"""Source-grounded worksheet remediation inventory for Stage 13.

Diagnostics never modify visual plans or deployment readiness.  In particular,
counting a blocker is not evidence that removing it would make a chart safe.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any


def build_visual_blocker_audit(resolution: dict[str, Any]) -> dict[str, Any]:
    groups: dict[tuple[str, str, str], set[str]] = defaultdict(set)
    blocked_by_workbook: dict[str, int] = {}
    worksheet_issues: list[dict[str, Any]] = []
    codes_by_workbook: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))

    for wb in resolution.get("workbooks", []):
        name = str(wb.get("workbook_name") or "")
        blocked = 0
        for visual in wb.get("visuals", []):
            if visual.get("resolution_status") == "PROMOTED_TO_PLANNED":
                continue
            blocked += 1
            sheet = str(visual.get("source_worksheet_name") or "UNKNOWN")
            unique_blockers: set[tuple[str, str]] = set()
            raw_blockers = visual.get("blockers", [])
            if not isinstance(raw_blockers, (list, tuple)):
                raw_blockers = ["MALFORMED_BLOCKER_PAYLOAD"]
            if not raw_blockers:
                raw_blockers = ["UNSPECIFIED_REVIEW_BLOCKER"]
            for raw in raw_blockers:
                code, _, subject = str(raw).partition(":")
                # Do not suppress or silently combine different source subjects.
                if code:
                    unique_blockers.add((code, subject))
            for code, subject in unique_blockers:
                groups[(name, code, subject)].add(sheet)
                codes_by_workbook[name][code].add(sheet)
            worksheet_issues.append({
                "workbook": name,
                "source_worksheet_name": sheet,
                "target_visual_type": visual.get("target_visual_type"),
                "blockers": [
                    {"code": code, "source_reference": subject}
                    for code, subject in sorted(unique_blockers)
                ],
                "blocker_count": len(unique_blockers),
            })
        blocked_by_workbook[name] = blocked

    items = [
        {"workbook": wb, "code": code, "source_reference": subject,
         "affected_worksheets": sorted(sheets), "affected_count": len(sheets)}
        for (wb, code, subject), sheets in groups.items()
    ]
    items.sort(key=lambda x: (-x["affected_count"], x["workbook"], x["code"], x["source_reference"]))
    worksheet_issues.sort(key=lambda x: (x["workbook"], -x["blocker_count"], x["source_worksheet_name"]))
    code_summary = [
        {"workbook": wb, "code": code, "affected_count": len(sheets),
         "affected_worksheets": sorted(sheets)}
        for wb, codes in codes_by_workbook.items()
        for code, sheets in codes.items()
    ]
    code_summary.sort(key=lambda x: (-x["affected_count"], x["workbook"], x["code"]))

    return {
        "audit_type": "VISUAL_SEMANTIC_BLOCKER_AUDIT",
        "notice": "Diagnostic only. Blocked visuals remain blocked; no DAX semantic parity is asserted. Counts overlap and are not additive.",
        "blocked_worksheets_by_workbook": blocked_by_workbook,
        "issues": items,
        "blocker_code_summary": code_summary,
        "worksheet_details": worksheet_issues,
    }
