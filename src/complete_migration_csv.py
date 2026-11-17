"""Evidence-only CSV reporting for a completed migration run.

One row per workbook (plus TOTAL) in migration_complete_summary.csv.  All
counts come from run files; absent provenance stays unknown, never guessed.
Accepted DAX promoted by Python is *AI-authored*, not Python-authored.
"""
from __future__ import annotations

import csv
from collections import Counter
from pathlib import Path
from typing import Any

from migration_summary import build_summary_data, _load, _first
from run_paths import workbook_dirs

FIELDS = [
    "run_id", "workbook", "record_type", "source_file", "migration_status",
    "tableau_worksheets", "tableau_dashboards", "tableau_data_sources",
    "tableau_physical_tables", "tableau_calculations", "tableau_parameters",
    "tableau_relationships", "powerbi_pages", "powerbi_native_worksheet_visuals",
    "powerbi_review_only_previews", "powerbi_suppressed_worksheets",
    "powerbi_unaccounted_worksheets", "native_worksheet_coverage_pct",
    "powerbi_total_visuals", "powerbi_measures", "powerbi_calculated_columns",
    "dax_converted", "dax_requires_review", "dax_not_converted",
    "dax_ai_authored_confirmed", "dax_ai_authored_python_promoted",
    "dax_python_authored_confirmed", "dax_authorship_unrecorded",
    "visual_python_promoted_confirmed", "visual_ai_authored_confirmed",
    "visual_authorship_unrecorded", "visual_review_required",
    "static_calculation_mismatches", "static_data_mismatches",
    "runtime_parity_checked", "runtime_calculations_matched",
    "artifact_validation_status", "artifact_errors", "artifact_warnings",
    "deployment_gate", "open_review_items", "blocker_review_items",
    "review_reasons", "source_evidence_status",
]


def _count(v: Any) -> int:
    try:
        return max(0, int(v or 0))
    except (ValueError, TypeError):
        return 0


def _csv_value(v: Any) -> Any:
    return "" if v is None else v


def _calc_provenance(workbook_dir: Path, data: dict[str, Any]) -> dict[str, int]:
    """Use recorded formula methods; no inference from success or AI being enabled."""
    result = Counter()
    for calc in data["migrated"]["calculations"]:
        if calc["status"] == "Not converted":
            continue
        origin = str(calc.get("origin") or "")
        if origin == "AI wrote it; deterministic rule promoted it":
            result["ai_promoted"] += 1
        elif origin.startswith("AI wrote it;"):
            result["ai"] += 1
        elif origin.startswith("Python wrote it;") or origin.startswith("Deterministic Python wrote it;"):
            result["python"] += 1
        else:
            result["unknown"] += 1
    return result


def _visual_provenance(workbook_dir: Path, data: dict[str, Any]) -> dict[str, int]:
    """Distinguish explicit deterministic promotions from unknown visual authorship.

    A Python *review* promotion is not proof that Python created the visual.
    AI-plan authorship is also not proof of the final emitted PBIR author.
    Therefore keep all emitted visuals unattributed until provenance is explicit.
    """
    report = data["migrated"]["report"]
    generated = _count(report["worksheet_visuals"])
    return {"python_promoted": 0, "ai": 0, "unknown": generated}


def workbook_record(workbook_dir: str | Path) -> dict[str, Any]:
    root = Path(workbook_dir)
    data = build_summary_data(root)
    t, m, review = data["tableau"], data["migrated"], data["review"]
    rates, report, model = m["rates"], m["report"], m["model"]
    validation = _load(root / "validation" / "artifact_validation.json")
    validation_summary = validation.get("summary") or {}
    prov = _calc_provenance(root, data)
    visual = _visual_provenance(root, data)
    worksheets = len(t["worksheets"])
    produced = _count(report["worksheet_visuals"])
    source_file = t.get("input_file") or ""
    gate = review.get("gate") or {}
    review_items = [item for item in review.get("items") or [] if not item.get("signed_off")]
    reasons = sorted({str(i.get("issue_id")) for i in review_items if i.get("issue_id")})
    mismatches = m.get("verification") or {}
    counts = Counter(str(i.get("tier") or "") for i in review_items)
    total_dax = len(m["calculations"])
    converted = _count(rates["calc_converted"][0])
    missing_evidence = []
    for label, rel in (("source metadata", "metadata/metadata.json"),
                       ("DAX plan", "generation/dax_plan.json"),
                       ("visual plan", "planning/visual_plan.json"),
                       ("artifact manifest", "powerbi_artifact/artifact_manifest.json")):
        if not (root / rel).is_file():
            missing_evidence.append(label)
    return dict(zip(FIELDS, [
        data["run_id"], data["workbook"], "WORKBOOK", source_file,
        review.get("readiness") or gate.get("status") or "UNKNOWN",
        worksheets, len(t["dashboards"]), len(t["data_sources"]),
        sum(len(s["physical_tables"]) for s in t["data_sources"]), total_dax,
        _count(t["parameters"]), _count(t["relationships"]),
        len(report.get("pages") or []), produced, _count(report["worksheet_previews"]),
        _count(report["worksheet_suppressed"]), _count(report["worksheet_unaccounted"]),
        round(100 * produced / worksheets, 1) if worksheets else "",
        _count(report["visuals_total"]), _count(model["measures"]), _count(model["calculated_columns"]),
        converted, _count(rates["calc_needs_review"][0]), _count(rates["calc_not_converted"][0]),
        prov["ai"], prov["ai_promoted"], prov["python"], prov["unknown"],
        visual["python_promoted"], visual["ai"], visual["unknown"],
        sum(bool(x["needs_review"]) for x in m["worksheets"]),
        _count(mismatches.get("static_mismatches")), _count(mismatches.get("data_mismatches")),
        str(bool(mismatches.get("runtime_checked"))).lower(), _count(mismatches.get("runtime_matches")),
        validation_summary.get("status") or validation.get("status") or "NOT_RECORDED",
        _csv_value(validation_summary.get("error_count")),
        _csv_value(validation_summary.get("warning_count")),
        gate.get("status") or "NOT_RECORDED", len(review_items), counts["BLOCKER"],
        "; ".join(reasons),
        "COMPLETE" if not missing_evidence else "MISSING: " + "; ".join(missing_evidence),
    ]))


