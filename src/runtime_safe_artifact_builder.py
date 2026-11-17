"""Stage 15 - runtime-safe Power BI project generation.

Sanitizes the DAX and visual plans so the project opens cleanly in Power BI Desktop
(removing bindings Power BI cannot use), runs the generator, then applies model enrichment.
The original plans are restored afterwards and every removal is recorded in
``generation/runtime_safe_artifact_review.json``.
"""

from __future__ import annotations



import copy

import json

import re

import subprocess

import sys

from pathlib import Path

from typing import Any



from best_effort_artifact_builder import prepare_best_effort_plans
from dax_review_resolver import rewrite_conditional_aggregate_candidate
from process_utils import no_window_kwargs







TEXT_FUNCTION_MARKERS = (
    "FORMAT(",
    "CONCATENATE(",
)



STRING_MARKERS = (

    ' & "',

    '" & ',

)





NUMERIC_DATATYPES = {
    "byte",
    "decimal",
    "double",
    "fixed decimal",
    "float",
    "int",
    "integer",
    "long",
    "number",
    "numeric",
    "real",
    "single",
    "whole",
    "whole number",
}

NON_NUMERIC_CHART_DATATYPES = {
    "bool",
    "boolean",
    "date",
    "datetime",
    "datetimezone",
    "string",
    "text",
    "time",
}

TEMPORAL_DATATYPES = {
    "date",
    "datetime",
    "datetimezone",
    "time",
}


def load_json(path: Path) -> dict[str, Any]:

    with path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ValueError(f"Expected a JSON object in {path}")
    return data





def write_json(path: Path, data: dict[str, Any]) -> None:

    path.parent.mkdir(parents=True, exist_ok=True)

    with path.open("w", encoding="utf-8") as handle:

        json.dump(data, handle, indent=2, ensure_ascii=False)





def normalize(value: Any) -> str:

    if value is None:

        return ""

    return re.sub(r"\s+", " ", str(value).strip().lower())


def explicit_shelf_field_ids(visual: dict[str, Any]) -> set[str]:
    """Return normalized source field ids explicitly present on rows/columns."""

    evidence = visual.get("source_visual_evidence") or {}
    result: set[str] = set()

    for shelf in ("rows", "columns"):
        expression = str(evidence.get(shelf) or "")

        for match in re.finditer(r"\[[^\]]+\]\.\[([^\]]+)\]", expression):
            inner = match.group(1)

            if inner.startswith(":"):
                continue

            parts = inner.split(":")
            if len(parts) >= 3:
                source_id = "[" + ":".join(parts[1:-1]) + "]"
            elif len(parts) == 2:
                source_id = "[" + parts[1] + "]"
            else:
                source_id = "[" + parts[0] + "]"

            result.add(normalize(source_id))

    return result





def _evidence_reference_ids(expression: Any) -> set[str]:
    result: set[str] = set()
    for match in re.finditer(r"\[[^\]]+\]\.\[([^\]]+)\]", str(expression or "")):
        inner = match.group(1)
        if inner.startswith(":"):
            continue
        parts = inner.split(":")
        if len(parts) >= 3:
            source_id = "[" + ":".join(parts[1:-1]) + "]"
        elif len(parts) == 2:
            source_id = "[" + parts[1] + "]"
        else:
            source_id = "[" + parts[0] + "]"
        result.add(normalize(source_id))
    return result


def filter_calculation_ids(visual: dict[str, Any]) -> set[str]:
    evidence = visual.get("source_visual_evidence") or {}
    result: set[str] = set()
    for source_filter in evidence.get("filters") or []:
        binding = source_filter.get("binding") or {}
        if binding.get("binding_kind") != "CALCULATION":
            continue
        source_id = (
            binding.get("source_calculation_id")
            or binding.get("source_field_id")
        )
        if source_id:
            result.add(normalize(source_id))
    return result


def displayed_calculation_ids(visual: dict[str, Any]) -> set[str]:
    """Calculations explicitly used by shelves or Marks-card encodings."""
    evidence = visual.get("source_visual_evidence") or {}
    result = _evidence_reference_ids(evidence.get("rows"))
    result |= _evidence_reference_ids(evidence.get("columns"))
    for encoding in evidence.get("mark_encodings") or []:
        if isinstance(encoding, dict):
            result |= _evidence_reference_ids(encoding.get("source_column"))
    return result


