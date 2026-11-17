"""Start, monitor and read the migration pipeline as a background process.

The pipeline runs detached from the viewer, so closing the browser or refreshing
the page does not stop it. State lives in output/.run_state.json.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from process_utils import background_kwargs

STATE_FILE = ".run_state.json"


def _state_path(root: Path) -> Path:
    return root / "output" / STATE_FILE


def _read_state(root: Path) -> dict[str, Any]:
    path = _state_path(root)
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def pid_is_running(pid: int) -> bool:
    """True if a process with this PID is alive (works on Windows and POSIX)."""
    if not pid:
        return False
    if os.name == "nt":
        # Ask Windows directly. Spawning tasklist opens a console window on every check.
        import ctypes
        from ctypes import wintypes

        still_active = 259  # STILL_ACTIVE
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        try:
            code = wintypes.DWORD()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return False
            return code.value == still_active
        finally:
            kernel32.CloseHandle(handle)
    try:
        # Reap our own finished child so it does not look alive as a zombie.
        done, _ = os.waitpid(pid, os.WNOHANG)
        if done == pid:
            return False
    except ChildProcessError:
        pass
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def status(root: Path) -> dict[str, Any]:
    """Return persisted exit status when available; never equate exit with success."""
    state = _read_state(root)
    if not state:
        return {"state": "NONE"}
    receipt_path = state.get("result_path")
    if receipt_path:
        try:
            receipt = json.loads(Path(receipt_path).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            receipt = None
        if isinstance(receipt, dict) and receipt.get("state") in {"SUCCEEDED", "FAILED", "CANCELLED"}:
            return {**state, **receipt}
    running = pid_is_running(int(state.get("pid") or 0))
    if running:
        return {**state, "state": "RUNNING"}
    # Legacy state files were written before receipt-based exit tracking.
    # Only a legacy status is ambiguous; new runs without a receipt were
    # interrupted, externally terminated, or crashed before writing one.
    return {**state, "state": "INTERRUPTED" if receipt_path else "FINISHED"}


def start(root: Path, command: list[str] | None = None, *, resume_run: Path | None = None, selected_workbooks: list[str] | None = None) -> dict[str, Any]:
    """Start the pipeline in the background. Refuses if a run is already active."""
    current = status(root)
    if current["state"] == "RUNNING":
        raise RuntimeError(f"A run is already in progress (PID {current.get('pid')}).")

    log_dir = root / "output"
    log_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_path = log_dir / f"run_{stamp}.log"
    stop_file = log_dir / f"run_{stamp}.stop"
    if resume_run is not None:
        from migration_lifecycle import resume_manifest, unfinished_workbooks
        resume_run = Path(resume_run).resolve()
        if resume_run.parent != log_dir.resolve():
            raise RuntimeError("Resume path must belong to this project's output folder")
        inputs = sorted(p for p in (root / "input").iterdir() if p.suffix.lower() in {".twb", ".twbx"})
        try:
            data = resume_manifest(resume_run, inputs)
        except (OSError, ValueError, KeyError) as exc:
            raise RuntimeError(f"Cannot resume run: {exc}") from exc
        if not unfinished_workbooks(data, inputs):
            raise RuntimeError("All workbooks in this run have finished; nothing to resume")
    cmd = command if command is not None else [sys.executable, str(root / "src" / "main.py")]
    if command is None:
        cmd = [*cmd, "--stop-file", str(stop_file)]
        if selected_workbooks is not None and resume_run is None:
            if not selected_workbooks:
                raise RuntimeError("Select at least one workbook before migration")
            available = {p.name for p in (root / "input").iterdir() if p.suffix.lower() in {".twb", ".twbx"}}
            if any(Path(name).name != name or name not in available for name in selected_workbooks):
                raise RuntimeError("Invalid or missing selected workbook")
            for name in selected_workbooks:
                cmd.extend(["--selected-workbook", name])
        if resume_run is not None:
            cmd.extend(["--resume-run", str(resume_run)])
    receipt_path = log_dir / f"run_{stamp}.result.json"
    # A dedicated supervisor writes a durable exit receipt even when the
    # Streamlit web process reloads or the user closes the browser.
    supervisor = [sys.executable, str(Path(__file__).with_name("run_supervisor.py")),
                  "--result", str(receipt_path), "--", *cmd]

    env = dict(os.environ, PYTHONUNBUFFERED="1")  # so the live log shows progress as it happens
    with log_path.open("w", encoding="utf-8") as log:
        process = subprocess.Popen(
            supervisor, cwd=str(root), stdout=log, stderr=subprocess.STDOUT, env=env,
            **background_kwargs()
        )

    state = {
        "pid": process.pid,
        "started_at": datetime.now().isoformat(timespec="seconds"),
        "log": str(log_path),
        "command": cmd,
        "result_path": str(receipt_path),
        "stop_file": str(stop_file),
        "resume_run": str(resume_run) if resume_run else None,
    }
    _state_path(root).write_text(json.dumps(state, indent=2), encoding="utf-8")
    return state


def active_run_manifest(root: Path, state: dict[str, Any]) -> dict[str, Any] | None:
    """Find the manifest belonging to the currently tracked process.

    A previous timestamped output must never be mistaken for the active run.
    File timestamps are compared in absolute time to accommodate the UTC
    manifest and local-time process-state timestamp.
    """
    resumed_path = state.get("resume_run")
    if resumed_path:
        candidate = Path(resumed_path).resolve()
        if candidate.parent == (root / "output").resolve():
            try:
                return json.loads((candidate / "run_manifest.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return None
        return None
    started = state.get("started_at")
    if not started:
        return None
    try:
        start_time = datetime.fromisoformat(started)
        if start_time.tzinfo is None:
            start_time = start_time.astimezone()
        start_ts = start_time.timestamp()
    except (TypeError, ValueError, OverflowError):
        return None
    output = root / "output"
    candidates = []
    for file in output.glob("*/run_manifest.json"):
        try:
            payload = json.loads(file.read_text(encoding="utf-8"))
            timestamp = datetime.fromisoformat(payload["started_at"])
            if timestamp.tzinfo is None:
                continue
            difference = timestamp.timestamp() - start_ts
            if -10 <= difference <= 120:
                candidates.append((abs(difference), payload))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return min(candidates, key=lambda item: item[0])[1] if candidates else None


def read_log_tail(log_path: str | Path, lines: int = 60) -> str:
    """Read a bounded portion of a potentially very large migration log.

    Read from the end so refreshing a long-running dashboard does not load the
    complete log into Streamlit memory. Invalid trailing UTF-8 is replaced.
    """
    if not log_path or lines <= 0:
        return ""
    path = Path(log_path)
    try:
        with path.open("rb") as handle:
            handle.seek(0, 2)
            remaining = handle.tell()
            chunks: list[bytes] = []
            found_lines = 0
            # Cap to 2 MB to avoid memory spikes on extremely long log lines.
            while remaining > 0 and sum(map(len, chunks)) < 2 * 1024 * 1024:
                size = min(16 * 1024, remaining, 2 * 1024 * 1024 - sum(map(len, chunks)))
                remaining -= size
                handle.seek(remaining)
                chunk = handle.read(size)
                chunks.append(chunk)
                found_lines += chunk.count(b"\n")
                if found_lines > lines:
                    break
        return "\n".join(b"".join(reversed(chunks)).decode("utf-8", errors="replace").splitlines()[-lines:])
    except (OSError, ValueError):
        return ""


def request_end(root: Path) -> dict[str, Any]:
    """Request a safe stop after the active workbook, without killing its AI call."""
    current = status(root)
    if current.get("state") != "RUNNING" or not current.get("stop_file"):
        raise RuntimeError("No controllable migration is running")
    flag = Path(current["stop_file"])
    if flag.parent.resolve() != (root / "output").resolve():
        raise RuntimeError("Invalid stop request location")
    flag.write_text("Stop after current workbook\n", encoding="utf-8")
    return current
