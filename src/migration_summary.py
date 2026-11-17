"""Migration summary report: what Tableau contained, what was migrated, what needs review.

Builds one readable Markdown document per migrated workbook from the
artifacts the pipeline already wrote.  Nothing is recomputed with AI: every number is read
from a run artifact, and every percentage states its numerator and denominator.

Output (per workbook)::

    documentation/migration_summary.md

Usage::

    python src/migration_summary.py                       # newest run, every workbook
    python src/migration_summary.py --run output/<ts> --workbook <name>

It also runs automatically at the end of ``main.py``.

Conversion ladder used for calculations
---------------------------------------
Converted       DAX exists in the generated Power BI model.
Trusted         converted, and the pipeline found no open semantic doubt.
Needs review    converted, but a developer must confirm it matches Tableau.
Not converted   no DAX was produced.
Verified        the number was compared to an independent value and matched
                (static parity against the workbook's own data, or a runtime check).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

from dax_risk_review import find_selectedvalue_on_data_columns
from run_paths import workbook_dirs

VISUAL_TYPE_LABELS = {
    "CLUSTERED_BAR_CHART": "Clustered bar chart",
    "CLUSTERED_COLUMN_CHART": "Clustered column chart",
    "LINE_CHART": "Line chart",
    "LINE_AND_CLUSTERED_COLUMN_CHART": "Line + clustered column (combo)",
    "SCATTER_CHART": "Scatter chart",
    "FILLED_MAP": "Filled map",
    "MATRIX": "Matrix",
    "TABLE": "Table",
    "MULTI_ROW_CARD": "Multi-row card",
    "PIE_CHART": "Pie chart",
    "DONUT_CHART": "Donut chart",
    "AREA_CHART": "Area chart",
}

PBIR_TYPE_LABELS = {
    "clusteredBarChart": "Clustered bar chart",
    "clusteredColumnChart": "Clustered column chart",
    "lineChart": "Line chart",
    "lineClusteredColumnComboChart": "Line + clustered column (combo)",
    "scatterChart": "Scatter chart",
    "filledMap": "Filled map",
    "pivotTable": "Matrix",
    "tableEx": "Table",
    "multiRowCard": "Multi-row card",
    "slicer": "Slicer (parameter control)",
    "image": "Image",
    "textbox": "Text box",
    "pieChart": "Pie chart",
    "donutChart": "Donut chart",
    "areaChart": "Area chart",
}

REVIEW_REASON_TEXT = {
    "UPSTREAM_MODEL_PLAN_REVIEW_REQUIRED": "the model plan flagged it for review",
    "TARGET_OBJECT_TYPE_REVIEW_REQUIRED": "unclear whether it belongs in the model as a measure or a column",
    "UPSTREAM_DEPENDENCY_REVIEW_REQUIRED": "it depends on a calculation that itself needs review",
    "TABLEAU_LOD_FILTER_CONTEXT": "LOD expression: filter-context behaviour differs between Tableau and DAX",
    "PARAMETER_DEPENDENT_IMPLEMENTATION": "its behaviour depends on a parameter",
    "TABLEAU_TABLE_CALCULATION_CONTEXT": "table calculation: the result depends on the view layout (addressing / partitioning)",
}

REMOVAL_REASON_TEXT = {
    "NOT_NUMERIC_CHART_VALUE": "a text calculation cannot be a chart value or colour in Power BI",
    "FILTER_ONLY_CALCULATION": "used only as a filter in Tableau, so it is not plotted",
    "DAX_NOT_RUNTIME_SAFE": "no safe DAX could be generated for it",
    "NUMERIC_FIELD_REMOVED_FROM_LINE_CHART_CATEGORY": "a numeric field cannot be a line-chart category",
}

STATUS_LABEL = {
    "Converted - trusted": "Converted, no open question",
    "Converted - needs review": "Converted, needs your check",
    "Not converted": "Not converted",
}

BLOCKER_TEXT = {
    "NO_CANDIDATE_DAX": "no candidate DAX was produced",
    "CANDIDATE_VALIDATION_NOT_PASS": "the candidate DAX failed validation",
    "CONTEXT_DEPENDENT_TABLEAU_SEMANTICS": "its result depends on the view layout, which cannot be proven from the workbook",
}

PLAIN_REASON = [
    ("UPSTREAM_DAX_NOT_GENERATED", "depends on another calculation that is not converted"),
    ("upstream dax not generated", "depends on another calculation that is not converted"),
    ("view layout", "its result depends on how the view is sorted or grouped; needs your decision"),
    ("text calculation", "a text value cannot be a chart value or colour in Power BI"),
    ("no safe DAX", "could not be translated automatically"),
    ("candidate DAX failed", "could not be translated automatically"),
    ("no candidate DAX", "could not be translated automatically"),
]


def _plain(text: str) -> str:
    for needle, plain in PLAIN_REASON:
        if needle.lower() in text.lower():
            return plain
    return text

_LOD = re.compile(r"\{[^{}]*\}")
_TABLE_CALC = re.compile(
    r"\b(RUNNING_\w+|WINDOW_\w+|LOOKUP|INDEX|RANK(?:_\w+)?|TOTAL|PREVIOUS_VALUE|FIRST|LAST|SIZE)\s*\(",
    re.IGNORECASE,
)
_AGGREGATE = re.compile(r"\b(SUM|AVG|COUNTD|COUNT|MIN|MAX|MEDIAN|ATTR|STDEV|VAR)\s*\(", re.IGNORECASE)


# --------------------------------------------------------------------------- helpers


def _load(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict):
            return {}
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _first(payload: dict[str, Any], key: str = "workbooks") -> dict[str, Any]:
    items = payload.get(key) or []
    return items[0] if items else {}


def _pct(numerator: int | float, denominator: int | float) -> float | None:
    if not denominator:
        return None
    return round(100.0 * numerator / denominator, 1)


def _fmt_pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.1f}%"


def _short(text: Any, limit: int = 90) -> str:
    collapsed = " ".join(str(text or "").split())
    collapsed = collapsed.replace("|", "\\|")
    return collapsed if len(collapsed) <= limit else collapsed[: limit - 1] + "…"


def calculation_kind(formula: str, has_parameters: bool) -> str:
    """Human label for a Tableau calculation, by the riskiest construct it contains."""

    text = str(formula or "")
    if _LOD.search(text):
        return "LOD expression"
    if _TABLE_CALC.search(text):
        return "Table calculation"
    if has_parameters:
        return "Parameter-driven"
    if _AGGREGATE.search(text):
        return "Aggregate measure"
    return "Row-level calculation"


def _blocker_text(blockers: list[str]) -> str:
    seen: list[str] = []
    for blocker in blockers or []:
        if str(blocker).startswith("UNSAFE_SEMANTIC_REASON:"):
            continue  # repeats the context-dependent reason in other words
        if str(blocker).startswith("UPSTREAM_DAX_NOT_GENERATED"):
            text = PLAIN_REASON[0][1]
        else:
            text = BLOCKER_TEXT.get(str(blocker), str(blocker).replace("_", " ").lower())
        if text not in seen:
            seen.append(text)
    return "; ".join(seen)


def _visual_haystack(visual: dict[str, Any]) -> str:
    """Everything a Tableau worksheet explicitly shows: shelves, marks, filters, measure names."""

    evidence = visual.get("source_visual_evidence") or {}
    parts: list[Any] = [evidence.get("rows"), evidence.get("columns")]
    parts += [e.get("source_column") for e in evidence.get("mark_encodings") or []]
    for flt in evidence.get("filters") or []:
        parts += [flt.get("members"), flt.get("binding")]
        parts += [m for m in flt.get("member_bindings") or []]
    parts.append(evidence.get("measure_names_member_bindings"))
    return json.dumps(parts, default=str)


def _shown_in(name: str, source_id: str, haystack: str) -> bool:
    bare = str(name).strip("[]")
    if source_id and source_id in haystack:
        return True
    return f":{bare}:" in haystack or f"[{bare}]" in haystack


def _generated_visual_fields(root: Path) -> dict[str, set[str]]:
    """{visual title: names bound in the generated Power BI visual}."""

    result: dict[str, set[str]] = {}
    for visual_json in sorted(root.glob("powerbi_artifact/*.Report/definition/pages/*/visuals/*/visual.json")):
        visual = _load(visual_json).get("visual") or {}
        try:
            title = visual["visualContainerObjects"]["title"][0]["properties"]["text"]["expr"]["Literal"]["Value"]
        except (KeyError, IndexError, TypeError):
            continue
        names: set[str] = set()
        for role in (visual.get("query") or {}).get("queryState", {}).values():
            for projection in role.get("projections") or []:
                field = projection.get("field") or {}
                node = field.get("Column") or field.get("Measure") or (field.get("Aggregation") or {}).get("Expression", {}).get("Column") or {}
                if node.get("Property"):
                    names.add(str(node["Property"]))
        result[str(title).strip("'")] = names
    return result


def _reason_text(reasons: list[str]) -> str:
    seen: list[str] = []
    for reason in reasons or []:
        text = REVIEW_REASON_TEXT.get(reason, str(reason).replace("_", " ").lower())
        if text not in seen:
            seen.append(text)
    return "; ".join(seen)


# --------------------------------------------------------------------------- data


def _tableau_inventory(root: Path) -> dict[str, Any]:
    metadata = _first(_load(root / "metadata" / "metadata.json"))
    canonical = _first(_load(root / "canonical" / "canonical.json"))
    discovery = _load(root / "metadata" / "discovery.json")
    complexity = _first(_load(root / "assessment" / "complexity.json"))
    visual_plan = _first(_load(root / "planning" / "visual_plan.json"))
    dax_plan = _first(_load(root / "generation" / "dax_plan.json"))
    security = _load(root / "planning" / "security_plan.json")
    scores = complexity.get("scores") or {}

    # --- data sources
    data_sources = []
    for source in metadata.get("data_sources") or []:
        data_sources.append(
            {
                "name": source.get("name"),
                "fields": len(source.get("fields") or []),
                "physical_tables": [p.get("name") for p in source.get("physical_objects") or []],
                "relationships": len(source.get("relationships") or []),
                "source_filters": len(source.get("source_filters") or []),
                "mapped_images": len(source.get("mapped_images") or []),
            }
        )

    # --- worksheets and dashboards
    dashboards_by_sheet: dict[str, list[str]] = {}
    dashboards = []
    for dash in metadata.get("dashboards") or []:
        names = list(dash.get("worksheet_names") or [])
        for name in names:
            dashboards_by_sheet.setdefault(str(name), []).append(str(dash.get("name")))
        size = (dash.get("size") or {}).get("attributes") or {}
        static_types = Counter(
            str(z.get("_normalized_type") or z.get("type-v2") or "other") for z in dash.get("static_zones_raw") or []
        )
        dashboards.append(
            {
                "name": dash.get("name"),
                "size": f"{size.get('maxwidth', '?')} x {size.get('maxheight', '?')}",
                "worksheets": names,
                "static_zones": dict(static_types),
                "parameter_controls": len(dash.get("parameter_controls_raw") or []),
            }
        )

    visual_by_sheet = {str(v.get("source_worksheet_name")): v for v in visual_plan.get("visuals") or []}
    worksheets = []
    for sheet in metadata.get("worksheets") or []:
        name = str(sheet.get("name"))
        plan = visual_by_sheet.get(name) or {}
        evidence = plan.get("source_visual_evidence") or {}
        worksheets.append(
            {
                "name": name,
                "marks": ", ".join(sheet.get("mark_classes") or []) or "-",
                "filters": len(evidence.get("filters") or []),
                "dashboards": dashboards_by_sheet.get(name, []),
            }
        )

    # --- calculations
    metadata_formulas = {str(c.get("id")): c for c in canonical.get("calculations") or []}
    calculations = []
    for calc in dax_plan.get("calculations") or []:
        source = metadata_formulas.get(str(calc.get("source_calculation_id"))) or {}
        formula = calc.get("source_formula") or source.get("formula") or ""
        has_params = bool(calc.get("referenced_parameters"))
        calculations.append(
            {
                "name": calc.get("target_name") or calc.get("source_calculation_name"),
                "formula": formula,
                "kind": calculation_kind(formula, has_params),
            }
        )

    # --- actions
    actions = []
    for action in ((metadata.get("actions") or {}).get("children")) or []:
        attrs = action.get("attributes") or {}
        kids = {k.get("tag"): k for k in action.get("children") or []}
        source = (kids.get("source") or {}).get("attributes") or {}
        command = (kids.get("command") or {}).get("attributes") or {}
        actions.append(
            {
                "caption": attrs.get("caption") or attrs.get("name"),
                "source": source.get("worksheet") or source.get("dashboard"),
                "command": command.get("command"),
            }
        )

    return {
        "input_file": discovery.get("input_file") or metadata.get("definition_file"),
        "tableau_version": canonical.get("tableau_version"),
        "hyper_extracts": len(discovery.get("hyper_files") or []),
        "packaged_files": len(discovery.get("packaged_files") or []),
        "packaged_images": len(_load(root / "metadata" / "metadata.json").get("packaged_assets") or []),
        "data_sources": data_sources,
        "worksheets": worksheets,
        "dashboards": dashboards,
        "calculations": calculations,
        "parameters": len(canonical.get("parameters") or metadata.get("parameters") or []),
        "actions": actions,
        "filters_total": sum(w["filters"] for w in worksheets),
        "relationships": int((scores.get("data_model") or {}).get("source_relationship_count", 0) or 0),
        "complexity": {
            "classification": complexity.get("classification"),
            "overall_score": complexity.get("overall_score"),
            "lod_count": int((scores.get("calculations") or {}).get("lod_count", 0) or 0),
            "table_calculation_count": int((scores.get("calculations") or {}).get("table_calculation_count", 0) or 0),
        },
        "security": {
            "status": security.get("security_status") or (scores.get("security") or {}).get("status"),
            "evidence_count": int((security.get("summary") or {}).get("evidence_count", 0) or 0),
        },
    }


def _report_visual_counts(root: Path) -> tuple[Counter, list[str]]:
    types: Counter = Counter()
    names_by_folder: dict[str, str] = {}
    for page_json in sorted(root.glob("powerbi_artifact/*.Report/definition/pages/*/page.json")):
        page = _load(page_json)
        names_by_folder[page_json.parent.name] = str(page.get("displayName") or page_json.parent.name)
        for visual_json in sorted(page_json.parent.glob("visuals/*/visual.json")):
            visual = _load(visual_json).get("visual") or {}
            types[PBIR_TYPE_LABELS.get(str(visual.get("visualType")), str(visual.get("visualType")))] += 1
    order = next(iter(root.glob("powerbi_artifact/*.Report/definition/pages/pages.json")), None)
    ordered = [n for n in (_load(order).get("pageOrder") or []) if n in names_by_folder] if order else []
    ordered += [n for n in sorted(names_by_folder) if n not in ordered]
    return types, [names_by_folder[n] for n in ordered]


ORIGIN_AI_VALIDATED = "AI wrote it; deterministic checks validated it"
ORIGIN_AI_REVIEW = "AI wrote it; deterministic checks validated it; needs review"
ORIGIN_RULE_PROMOTED = "AI wrote it; deterministic rule promoted it"
ORIGIN_NONE = "not converted (no accepted formula)"


def _provenance(name: str, method: str, promoted: dict[str, str], status: str) -> tuple[str, str]:
    """Who wrote the formula, and who decided it could go into the model.

    Read only from the recorded methods; nothing is inferred.
    """

    if name in promoted:
        return ORIGIN_RULE_PROMOTED, promoted[name] or "deterministic rule"
    if method == "EXISTING_GENERATED_DAX":
        return ORIGIN_AI_VALIDATED, "deterministic validator"
    if method == "VALIDATED_CANDIDATE_WITH_SEMANTIC_REVIEW":
        return ORIGIN_AI_REVIEW, "deterministic validator; review still required"
    if status == "Not converted":
        return ORIGIN_NONE, "-"
    return "unrecorded", "not recorded in the run files"


def _migration_results(root: Path, inventory: dict[str, Any]) -> dict[str, Any]:
    manifest = _load(root / "powerbi_artifact" / "artifact_manifest.json")
    summary = manifest.get("summary") or {}
    validation = _load(root / "validation" / "artifact_validation.json")
    dax_plan = _first(_load(root / "generation" / "dax_plan.json"))
    visual_plan = _first(_load(root / "planning" / "visual_plan.json"))
    parity = _load(root / "validation" / "numerical_parity.json")
    sanitization = (
        _load(root / "generation" / "runtime_safe_artifact_review.json").get("visual_runtime_sanitization") or {}
    )
    enrichment = _load(root / "generation" / "model_enrichment.json")
    visual_types, pages = _report_visual_counts(root)

    verified: set[str] = set()
    for check in parity.get("calculation_checks") or []:
        if check.get("status") in {"MATCH", "MATCH_WITH_ROUNDING"}:
            verified.add(str(check.get("target_name")))
    runtime_verified: set[str] = set()
    for check in (parity.get("power_bi_runtime_validation") or {}).get("checks") or []:
        if check.get("status") in {"MATCH", "MATCH_WITH_ROUNDING"}:
            runtime_verified.add(str(check.get("target_name")))
    verified |= runtime_verified

    resolution = _load(root / "generation" / "dax_review_resolution.json")
    promoted = {str(x.get("target_name")) for x in resolution.get("promoted_dax") or []}
    blocked = {str(x.get("source_calculation_name")): x.get("blockers") or [] for x in resolution.get("blocked_dax") or []}
    haystacks = {str(v.get("source_worksheet_name")): _visual_haystack(v) for v in visual_plan.get("visuals") or []}
    id_by_name = {
        str(c.get("target_name") or c.get("source_calculation_name")): str(c.get("source_calculation_id") or "").strip("[]")
        for c in dax_plan.get("calculations") or []
    }
    risky_dax = find_selectedvalue_on_data_columns(root)
    calc_rows = []
    counts = Counter()
    provenance_counts: Counter = Counter()
    promoted_methods = {
        str(x.get("target_name")): str(x.get("method") or "")
        for x in resolution.get("promoted_dax") or []
    }
    kinds = {c["name"]: c["kind"] for c in inventory["calculations"]}
    for calc in dax_plan.get("calculations") or []:
        name = str(calc.get("target_name") or calc.get("source_calculation_name"))
        available = bool(calc.get("artifact_dax_available") or calc.get("dax_expression"))
        needs_review = bool(calc.get("artifact_semantic_review_required")) or (
            calc.get("translation_status") != "GENERATED"
        )
        if not available:
            status = "Not converted"
        elif needs_review or name in risky_dax:
            status = "Converted - needs review"
        else:
            status = "Converted - trusted"
        counts[status] += 1
        used_on = [sheet for sheet, hay in haystacks.items() if _shown_in(name, id_by_name.get(name, ""), hay)]
        if status == "Converted - trusted":
            note = "promoted by deterministic proof of its Tableau semantics" if name in promoted else "-"
        elif status == "Not converted":
            note = _blocker_text(blocked.get(name) or []) or "no safe DAX could be generated"
            if not used_on:
                note += "; not displayed on any worksheet"
        else:
            note = _reason_text(calc.get("semantic_review_reasons") or [])
            if name in risky_dax:
                note = (
                    f"its DAX reads SELECTEDVALUE of {', '.join(risky_dax[name])}, which is blank whenever several "
                    "values are in context; it will not return a value in a normal visual"
                    + (f"; {note}" if note else "")
                )
        origin, decided_by = _provenance(
            name,
            str(calc.get("artifact_dax_method") or ""),
            promoted_methods,
            status,
        )
        provenance_counts[origin] += 1
        calc_rows.append(
            {
                "name": name,
                "kind": kinds.get(name, "-"),
                "status": status,
                "verified": name in verified,
                "runtime_verified": name in runtime_verified,
                "note": note,
                "used_on": used_on,
                "origin": origin,
                "decided_by": decided_by,
            }
        )
    total_calcs = len(calc_rows)
    converted = counts["Converted - trusted"] + counts["Converted - needs review"]

    generated_fields = _generated_visual_fields(root)
    plan_by_sheet = {str(v.get("source_worksheet_name")): v for v in visual_plan.get("visuals") or []}
    removed_by_visual: dict[str, list[str]] = {}
    background_by_visual: dict[str, int] = {}
    filter_only_calculations: set[str] = set()
    for key in ("calculation_bindings_removed", "field_bindings_removed"):
        for item in sanitization.get(key) or []:
            if str(item.get("reason")) == "FILTER_ONLY_CALCULATION":
                # Used only as a filter in Tableau: the filter is applied to the visual, the
                # calculation is simply not plotted.  Not a difference from Tableau.
                filter_only_calculations.add(str(item.get("calculation") or item.get("field")))
                continue
            sheet = str(item.get("visual"))
            label = str(item.get("calculation") or item.get("field") or "?")
            reason = REMOVAL_REASON_TEXT.get(str(item.get("reason")), str(item.get("reason") or "").lower())
            plan = plan_by_sheet.get(sheet) or {}
            shown = _shown_in(label, id_by_name.get(label, ""), _visual_haystack(plan)) if plan else True
            title = str(plan.get("target_title") or sheet)
            still_bound = label.strip("[]") in generated_fields.get(title, set())
            if shown and not still_bound:
                removed_by_visual.setdefault(sheet, []).append(f"{label} ({reason})")
            else:
                background_by_visual[sheet] = background_by_visual.get(sheet, 0) + 1

    generated_keys = set(summary.get("worksheet_visual_keys_generated") or [])
    preview_keys = set(summary.get("worksheet_visual_preview_keys") or [])
    suppressed_keys = set(summary.get("worksheet_visual_keys_suppressed") or [])
    worksheet_rows = []
    clean_visuals = 0
    for visual in visual_plan.get("visuals") or []:
        name = str(visual.get("source_worksheet_name"))
        key = visual.get("visual_key")
        if key in preview_keys:
            produced = "Review-only preview"
        elif key in generated_keys:
            produced = "Generated"
        elif key in suppressed_keys:
            produced = "Suppressed"
        else:
            produced = "Not generated"
        dropped = removed_by_visual.get(name, [])
        review = visual.get("status") == "REVIEW_REQUIRED"
        is_clean = produced == "Generated" and not dropped and not review
        clean_visuals += int(is_clean)
        worksheet_rows.append(
            {
                "name": name,
                "power_bi_type": VISUAL_TYPE_LABELS.get(str(visual.get("target_visual_type")), str(visual.get("target_visual_type"))),
                "produced": produced,
                "needs_review": review,
                "dropped": dropped,
                "background_removed": background_by_visual.get(name, 0),
                "clean": is_clean,
            }
        )

    tableau_tables = sum(len(d["physical_tables"]) for d in inventory["data_sources"])
    planned_tables = int((validation.get("coverage") or {}).get("planned_table_count", tableau_tables) or 0)
    missing_tables = int((validation.get("coverage") or {}).get("missing_table_count", 0) or 0)
    tables_migrated = max(planned_tables - missing_tables, 0)

    worksheets_total = len(inventory["worksheets"])
    worksheets_generated = len(generated_keys) if generated_keys else int(summary.get("worksheet_visuals_generated", 0) or 0)
    worksheets_preview = len(preview_keys)
    worksheets_suppressed = len(suppressed_keys)
    if (generated_keys or preview_keys or suppressed_keys) and (
        generated_keys & preview_keys or generated_keys & suppressed_keys or preview_keys & suppressed_keys
    ):
        raise ValueError("Artifact worksheet classifications overlap")
    if worksheets_generated + worksheets_preview + worksheets_suppressed > worksheets_total:
        raise ValueError("Artifact worksheet classifications exceed Tableau worksheet count")
    dashboards_total = len(inventory["dashboards"])
    # Only pages that correspond to a Tableau dashboard count as converted dashboards.  The
    # migration also adds helper pages ("Standalone Planned Visuals", "Migration Review -
    # Layout") that must not be counted as extra dashboards.
    dashboard_names = {str(d["name"]).strip() for d in inventory["dashboards"]}
    pages_expected = dashboards_total
    if pages:
        page_names = {str(name).strip() for name in pages}
        pages_generated = len(dashboard_names & page_names)
        helper_pages = [name for name in pages if str(name).strip() not in dashboard_names]
    else:
        pages_generated = int((validation.get("coverage") or {}).get("generated_page_count", 0) or 0)
        helper_pages = []
    relationships_migrated = int((validation.get("summary") or {}).get("relationship_count", 0) or 0)
    parameters_migrated = int(summary.get("parameters_generated", 0) or 0)

    # Object-level coverage: every Tableau object counts once; not effort-weighted.
    objects_total = tableau_tables + inventory["relationships"] + inventory["parameters"] + total_calcs + worksheets_total + dashboards_total
    objects_converted = (
        min(tables_migrated, tableau_tables)
        + min(relationships_migrated, inventory["relationships"])
        + min(parameters_migrated, inventory["parameters"])
        + converted
        + worksheets_generated
        + min(pages_generated, dashboards_total)
    )
    objects_trusted = (
        min(tables_migrated, tableau_tables)
        + min(relationships_migrated, inventory["relationships"])
        + min(parameters_migrated, inventory["parameters"])
        + counts["Converted - trusted"]
        + clean_visuals
        + min(pages_generated, dashboards_total)
    )

    psum = parity.get("summary") or {}
    verdicts = psum.get("verdicts") or {}
    evaluable_calcs = sum(
        int(verdicts.get(v, 0) or 0) for v in ("CONFIRMED", "MATCH_NEEDS_REVIEW", "MISMATCH")
    )
    return {
        "model": {
            "tables": int(summary.get("semantic_tables_generated", 0) or 0),
            "physical_columns": int(summary.get("physical_columns_generated", 0) or 0),
            "calculated_columns": int(summary.get("calculated_columns_generated", 0) or 0),
            "measures": int(summary.get("measures_generated", 0) or 0),
            "parameters": parameters_migrated,
            "relationships": relationships_migrated,
            "formats_applied": int(enrichment.get("formats_applied", 0) or 0),
            "data_categories_applied": int(enrichment.get("data_categories_applied", 0) or 0),
        },
        "report": {
            "pages": pages,
            "helper_pages": helper_pages,
            "visuals_total": int(summary.get("visuals_generated", 0) or 0),
            "worksheet_visuals": worksheets_generated,
            "worksheet_previews": worksheets_preview,
            "worksheet_suppressed": worksheets_suppressed,
            "worksheet_unaccounted": max(0, worksheets_total - worksheets_generated - worksheets_preview - worksheets_suppressed),
            "parameter_controls": int(summary.get("parameter_controls_generated", 0) or 0),
            "static_zones": int(summary.get("static_zones_generated", 0) or 0),
            "by_type": dict(visual_types),
        },
        "calculations": calc_rows,
        "provenance_counts": dict(provenance_counts),
        "worksheets": worksheet_rows,
        "filter_only_calculations": sorted(filter_only_calculations),
        "visual_relationship_path_issues": [
            {"source": item.get("source"), "tables": item.get("tables") or []}
            for item in (manifest.get("review_items") or [])
            if isinstance(item, dict) and item.get("code") == "VISUAL_EMITTED_RELATIONSHIP_PATH_MISSING"
        ],
        "rates": {
            "tables": (tables_migrated, tableau_tables),
            "relationships": (relationships_migrated, inventory["relationships"]),
            "parameters": (parameters_migrated, inventory["parameters"]),
            "calc_converted": (converted, total_calcs),
            "calc_trusted": (counts["Converted - trusted"], total_calcs),
            "calc_needs_review": (counts["Converted - needs review"], total_calcs),
            "calc_not_converted": (counts["Not converted"], total_calcs),
            "calc_verified": (len(verified), total_calcs),
            "calc_evaluable": (evaluable_calcs, total_calcs),
            "calc_runtime_verified": (len(runtime_verified), total_calcs),
            "visuals_generated": (worksheets_generated, worksheets_total),
            "visuals_preview": (worksheets_preview, worksheets_total),
            "visuals_suppressed": (worksheets_suppressed, worksheets_total),
            "visuals_clean": (clean_visuals, worksheets_total),
            "pages": (pages_generated, pages_expected),
            "objects_converted": (objects_converted, objects_total),
            "objects_trusted": (objects_trusted, objects_total),
        },
        "verification": {
            "static_calcs_checked": int(psum.get("calculation_checks", 0) or 0),
            "static_matches": int(psum.get("calculation_matches", 0) or 0),
            "static_mismatches": int(psum.get("calculation_mismatches", 0) or 0),
            "data_tables_checked": int(psum.get("data_tables_checked", 0) or 0),
            "data_mismatches": int(psum.get("data_table_mismatches", 0) or 0),
            "runtime_checked": bool(psum.get("runtime_checked")),
            "runtime_matches": len(runtime_verified),
            "status": psum.get("status"),
        },
    }


def _review(root: Path) -> dict[str, Any]:
    docs = _load(root / "documentation" / "documentation_manifest.json")
    return {
        "readiness": docs.get("readiness"),
        "gate": docs.get("deployment_gate") or {},
        "items": docs.get("review_items") or [],
    }


def _review_suggestions(root: Path) -> list[dict[str, Any]]:
    """Review-only DAX suggestions, listed for a developer to check.

    These are never promoted into the model; they only appear on the review page.
    """
    path = root / "generation" / "dax_plan.json"
    if not path.exists():
        return []
    try:
        plan = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return []
    out: list[dict[str, Any]] = []
    for workbook in plan.get("workbooks", []):
        for calc in workbook.get("calculations", []):
            dax = calc.get("review_suggestion_dax_expression")
            if not dax:
                continue
            context = calc.get("review_suggestion_context") or {}
            out.append({
                "calculation": calc.get("source_calculation_name") or "",
                "method": context.get("method") or "",
                "axis": context.get("axis_reference") or "",
                "dax": dax,
                "review_notes": context.get("review_notes") or "",
                "used_on": calc.get("used_on") or [],
            })
    return out


def build_summary_data(workbook_dir: str | Path) -> dict[str, Any]:
    root = Path(workbook_dir)
    inventory = _tableau_inventory(root)
    results = _migration_results(root, inventory)
    return {
        "schema_version": "1.0",
        "workbook": root.name,
        "run_id": root.parent.name,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "tableau": inventory,
        "migrated": results,
        "review": _review(root),
        "review_suggestions": _review_suggestions(root),
    }


# --------------------------------------------------------------------------- rendering


def _ratio(pair: tuple[int, int]) -> str:
    return f"{pair[0]} / {pair[1]}"


def _rate_row(label: str, pair: tuple[int, int], note: str) -> str:
    return f"| {label} | {_ratio(pair)} | **{_fmt_pct(_pct(*pair))}** | {note} |"


def _evidence_note(issue_id: str, migrated: dict[str, Any]) -> str:
    """Deterministic cross-check appended to AI-written review items.

    The AI review text is written from the removal log, so it can describe a removed
    binding as a visible loss when the field was only a background dependency.  This
    note states what the Tableau shelves and the generated visuals actually show.
    """

    if issue_id == "VISUAL_SEMANTIC_REVIEW":
        visible = [
            f"{w['name']}: {'; '.join(w['dropped'])}" for w in migrated["worksheets"] if w["dropped"]
        ]
        background = sum(w["background_removed"] for w in migrated["worksheets"])
        parts = []
        if visible:
            parts.append("Worksheets where something a viewer can see is missing: " + " | ".join(visible))
        else:
            parts.append("No worksheet is missing anything a viewer can see")
        if background:
            parts.append(f"{background} hidden helper reference(s) were removed; they had no visible effect")
        if migrated["filter_only_calculations"]:
            parts.append(
                "filter-only calculations ("
                + ", ".join(migrated["filter_only_calculations"])
                + ") are applied as visual filters"
            )
        return "; ".join(parts) + "."
    if issue_id == "MODEL_RELATIONSHIP_REVIEW":
        migrated_count, total = migrated["rates"]["relationships"]
        if total and migrated_count < total:
            return (
                f"only {migrated_count} of {total} Tableau relationships are in the model; "
                "the rest were not created (see the relationship items above)."
            )
        return f"all {total} Tableau relationship(s) are in the model."
    if issue_id == "DAX_SEMANTIC_REVIEW":
        open_calcs = [c for c in migrated["calculations"] if c["status"] != "Converted - trusted"]
        if not open_calcs:
            return "every calculation is converted and trusted."
        bits = []
        for c in open_calcs:
            where = ", ".join(c["used_on"]) if c["used_on"] else "not displayed on any worksheet"
            bits.append(f"{c['name']} ({c['status'].lower()}; {where})")
        return "; ".join(bits) + "."
    return ""


def render_markdown(data: dict[str, Any]) -> str:
    t, m, r = data["tableau"], data["migrated"], data["review"]
    rates, gate = m["rates"], r["gate"]
    out: list[str] = []
    add = out.append

    add(f"# Migration summary - {data['workbook']}")
    add("")
    add(
        f"Source workbook `{t.get('input_file')}` (Tableau {t.get('tableau_version') or 'version unknown'}) "
        f"migrated to a Power BI project. Run `{data['run_id']}`, report generated {data['generated_at']}."
    )
    add("")
    add("## 1. At a glance")
    add("")
    add(f"- **Overall readiness:** {r.get('readiness') or 'UNKNOWN'}")
    add(
        f"- **Deployment gate:** `{gate.get('status', 'UNKNOWN')}` - {gate.get('blocker_count', 0)} blocker, "
        f"{gate.get('must_review_count', 0)} must-review, {gate.get('checklist_count', 0)} checklist, "
        f"{gate.get('signed_off_count', 0)} signed off"
    )
    add(
        f"- **Objects converted:** {_ratio(rates['objects_converted'])} "
        f"(**{_fmt_pct(_pct(*rates['objects_converted']))}**). With no open question: "
        f"{_ratio(rates['objects_trusted'])} (**{_fmt_pct(_pct(*rates['objects_trusted']))}**)."
    )
    add(
        f"- **Calculations confirmed to match Tableau:** {rates['calc_verified'][0]} of "
        f"{rates['calc_evaluable'][0]} evaluable calculations "
        f"({rates['calc_verified'][0]} of {rates['calc_verified'][1]} in total)"
        + (
            " - none has been checked in Power BI yet, so \"converted\" does not yet mean \"correct\"."
            if rates["calc_verified"][0] == 0
            else "."
        )
    )
    add(f"- **Tableau complexity:** {t['complexity'].get('classification')} ({t['complexity'].get('overall_score')}/5)")
    add("")

    add("## Reading the outcome")
    add("")
    add("**Inventory** means source content detected. **Generated** means a normal Power BI artifact")
    add("was emitted. **Review preview** means diagnostic only; it is excluded from migration")
    add("coverage. **Confirmed parity** requires comparable evidence and is narrower than")
    add("conversion coverage. **Runtime parity** requires real Power BI execution evidence.")
    add("A missing check is not a pass; unresolved issues remain developer-review obligations.")
    add("")
    add("## 2. What Tableau contained")
    add("")
    add("| Tableau object | Count | Detail |")
    add("|---|---:|---|")
    add(f"| Data sources | {len(t['data_sources'])} | {', '.join(str(d['name']) for d in t['data_sources']) or '-'} |")
    tables = [x for d in t["data_sources"] for x in d["physical_tables"]]
    add(f"| Physical tables | {len(tables)} | {', '.join(map(str, tables)) or '-'} |")
    add(f"| Fields | {sum(d['fields'] for d in t['data_sources'])} | columns and calculated fields in the data source |")
    add(f"| Relationships | {t['relationships']} | defined in the Tableau data model |")
    add(f"| Hyper extracts | {t['hyper_extracts']} | packaged data inside the .twbx |")
    kinds = Counter(c["kind"] for c in t["calculations"])
    add(f"| Calculated fields | {len(t['calculations'])} | {', '.join(f'{v} {k.lower()}' for k, v in kinds.most_common()) or '-'} |")
    add(f"| Parameters | {t['parameters']} | |")
    add(f"| Worksheets | {len(t['worksheets'])} | |")
    add(f"| Dashboards | {len(t['dashboards'])} | {', '.join(str(d['name']) for d in t['dashboards']) or '-'} |")
    add(f"| Filters on worksheets | {t['filters_total']} | |")
    add(f"| Dashboard actions | {len(t['actions'])} | {'; '.join(_short(a['caption'], 40) for a in t['actions']) or '-'} |")
    add(f"| Packaged images | {t['packaged_images']} | dashboard backgrounds / header images |")
    add(f"| Security evidence | {t['security']['evidence_count']} | status: {t['security']['status']} |")
    add("")

    add("### Dashboards")
    add("")
    add("| Dashboard | Canvas | Worksheets | Static zones | Parameter controls |")
    add("|---|---|---:|---|---:|")
    for d in t["dashboards"]:
        zones = ", ".join(f"{v} {k}" for k, v in d["static_zones"].items()) or "-"
        add(f"| {d['name']} | {d['size']} | {len(d['worksheets'])} | {zones} | {d['parameter_controls']} |")
    add("")

    add("### Worksheets")
    add("")
    add("| Worksheet | Mark types | Filters | Used on dashboard |")
    add("|---|---|---:|---|")
    for w in t["worksheets"]:
        add(f"| {_short(w['name'], 50)} | {w['marks']} | {w['filters']} | {', '.join(w['dashboards']) or '- (standalone)'} |")
    add("")

    add("## 3. What was migrated")
    add("")
    model, report = m["model"], m["report"]
    add("### Power BI semantic model")
    add("")
    add("| Item | Count |")
    add("|---|---:|")
    add(f"| Tables (including the measures table) | {model['tables']} |")
    add(f"| Imported columns | {model['physical_columns']} |")
    add(f"| Calculated columns | {model['calculated_columns']} |")
    add(f"| Measures | {model['measures']} |")
    add(f"| Parameter tables | {model['parameters']} |")
    add(f"| Relationships | {model['relationships']} |")
    add(f"| Number formats carried over from Tableau | {model['formats_applied']} |")
    add(f"| Geographic data categories set | {model['data_categories_applied']} |")
    add("")
    add("### Power BI report")
    add("")
    add(f"Pages: {', '.join(report['pages']) or '-'}")
    if report["helper_pages"]:
        add("")
        add(
            f"Helper pages added by the migration (not Tableau dashboards): {', '.join(report['helper_pages'])}. "
            "*Standalone Planned Visuals* holds worksheets that are not on any dashboard; "
            "*Migration Review - Layout* holds overlay sheets that would have covered the charts."
        )
    add("")
    add("| Item | Count |")
    add("|---|---:|")
    add(f"| Report visuals in total | {report['visuals_total']} |")
    add(f"| Worksheet visuals classified as generated | {report['worksheet_visuals']} |")
    add(f"| Review-only worksheet previews (not migrated) | {report['worksheet_previews']} |")
    add(f"| Suppressed source worksheets | {report['worksheet_suppressed']} |")
    add(f"| Unaccounted source worksheets | {report['worksheet_unaccounted']} |")
    add(f"| Parameter controls (slicers) | {report['parameter_controls']} |")
    add(f"| Static zones (images, text) | {report['static_zones']} |")
    add("")
    if report["by_type"]:
        add("| Visual type | Count |")
        add("|---|---:|")
        for label, count in sorted(report["by_type"].items(), key=lambda kv: (-kv[1], kv[0])):
            add(f"| {label} | {count} |")
        add("")

    add("## 4. Conversion percentages")
    add("")
    add("| Measure | Converted / Total | Percent | What it means |")
    add("|---|---:|---:|---|")
    add(_rate_row("Tables", rates["tables"], "Tableau physical tables present in the model"))
    add(_rate_row("Relationships", rates["relationships"], "Tableau relationships present in the model"))
    add(_rate_row("Parameters", rates["parameters"], "Tableau parameters rebuilt as Power BI parameters"))
    add(_rate_row("Calculations converted", rates["calc_converted"], "DAX exists in the model"))
    add(_rate_row("Calculations with no open question", rates["calc_trusted"], "converted, nothing left for you to decide"))
    add(_rate_row("Calculations needing review", rates["calc_needs_review"], "converted, developer must confirm"))
    add(_rate_row("Calculations not converted", rates["calc_not_converted"], "no DAX produced"))
    add(_rate_row("Calculations confirmed to match Tableau", rates["calc_verified"], "of all calculations, checked against an independent value"))
    add(f"| Calculations evaluable by the check | {_ratio(rates['calc_evaluable'])} | **{_fmt_pct(_pct(*rates['calc_evaluable']))}** | the rest could not be computed on both sides |")
    add(_rate_row("Worksheets converted to visuals", rates["visuals_generated"], "normal generated visual; does not imply runtime parity"))
    add(_rate_row("Review-only visual previews", rates["visuals_preview"], "diagnostic only; excluded from conversion success"))
    add(_rate_row("Suppressed worksheets", rates["visuals_suppressed"], "not materialized; requires developer review"))
    add(_rate_row("Worksheets converted cleanly", rates["visuals_clean"], "visual exists, nothing dropped, no review flag"))
    add(_rate_row("Dashboards converted to pages", rates["pages"], "a Power BI page exists"))
    add(_rate_row("**All objects converted**", rates["objects_converted"], "tables + relationships + parameters + calculations + worksheets + dashboards"))
    add(_rate_row("**All objects with no open question**", rates["objects_trusted"], "same objects, counting only those with nothing left to decide"))
    add("")
    v = m["verification"]
    add(
        "*Converted* = a Power BI object exists. *No open question* = converted and the pipeline found "
        "nothing that still needs your decision. *Confirmed to match Tableau* = the value was checked "
        "against an independent value. Every object counts once, so the figures are "
        "coverage, not effort."
    )
    add("")
    add(
        f"Verification: {v['data_tables_checked']} data table(s) compared with the extract "
        f"({v['data_mismatches']} mismatches); {v['static_matches']} calculation(s) matched the workbook's own "
        f"data statically ({v['static_mismatches']} mismatched); runtime check against Power BI: "
        + (f"{v['runtime_matches']} matched." if v["runtime_checked"] else "not run.")
    )
    add("")

    add("## 5. Calculations in detail")
    add("")
    add("### Provenance: who wrote each formula and who decided it could be used")
    add("")
    add("| Origin | Calculations |")
    add("|---|---:|")
    for origin_label, count in sorted(m.get("provenance_counts", {}).items(), key=lambda kv: (-kv[1], kv[0])):
        add(f"| {origin_label} | {count} |")
    add("")
    add("| Calculation | Origin | Decided by |")
    add("|---|---|---|")
    for c in m["calculations"]:
        add(f"| {_short(c['name'], 40)} | {c.get('origin', 'unrecorded')} | {_short(c.get('decided_by', '-'), 70)} |")
    add("")
    add("### Details")
    add("")
    add("| Calculation | Kind | Status | Verified | Used on | Notes |")
    add("|---|---|---|---|---|---|")
    for c in m["calculations"]:
        verified = "runtime" if c["runtime_verified"] else ("static" if c["verified"] else "no")
        used = _short(", ".join(c["used_on"]), 60) if c["used_on"] else "- (not displayed)"
        note = _plain(c["note"]) if c["note"] != "-" else "-"
        add(f"| {_short(c['name'], 40)} | {c['kind']} | {STATUS_LABEL.get(c['status'], c['status'])} | {verified} | {used} | {_short(note, 170)} |")
    add("")

    # Report real Power BI relationship-path issues from emitted PBIR/TMDL.
    # These are distinct from the number of planned source relationships.
    path_issues = m.get("visual_relationship_path_issues") or []
    add("## Power BI visual relationship-path checks")
    add("")
    add(f"Visuals referencing disconnected model tables: **{len(path_issues)}**")
    add("")
    if path_issues:
        add("These charts may display Power BI's relationship error, even when PBIR JSON is valid.")
        add("")
        add("| Tableau worksheet | Power BI tables in the visual |")
        add("|---|---|")
        for issue in path_issues:
            add(f"| {_short(str(issue.get('source') or '-'), 65)} | {_short(', '.join(map(str, issue.get('tables') or [])), 120)} |")
        add("")
        add("The missing model relationships require verified grain/cardinality; do not force an unsafe join.")
    else:
        add("No disconnected visual relationships were detected in the generated query projections (not a runtime parity test).")
    add("")

    add("## 6. Worksheets in detail")
    add("")
    add("| Worksheet | Power BI visual | Result | Differences from Tableau |")
    add("|---|---|---|---|")
    for w in m["worksheets"]:
        notes = "; ".join(w["dropped"]) or ("flagged for review" if w["needs_review"] else "none found")
        if w["background_removed"]:
            notes += f" (+{w['background_removed']} background dependency removed, no visible change)"
        result = w["produced"] + (" (review)" if w["needs_review"] else "")
        add(f"| {_short(w['name'], 40)} | {w['power_bi_type']} | {result} | {_short(notes, 160)} |")
    add("")

    if m["filter_only_calculations"]:
        add("")
        add(
            f"Calculations used only as filters in Tableau ({', '.join(m['filter_only_calculations'])}) are applied "
            "as visual filters in Power BI and are not plotted, so they are not listed as differences."
        )
    add("")
    add("## 7. What did not convert")
    add("")
    not_converted = [c for c in m["calculations"] if c["status"] == "Not converted"]
    if not_converted:
        add(f"{len(not_converted)} calculation(s) could not be converted automatically:")
        add("")
        add("| Calculation | Plain reason | What to do |")
        add("|---|---|---|")
        for c in not_converted:
            reason = _plain(c["note"]) if c["note"] != "-" else "could not be translated automatically"
            add(f"| {_short(c['name'], 40)} | {_short(reason, 150)} | Rebuild it in Power BI and check it against Tableau |")
        add("")
    else:
        add("Every calculation was converted.")
        add("")
    lost = [w for w in m["worksheets"] if w["dropped"] or w["produced"] != "Generated"]
    if lost:
        add(f"{len(lost)} worksheet(s) are incomplete or missing:")
        add("")
        add("| Worksheet | Result | What is different |")
        add("|---|---|---|")
        for w in lost:
            what = "; ".join(w["dropped"]) if w["dropped"] else "not produced"
            add(f"| {_short(w['name'], 40)} | {w['produced']} | {_short(what, 160)} |")
        add("")
    suggestions = data.get("review_suggestions") or []
    if suggestions:
        add("## 8a. Review-only DAX suggestions")
        add("")
        add(
            "These Tableau calculations were NOT converted into the model. Each DAX below is a suggestion "
            "that approximates the Tableau behaviour on the chart's axis. Check a few values against Tableau "
            "before using it, then decide whether to adopt it."
        )
        add("")
        for item in suggestions:
            add(f"### {item['calculation']}")
            add("")
            add(f"- Method: `{item['method']}`")
            add(f"- Axis: `{item['axis'] or 'unknown'}`")
            if item.get("used_on"):
                add(f"- Used on: {', '.join(map(str, item['used_on']))}")
            if item.get("review_notes"):
                add(f"- Check: {item['review_notes']}")
            add("")
            add("```dax")
            add(item["dax"])
            add("```")
            add("")

    add("## 8. Review required")
    add("")
    items = r["items"]
    if not items:
        add("No review items were recorded.")
    for tier, title in (
        ("BLOCKER", "Blockers (must be fixed or signed off)"),
        ("MUST_REVIEW", "Must review (Tableau meaning not proven equivalent)"),
        ("CHECKLIST", "Checklist (confirmations that never gate)"),
    ):
        group = [i for i in items if i.get("tier") == tier]
        if not group:
            continue
        add(f"### {title}")
        add("")
        for item in group:
            signed = " - *signed off*" if item.get("signed_off") else ""
            add(f"**{item.get('title')}** (`{item.get('issue_id')}`){signed}")
            add("")
            add(f"- Why: {item.get('reason')}")
            add(f"- What to do: {item.get('developer_action')}")
            objects = item.get("affected_objects") or []
            if objects and item.get("issue_id") != "SECURITY_REVIEW_REQUIRED":
                add(f"- Affects: {', '.join(map(str, objects[:12]))}{' ...' if len(objects) > 12 else ''}")
            note = _evidence_note(str(item.get("issue_id")), m)
            if note:
                add(f"- Checked against the Tableau shelves and visuals: {note}")
            add("")

    return "\n".join(out) + "\n"


# --------------------------------------------------------------------------- csv

CSV_COLUMNS = ["workbook", "section", "item", "kind", "status", "value", "detail"]


def _csv_rows(data: dict[str, Any]) -> list[list[Any]]:
    """One row per fact in the migration summary, from the same data as the markdown."""
    t, m, r = data["tableau"], data["migrated"], data["review"]
    rates, gate = m["rates"], r["gate"]
    wb = data["workbook"]
    rows: list[list[Any]] = []

    def row(section, item, value="", kind="", status="", detail=""):
        rows.append([wb, section, item, kind, status, value, detail])

    row("summary", "Overall readiness", r.get("readiness") or "UNKNOWN", "readiness")
    row("summary", "Deployment gate", gate.get("status", "UNKNOWN"), "gate", gate.get("status", ""),
        f"{gate.get('blocker_count', 0)} blocker, {gate.get('must_review_count', 0)} must-review, "
        f"{gate.get('checklist_count', 0)} checklist, {gate.get('signed_off_count', 0)} signed off")
    row("summary", "Tableau complexity", t["complexity"].get("overall_score", ""), "complexity",
        t["complexity"].get("classification", ""), "score out of 5")

    for name, pair in rates.items():
        converted, total = pair
        row("conversion", name, _fmt_pct(_pct(converted, total)).strip() if total else "",
            "percent", f"{converted} of {total}", "converted / total")

    row("tableau", "Data sources", len(t["data_sources"]), "count")
    row("tableau", "Physical tables", sum(len(d["physical_tables"]) for d in t["data_sources"]), "count")
    row("tableau", "Fields", sum(d["fields"] for d in t["data_sources"]), "count")
    row("tableau", "Relationships", t["relationships"], "count")
    row("tableau", "Hyper extracts", t["hyper_extracts"], "count")
    row("tableau", "Calculated fields", len(t["calculations"]), "count")
    row("tableau", "Parameters", t["parameters"], "count")
    row("tableau", "Worksheets", len(t["worksheets"]), "count")
    row("tableau", "Dashboards", len(t["dashboards"]), "count")

    for section, block in (("model", m["model"]), ("report", m["report"])):
        for key, value in block.items():
            if isinstance(value, (int, float, str)):
                row(section, key.replace("_", " "), value, "count")

    for c in m["calculations"]:
        verified = "runtime" if c.get("runtime_verified") else ("static" if c.get("verified") else "no")
        row("calculation", c["name"], c.get("kind", ""), "calculation", c.get("status", ""),
            " | ".join(
                x for x in (
                    f"origin: {c.get('origin', 'unrecorded')}",
                    f"verified: {verified}",
                    f"used on: {', '.join(c.get('used_on') or []) or 'not displayed'}",
                    f"note: {c.get('note')}" if c.get("note") not in (None, "", "-") else "",
                ) if x
            ))

    for w in m["worksheets"]:
        row("worksheet", w["name"], w.get("produced", ""), "worksheet",
            "review" if w.get("needs_review") else str(w.get("produced") or "").lower(),
            " | ".join(
                x for x in (
                    f"power bi type: {w.get('power_bi_type', '')}",
                    f"differences: {'; '.join(w.get('dropped') or []) or 'none found'}",
                    f"background removed: {w['background_removed']}" if w.get("background_removed") else "",
                ) if x
            ))

    for item in data.get("review_suggestions") or []:
        row("review_suggestion", item["calculation"], item["axis"], "review-only DAX suggestion",
            "review", " | ".join(x for x in (
                f"method: {item['method']}",
                f"dax: {' '.join(item['dax'].split())}",
                f"check: {item.get('review_notes', '')}" if item.get("review_notes") else "",
            ) if x))

    for item in r["items"]:
        row("review", item.get("title", ""), item.get("issue_id", ""), "review item",
            item.get("tier", ""),
            " | ".join(x for x in (
                f"reason: {item.get('reason', '')}",
                f"action: {item.get('developer_action', '')}",
                "signed off" if item.get("signed_off") else "",
            ) if x))
    return rows


def render_csv(data: dict[str, Any]) -> str:
    import csv
    import io

    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(CSV_COLUMNS)
    writer.writerows(_csv_rows(data))
    return buffer.getvalue()


# --------------------------------------------------------------------------- entry points


LEGACY_OUTPUTS = ("migration_summary.md", "migration_summary.csv")


def generate(workbook_dir: str | Path) -> Path:
    """Write the team outputs: summary.md, actions.csv and workbook_summary.xlsx.

    The older mixed-format migration_summary.md/.csv are retired and removed.
    """
    import summary_outputs as so

    root = Path(workbook_dir)
    data = build_summary_data(root)
    out_dir = root / "documentation"
    out_dir.mkdir(parents=True, exist_ok=True)
    for legacy in LEGACY_OUTPUTS:
        (out_dir / legacy).unlink(missing_ok=True)
    summary_path = out_dir / "summary.md"
    summary_path.write_text(so.render_summary_markdown(data), encoding="utf-8")
    so.write_actions_csv(data, out_dir / "actions.csv")
    so.write_excel(data, out_dir / "workbook_summary.xlsx")
    try:
        import verification_reference as vr

        vr.write_reference(root)
    except Exception:
        pass  # verification is additive; it must never block the documentation
    return summary_path


def facts_rows(workbook_dir: str | Path) -> list[list[Any]]:
    """In-memory rows for the viewer (no file is written)."""
    return _csv_rows(build_summary_data(Path(workbook_dir)))


def generate_for_run(run_dir: str | Path) -> list[Path]:
    return [generate(folder) for folder in workbook_dirs(run_dir)]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate the migration summary report")
    parser.add_argument("--run", help="run folder (default: newest in output/)")
    parser.add_argument("--workbook", help="workbook folder name inside the run (default: all)")
    args = parser.parse_args(argv)

    if not args.run:
        parser.error("--run is required: name the run folder to summarise (earlier runs are not used)")
    run_dir = Path(args.run)
    folders = [f for f in workbook_dirs(run_dir) if not args.workbook or f.name == args.workbook]
    if not folders:
        print(f"No matching workbook folder in {run_dir}")
        return 2
    for folder in folders:
        print(generate(folder))
    return 0


if __name__ == "__main__":
    sys.exit(main())