def measure_refs(expression: str) -> set[str]:

    if not expression:

        return set()



    # Bare [Measure] references only. Table-qualified 'Table'[Column]

    # references are columns and intentionally excluded.

    refs: set[str] = set()



    for match in re.finditer(r"(?<!')(?<![\w])\[([^\]]+)\]", expression):

        start = match.start()



        # If immediately preceded by a quoted table reference, skip it.

        prefix = expression[max(0, start - 100):start]

        if re.search(r"'[^']+'\s\*$", prefix):

            continue



        refs.add(match.group(1))



    return refs





def rewrite_measure_aggregations(

    expression: str,

    known_measure_names: set[str],

) -> tuple[str, list[str]]:

    notes: list[str] = []

    result = expression

    def replace_measure_average_ratio(match: re.Match[str]) -> str:
        name1 = match.group(1)
        name2 = match.group(2)

        if normalize(name1) != normalize(name2):
            return match.group(0)

        if normalize(name1) not in known_measure_names:
            return match.group(0)

        notes.append(f"SUM_COUNT_MEASURE_AVERAGE_REWRITTEN:{name1}")
        return f"[{name1}]"

    result = re.sub(
        r"DIVIDE\s*\(\s*SUM\s*\(\s*\[([^\]]+)\]\s*\)\s*,\s*"
        r"COUNT\s*\(\s*\[([^\]]+)\]\s*\)\s*\)",
        replace_measure_average_ratio,
        result,
        flags=re.IGNORECASE,
    )

    result = re.sub(
        r"SUM\s*\(\s*\[([^\]]+)\]\s*\)\s*/\s*"
        r"COUNT\s*\(\s*\[([^\]]+)\]\s*\)",
        replace_measure_average_ratio,
        result,
        flags=re.IGNORECASE,
    )



    def replace_simple(match: re.Match[str]) -> str:

        func = match.group(1).upper()

        name = match.group(2)



        if normalize(name) not in known_measure_names:

            return match.group(0)



        notes.append(f"{func}_OVER_MEASURE_REWRITTEN:{name}")

        return f"[{name}]"



    result = re.sub(

        r"\b(SUM|AVERAGE|AVG)\s*\(\s*\[([^\]]+)\]\s*\)",

        replace_simple,

        result,

        flags=re.IGNORECASE,

    )



    def replace_average_pattern(match: re.Match[str]) -> str:

        name1 = match.group(1)

        name2 = match.group(2)



        if normalize(name1) != normalize(name2):

            return match.group(0)



        if normalize(name1) not in known_measure_names:

            return match.group(0)



        notes.append(f"SUM_COUNT_MEASURE_AVERAGE_REWRITTEN:{name1}")

        return f"[{name1}]"



    result = re.sub(

        r"DIVIDE\s*\(\s*SUM\s*\(\s*\[([^\]]+)\]\s*\)\s*,\s*"

        r"COUNT\s*\(\s*\[([^\]]+)\]\s*\)\s*\)",

        replace_average_pattern,

        result,

        flags=re.IGNORECASE,

    )



    return result, notes





def is_text_measure(expression: str) -> bool:
    """
    Best-effort detection for DAX measures that return display text.

    Strong typing from the visual plan is checked separately by
    sanitize_visual_plan().
    """
    if not expression:
        return False

    upper = expression.upper()

    if any(marker in upper for marker in TEXT_FUNCTION_MARKERS):
        return True

    if any(marker in expression for marker in STRING_MARKERS):
        return True

    if re.fullmatch(r'\s*"(?:[^"]|"")*"\s*', expression):
        return True

    return False


def is_numeric_datatype(value: Any) -> bool:
    return normalize(value) in NUMERIC_DATATYPES


def is_temporal_datatype(value: Any) -> bool:
    return normalize(value) in TEMPORAL_DATATYPES


def is_non_numeric_chart_binding(
    calculation: dict[str, Any],
    dax_record: dict[str, Any],
) -> bool:
    """
    True when a calculation must not be placed in a numeric chart value role.
    """
    expression = str(dax_record.get("dax_expression") or "")

    if is_text_measure(expression):
        return True

    datatype = normalize(
        calculation.get("source_datatype")
        or dax_record.get("source_datatype")
        or dax_record.get("target_datatype")
    )

    if datatype in NON_NUMERIC_CHART_DATATYPES:
        return True

    if datatype in NUMERIC_DATATYPES:
        return False

    return False


from unsafe_dax_guard import mark_unsafe_calculations  # noqa: E402


