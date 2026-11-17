"""Team-facing outputs built from the same data as the migration summary.

Per workbook, in documentation/:
    summary.md            one-page status for managers
    actions.csv           prioritised action list for the team
    workbook_summary.xlsx Summary, Actions, Calculations, Worksheets, Review suggestions, Glossary

Everything is derived from migration_summary.build_summary_data, so the three
files cannot disagree with each other.
"""
from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

from review_reasons import explain

PRIORITY = {"BLOCKER": 1, "MUST_REVIEW": 2, "CHECKLIST": 3}
CATEGORY_TEXT = {
    "BLOCKER": "Blocker: must be fixed or signed off before deployment",
    "MUST_REVIEW": "Must review: Tableau meaning not proven equivalent",
    "CHECKLIST": "Checklist: confirmation only, does not block deployment",
}
ACTION_HEADERS = ["priority", "workbook", "category", "issue", "what_to_do", "affected", "why", "owner", "status"]

GLOSSARY = [
    ("Converted", "A Power BI object (table, measure, visual) was produced from the Tableau object."),
    ("Confirmed to match Tableau", "The value was compared with an independent calculation and matched. Only these numbers say anything about correctness."),
    ("Blocker", "Stops deployment until it is fixed or signed off."),
    ("Must review", "Tableau behaviour has not been proven equivalent. A person must check it."),
    ("Checklist", "A confirmation step. It never blocks deployment."),
    ("Review-only suggestion", "A DAX formula offered for checking. It is not in the model."),
    ("Withheld visual", "A Tableau worksheet that was not created in Power BI because a calculation it needs could not be translated safely."),
]


def _pct(pair: tuple[int, int]) -> str:
    converted, total = pair
    if not total:
        return "n/a"
    return f"{100.0 * converted / total:.0f}%"


def _rates(data: dict[str, Any]) -> dict[str, tuple[int, int]]:
    return data["migrated"]["rates"]


def build_actions(data: dict[str, Any]) -> list[dict[str, Any]]:
    """One row per open review item, plus one row per review-only suggestion, ordered by priority."""
    workbook = data["workbook"]
    rows: list[dict[str, Any]] = []
    for item in data["review"]["items"]:
        if item.get("signed_off"):
            continue
        tier = str(item.get("tier") or "CHECKLIST")
        affected = item.get("affected_objects") or []
        rows.append({
            "priority": PRIORITY.get(tier, 3),
            "workbook": workbook,
            "category": CATEGORY_TEXT.get(tier, tier),
            "issue": item.get("issue_id") or "",
            "what_to_do": item.get("developer_action") or item.get("title") or "",
            "affected": "; ".join(map(str, affected[:12])) + (" ..." if len(affected) > 12 else ""),
            "why": explain(item.get("issue_id"))["why"] if not item.get("reason") else item.get("reason"),
            "owner": "",
            "status": "open",
        })
    for suggestion in data.get("review_suggestions") or []:
        rows.append({
            "priority": 2,
            "workbook": workbook,
            "category": CATEGORY_TEXT["MUST_REVIEW"],
            "issue": "REVIEW_ONLY_DAX_SUGGESTION",
            "what_to_do": f"Compare {suggestion['calculation']} with Tableau on a few points, then decide whether to adopt the suggested DAX",
            "affected": suggestion.get("calculation") or "",
            "why": "Calculation not converted into the model; see the review-only DAX in the Review suggestions tab",
            "owner": "",
            "status": "open",
        })
    return sorted(rows, key=lambda r: (r["priority"], r["issue"]))


def headline_text(data: dict[str, Any]) -> list[str]:
    rates = _rates(data)
    gate = data["review"]["gate"]
    status = gate.get("status") or data["review"].get("readiness") or "UNKNOWN"
    confirmed_n, total_calcs = rates["calc_verified"]
    converted = rates["objects_converted"]
    trusted = rates["objects_trusted"]
    return [
        f"**Status: {status}.**",
        f"- Converted: {_pct(converted)} of the workbook ({converted[0]} of {converted[1]} objects).",
        f"- Converted with nothing left to decide: {_pct(trusted)} ({trusted[0]} of {trusted[1]}).",
        f"- Confirmed to match Tableau: {confirmed_n} of {total_calcs} calculations.",
    ]