ADDITIVE = {
    "tableau_worksheets", "tableau_dashboards", "tableau_data_sources", "tableau_physical_tables",
    "tableau_calculations", "tableau_parameters", "tableau_relationships", "powerbi_pages",
    "powerbi_native_worksheet_visuals", "powerbi_review_only_previews", "powerbi_suppressed_worksheets",
    "powerbi_unaccounted_worksheets", "powerbi_total_visuals", "powerbi_measures",
    "powerbi_calculated_columns", "dax_converted", "dax_requires_review", "dax_not_converted",
    "dax_ai_authored_confirmed", "dax_ai_authored_python_promoted", "dax_python_authored_confirmed",
    "dax_authorship_unrecorded", "visual_python_promoted_confirmed",
    "visual_ai_authored_confirmed", "visual_authorship_unrecorded", "visual_review_required",
    "static_calculation_mismatches", "static_data_mismatches", "runtime_calculations_matched",
    "open_review_items", "blocker_review_items",
}


def total_record(rows: list[dict[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = dict.fromkeys(FIELDS, "")
    result.update(run_id=rows[0]["run_id"] if rows else "", workbook="ALL WORKBOOKS", record_type="TOTAL")
    for key in ADDITIVE:
        result[key] = sum(_count(r[key]) for r in rows)
    count = result["tableau_worksheets"]
    if count:
        result["native_worksheet_coverage_pct"] = round(100 * result["powerbi_native_worksheet_visuals"] / count, 1)
    statuses = set(str(r["migration_status"]) for r in rows)
    result["migration_status"] = statuses.pop() if len(statuses) == 1 else "MIXED"
    result["source_evidence_status"] = "COMPLETE" if all(r["source_evidence_status"] == "COMPLETE" for r in rows) else "INCOMPLETE"
    result["review_reasons"] = "; ".join(sorted({v.strip() for row in rows for v in str(row["review_reasons"]).split(";") if v.strip()}))
    result["runtime_parity_checked"] = "true" if rows and all(r["runtime_parity_checked"] == "true" for r in rows) else "false"
    return result


def write_csv(path: Path, rows: list[dict[str, Any]]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    return path


def generate_for_run(run_dir: str | Path) -> Path:
    root = Path(run_dir)
    folders = workbook_dirs(root)
    rows = [workbook_record(folder) for folder in folders]
    details = []
    for folder, row in zip(folders, rows):
        write_csv(folder / "documentation" / "migration_complete_summary.csv", [row])
        detail = detail_rows(folder)
        write_detail_csv(folder / "documentation" / "migration_object_details.csv", detail)
        details.extend(detail)
    write_detail_csv(root / "migration_object_details.csv", details)
    return write_csv(root / "migration_complete_summary.csv", rows + ([total_record(rows)] if rows else []))

DETAIL_FIELDS = ["run_id", "workbook", "object_type", "source_object", "target_object",
                 "status", "authorship", "python_validation_or_promotion", "review_required", "details"]


def detail_rows(workbook_dir: str | Path) -> list[dict[str, str]]:
    root = Path(workbook_dir)
    data = build_summary_data(root)
    rows = []
    for calc in data["migrated"]["calculations"]:
        origin = str(calc.get("origin") or "unrecorded")
        if calc["status"] == "Not converted":
            authorship = "not converted"
        elif origin.startswith("AI wrote it;"):
            authorship = "AI"
        elif origin.startswith(("Python wrote it;", "Deterministic Python wrote it;")):
            authorship = "deterministic Python"
        else:
            authorship = "unrecorded"
        rows.append(dict(run_id=data["run_id"], workbook=data["workbook"],
                         object_type="calculation", source_object=calc["name"],
                         target_object=calc["name"] if calc["status"] != "Not converted" else "",
                         status=calc["status"], authorship=authorship,
                         python_validation_or_promotion=calc.get("decided_by") or "",
                         review_required=str(calc["status"] == "Converted - needs review").lower(),
                         details=str(calc.get("note") or "")))
    for visual in data["migrated"]["worksheets"]:
        rows.append(dict(run_id=data["run_id"], workbook=data["workbook"],
                         object_type="worksheet", source_object=visual["name"],
                         target_object=visual.get("power_bi_type") or "", status=visual["produced"],
                         authorship="unrecorded" if visual["produced"] == "Generated" else "not generated",
                         python_validation_or_promotion="", review_required=str(bool(visual["needs_review"])).lower(),
                         details="; ".join(visual.get("dropped") or [])))
    return rows


def write_detail_csv(path: Path, rows: list[dict[str, Any]]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=DETAIL_FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    return path
