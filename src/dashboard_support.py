"""Generic, UI-independent helpers for the migration dashboard.

No Tableau workbook identity or migration outcome is hardcoded here.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

SUPPORTED_SUFFIXES = frozenset({'.twb', '.twbx'})
_INVALID_WINDOWS_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def safe_upload_name(name: str) -> str:
    """Validate a user-supplied upload name before storing it in input/."""
    if not isinstance(name, str) or not name or name != name.strip():
        raise ValueError('The uploaded file needs a valid filename.')
    if name in {'.', '..'} or Path(name).name != name or _INVALID_WINDOWS_NAME.search(name):
        raise ValueError('The filename contains invalid or unsafe characters.')
    if name.endswith(('.', ' ')) or name.split('.')[0].upper() in {
        'CON', 'PRN', 'AUX', 'NUL', *(f'COM{i}' for i in range(1, 10)),
        *(f'LPT{i}' for i in range(1, 10)),
    }:
        raise ValueError('The filename is reserved or unsupported on Windows.')
    if Path(name).suffix.lower() not in SUPPORTED_SUFFIXES:
        raise ValueError('Only Tableau .twb and .twbx files can be uploaded.')
    return name


def stage_upload(folder: Path, name: str, content: bytes, *, replace: bool = False) -> str:
    """Save a workbook without silently replacing a different staged workbook.

    Returns one of ``saved``, ``unchanged``, or ``conflict``.
    """
    filename = safe_upload_name(name)
    folder.mkdir(parents=True, exist_ok=True)
    destination = folder / filename
    if destination.exists():
        if destination.is_symlink() or not destination.is_file():
            raise ValueError('The upload destination is not a regular file.')
        if destination.read_bytes() == content:
            return 'unchanged'
        if not replace:
            return 'conflict'
    temp = folder / f'.{filename}.{os.getpid()}.uploading'
    try:
        temp.write_bytes(content)
        temp.replace(destination)
    finally:
        temp.unlink(missing_ok=True)
    return 'saved'


def portfolio_health(rows: list[dict]) -> dict[str, int]:
    """Count gates exactly as recorded; errors and unknown gates are not ready."""
    result = {'total': len(rows), 'ready': 0, 'review': 0, 'blocked': 0, 'unknown': 0,
              'worksheets_generated': 0, 'worksheets_total': 0}
    for row in rows:
        gate = str(row.get('deployment_status') or row.get('status') or '').upper()
        if gate == 'READY':
            result['ready'] += 1
        elif gate == 'REVIEW_PENDING':
            result['review'] += 1
        elif gate in {'BLOCKED', 'FAILED', 'ERROR'}:
            result['blocked'] += 1
        else:
            result['unknown'] += 1
        # Use original numeric counts rather than parsing display strings.
        result['worksheets_generated'] += int(row.get('worksheets_generated_count') or 0)
        result['worksheets_total'] += int(row.get('worksheets_total_count') or 0)
    return result


def coverage_breakdown(rows: list[dict]) -> dict[str, int]:
    """Source-grounded worksheet coverage; an absent total is not full coverage."""
    generated = sum(max(0, int(r.get('worksheets_generated_count') or 0)) for r in rows)
    total = sum(max(0, int(r.get('worksheets_total_count') or 0)) for r in rows)
    generated = min(generated, total)
    return {'generated': generated, 'withheld': total - generated, 'total': total}


def action_breakdown(actions: list[dict]) -> dict[str, int]:
    """Count actionable priorities exactly as recorded in run-generated action lists."""
    counts = {'Blocking': 0, 'Review': 0, 'Other': 0}
    for item in actions:
        if str(item.get('status', '')).strip().lower() in {'done', 'closed', 'resolved', 'signed off'}:
            continue
        try:
            priority = int(item.get('priority', 0))
        except (TypeError, ValueError):
            priority = 0
        counts['Blocking' if priority == 1 else 'Review' if priority == 2 else 'Other'] += 1
    return counts


def dashboard_coverage(dashboards: list[dict]) -> dict[str, int]:
    """Count worksheet placement coverage without equating it to visual parity."""
    counts = {'Complete': 0, 'Partial': 0, 'Not generated': 0}
    for dashboard in dashboards:
        total = max(0, int(dashboard.get('worksheets_total') or 0))
        made = max(0, int(dashboard.get('worksheets_created') or 0))
        if total and made >= total:
            counts['Complete'] += 1
        elif made:
            counts['Partial'] += 1
        else:
            counts['Not generated'] += 1
    return counts


def deployment_evidence(workbook_dir: Path) -> dict:
    """Read validation evidence without silently rewriting historical gate decisions.

    Coverage warnings and structural errors must remain distinct in the UI.
    Missing/unreadable validation is unknown, never a pass.
    """
    import json

    path = Path(workbook_dir) / "validation" / "artifact_validation.json"
    out = {"available": False, "status": "UNKNOWN", "errors": 0,
           "warnings": 0, "critical_issues": [], "coverage_issues": []}
    try:
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(payload, dict):
            return out
        summary = payload.get("summary") or {}
        if not isinstance(summary, dict):
            return out
        out.update(available=True, status=str(payload.get("validation_status") or "UNKNOWN"),
                   errors=max(0, int(summary.get("error_count") or 0)),
                   warnings=max(0, int(summary.get("warning_count") or 0)))
        for issue in payload.get("issues") or []:
            if not isinstance(issue, dict):
                continue
            row = {"code": str(issue.get("code") or ""),
                   "message": str(issue.get("message") or ""),
                   "severity": str(issue.get("severity") or "").upper()}
            if row["severity"] == "ERROR":
                out["critical_issues"].append(row)
            if row["code"] == "SOURCE_WORKSHEETS_SUPPRESSED":
                out["coverage_issues"].append(row)
        return out
    except (OSError, ValueError, TypeError):
        return out


def visual_artifact_health(workbook_dir: Path) -> dict:
    """Read exact visual outcomes from the current workbook's generated artifacts.

    Deliberately distinguishes report components from worksheet visuals. Blocker
    categories overlap, so their counts must not be summed into a worksheet total.
    """
    import json

    workbook_dir = Path(workbook_dir)
    manifest = workbook_dir / 'powerbi_artifact' / 'artifact_manifest.json'
    audit = workbook_dir / 'planning' / 'visual_blocker_audit.json'
    outcome = {'available': False, 'planned': 0, 'native': 0, 'previews': 0,
               'suppressed': 0, 'other_report_components': 0, 'blockers': []}
    try:
        data = json.loads(manifest.read_text(encoding='utf-8-sig'))
        summary = data.get('summary') or {}
        if not isinstance(summary, dict):
            return outcome
        native = max(0, int(summary.get('worksheet_visuals_generated') or 0))
        previews = max(0, int(summary.get('worksheet_visual_previews_generated') or 0))
        suppressed = max(0, int(summary.get('worksheet_visuals_suppressed') or 0))
        planned = max(0, int(summary.get('planned_visuals') or 0))
        total_objects = max(0, int(summary.get('visuals_generated') or 0))
        outcome.update(available=True, planned=planned, native=native,
                       previews=previews, suppressed=suppressed,
                       other_report_components=max(0, total_objects - native - previews))
    except (OSError, ValueError, TypeError):
        return outcome
    # Newer migrations write an authoritative worksheet-level emission audit.
    # Older runs remain supported via the artifact manifest above.
    emitted = workbook_dir / 'powerbi_artifact' / 'worksheet_emission_audit.json'
    try:
        emitted_data = json.loads(emitted.read_text(encoding='utf-8-sig'))
        rows = emitted_data.get('worksheets') or []
        if isinstance(rows, list):
            outcome['worksheet_outcomes'] = [row for row in rows if isinstance(row, dict)]
            outcome['planned'] = len(outcome['worksheet_outcomes'])
    except (OSError, ValueError, TypeError):
        pass
    try:
        details = json.loads(audit.read_text(encoding='utf-8-sig'))
        summary_rows = details.get('blocker_code_summary') or []
        if isinstance(summary_rows, list):
            outcome['blockers'] = sorted(({
                'code': str(row.get('code') or 'UNKNOWN'),
                'affected_count': max(0, int(row.get('affected_count') or 0)),
                'worksheets': ', '.join(str(w) for w in row.get('affected_worksheets', []) if w),
            } for row in summary_rows if isinstance(row, dict)),
                key=lambda row: (-row['affected_count'], row['code']))
    except (OSError, ValueError, TypeError):
        pass
    return outcome


def parity_evidence(workbook_dir: Path) -> dict:
    """Report recorded static and runtime parity without inventing verification.

    Missing or malformed files are UNKNOWN rather than zero failures or PASS.
    """
    import json

    result = {"available": False, "status": "UNKNOWN", "calculation_checks": 0,
              "confirmed": 0, "mismatches": 0, "review_required": 0,
              "not_evaluable": 0, "table_matches": 0, "table_checked": 0,
              "runtime_checked": False, "runtime_status": "NOT_RUN"}
    try:
        path = Path(workbook_dir) / "validation" / "numerical_parity.json"
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
        summary = payload.get("summary")
        if not isinstance(summary, dict):
            return result
        verdicts = summary.get("verdicts") or {}
        if not isinstance(verdicts, dict):
            verdicts = {}
        def count(key):
            return max(0, int(summary.get(key) or 0))
        result.update(available=True, status=str(summary.get("status") or "UNKNOWN"),
                      calculation_checks=count("calculation_checks"),
                      confirmed=max(0, int(verdicts.get("CONFIRMED") or 0)),
                      mismatches=count("calculation_mismatches"),
                      review_required=count("calculation_review_required"),
                      not_evaluable=max(0, int(verdicts.get("NOT_EVALUABLE") or 0)),
                      table_matches=count("data_table_matches"),
                      table_checked=count("data_tables_checked"),
                      runtime_checked=summary.get("runtime_checked") is True,
                      runtime_status=str(summary.get("runtime_status") or "NOT_RUN"))
    except (OSError, ValueError, TypeError):
        pass
    return result


def calculation_coverage(overview: dict) -> dict:
    """Separate materialized calculations from unverified calculation semantics."""
    calculations = overview.get("calculations") or []
    status_counts = {"created_without_open_questions": 0, "created_review_required": 0,
                     "not_created": 0, "unclassified": 0}
    for item in calculations:
        status = str(item.get("status") or "").strip().lower()
        if status == "converted - trusted":
            status_counts["created_without_open_questions"] += 1
        elif status == "converted - review":
            status_counts["created_review_required"] += 1
        elif status in {"not converted", "review required"}:
            status_counts["not_created"] += 1
        else:
            status_counts["unclassified"] += 1
    return {"total": len(calculations), **status_counts,
            "created": status_counts["created_without_open_questions"] + status_counts["created_review_required"]}


# This summary uses the physical PBIR emission audit when available. Source-side
# planner decisions are deliberately not represented as native PBIR output.
def translation_worksheet_rows(overview: dict, artifact: dict) -> list[dict]:
    """Build a concise, source-grounded worksheet translation inventory.

    Older runs without a worksheet emission audit are marked as unverified;
    an AI plan or an aggregate manifest counter cannot prove individual charts.
    """
    worksheets = overview.get("worksheets") or []
    actual = artifact.get("worksheet_outcomes")
    indexed = {}
    if isinstance(actual, list):
        for record in actual:
            if isinstance(record, dict):
                name = str(record.get("source_worksheet_name") or "").strip()
                if name:
                    indexed.setdefault(name.casefold(), []).append(record)
    rows = []
    for sheet in worksheets:
        name = str(sheet.get("name") or "").strip()
        candidates = indexed.get(name.casefold(), [])
        if len(candidates) == 1:
            rec = candidates[0]
            state = str(rec.get("actual_status") or "").upper()
            classification = {"NATIVE": "Translated", "REVIEW_PREVIEW": "Review required",
                              "SUPPRESSED": "Not translated"}.get(state, "Not verified")
            reasons = [str(r).strip() for r in rec.get("reasons") or [] if str(r).strip()]
            if classification == "Translated":
                reason = "Native Power BI visual generated"
            else:
                reason = "; ".join(reasons[:2]) or "; ".join(sheet.get("dropped") or []) or (
                    "Preview requires validation" if classification == "Review required" else "No native visual emitted")
            visual = str(rec.get("target_visual_type") or sheet.get("power_bi_type") or "")
        else:
            classification = "Not verified"
            reason = "Worksheet-level PBIR evidence unavailable" if not candidates else "Ambiguous worksheet emission records"
            visual = str(sheet.get("power_bi_type") or "")
        rows.append({"Worksheet": name, "Translation status": classification,
                     "Power BI visual": visual or "—", "Reason": reason})
    return rows


def translation_totals(rows: list[dict]) -> dict[str, int]:
    """Return non-overlapping worksheet outcome counts; unknown stays unknown."""
    statuses = [row.get("Translation status") for row in rows]
    return {"total": len(statuses),
            "translated": statuses.count("Translated"),
            "review": statuses.count("Review required"),
            "not_translated": statuses.count("Not translated"),
            "not_verified": statuses.count("Not verified")}