def _first_sentence(text: str, limit: int = 220) -> str:
    text = " ".join(str(text).split())
    cut = text.find(". ")
    sentence = text[: cut + 1] if 0 < cut < limit else text
    return sentence if len(sentence) <= limit else sentence[: limit - 1].rstrip() + "..."


def why_review_section(data: dict[str, Any]) -> list[str]:
    """One plain-language entry per distinct reason this workbook needs review."""
    codes: list[str] = []
    for item in data["review"]["items"]:
        if item.get("signed_off"):
            continue
        code = str(item.get("issue_id") or "")
        if code and code not in codes:
            codes.append(code)
    if data.get("review_suggestions") and "DAX_SEMANTIC_REVIEW" not in codes:
        codes.append("DAX_SEMANTIC_REVIEW")
    if not codes:
        return []
    lines = ["## Why review is needed", ""]
    for code in codes:
        info = explain(code)
        lines.append(f"- **{info['title']}.** {info['why']} *Check:* {info['check']}")
    return lines + [""]


def _action_title(issue: str) -> str:
    """Plain-language heading for an action, never the internal code."""
    if issue == "REVIEW_ONLY_DAX_SUGGESTION":
        return "Check a suggested formula"
    return explain(issue)["title"]


def _action_step(action: dict[str, Any]) -> str:
    """Plain next step. Uses the reason's check sentence; the detailed instruction stays in actions.csv."""
    if action["issue"] == "REVIEW_ONLY_DAX_SUGGESTION":
        return _first_sentence(action["what_to_do"])
    return explain(action["issue"])["check"]


def render_summary_markdown(data: dict[str, Any]) -> str:
    actions = build_actions(data)
    rates = _rates(data)
    lines = [
        f"# {data['workbook']}: migration status",
        "",
        f"Run {data['run_id']}, generated {data['generated_at']}.",
        "",
        *headline_text(data),
        "",
        "> Converted does not mean correct. Only the confirmed figure says anything about whether the numbers match Tableau.",
        "",
        "## What this report measures",
        "",
        "- **Converted:** an object was emitted or represented; it may still require review.",
        "- **Confirmed:** the available validation evidence supports the checked comparison context.",
        "- **Native worksheet:** a source worksheet materialized as an ordinary Power BI visual.",
        "- **Review preview:** a diagnostic representation, not a migrated worksheet.",
        "- **Suppressed:** no normal native visual was emitted for that worksheet.",
        "- **Blocked:** unresolved gate issues prevent treating this run as deployment-ready.",
        "- **Unknown/not checked:** evidence is missing and must not be treated as success.",
        "",
        "For object-level evidence, open `workbook_summary.xlsx` and filter the Calculations and",
        "Worksheets tabs. Use `actions.csv` to assign ownership and track dispositions.",
        "Power BI Desktop runtime parity is separate from this static report.",
        "",
        "## Next steps",
        "",
    ]
    top = actions[:3]
    if not top:
        lines.append("No open actions.")
    for index, action in enumerate(top, 1):
        lines.append(f"{index}. **{_action_title(action['issue'])}:** {_action_step(action)}")
    if len(actions) > 3:
        lines += ["", f"{len(actions) - 3} more action(s) are in actions.csv."]
    lines += [""] + why_review_section(data)
    withheld = rates.get("visuals_suppressed", (0, 0))[0]
    if withheld:
        lines += ["", f"{withheld} Tableau worksheet(s) were not created as visuals and need review. See the Worksheets tab in workbook_summary.xlsx."]
    lines += ["", "Full technical detail is in migration_documentation.md and powerbi_developer_review.md."]
    return "\n".join(lines) + "\n"


def write_actions_csv(data: dict[str, Any], path: Path) -> Path:
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=ACTION_HEADERS)
        writer.writeheader()
        writer.writerows(build_actions(data))
    return path


