"""Data loading for the results viewer. No UI code here, so it can be tested without Streamlit."""
from __future__ import annotations

import csv
from pathlib import Path

import pandas as pd

SUMMARY_MARKDOWN = Path("documentation") / "summary.md"
SUMMARY_CSV = Path("documentation") / "actions.csv"
CONVERSION_ITEMS = [
    ("objects_converted", "Objects converted"),
    ("objects_trusted", "Objects with no open question"),
    ("calc_converted", "Calculations converted"),
    ("calc_verified", "Calculations confirmed to match Tableau"),
]


def list_runs(output_dir: str | Path) -> list[str]:
    """Run folders under output/, newest first (names are timestamps)."""
    root = Path(output_dir)
    if not root.is_dir():
        return []
    runs = [p.name for p in root.iterdir() if p.is_dir() and (p / "run_manifest.json").exists()]
    return sorted(runs, reverse=True)


def list_workbooks(run_dir: str | Path) -> list[str]:
    """Workbook folders in a run that have a migration summary."""
    root = Path(run_dir)
    return sorted(
        p.name for p in root.iterdir()
        if p.is_dir() and (p / SUMMARY_MARKDOWN).exists()
    )


def load_summary(run_dir: str | Path, workbook: str) -> pd.DataFrame:
    """Facts for one workbook, built from the same data as the documentation."""
    import sys

    src = Path(__file__).resolve().parent
    if str(src) not in sys.path:
        sys.path.insert(0, str(src))
    from migration_summary import facts_rows

    rows = facts_rows(Path(run_dir) / workbook)
    headers = ["workbook", "section", "item", "kind", "status", "value", "detail"]
    return pd.DataFrame([dict(zip(headers, row)) for row in rows], columns=headers)


def section(df: pd.DataFrame, name: str) -> pd.DataFrame:
    """Rows for one section of the summary, without the empty columns."""
    part = df[df["section"] == name].reset_index(drop=True)
    return part.loc[:, [c for c in part.columns if part[c].astype(str).str.strip().any()]]


def headline_figures(df: pd.DataFrame) -> list[dict[str, str]]:
    """The four conversion figures shown as headline numbers, in a fixed order."""
    conv = df[df["section"] == "conversion"]
    out = []
    for item, label in CONVERSION_ITEMS:
        match = conv[conv["item"] == item]
        if match.empty:
            out.append({"label": label, "value": "n/a", "detail": ""})
        else:
            row = match.iloc[0]
            out.append({"label": label, "value": str(row["value"]), "detail": str(row["status"])})
    return out


def gate_status(df: pd.DataFrame) -> dict[str, str]:
    """Deployment gate and readiness, for the header."""
    summary = df[df["section"] == "summary"]
    gate = summary[summary["item"] == "Deployment gate"]
    readiness = summary[summary["item"] == "Overall readiness"]
    return {
        "gate": str(gate.iloc[0]["value"]) if not gate.empty else "UNKNOWN",
        "gate_detail": str(gate.iloc[0]["detail"]) if not gate.empty else "",
        "readiness": str(readiness.iloc[0]["value"]) if not readiness.empty else "UNKNOWN",
    }


# ---------------------------------------------------------------------------
# Team-facing overview: built from the same data as summary.md and the Excel file.
# ---------------------------------------------------------------------------

def _pct_value(pair) -> float | None:
    converted, total = pair
    if not total:
        return None
    return round(100.0 * converted / total, 1)


def _summary_data(run_dir: str | Path, workbook: str) -> dict:
    import sys

    src = Path(__file__).resolve().parent
    if str(src) not in sys.path:
        sys.path.insert(0, str(src))
    from migration_summary import build_summary_data

    return build_summary_data(Path(run_dir) / workbook)