def sanitize_dax_plan(

    dax_plan: dict[str, Any],

) -> dict[str, Any]:

    report: dict[str, Any] = {

        "rewritten": [],

        "deferred": [],

        "materialized_review_objects": [],

    }



    for workbook in dax_plan.get("workbooks", []):

        calculations = workbook.get("calculations", [])
        report.setdefault("unsafe_single_value_measures", []).extend(
            {**item, "workbook_name": workbook.get("workbook_name")}
            for item in mark_unsafe_calculations(calculations)
        )



        generated_names = {

            normalize(item.get("target_name"))

            for item in calculations

            if item.get("dax_expression")

        }



        # First pass: rewrite illegal aggregation-over-measure patterns.

        for calculation in calculations:

            expression = calculation.get("dax_expression")



            if not expression:

                continue



            rewritten, notes = rewrite_measure_aggregations(

                expression,

                generated_names,

            )

            conditional_rewrite = rewrite_conditional_aggregate_candidate(rewritten)
            if conditional_rewrite and conditional_rewrite != rewritten:
                rewritten = conditional_rewrite
                notes.append("TABLEAU_CONDITIONAL_AGGREGATE_ITERATOR_REWRITE")



            if rewritten != expression:

                calculation["dax_expression"] = rewritten

                calculation.setdefault(

                    "runtime_review_fix",

                    {},

                )["rewrites"] = notes



                report["rewritten"].append(

                    {

                        "name": calculation.get("target_name"),

                        "rewrites": notes,

                    }

                )



        # Any already generated review object should be allowed to materialize

        # as a measure in the review artifact.

        for calculation in calculations:

            if (

                calculation.get("translation_status") == "GENERATED"

                and calculation.get("dax_expression")

                and str(

                    calculation.get("planned_target_object_type") or ""

                ).upper()

                != "MEASURE"

            ):

                calculation["artifact_generation_review_required"] = True



                report["materialized_review_objects"].append(

                    calculation.get("target_name")

                )



        # Dependency closure. If a generated review measure refers to a

        # measure that is not generated, defer it instead of creating an

        # invalid semantic model.

        changed = True



        while changed:

            changed = False



            available = {

                normalize(item.get("target_name"))

                for item in calculations

                if (

                    item.get("translation_status") == "GENERATED"

                    and item.get("dax_expression")

                )

            }



            for calculation in calculations:

                if (

                    calculation.get("translation_status") != "GENERATED"

                    or not calculation.get("dax_expression")

                ):

                    continue



                refs = measure_refs(

                    str(calculation["dax_expression"])

                )



                missing = sorted(

                    ref

                    for ref in refs

                    if normalize(ref) not in available

                )



                if missing:

                    report["deferred"].append(

                        {

                            "name": calculation.get("target_name"),

                            "missing_dependencies": missing,

                        }

                    )



                    calculation["runtime_deferred_dax_expression"] = (

                        calculation["dax_expression"]

                    )

                    calculation["dax_expression"] = None

                    calculation["translation_status"] = "REVIEW_REQUIRED"

                    calculation["artifact_generation_review_required"] = False

                    changed = True



    return report





def dax_lookup(

    dax_workbook: dict[str, Any],

) -> dict[str, dict[str, Any]]:

    lookup: dict[str, dict[str, Any]] = {}



    for calculation in dax_workbook.get("calculations", []):

        for alias in (

            calculation.get("source_calculation_id"),

            calculation.get("source_calculation_name"),

            calculation.get("target_name"),

        ):

            key = normalize(alias)



            if key:

                lookup[key] = calculation



    return lookup





def workbook_for_name(
    document: dict[str, Any],
    workbook_name: str,
) -> dict[str, Any] | None:
    workbooks = document.get("workbooks") or []
    if not isinstance(workbooks, list):
        raise ValueError("DAX plan workbooks must be a list")
    matches = [
        workbook for workbook in workbooks
        if isinstance(workbook, dict) and workbook.get("workbook_name") == workbook_name
    ]
    if len(matches) > 1:
        raise ValueError(f"Ambiguous DAX workbook name: {workbook_name!r}")
    if matches:
        return matches[0]
    # Legacy single-workbook plans may be unnamed; never use a differently
    # named workbook as implicit DAX evidence.
    if len(workbooks) == 1 and isinstance(workbooks[0], dict) and not workbooks[0].get("workbook_name"):
        return workbooks[0]
    return None


