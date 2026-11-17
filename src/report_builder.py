"""Reports for the results page: live progress, lineage, quality, conversion, errors and next steps.

Everything is read from the files a run already writes, so it works for any workbook.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

STAGE_HEADER = re.compile(r"^\[(\d+)/(\d+)\]\s+(.+?)\s*$")
ERROR_HINTS = ("failed", "traceback", "error", "invalid json", "unavailable", "503", "429")


def _json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None


# ------------------------------------------------------------------ live progress
def parse_progress(log_text: str, total: int = 20) -> dict[str, Any]:
    """Which stages have started, which one is running now, and the latest activity line."""
    stages: dict[int, str] = {}
    last_activity = ""
    for line in log_text.splitlines():
        match = STAGE_HEADER.match(line.strip())
        if match:
            stages[int(match.group(1))] = match.group(3)
        elif line.strip() and "waiting for AI" in line or "AI attempt" in line:
            last_activity = line.strip()
    current = max(stages) if stages else 0
    return {
        "total": total,
        "current": current,
        "current_name": stages.get(current, "Not started"),
        "completed": max(current - 1, 0),
        "stages": [{"number": n, "name": stages[n],
                    "state": "done" if n < current else "running" if n == current else "waiting"}
                   for n in sorted(stages)],
        "latest_activity": last_activity,
    }


def multi_workbook_progress(log_text: str, workbook_total: int, manifest: dict[str, Any] | None = None,
                            *, process_finished: bool = False, total_stages: int = 20) -> dict[str, Any]:
    """Run-wide progress; stage counters restart for every Tableau workbook.

    Prefer the authoritative per-workbook run manifest. The log-only fallback
    treats a restart at stage 1 as a *new workbook*, not a regression or a
    previously completed migration. Never claim 100% before process exit.
    """
    workbook_total = max(1, int(workbook_total or 1))
    total_stages = max(1, int(total_stages or 20))
    records = (manifest or {}).get("workbooks") if isinstance(manifest, dict) else None
    if isinstance(records, dict) and records:
        expected = len((manifest or {}).get("inputs") or []) or workbook_total
        workbook_total = max(workbook_total, expected, len(records))
        finished = sum(record.get("status") in {"COMPLETED", "FAILED"}
                       for record in records.values() if isinstance(record, dict))
        active = next(((name, rec) for name, rec in records.items()
                       if isinstance(rec, dict) and rec.get("status") == "RUNNING"), None)
        if active:
            name, record = active
            stage = record.get("current_stage") or {}
            current = int(stage.get("number") or 0)
            completed = min(total_stages, len(record.get("completed_stages") or []))
            current_name = stage.get("name") or "Preparing workbook"
            workbook_number = min(workbook_total, finished + 1)
        else:
            name = ""
            current = 0
            completed = 0
            current_name = "Finalizing run" if finished else "Preparing workbooks"
            workbook_number = min(workbook_total, finished + 1)
        overall_completed = min(workbook_total * total_stages, finished * total_stages + completed)
        if not process_finished:
            overall_completed = min(overall_completed, workbook_total * total_stages - 1)
        return {"workbook_total": workbook_total, "workbook_number": workbook_number,
                "workbook_name": name, "completed_workbooks": finished,
                "current": current, "current_name": current_name,
                "completed": overall_completed, "total": workbook_total * total_stages,
                "finished": bool(process_finished)}

    # Log fallback for older runs without a manifest, based on the last
    # occurrence of stage 1, rather than the maximum stage ever observed.
    seen = 0
    previous = 0
    current = 0
    current_name = "Preparing workbooks"
    for line in log_text.splitlines():
        match = STAGE_HEADER.match(line.strip())
        if not match:
            continue
        number = int(match.group(1))
        if seen == 0 or (number == 1 and previous > 1):
            seen += 1
        previous = number
        current = number
        current_name = match.group(3)
    finished_workbooks = max(0, seen - 1)
    completed = min(workbook_total * total_stages,
                    finished_workbooks * total_stages + max(0, current - 1))
    if not process_finished:
        completed = min(completed, workbook_total * total_stages - 1)
    return {"workbook_total": workbook_total, "workbook_number": min(workbook_total, max(1, seen)),
            "workbook_name": "", "completed_workbooks": finished_workbooks,
            "current": current, "current_name": current_name,
            "completed": completed, "total": workbook_total * total_stages,
            "finished": bool(process_finished)}


# ------------------------------------------------------------------ errors and explanations
ERROR_RULES: list[tuple[re.Pattern, str, str, str]] = [
    (re.compile(r"503|UNAVAILABLE|high demand", re.I),
     "The AI service is busy",
     "The AI provider was overloaded, so it did not answer. The pipeline waited and retried, but the service stayed busy.",
     "Wait 15 to 30 minutes and start the run again. Finished AI results are kept, so only the remaining work runs."),
    (re.compile(r"429|RESOURCE_EXHAUSTED|quota|rate limit", re.I),
     "The AI usage limit was reached",
     "The AI provider limits how many requests can be sent in a period, and that limit was hit.",
     "Wait a minute and retry, or check the account's usage limit."),
    (re.compile(r"invalid JSON", re.I),
     "The AI reply was not in the expected format",
     "The AI answered, but the answer could not be read as structured data, usually because of extra text or a cut-off reply.",
     "The pipeline retries automatically. If it keeps failing, the workbook needs a smaller batch, or the developer should check the log."),
    (re.compile(r"Calculation decision is missing", re.I),
     "The AI left a calculation without a decision",
     "The AI reply did not say what to do with one of the calculations in the batch.",
     "The pipeline retries that batch. A repeat failure means that calculation needs a manual decision."),
    (re.compile(r"does not resolve uniquely|not in the extracted data|Planned source column", re.I),
     "A planned column is not in the data",
     "The migration plan refers to a column that the extracted data does not contain.",
     "Check the field in the Tableau source. If it is a real field, include its table in the extract and run again."),
    (re.compile(r"TABLEAU_SYNTAX_REMAINS", re.I),
     "A formula still contains Tableau syntax",
     "The translated formula still has Tableau-only code, so it cannot run in Power BI as written.",
     "Rewrite that formula by hand in DAX, or accept it as a review item."),
    (re.compile(r"UNKNOWN_TARGET_TABLE_REFERENCE", re.I),
     "A formula refers to a table that does not exist",
     "The formula uses a table name that is not in the Power BI model.",
     "Check the table name in the model and correct the formula."),
    (re.compile(r"SOURCE_DEPENDENCY_ARITHMETIC_NOT_PRESERVED", re.I),
     "A formula changes the arithmetic of its source",
     "The check found that the translated formula does not keep the original calculation's arithmetic.",
     "Compare the formula with Tableau on a few values before using it."),
    (re.compile(r"timed out|timeout", re.I),
     "The AI call took too long",
     "One AI call did not finish within the time limit.",
     "Run again. If it repeats, raise the timeout setting."),
    (re.compile(r"Power BI artifact generation failed|ArtifactGenerationError", re.I),
     "The Power BI project could not be built",
     "A step that writes the Power BI files failed. The message after this line gives the exact cause.",
     "Read the message after the failure line. It names the table or column involved."),
]


def explain_error(text: str) -> dict[str, str]:
    for pattern, title, why, action in ERROR_RULES:
        if pattern.search(text):
            return {"title": title, "why": why, "action": action}
    return {"title": "Unexpected error",
            "why": "The message does not match a known cause.",
            "action": "Send the message and the run log to the developer."}


def errors_from_log(log_text: str) -> list[dict[str, str]]:
    """Each failing line, grouped by its explanation, with the stage it happened in."""
    stage = "Not started"
    found: list[dict[str, str]] = []
    for line in log_text.splitlines():
        header = STAGE_HEADER.match(line.strip())
        if header:
            stage = header.group(3)
            continue
        lower = line.lower()
        if any(hint in lower for hint in ERROR_HINTS) and ("attempt" in lower or "failed" in lower
                                                           or "error" in lower or "invalid" in lower
                                                           or "review" in lower or "503" in lower):
            explanation = explain_error(line)
            found.append({"stage": stage, "message": line.strip(), **explanation})
    return found


def errors_from_manifest(manifest: dict[str, Any] | None, workbook: str) -> list[dict[str, str]]:
    if not manifest:
        return []
    record = (manifest.get("workbooks") or {}).get(workbook) or {}
    error = record.get("error")
    if not error:
        return []
    text = json.dumps(error) if not isinstance(error, str) else error
    stage = (record.get("current_stage") or {}).get("name", "Unknown stage")
    return [{"stage": str(stage), "message": text[:600], **explain_error(text)}]


# ------------------------------------------------------------------ lineage
def lineage(workbook_dir: Path) -> dict[str, Any]:
    """The chain from Tableau content to Power BI content, with counts at each step."""
    meta = _json(workbook_dir / "metadata" / "metadata.json") or {}
    wb = (meta.get("workbooks") or [{}])[0]
    dax = _json(workbook_dir / "generation" / "dax_plan.json") or {}
    dax_calcs = [c for w in dax.get("workbooks", []) for c in w.get("calculations", [])]
    art = _json(workbook_dir / "powerbi_artifact" / "artifact_manifest.json") or {}
    summary = art.get("summary") or {}
    tables = list((workbook_dir / "materialized_source" / "tables").glob("*.csv"))
    return {
        "steps": [
            {"step": "Tableau workbook", "items": len(wb.get("worksheets", [])) + len(wb.get("dashboards", [])),
             "detail": f"{len(wb.get('worksheets', []))} worksheets, {len(wb.get('dashboards', []))} dashboards"},
            {"step": "Data sources", "items": len(wb.get("data_sources", [])),
             "detail": f"{len(tables)} data table(s) extracted"},
            {"step": "Calculations", "items": len(wb.get("calculations", [])) or len(dax_calcs),
             "detail": f"{sum(1 for c in dax_calcs if c.get('candidate_dax_expression'))} candidate formula(s), "
                       f"{sum(1 for c in dax_calcs if c.get('review_suggestion_dax_expression') and not c.get('candidate_dax_expression'))} with a review-only formula"},
            {"step": "Power BI model", "items": int(summary.get("measures_generated", 0) or 0),
             "detail": f"{summary.get('semantic_tables_generated', 0)} tables, {summary.get('measures_generated', 0)} measures"},
            {"step": "Worksheets", "items": int(summary.get("worksheet_visuals_generated", 0) or 0),
             "detail": f"{summary.get('worksheet_visuals_generated', 0)} created, {summary.get('worksheet_visuals_suppressed', 0)} withheld"},
            {"step": "Report pages", "items": int(summary.get("pages_generated", 0) or 0),
             "detail": f"{summary.get('pages_generated', 0)} pages, {summary.get('visuals_generated', 0)} visuals"},
        ],
    }


# ------------------------------------------------------------------ quality and processing
def quality(workbook_dir: Path) -> list[dict[str, str]]:
    checks: list[dict[str, str]] = []
    validation = _json(workbook_dir / "validation" / "artifact_validation.json") or {}
    if validation:
        checks.append({"check": "Power BI project structure",
                       "result": str(validation.get("validation_status") or "UNKNOWN"),
                       "detail": f"{(validation.get('summary') or {}).get('error_count', 0)} error(s), "
                                 f"{(validation.get('summary') or {}).get('warning_count', 0)} warning(s)"})
    canonical = _json(workbook_dir / "validation" / "canonical_validation.json") or {}
    if canonical:
        rows = canonical.get("workbooks") or [{}]
        status = str(canonical.get("overall_status") or "UNKNOWN")
        missing = sum(int(r.get("missing_objects", 0) or 0) for r in rows if isinstance(r, dict))
        mismatch = sum(int(r.get("mismatches", 0) or 0) for r in rows if isinstance(r, dict))
        checks.append({"check": "Tableau model read-back", "result": status,
                       "detail": f"{missing} missing object(s), {mismatch} mismatch(es)"})
    kg = _json(workbook_dir / "canonical" / "knowledge_graph.json") or {}
    if kg:
        diagnostics = kg.get("diagnostics") or []
        checks.append({"check": "Lineage graph",
                       "result": "WARN" if diagnostics else "PASS",
                       "detail": f"{len(kg.get('nodes', []))} nodes, {len(kg.get('edges', []))} links, {len(diagnostics)} diagnostic(s)"})
    parity = _json(workbook_dir / "validation" / "numerical_parity.json") or {}
    if parity:
        checks.append({"check": "Numbers against source data",
                       "result": str(parity.get("status") or parity.get("validation_status") or "UNKNOWN"),
                       "detail": "Static check only; open Power BI and compare the Verification tab for a full check"})
    return checks


def processing(workbook_dir: Path, manifest: dict[str, Any] | None, workbook: str) -> dict[str, Any]:
    record = ((manifest or {}).get("workbooks") or {}).get(workbook) or {}
    return {
        "status": str(record.get("status") or "UNKNOWN"),
        "started": str(record.get("started_at") or ""),
        "finished": str(record.get("finished_at") or ""),
        "completed_stages": len(record.get("completed_stages") or []),
    }


# ------------------------------------------------------------------ conversion percentages
def _pct(part: int, whole: int) -> float | None:
    return round(100.0 * part / whole, 1) if whole else None


def conversion(overview: dict[str, Any]) -> list[dict[str, Any]]:
    """Each measure of success, as count and percentage, in plain words."""
    calcs = overview.get("calculations") or []
    with_formula = sum(1 for c in calcs if str(c.get("status")) != "Not converted")
    confirmed = sum(1 for c in calcs if c.get("runtime_verified") or c.get("verified"))
    dash = overview.get("dashboards") or []
    dash_ready = sum(1 for d in dash if d.get("worksheets_total") and d.get("worksheets_created") == d.get("worksheets_total"))
    ws_total = overview.get("worksheets_total", 0)
    ws_made = overview.get("worksheets_generated", 0)
    rows = [
        ("Calculations with a formula", with_formula, len(calcs), "Share of Tableau calculations that now have a DAX formula"),
        ("Worksheets created", ws_made, ws_total, "Share of Tableau worksheets that became Power BI visuals"),
        ("Dashboards fully created", dash_ready, len(dash), "Share of dashboards where every worksheet is created"),
        ("Calculations checked against Tableau", confirmed, len(calcs), "Share confirmed to match. The only measure of correctness"),
    ]
    return [{"measure": m, "done": d, "total": t, "percent": _pct(d, t), "meaning": note}
            for m, d, t, note in rows]


# ------------------------------------------------------------------ next steps
def next_steps(errors: list[dict[str, str]], checks: list[dict[str, str]], conv: list[dict[str, Any]]) -> list[str]:
    steps: list[str] = []
    for err in errors:
        if err["action"] not in steps:
            steps.append(err["action"])
    for check in checks:
        if str(check.get("result", "")).upper() in {"FAIL", "FAILED"}:
            steps.append(f"Fix the failed check '{check['check']}': {check['detail']}.")
    by = {c["measure"]: c for c in conv}
    if by.get("Calculations checked against Tableau", {}).get("done") == 0:
        steps.append("Check a few key numbers against Tableau using the Verification tab. Nothing is confirmed yet.")
    if by.get("Worksheets created", {}).get("percent") not in (None, 100.0):
        steps.append("Review the withheld worksheets in the Dashboards tab and start with the dashboard your manager uses most.")
    return steps or ["No action needed beyond the review items."]


def logs_for_run(output_dir: Path, run_name: str, window_seconds: int = 120) -> list[Path]:
    """Run logs (output/run_<timestamp>.log) that started within a couple of minutes of this run folder."""
    from datetime import datetime

    try:
        run_time = datetime.strptime(run_name[:15], "%Y%m%d_%H%M%S")
    except ValueError:
        return []
    found = []
    for log in sorted(Path(output_dir).glob("run_*.log")):
        try:
            log_time = datetime.strptime(log.stem.replace("run_", "")[:15], "%Y%m%d_%H%M%S")
        except ValueError:
            continue
        if abs((log_time - run_time).total_seconds()) <= window_seconds:
            found.append(log)
    return found