def workbook_overview(run_dir: str | Path, workbook: str) -> dict:
    """Everything the page needs for one workbook, in plain terms."""
    import sys

    src = Path(__file__).resolve().parent
    if str(src) not in sys.path:
        sys.path.insert(0, str(src))
    import review_reasons
    import summary_outputs

    data = _summary_data(run_dir, workbook)
    rates = data["migrated"]["rates"]
    gate = data["review"]["gate"]
    calcs = data["migrated"]["calculations"]
    worksheets = data["migrated"]["worksheets"]

    reasons: dict[str, dict] = {}
    for item in data["review"]["items"]:
        if item.get("signed_off"):
            continue
        info = review_reasons.explain(item.get("issue_id"))
        entry = reasons.setdefault(info["title"], {
            "title": info["title"], "why": info["why"], "check": info["check"],
            "count": 0, "codes": [], "objects": [],
        })
        entry["count"] += 1
        code = str(item.get("issue_id") or "")
        if code and code not in entry["codes"]:
            entry["codes"].append(code)
        for obj in item.get("affected_objects") or []:
            if str(obj) not in entry["objects"]:
                entry["objects"].append(str(obj))

    actions = summary_outputs.build_actions(data)
    suggestions = data.get("review_suggestions") or []

    produced = [w for w in worksheets if str(w.get("produced")).lower() == "generated"]
    confirmed = sum(1 for c in calcs if c.get("runtime_verified") or c.get("verified"))

    blockers = sum(1 for a in actions if a["priority"] == 1)
    must_review = sum(1 for a in actions if a["priority"] == 2)

    return {
        "workbook": workbook,
        "run_id": data.get("run_id", ""),
        "generated_at": data.get("generated_at", ""),
        "status": str(gate.get("status") or data["review"].get("readiness") or "UNKNOWN"),
        "converted": rates["objects_converted"],
        "converted_pct": _pct_value(rates["objects_converted"]),
        "trusted": rates["objects_trusted"],
        "trusted_pct": _pct_value(rates["objects_trusted"]),
        "confirmed": (confirmed, len(calcs)),
        "confirmed_pct": _pct_value((confirmed, len(calcs))),
        "worksheets_total": len(worksheets),
        "worksheets_generated": len(produced),
        "worksheets_withheld": len(worksheets) - len(produced),
        "blockers": blockers,
        "must_review": must_review,
        "reasons": list(reasons.values()),
        "actions": actions,
        "suggestions": suggestions,
        "calculations": calcs,
        "worksheets": worksheets,
        "documentation_dir": str(Path(run_dir) / workbook / "documentation"),
    }


def portfolio(run_dir: str | Path) -> list[dict]:
    """One row per workbook in the run, for the overview table."""
    rows = []
    for workbook in list_workbooks(run_dir):
        try:
            o = workbook_overview(run_dir, workbook)
        except Exception as error:  # a broken workbook must not hide the others
            rows.append({"workbook": workbook, "status": "ERROR", "error": str(error)})
            continue
        rows.append({
            "workbook": o["workbook"],
            "deployment": plain_gate(o["status"]),
            "deployment_status": o["status"],
            "converted_pct": o["converted_pct"],
            "confirmed_to_match_tableau_pct": o["confirmed_pct"],
            "calculations_confirmed": f"{o['confirmed'][0]} of {o['confirmed'][1]}",
            "worksheets_created": f"{o['worksheets_generated']} of {o['worksheets_total']}",
            "worksheets_generated_count": o["worksheets_generated"],
            "worksheets_total_count": o["worksheets_total"],
            "blockers": o["blockers"],
            "to_review": o["must_review"],
        })
    return rows


def calculations_frame(overview: dict) -> pd.DataFrame:
    rows = []
    for c in overview["calculations"]:
        verified = bool(c.get("runtime_verified") or c.get("verified"))
        rows.append({
            "calculation": c.get("name", ""),
            "kind": c.get("kind", ""),
            "status": plain_status(c.get("status", "")),
            "confirmed": "yes" if verified else "no",
            "used_on": ", ".join(c.get("used_on") or []) or "not displayed",
        })
    return pd.DataFrame(rows, columns=["calculation", "kind", "status", "confirmed", "used_on"])


def worksheets_frame(overview: dict) -> pd.DataFrame:
    rows = []
    for w in overview["worksheets"]:
        rows.append({
            "worksheet": w.get("name", ""),
            "power_bi_visual": w.get("power_bi_type", ""),
            "result": w.get("produced", ""),
            "needs_review": "yes" if w.get("needs_review") else "no",
            "differences": "; ".join(w.get("dropped") or []) or "none found",
        })
    return pd.DataFrame(rows, columns=["worksheet", "power_bi_visual", "result", "needs_review", "differences"])


def actions_frame(overview: dict) -> pd.DataFrame:
    rows = [{k: a.get(k, "") for k in ("priority", "category", "issue", "what_to_do", "affected", "why", "status")}
            for a in overview["actions"]]
    return pd.DataFrame(rows, columns=["priority", "category", "issue", "what_to_do", "affected", "why", "status"])