def _calc_rows(data: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for c in data["migrated"]["calculations"]:
        out.append({
            "calculation": c.get("name", ""),
            "kind": c.get("kind", ""),
            "status": c.get("status", ""),
            "confirmed_to_match_tableau": "yes" if c.get("runtime_verified") or c.get("verified") else "no",
            "used_on": ", ".join(c.get("used_on") or []) or "not displayed",
            "origin": c.get("origin", ""),
        })
    return out


def _worksheet_rows(data: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for w in data["migrated"]["worksheets"]:
        out.append({
            "worksheet": w.get("name", ""),
            "power_bi_visual": w.get("power_bi_type", ""),
            "result": w.get("produced", ""),
            "needs_review": "yes" if w.get("needs_review") else "no",
            "differences_from_tableau": "; ".join(w.get("dropped") or []) or "none found",
        })
    return out


def _suggestion_rows(data: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {
            "calculation": s.get("calculation", ""),
            "method": s.get("method", ""),
            "axis": s.get("axis", ""),
            "dax_suggestion": s.get("dax", ""),
            "what_to_check": s.get("review_notes", ""),
        }
        for s in data.get("review_suggestions") or []
    ]


def write_excel(data: dict[str, Any], path: Path) -> Path | None:
    """Write the Excel workbook. Returns None if openpyxl is not installed."""
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill
        from openpyxl.utils import get_column_letter
    except ImportError:
        return None

    wb = Workbook()
    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill("solid", fgColor="1F4E78")
    status_fills = {
        "BLOCKER": PatternFill("solid", fgColor="F8CBAD"),
        "MUST_REVIEW": PatternFill("solid", fgColor="FFE699"),
        "CHECKLIST": PatternFill("solid", fgColor="E2EFDA"),
    }

    def table(sheet, headers, rows, widths=None, tier_column=None):
        sheet.append(headers)
        for cell in sheet[1]:
            cell.font = header_font
            cell.fill = header_fill
            cell.alignment = Alignment(wrap_text=True, vertical="top")
        for row in rows:
            sheet.append([row.get(h, "") for h in headers])
        for row in sheet.iter_rows(min_row=2):
            for cell in row:
                cell.alignment = Alignment(wrap_text=True, vertical="top")
        if tier_column:
            for row in sheet.iter_rows(min_row=2):
                tier = row[tier_column].value or ""
                for key, fill in status_fills.items():
                    if str(tier).startswith(CATEGORY_TEXT[key].split(":")[0]):
                        row[tier_column].fill = fill
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        for index, header in enumerate(headers, 1):
            width = (widths or {}).get(header, max(12, min(60, len(header) + 4)))
            sheet.column_dimensions[get_column_letter(index)].width = width

    summary = wb.active
    summary.title = "Summary"
    summary.append([f"{data['workbook']}: migration status"])
    summary["A1"].font = Font(bold=True, size=14)
    summary.append([])
    for line in headline_text(data):
        summary.append([line.replace("**", "")])
    summary.append([])
    summary.append(["Converted does not mean correct. Only the confirmed figure says anything about whether the numbers match Tableau."])
    summary.column_dimensions["A"].width = 110

    table(wb.create_sheet("Actions"), ACTION_HEADERS, build_actions(data),
          widths={"what_to_do": 60, "why": 60, "affected": 40, "category": 42, "issue": 30},
          tier_column=ACTION_HEADERS.index("category"))
    table(wb.create_sheet("Calculations"),
          ["calculation", "kind", "status", "confirmed_to_match_tableau", "used_on", "origin"],
          _calc_rows(data), widths={"calculation": 36, "used_on": 40, "origin": 36})
    table(wb.create_sheet("Worksheets"),
          ["worksheet", "power_bi_visual", "result", "needs_review", "differences_from_tableau"],
          _worksheet_rows(data), widths={"differences_from_tableau": 70})
    table(wb.create_sheet("Review suggestions"),
          ["calculation", "method", "axis", "dax_suggestion", "what_to_check"],
          _suggestion_rows(data), widths={"dax_suggestion": 80, "what_to_check": 50})
    table(wb.create_sheet("Glossary"), ["term", "meaning"],
          [{"term": t, "meaning": m} for t, m in GLOSSARY], widths={"term": 28, "meaning": 100})

    wb.save(path)
    return path