def sanitize_visual_plan(
    visual_plan: dict[str, Any],
    dax_plan: dict[str, Any],
) -> dict[str, Any]:
    """
    Remove visual bindings that are unsafe for Power BI runtime loading.

    Runtime safety is enforced for every visual, rather than only visuals
    already marked for developer review.
    """
    report: dict[str, Any] = {
        "calculation_bindings_removed": [],
        "calculation_bindings_kept": [],
        "field_bindings_removed": [],
        "visuals_sanitized": [],
        "visuals_losing_calculation_bindings": [],
        "visuals_losing_field_bindings": [],
    }

    numeric_chart_types = {
        "CLUSTERED_BAR_CHART",
        "CLUSTERED_COLUMN_CHART",
        "LINE_CHART",
        "SCATTER_CHART",
        "LINE_AND_CLUSTERED_COLUMN_CHART",
    }

    workbooks = visual_plan.get("workbooks", [])
    if not isinstance(workbooks, list):
        raise ValueError("Visual plan 'workbooks' must be a list")
    for visual_workbook in workbooks:
        if not isinstance(visual_workbook, dict):
            raise ValueError("Each visual workbook must be a JSON object")
        if not isinstance(visual_workbook.get("visuals", []), list):
            raise ValueError("Each visual workbook 'visuals' must be a list")
        for item in visual_workbook.get("visuals", []):
            if not isinstance(item, dict):
                raise ValueError("Every visual plan entry must be a JSON object")
            context = item.get("target_context") or {}
            if not isinstance(context, dict):
                raise ValueError("Visual target_context must be a JSON object")
            if not isinstance(context.get("calculations") or [], list):
                raise ValueError("Visual calculations must be a list")

    for visual_workbook in workbooks:
        workbook_name = str(
            visual_workbook.get("workbook_name") or ""
        )

        dax_workbook = workbook_for_name(
            dax_plan,
            workbook_name,
        )

        if not dax_workbook:
            # A missing workbook-level DAX plan is not evidence that source
            # calculations are executable. Keep the original visual evidence,
            # but explicitly gate the entire workbook for developer review.
            for visual in visual_workbook.get("visuals", []):
                if not isinstance(visual, dict):
                    continue
                visual["runtime_binding_review_required"] = True
                visual["developer_review_required"] = True
                reasons = visual.setdefault("runtime_binding_review_reasons", [])
                reason = "MISSING_DAX_WORKBOOK_PLAN"
                if reason not in reasons:
                    reasons.append(reason)
                report["visuals_sanitized"].append({
                    "visual": visual.get("source_worksheet_name"),
                    "workbook": workbook_name,
                    "reason": reason,
                })
            continue

        lookup = dax_lookup(dax_workbook)

        for visual in visual_workbook.get("visuals", []):
            context = visual.get("target_context") or {}
            visual_name = visual.get("source_worksheet_name")
            visual_type = str(
                visual.get("target_visual_type") or ""
            ).upper()

            from visual_type_contract import unsupported_visual_type_reason
            type_blocker = unsupported_visual_type_reason(visual_type)
            if type_blocker:
                visual["runtime_binding_review_required"] = True
                visual.setdefault("runtime_type_review_reasons", [])
                if type_blocker not in visual["runtime_type_review_reasons"]:
                    visual["runtime_type_review_reasons"].append(type_blocker)

            # Report entries are append-only across all workbooks. Capture offsets
            # so two worksheets with the same display name cannot inherit one
            # another's removed binding evidence.
            calculation_report_start = len(report["calculation_bindings_removed"])
            field_report_start = len(report["field_bindings_removed"])
            kept: list[dict[str, Any]] = []
            removed_for_visual = False
            filter_only_ids = filter_calculation_ids(visual) - displayed_calculation_ids(visual)

            for calculation in context.get("calculations") or []:
                source_id = normalize(
                    calculation.get("source_calculation_id")
                )
                source_name = normalize(
                    calculation.get("source_calculation_name")
                )
                target_alias = normalize(
                    calculation.get("target_name")
                )

                dax_record = (
                    lookup.get(source_id)
                    or lookup.get(source_name)
                    or lookup.get(target_alias)
                )

                if (
                    not dax_record
                    or dax_record.get("translation_status") != "GENERATED"
                    or not dax_record.get("dax_expression")
                ):
                    # A source row expression can be unmaterializable as a
                    # standalone Power BI measure yet appear only beneath a
                    # Tableau aggregate shelf (e.g. COUNTD([Customer ID])).
                    # Keep the original source binding as evidence ONLY when a
                    # generated, validated aggregate with the exact source ID
                    # and aggregation is available. The artifact writer then
                    # resolves that shelf to the corresponding measure.
                    # Never treat this as a conversion of the row expression.
                    from semantic_binding_contract import (
                        aggregate_index, aggregate_shelf_coverage,
                    )
                    aggregate_records = list({
                        id(item): item for item in lookup.values()
                        if isinstance(item, dict)
                    }.values())
                    covered = aggregate_shelf_coverage(
                        visual.get("source_visual_evidence") or {},
                        str(calculation.get("source_calculation_id") or ""),
                        aggregate_index(aggregate_records),
                    )
                    if covered:
                        preserved = copy.deepcopy(calculation)
                        preserved["runtime_aggregate_shelf_covered"] = True
                        kept.append(preserved)
                        report["calculation_bindings_kept"].append({
                            "visual": visual_name,
                            "calculation": calculation.get("source_calculation_name"),
                            "reason": "EXACT_GENERATED_AGGREGATE_SHELF_SUBSTITUTION",
                        })
                        continue
                    report["calculation_bindings_removed"].append(
                        {
                            "visual": visual_name,
                            "calculation": calculation.get(
                                "source_calculation_name"
                            ),
                            "reason": "DAX_NOT_RUNTIME_SAFE",
                        }
                    )
                    removed_for_visual = True
                    continue

                target_name = str(
                    dax_record.get("target_name") or ""
                )

                if (
                    visual_type in numeric_chart_types
                    and source_id in filter_only_ids
                ):
                    report["calculation_bindings_removed"].append(
                        {
                            "visual": visual_name,
                            "calculation": target_name,
                            "reason": "FILTER_ONLY_CALCULATION",
                        }
                    )
                    removed_for_visual = True
                    continue

                if (
                    visual_type in numeric_chart_types
                    and is_non_numeric_chart_binding(
                        calculation,
                        dax_record,
                    )
                ):
                    report["calculation_bindings_removed"].append(
                        {
                            "visual": visual_name,
                            "calculation": target_name,
                            "reason": "NOT_NUMERIC_CHART_VALUE",
                            "source_datatype": calculation.get(
                                "source_datatype"
                            ),
                        }
                    )
                    removed_for_visual = True
                    continue

                updated = copy.deepcopy(calculation)
                updated["translation_status"] = "GENERATED"
                updated["dax_available"] = True
                kept.append(updated)

                report["calculation_bindings_kept"].append(
                    {
                        "visual": visual_name,
                        "calculation": target_name,
                    }
                )

            context["calculations"] = kept

            fields = list(context.get("fields") or [])
            shelf_field_ids = explicit_shelf_field_ids(visual)
            if (
                visual_type == "LINE_CHART"
                and kept
                and any(
                    is_temporal_datatype(field.get("source_datatype"))
                    for field in fields
                )
            ):
                safe_fields: list[dict[str, Any]] = []

                for field in fields:
                    if is_numeric_datatype(
                        field.get("source_datatype")
                    ) and normalize(
                        field.get("source_field_id")
                    ) not in shelf_field_ids:
                        report["field_bindings_removed"].append(
                            {
                                "visual": visual_name,
                                "field": field.get(
                                    "source_field_name"
                                ),
                                "reason": (
                                    "NUMERIC_FIELD_REMOVED_FROM_"
                                    "LINE_CHART_CATEGORY"
                                ),
                            }
                        )
                        removed_for_visual = True
                        continue

                    safe_fields.append(field)

                context["fields"] = safe_fields

            visual["target_context"] = context

            if removed_for_visual:
                # Preserve review evidence: removing bindings to make PBIP open
                # must never be interpreted as successfully migrated semantics.
                removed_calculations = [
                    item for item in report["calculation_bindings_removed"][calculation_report_start:]
                ]
                removed_fields = [
                    item for item in report["field_bindings_removed"][field_report_start:]
                ]
                # Removing a chart field changes the visual's intended grain,
                # even if every DAX calculation survived. Keep explicit review
                # evidence rather than marking the sanitized chart equivalent.
                if removed_fields:
                    visual["runtime_binding_review_required"] = True
                    visual["developer_review_required"] = True
                    visual["runtime_removed_fields"] = sorted({
                        str(item.get("field") or "")
                        for item in removed_fields if item.get("field")
                    })
                    report["visuals_losing_field_bindings"].append({
                        "visual": visual_name,
                        "workbook": workbook_name,
                        "removed": len(removed_fields),
                    })
                if removed_calculations:
                    visual["runtime_binding_review_required"] = True
                    visual["developer_review_required"] = True
                    visual["runtime_removed_calculations"] = sorted({
                        str(item.get("calculation") or "")
                        for item in removed_calculations
                        if item.get("calculation")
                    })
                    report["visuals_losing_calculation_bindings"].append({
                        "visual": visual_name,
                        "workbook": workbook_name,
                        "removed": len(removed_calculations),
                    })
                report["visuals_sanitized"].append(
                    {
                        "visual": visual_name,
                        "visual_type": visual_type,
                    }
                )

    return report


