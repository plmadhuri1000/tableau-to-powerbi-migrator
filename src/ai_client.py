"""Governed configurable AI adapter for the migration pipeline.

The POC remains AI-driven: the selected provider performs semantic reasoning,
planning and translation.  This module supplies the guardrails around that reasoning:
text-only sessions, retries/timeouts, deterministic caching, a shared source-
fidelity policy, and provenance that can be audited without storing prompts.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import os
import random
import re
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CACHE_DIR = PROJECT_ROOT / ".cache" / "ai"
CACHE_SCHEMA_VERSION = "3"
AI_POLICY_VERSION = "3.1"

_AI_EVENTS: list[dict[str, Any]] = []
_AI_EVENTS_LOCK = Lock()


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _env_int(name: str, default: int, minimum: int = 0) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except ValueError:
        value = default
    return max(minimum, value)


def _env_float(name: str, default: float, minimum: float = 0.0) -> float:
    try:
        value = float(os.getenv(name, str(default)))
    except (ValueError, OverflowError):
        value = default
    if not math.isfinite(value):
        value = default
    return max(minimum, value)


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() not in {"0", "false", "no", "off"}


def _sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _infer_agent_name(system_prompt: str) -> str:
    """Return a stable, non-secret label for provenance."""
    first_lines = [line.strip() for line in system_prompt.splitlines() if line.strip()]
    if not first_lines:
        return "UNKNOWN_AI_AGENT"
    first = first_lines[0]
    if first.lower().startswith("you are "):
        first = first[8:]
    return first.rstrip(".")[:120]


def _deny_permission_request(request, invocation):  # noqa: ARG001
    """Deny every Copilot permission request; migration AI is text-only."""
    from copilot.rpc import PermissionDecisionReject

    kind = type(request).__name__
    return PermissionDecisionReject(
        feedback=(
            "Tool execution is disabled for Tableau migration AI sessions "
            f"(request type: {kind}). Return text only."
        )
    )


def _combined_prompt(system_prompt: str, user_prompt: str) -> str:
    # This contract applies to every agent, including future agents, so source
    # fidelity does not depend on each individual prompt author remembering it.
    governance = f"""