PLAIN_STATUS = {
    "Converted - trusted": "Converted, nothing open",
    "Converted - review": "Converted, needs a check",
    "Not converted": "Not converted",
    "Review required": "Needs a decision",
}
PLAIN_GATE = {
    "BLOCKED": "Blocked: must be fixed before deployment",
    "REVIEW_PENDING": "Ready after review",
    "READY": "Ready to deploy",
    "UNKNOWN": "Status unknown",
}


def plain_status(status: str) -> str:
    return PLAIN_STATUS.get(str(status), str(status))


def plain_gate(status: str) -> str:
    return PLAIN_GATE.get(str(status), str(status))


def review_visual_candidates(overview: dict) -> list[dict]:
    """Withheld worksheets whose every blocking calculation has a review-only suggestion.

    These are the worksheets that could be shown as review-flagged visuals. Nothing here
    changes the model: it only reports which worksheets qualify.
    """
    suggested = {str(s.get("calculation") or "").strip() for s in overview.get("suggestions") or []}
    calcs = overview.get("calculations") or []
    out = []
    for sheet in overview.get("worksheets") or []:
        if str(sheet.get("produced") or "").lower() == "generated":
            continue
        name = str(sheet.get("name") or "")
        blocking = [
            c for c in calcs
            if name in (c.get("used_on") or []) and str(c.get("status")) == "Not converted"
        ]
        if not blocking:
            continue
        missing = [c.get("name") for c in blocking if str(c.get("name") or "").strip() not in suggested]
        out.append({
            "worksheet": name,
            "blocking_calculations": [str(c.get("name")) for c in blocking],
            "has_suggestions": not missing,
            "missing_suggestions": missing,
        })
    return out


def dashboard_overview(run_dir: str | Path, workbook: str) -> list[dict]:
    """Each Tableau dashboard with its worksheets, whether each is created, and the plain reason if not."""
    import ast
    import sys

    src = Path(__file__).resolve().parent
    if str(src) not in sys.path:
        sys.path.insert(0, str(src))
    import review_reasons

    wb_dir = Path(run_dir) / workbook
    overview = cached_overview_data(wb_dir)
    sheets = {str(w.get("name") or "").strip(): w for w in overview["worksheets"]}
    reasons: dict[str, str] = {}
    for item in overview.get("review_items", []):
        source = str(item.get("source") or "").strip()
        if source and source not in reasons:
            reasons[source] = review_reasons.explain(item.get("issue_id"))["title"]

    artifact = wb_dir / "powerbi_artifact" / "artifact_manifest.json"
    if artifact.exists():
        import json as _json
        for item in _json.loads(artifact.read_text(encoding="utf-8-sig")).get("review_items", []):
            if item.get("code") == "SOURCE_WORKSHEET_NOT_MATERIALIZED":
                reasons[str(item.get("source") or "").strip()] = review_reasons.worksheet_reason(item.get("message"))

    metadata = wb_dir / "metadata" / "metadata.json"
    if not metadata.exists():
        return []
    import json
    data = json.loads(metadata.read_text(encoding="utf-8-sig"))
    out = []
    for dash in (data.get("workbooks") or [{}])[0].get("dashboards") or []:
        try:
            names = ast.literal_eval(str(dash.get("worksheet_names") or "[]"))
        except (ValueError, SyntaxError):
            names = []
        items = []
        for name in names:
            sheet = sheets.get(str(name).strip())
            produced = str(sheet.get("produced")) if sheet else "not found"
            created = produced.lower() == "generated"
            items.append({
                "worksheet": str(name),
                "created": "yes" if created else "no",
                "reason": "" if created else reasons.get(str(name).strip(), "withheld for review"),
            })
        out.append({
            "dashboard": str(dash.get("name") or ""),
            "worksheets_total": len(items),
            "worksheets_created": sum(1 for i in items if i["created"] == "yes"),
            "worksheets": items,
        })
    return out


def cached_overview_data(wb_dir: Path) -> dict:
    """Worksheets and review items for one workbook folder, read from the same data as the summary."""
    import sys

    src = Path(__file__).resolve().parent
    if str(src) not in sys.path:
        sys.path.insert(0, str(src))
    from migration_summary import build_summary_data

    data = build_summary_data(wb_dir)
    return {
        "worksheets": data["migrated"]["worksheets"],
        "review_items": data["review"]["items"],
    }