def run_generator(

    root: Path,

    project_root: Path,

) -> str:

    generator = (

        project_root

        / "src"

        / "powerbi_artifact_generator.py"

    )



    process = subprocess.run(

        [

            sys.executable,

            str(generator),

            str(root),

        ],

        cwd=str(project_root),

        capture_output=True,

        text=True,
        **no_window_kwargs(),
    )



    output = (

        (process.stdout or "")

        + (process.stderr or "")

    )



    if process.returncode != 0:

        raise RuntimeError(

            "Power BI artifact generation failed.\n"

            + output

        )



    return output.strip()





def unsafe_measures_used_without_verified_aggregate(
    evidence: dict[str, Any], unsafe_names: set[str],
    unsafe_source_ids: dict[str, str], approved_aggregates: dict[tuple[str, str], dict[str, Any]],
) -> list[str]:
    """Return unsafe displayed measures not fully protected by a valid aggregate.

    Do not turn unrelated dependency inventory entries into render blockers.
    Tableau's explicit encodings are the authority, and all source uses must
    have an approved aggregate equivalent to qualify for an exception.
    """
    from semantic_binding_contract import aggregate_shelf_coverage

    displayed = json.dumps([
        evidence.get("rows"), evidence.get("columns"),
        evidence.get("row_axis"), evidence.get("column_axis"),
        evidence.get("mark_encodings"),
    ], default=str)
    return sorted(
        name for name in unsafe_names
        if (f":{name}:" in displayed or f"[{name}]" in displayed)
        and not aggregate_shelf_coverage(
            evidence, unsafe_source_ids.get(name, ""), approved_aggregates
        )
    )