GLOBAL MIGRATION GOVERNANCE (policy {AI_POLICY_VERSION}):
- This is an AI-driven migration, but deterministic Tableau evidence is the factual source of truth.
- Never invent source objects, target bindings, relationships, fields, calculations, filters, parameters, or interactions.
- Preserve every source-facing Tableau dashboard and worksheet name EXACTLY, including capitalization, spaces and names such as "Sheet 12". Do not improve, normalize or rewrite those names.
- Internal technical identifiers may be normalized only when the target format requires it.
- If AI reasoning conflicts with canonical/knowledge-graph evidence, the deterministic evidence wins.
- Never choose an unrelated measure merely to populate an empty chart; preserve missing axis/measure evidence and require review.
- A Power BI page, text box or image is not evidence that a Tableau worksheet was migrated as a functioning data visual.
- Do not claim numerical parity or runtime success from static syntax checks or from a structurally valid PBIP.
- If a calculation required by a worksheet has no validated translation, report the missing dependency explicitly rather than silently stripping the data binding.
- If required semantics cannot be proven from supplied evidence, return REVIEW_REQUIRED (or the agent's equivalent) and explain the uncertainty instead of guessing.
- Before returning, silently self-check that referenced objects exist in the supplied input, required output coverage is complete, names are preserved, and the requested JSON/schema is valid.
- Do not reveal chain-of-thought. Return only the requested final structured result.
""".strip()

    return f"""
SYSTEM INSTRUCTIONS:

{system_prompt}

{governance}

USER REQUEST:

{user_prompt}

IMPORTANT:
Follow the system instructions exactly.
Do not use external tools.
Return only the requested response.
"""


def _cache_enabled() -> bool:
    return _env_bool("TABLEAU_MIGRATION_AI_CACHE", True)


def _cache_dir() -> Path:
    override = os.getenv("TABLEAU_MIGRATION_AI_CACHE_DIR")
    if override:
        return Path(override).expanduser().resolve()
    return DEFAULT_CACHE_DIR


def _cache_key(combined_prompt: str, model: str, provider: str = "copilot") -> str:
    payload = "\n".join([CACHE_SCHEMA_VERSION, AI_POLICY_VERSION, provider, model, combined_prompt]).encode(
        "utf-8"
    )
    return hashlib.sha256(payload).hexdigest()


def _read_cache(key: str) -> str | None:
    if not _cache_enabled():
        return None
    path = _cache_dir() / f"{key}.txt"
    try:
        content = path.read_text(encoding="utf-8")
    except (FileNotFoundError, OSError):
        return None
    return content or None


def _write_cache(key: str, content: str) -> None:
    if not _cache_enabled() or not content:
        return
    cache_dir = _cache_dir()
    temp_path: Path | None = None
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=cache_dir,
            prefix=f".{key}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            handle.write(content)
            temp_path = Path(handle.name)
        temp_path.replace(cache_dir / f"{key}.txt")
    except OSError:
        try:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)
        except Exception:
            pass


def _append_provenance_file(event: dict[str, Any]) -> None:
    raw = os.getenv("TABLEAU_MIGRATION_AI_PROVENANCE_PATH", "").strip()
    if not raw:
        return
    path = Path(raw).expanduser()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(event, ensure_ascii=False, sort_keys=True) + "\n")
    except OSError:
        # Provenance must not make an otherwise valid migration fail.
        pass


def _record_ai_event(event: dict[str, Any]) -> None:
    with _AI_EVENTS_LOCK:
        _AI_EVENTS.append(dict(event))
    _append_provenance_file(event)


def reset_ai_provenance() -> None:
    with _AI_EVENTS_LOCK:
        _AI_EVENTS.clear()


def get_ai_provenance_events() -> list[dict[str, Any]]:
    with _AI_EVENTS_LOCK:
        return [dict(event) for event in _AI_EVENTS]


def get_ai_provenance_summary() -> dict[str, Any]:
    events = get_ai_provenance_events()
    agents: dict[str, int] = {}
    models: dict[str, int] = {}
    for event in events:
        agents[event.get("agent", "UNKNOWN_AI_AGENT")] = agents.get(
            event.get("agent", "UNKNOWN_AI_AGENT"), 0
        ) + 1
        models[event.get("model", "unknown")] = models.get(event.get("model", "unknown"), 0) + 1
    return {
        "policy_version": AI_POLICY_VERSION,
        "call_count": len(events),
        "successful_calls": sum(1 for event in events if event.get("status") == "SUCCESS"),
        "failed_calls": sum(1 for event in events if event.get("status") == "FAILED"),
        "cache_hits": sum(1 for event in events if event.get("cache_hit")),
        "agents": agents,
        "models": models,
        "provenance_file": os.getenv("TABLEAU_MIGRATION_AI_PROVENANCE_PATH") or None,
    }


async def _call_copilot_once(
    combined_prompt: str,
    *,
    model: str,
    timeout_seconds: int,
) -> str:
    try:
        from copilot import CopilotClient
    except ImportError as error:
        raise RuntimeError(
            "GitHub Copilot SDK is not installed. Run: pip install -r requirements.txt"
        ) from error

    copilot_home = Path(
        os.getenv("TABLEAU_MIGRATION_COPILOT_HOME", str(Path.home() / ".copilot"))
    ).expanduser()
    copilot_home.mkdir(parents=True, exist_ok=True)

    async with CopilotClient(mode="empty", base_directory=str(copilot_home)) as client:
        async with await client.create_session(
            model=model,
            on_permission_request=_deny_permission_request,
            tools=[],
            available_tools=[],
            enable_config_discovery=False,
            enable_session_store=False,
        ) as session:
            try:
                response = await asyncio.wait_for(
                    session.send_and_wait(combined_prompt), timeout=timeout_seconds
                )
            except asyncio.TimeoutError as error:
                raise TimeoutError(
                    f"Copilot call exceeded {timeout_seconds} seconds."
                ) from error

            if not response:
                raise RuntimeError("Copilot returned no response.")
            content = getattr(response.data, "content", None)
            if not content:
                raise RuntimeError("Copilot response contained no message content.")
            return content


def _ai_provider() -> str:
    # GitHub Copilot is the default provider. Set TABLEAU_MIGRATION_AI_PROVIDER=gemini to use Gemini.
    provider = os.getenv("TABLEAU_MIGRATION_AI_PROVIDER", "copilot").strip().lower()
    if provider not in {"gemini", "copilot"}:
        raise ValueError("TABLEAU_MIGRATION_AI_PROVIDER must be 'gemini' or 'copilot'.")
    return provider


def _call_gemini_sync(combined_prompt: str, *, model: str, timeout_seconds: int) -> str:
    """Single text-only Gemini request; no project files or tools are exposed."""
    try:
        from google import genai
        from google.genai import types
    except ImportError as error:
        raise RuntimeError("Gemini SDK missing; run: python -m pip install -r requirements.txt") from error
    if not os.getenv("GEMINI_API_KEY"):
        raise RuntimeError("GEMINI_API_KEY is not set in this Python process.")
    client = genai.Client(
        api_key=os.environ["GEMINI_API_KEY"],
        http_options=types.HttpOptions(timeout=timeout_seconds * 1000),
    )
    try:
        response = client.models.generate_content(
            model=model,
            contents=combined_prompt,
            config=types.GenerateContentConfig(temperature=0),
        )
        content = response.text
        if not content or not content.strip():
            raise RuntimeError("Gemini returned empty text (possibly blocked or truncated).")
        return content
    finally:
        client.close()


async def _call_gemini_once(combined_prompt: str, *, model: str, timeout_seconds: int) -> str:
    return await asyncio.wait_for(
        asyncio.to_thread(_call_gemini_sync, combined_prompt, model=model, timeout_seconds=timeout_seconds),
        timeout=timeout_seconds + 5,
    )


def _non_retryable_provider_error(error: Exception) -> bool:
    """Stop immediately for permanent API failures; retry server overloads.

    Prevent repeated calls on expired model names, invalid credentials, or
    exhausted billing/quota. Do not inspect error strings (which may vary).
    """
    code = getattr(error, "code", None)
    if code is None:
        code = getattr(error, "status_code", None)
    if code is None and getattr(error, "response", None) is not None:
        code = getattr(error.response, "status_code", None)
    try:
        code = int(code)
    except (ValueError, TypeError):
        return False
    return code in {400, 401, 403, 404, 413, 422}


_RATE_LIMIT_CODES = {429}
_OVERLOAD_CODES = {503}
_DAILY_QUOTA_MARKERS = ("perday", "per_day", "per day", "daily")


def _is_rate_limited(error: Exception) -> bool:
    """True for quota/rate-limit responses that clear after a short wait."""
    code = getattr(error, "code", None)
    if code is None:
        code = getattr(error, "status_code", None)
    try:
        if int(code) in _RATE_LIMIT_CODES:
            return True
    except (ValueError, TypeError):
        pass
    text = str(error).upper()
    return "RESOURCE_EXHAUSTED" in text or "RATE LIMIT" in text or "QUOTA" in text


def _is_overloaded(error: Exception) -> bool:
    """True for temporary overload (503 UNAVAILABLE, 'high demand'). These clear after a wait."""
    code = getattr(error, "code", None)
    if code is None:
        code = getattr(error, "status_code", None)
    try:
        if int(code) in _OVERLOAD_CODES:
            return True
    except (ValueError, TypeError):
        pass
    text = str(error).upper()
    return "503" in text or "UNAVAILABLE" in text or "HIGH DEMAND" in text


def _is_daily_quota(error: Exception) -> bool:
    """Daily quotas do not reset within a retry window, so waiting is wasted."""
    text = str(error).casefold()
    return any(marker in text for marker in _DAILY_QUOTA_MARKERS)


def _server_retry_delay(error: Exception) -> float | None:
    """Read the provider's suggested wait (e.g. 'retry in 38.2s' or 'retryDelay': '38s')."""
    text = str(error)
    match = re.search(r"retry(?:Delay)?[\"'\s:in]*?(\d+(?:\.\d+)?)\s*s", text, re.IGNORECASE)
    if match:
        return float(match.group(1))
    return None


async def _with_heartbeat(awaitable, label: str, every: float = 60.0):
    """Await an AI call, printing elapsed time every `every` seconds so a long wait is visible."""
    task = asyncio.ensure_future(awaitable)
    started = time.perf_counter()
    while True:
        done, _ = await asyncio.wait({task}, timeout=every)
        if done:
            return task.result()
        elapsed = int(time.perf_counter() - started)
        print(f"  waiting for AI ({label}): {elapsed} s elapsed", flush=True)


async def _call_copilot_async(system_prompt: str, user_prompt: str) -> str:
    combined_prompt = _combined_prompt(system_prompt, user_prompt)
    provider = _ai_provider()
    model_default = "gemini-3.1-flash-lite" if provider == "gemini" else "auto"
    # The pipeline-wide override wins, followed by the provider-specific setting
    # used in VS Code setup. Never accidentally apply GEMINI_MODEL to Copilot.
    model = (os.getenv("TABLEAU_MIGRATION_AI_MODEL") or
             (os.getenv("GEMINI_MODEL") if provider == "gemini" else None) or
             model_default).strip() or model_default
    timeout_seconds = _env_int("TABLEAU_MIGRATION_AI_TIMEOUT_SECONDS", 300, minimum=1)
    retries = _env_int("TABLEAU_MIGRATION_AI_RETRIES", 2, minimum=0)
    backoff_seconds = _env_float(
        "TABLEAU_MIGRATION_AI_RETRY_BACKOFF_SECONDS", 2.0, minimum=0.0
    )

    agent = _infer_agent_name(system_prompt)
    started_at = _utc_now()
    started_perf = time.perf_counter()
    key = _cache_key(combined_prompt, model, provider)
    base_event: dict[str, Any] = {
        "event_schema_version": "1.0",
        "policy_version": AI_POLICY_VERSION,
        "started_at": started_at,
        "agent": agent,
        "model": model,
        "provider": provider,
        "system_prompt_sha256": _sha256_text(system_prompt),
        "user_prompt_sha256": _sha256_text(user_prompt),
        "request_sha256": key,
    }

    cached = _read_cache(key)
    if cached is not None:
        event = {
            **base_event,
            "finished_at": _utc_now(),
            "duration_ms": round((time.perf_counter() - started_perf) * 1000, 2),
            "status": "SUCCESS",
            "cache_hit": True,
            "attempts": 0,
            "response_sha256": _sha256_text(cached),
        }
        _record_ai_event(event)
        return cached

    rate_limit_retries = _env_int("TABLEAU_MIGRATION_AI_RATE_LIMIT_RETRIES", 8, minimum=0)
    rate_limit_wait = _env_float("TABLEAU_MIGRATION_AI_RATE_LIMIT_WAIT_SECONDS", 65.0, minimum=0.0)
    last_error: Exception | None = None
    attempts = 0
    rate_limit_attempts = 0
    overload_retries = _env_int("TABLEAU_MIGRATION_AI_OVERLOAD_RETRIES", 6, minimum=0)
    overload_wait = _env_float("TABLEAU_MIGRATION_AI_OVERLOAD_WAIT_SECONDS", 20.0, minimum=0.0)
    overload_attempts = 0
    attempt = -1
    while True:
        attempt += 1
        attempts = attempt + 1
        try:
            if provider == "gemini":
                content = await _with_heartbeat(
                    _call_gemini_once(combined_prompt, model=model, timeout_seconds=timeout_seconds),
                    f"{agent}, {provider}",
                )
            else:
                content = await _with_heartbeat(
                    _call_copilot_once(combined_prompt, model=model, timeout_seconds=timeout_seconds),
                    f"{agent}, {provider}",
                )
            _write_cache(key, content)
            event = {
                **base_event,
                "finished_at": _utc_now(),
                "duration_ms": round((time.perf_counter() - started_perf) * 1000, 2),
                "status": "SUCCESS",
                "cache_hit": False,
                "attempts": attempts,
                "response_sha256": _sha256_text(content),
            }
            _record_ai_event(event)
            return content
        except Exception as error:
            last_error = error
            if _non_retryable_provider_error(error):
                break
            if _is_overloaded(error) and not _is_daily_quota(error):
                if overload_attempts >= overload_retries:
                    break
                overload_attempts += 1
                # Short, capped waits: a few minutes in total, so a stalled run is visible quickly.
                await asyncio.sleep(min(overload_wait, 60.0))
                attempt -= 1  # overload waits do not consume ordinary retries
                continue
            if _is_rate_limited(error):
                if _is_daily_quota(error) or rate_limit_attempts >= rate_limit_retries:
                    break
                rate_limit_attempts += 1
                wait = _server_retry_delay(error)
                delay = max(wait + 1.0 if wait is not None else 0.0, rate_limit_wait)
                await asyncio.sleep(delay)
                attempt -= 1  # rate-limit waits do not consume ordinary retries
                continue
            if attempt >= retries:
                break
            delay = backoff_seconds * (2**attempt)
            if delay > 0:
                delay += random.uniform(0.0, min(0.5, delay * 0.1))
                await asyncio.sleep(delay)

    assert last_error is not None
    _record_ai_event(
        {
            **base_event,
            "finished_at": _utc_now(),
            "duration_ms": round((time.perf_counter() - started_perf) * 1000, 2),
            "status": "FAILED",
            "cache_hit": False,
            "attempts": attempts,
            "error_type": type(last_error).__name__,
            "error_message_sha256": _sha256_text(str(last_error)),
        }
    )
    raise last_error


def call_copilot(system_prompt: str, user_prompt: str) -> str:
    """Compatibility entry point; routes to configured Gemini or Copilot."""
    try:
        return asyncio.run(_call_copilot_async(system_prompt, user_prompt))
    except Exception as error:
        raise RuntimeError(f"Migration AI provider call failed: {error}") from error