def build_runtime_safe_artifact(

    workbook_root: str | Path,

) -> dict[str, Any]:

    root = Path(workbook_root).resolve()

    project_root = Path(__file__).resolve().parents[1]



    dax_path = root / "generation" / "dax_plan.json"

    visual_path = root / "planning" / "visual_plan.json"



    original_dax = dax_path.read_bytes()

    original_visual = visual_path.read_bytes()



    temp_dax, temp_visual, best_effort_report = (

        prepare_best_effort_plans(root)

    )



    dax_report = sanitize_dax_plan(temp_dax)

    # Match Tableau's COUNT/COUNTD returning 0 (not blank) for empty groups.
    try:
        from dax_null_semantics import apply_tableau_count_semantics

        dax_report["tableau_count_semantics"] = apply_tableau_count_semantics(temp_dax)
    except Exception as exc:
        dax_report["tableau_count_semantics"] = [{"error": str(exc)}]

    # Visuals whose context depends on a measure removed as unsafe are not generated:
    # showing their remaining fields (for example a list of dates) would mislead.
    dropped_visuals: list[dict[str, Any]] = []
    unsafe_by_workbook: dict[str, set[str]] = {}
    for item in dax_report.get("unsafe_single_value_measures", []):
        name = str(item.get("target_name") or "").strip()
        if name:
            unsafe_by_workbook.setdefault(str(item.get("workbook_name") or ""), set()).add(name)
    from semantic_binding_contract import aggregate_index, aggregate_shelf_coverage
    unsafe_dax_workbooks = {
        str(w.get("workbook_name") or ""): w
        for w in temp_dax.get("workbooks", []) if isinstance(w, dict)
    }
    for workbook in temp_visual.get("workbooks", []):
        workbook_name = str(workbook.get("workbook_name") or "")
        unsafe_names = unsafe_by_workbook.get(workbook_name, set())
        if not unsafe_names:
            continue
        dax_workbook = unsafe_dax_workbooks.get(workbook_name) or {}
        calculations = [c for c in dax_workbook.get("calculations", []) if isinstance(c, dict)]
        safe_aggregates = aggregate_index(calculations)
        unsafe_source_ids = {
            str(c.get("target_name") or ""): str(c.get("source_calculation_id") or "")
            for c in calculations if str(c.get("target_name") or "") in unsafe_names
        }
        for visual in workbook.get("visuals", []):
            evidence = visual.get("source_visual_evidence") or {}
            displayed = json.dumps(
                [evidence.get("rows"), evidence.get("columns"), evidence.get("row_axis"),
                 evidence.get("column_axis"), evidence.get("mark_encodings")],
                default=str,
            )
            hit = unsafe_measures_used_without_verified_aggregate(
                evidence, unsafe_names, unsafe_source_ids, safe_aggregates
            )
            if hit:
                visual["artifact_generation_status"] = "SUPPRESSED_WITH_DEVELOPER_REVIEW"
                dropped_visuals.append({
                    "visual": visual.get("source_worksheet_name"),
                    "reason": "DEPENDS_ON_UNSAFE_MEASURE",
                    "measures": hit,
                })

    # Visuals whose axes or marks use a calculated field that has no working translation
    # would bind to a column that does not exist in the model.  Withhold them and say why.
    from unsafe_dax_guard import close_over_unavailable_dependencies, is_dimension_switch

    # Scope availability to the matching workbook and to *displayed Tableau
    # references*. AI target_context includes calculation lineage and source
    # dependencies that may never be plotted. Treating every context member as
    # a rendered binding was suppressing legitimate charts, especially when a
    # row-level expression is safely consumed by an emitted aggregate measure.
    from semantic_binding_contract import aggregate_index, aggregate_shelf_coverage

    axis_suppressed: list[dict[str, Any]] = []
    dax_workbooks = {
        str(w.get("workbook_name") or ""): w
        for w in temp_dax.get("workbooks", [])
        if isinstance(w, dict)
    }
    for workbook in temp_visual.get("workbooks", []):
        dax_workbook = dax_workbooks.get(str(workbook.get("workbook_name") or ""))
        if dax_workbook is None:
            # Unmatched model evidence is not permission to emit a chart.
            for visual in workbook.get("visuals", []):
                if str(visual.get("artifact_generation_status") or "").startswith("SUPPRESSED"):
                    continue
                visual["artifact_generation_status"] = "SUPPRESSED_WITH_DEVELOPER_REVIEW"
                axis_suppressed.append({
                    "visual": visual.get("source_worksheet_name"),
                    "reason": "DAX_WORKBOOK_NOT_FOUND",
                    "calculations": [],
                })
            continue
        calculations = [c for c in dax_workbook.get("calculations", []) if isinstance(c, dict)]
        unavailable = close_over_unavailable_dependencies(calculations)
        indexed_aggregates = aggregate_index(calculations)
        for visual in workbook.get("visuals", []):
            if str(visual.get("artifact_generation_status") or "").startswith("SUPPRESSED"):
                continue
            evidence = visual.get("source_visual_evidence") or {}
            if not isinstance(evidence, dict):
                evidence = {}
            surfaces = [evidence.get("rows"), evidence.get("columns")]
            for key in ("mark_encodings", "filters"):
                for entry in evidence.get(key) or []:
                    if isinstance(entry, dict):
                        surfaces.append(entry.get("source_column"))
            display_text = " ".join(str(value or "") for value in surfaces)
            hits: set[str] = set()
            switches: set[str] = set()
            for calculation in calculations:
                name = str(calculation.get("source_calculation_name") or calculation.get("target_name") or "").strip()
                source_id = str(calculation.get("source_calculation_id") or "").strip()
                raw_id = source_id[1:-1] if source_id.startswith("[") and source_id.endswith("]") else source_id
                if not name or not raw_id:
                    continue
                # Use exact Tableau token boundaries, not fuzzy display-name
                # containment (which also confused similarly named fields).
                referenced = bool(re.search(r"(?<![\w])" + re.escape(raw_id) + r"(?=[:\]])", display_text))
                if not referenced:
                    continue
                if name in unavailable:
                    if aggregate_shelf_coverage(evidence, source_id, indexed_aggregates):
                        continue
                    hits.add(name)
                if is_dimension_switch(calculation.get("source_formula")):
                    switches.add(name)
            if hits or switches:
                visual["artifact_generation_status"] = "SUPPRESSED_WITH_DEVELOPER_REVIEW"
                axis_suppressed.append({
                    "visual": visual.get("source_worksheet_name"),
                    "reason": "AXIS_DEPENDS_ON_NOT_CONVERTED_CALCULATION" if hits else "DIMENSION_SWITCH_NEEDS_FIELD_PARAMETER",
                    "calculations": sorted(hits or switches),
                })

    # A worksheet with no shelves, no mark encodings and no filters shows no data in Tableau
    # (typically a legend or helper sheet).  It is not a visual to migrate, so record it as an
    # intentional omission instead of a coverage error.
    helper_sheets: list[str] = []
    for workbook in temp_visual.get("workbooks", []):
        for visual in workbook.get("visuals", []):
            evidence = visual.get("source_visual_evidence") or {}
            encodings = evidence.get("mark_encodings") or []
            text_only = all(str(e.get("channel") or "").upper() == "TEXT" for e in encodings)
            if (
                not evidence.get("rows")
                and not evidence.get("columns")
                and text_only
                and all(str(c).casefold() == "automatic" for c in evidence.get("mark_classes") or ["Automatic"])
                and str(visual.get("artifact_generation_status") or "") == ""
            ):
                visual["artifact_generation_status"] = "SUPPRESSED_WITH_DEVELOPER_REVIEW"
                helper_sheets.append(str(visual.get("source_worksheet_name")))

    visual_report = sanitize_visual_plan(

        temp_visual,

        temp_dax,

    )




    report = {

        "generation_mode": (

            "RUNTIME_SAFE_BEST_EFFORT_WITH_DEVELOPER_REVIEW"

        ),

        "best_effort_summary": best_effort_report.get(

            "summary",

            {},

        ),

        "dax_runtime_sanitization": dax_report,

        "visual_runtime_sanitization": visual_report,
        "visuals_dropped_unsafe_measure": dropped_visuals,
        "helper_sheets_without_data": helper_sheets,
        "visuals_withheld_unconverted_axis": axis_suppressed,

    }



    report_path = (

        root

        / "generation"

        / "runtime_safe_artifact_review.json"

    )



    try:

        write_json(dax_path, temp_dax)

        write_json(visual_path, temp_visual)



        output = run_generator(

            root,

            project_root,

        )



        report["generation_status"] = (

            "GENERATED_WITH_DEVELOPER_REVIEW"

        )

        # Raw Tableau parameter references in any report text (titles, legends) are removed.
        try:
            from unsafe_dax_guard import clean_report_json_strings

            report["report_text_cleaned_files"] = clean_report_json_strings(
                root / "powerbi_artifact"
            )
        except Exception as exc:
            report["report_text_cleaned_files"] = f"FAILED: {exc}"

        # Carry Tableau number formats and geographic roles into the model.
        # Presentation only: a failure here must not fail artifact generation.
        try:
            from model_enrichment import enrich_semantic_model

            report["model_enrichment"] = enrich_semantic_model(root)
        except Exception as exc:
            report["model_enrichment"] = {
                "status": "FAILED",
                "error": str(exc),
            }

        report["artifact_generator_output"] = output



        write_json(

            report_path,

            report,

        )



    finally:

        dax_path.write_bytes(original_dax)

        visual_path.write_bytes(original_visual)



    report["report_path"] = str(

        report_path

    )



    return report





def main() -> None:

    if len(sys.argv) != 2:

        print(

            "Usage: python "

            "src/runtime_safe_artifact_builder.py "

            "<workbook-output-folder>"

        )

        raise SystemExit(1)



    report = build_runtime_safe_artifact(

        sys.argv[1]

    )



    dax_report = report[

        "dax_runtime_sanitization"

    ]



    visual_report = report[

        "visual_runtime_sanitization"

    ]



    print()

    print("RUNTIME-SAFE POWER BI ARTIFACT")

    print(

        "Status               :",

        report["generation_status"],

    )

    print(

        "DAX rewrites         :",

        len(dax_report["rewritten"]),

    )

    print(

        "DAX deferred         :",

        len(dax_report["deferred"]),

    )

    print(

        "Review objects       :",

        len(

            dax_report[

                "materialized_review_objects"

            ]

        ),

    )

    print(

        "Visual calcs removed :",

        len(

            visual_report[

                "calculation_bindings_removed"

            ]

        ),

    )

    print(

        "Visual calcs kept    :",

        len(

            visual_report[

                "calculation_bindings_kept"

            ]

        ),

    )

    print(

        "Visual fields removed:",

        len(

            visual_report[

                "field_bindings_removed"

            ]

        ),

    )

    print(

        "Visuals sanitized    :",

        len(

            visual_report[

                "visuals_sanitized"

            ]

        ),

    )

    print(

        "Review report        :",

        report["report_path"],

    )

    print()

    print(

        report["artifact_generator_output"]

    )





if __name__ == "__main__":

    main()
