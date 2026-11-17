"""Stage 13 - visual review resolution.

Re-evaluates review-gated visual plans using the finalized DAX state and promotes the
visuals whose dependencies are now safe.
"""

from __future__ import annotations

import copy
import json
import re
import shutil
import sys
from collections import Counter
from pathlib import Path
from typing import Any


from visual_type_contract import PBIR_SUPPORTED_TYPES, unsupported_visual_type_reason, canonical_visual_type
from semantic_binding_contract import aggregate_index, aggregate_shelf_coverage

SUPPORTED_VISUAL_TYPES = PBIR_SUPPORTED_TYPES

SOFT_REVIEW_REASON_CODES = {
    "AI_UNSUPPORTED_REQUIRES_DETERMINISTIC_CONFIRMATION",
    "AI_REVIEW_REQUIRED",
}

# These AI-era review reasons are re-evaluated by dedicated deterministic
# checks later in this resolver.  Keeping the stale reason itself as a blocker
# would prevent promotion even after canonical shelf/Marks/filter evidence has
# become fully resolvable.
REVALIDATED_REVIEW_REASON_CODES = {
    "AXIS_BINDING_UNRESOLVED",
    "FILTER_BINDING_UNRESOLVED",
    "FILTER_CALCULATION_REVIEW_REQUIRED",
    "SUPPORTING_REFERENCE_UNRESOLVED",
    "AXIS_CALCULATION_REVIEW_REQUIRED",
    "TABLEAU_SPECIAL_FIELD_USAGE",
    "TABLEAU_SPECIAL_FILTER_MEMBER_REVIEW_REQUIRED",
    "MAP_UNSUPPORTED",
}

HARD_REASON_FRAGMENTS = {
    "AXIS_CALCULATION_UNSUPPORTED",
    "UNRESOLVED",
    "AMBIGUOUS",
    "MISSING_BINDING",
    "NO_TARGET_BINDING",
    "UNSUPPORTED_CALCULATION",
    "UNSUPPORTED_FILTER",
    "FILTER_UNRESOLVED",
    "PARAMETER_BEHAVIOR_REVIEW",
    "DEPENDENCY_UNRESOLVED",
    "LOD_UNSUPPORTED",
    "SET_UNSUPPORTED",
    "DUAL_AXIS_UNSUPPORTED",
}


def load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def write_json(
    path: Path,
    data: dict[str, Any],
) -> None:
    path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    with path.open(
        "w",
        encoding="utf-8",
    ) as handle:
        json.dump(
            data,
            handle,
            indent=2,
            ensure_ascii=False,
        )


def normalize_name(value: Any) -> str:
    if value is None:
        return ""

    return (
        str(value)
        .strip()
        .lower()
        .replace("_", " ")
        .replace("-", " ")
    )


def workbook_for_name(
    document: dict[str, Any],
    workbook_name: str,
) -> dict[str, Any] | None:
    for workbook in document.get(
        "workbooks",
        [],
    ):
        if (
            workbook.get("workbook_name")
            == workbook_name
        ):
            return workbook

    if not workbook_name and len(document.get("workbooks", [])) == 1:
        return document["workbooks"][0]

    return None


def parameter_behavior_lookup(
    model_workbook: dict[str, Any] | None,
) -> dict[str, dict[str, Any]]:
    lookup: dict[
        str,
        dict[str, Any],
    ] = {}

    if not model_workbook:
        return lookup

    for parameter in model_workbook.get(
        "parameter_mappings",
        [],
    ):
        source_id = parameter.get(
            "source_parameter_id"
        )

        source_name = parameter.get(
            "source_parameter_name"
        )

        if source_id:
            lookup[str(source_id)] = (
                parameter
            )

        if source_name:
            lookup[
                normalize_name(source_name)
            ] = parameter

    return lookup


def dax_calculation_lookup(
    dax_workbook: dict[str, Any] | None,
) -> dict[str, dict[str, Any]]:
    lookup: dict[
        str,
        dict[str, Any],
    ] = {}

    if not dax_workbook:
        return lookup

    for calculation in dax_workbook.get(
        "calculations",
        [],
    ):
        source_id = calculation.get(
            "source_calculation_id"
        )

        source_name = calculation.get(
            "source_calculation_name"
        )

        target_name = calculation.get(
            "target_name"
        )

        if source_id:
            lookup[str(source_id)] = (
                calculation
            )

        if source_name:
            lookup[
                normalize_name(source_name)
            ] = calculation

        if target_name:
            lookup[
                normalize_name(target_name)
            ] = calculation

    return lookup


def is_empty(value: Any) -> bool:
    return value in (
        None,
        "",
        [],
        {},
    )


def review_reason_text(
    reason: Any,
) -> str:
    if isinstance(reason, str):
        return reason.strip()

    if isinstance(reason, dict):
        for key in (
            "code",
            "reason",
            "message",
            "type",
        ):
            value = reason.get(key)

            if value:
                return str(value).strip()

    return str(reason).strip()


def reason_code(
    reason: Any,
) -> str:
    text = review_reason_text(
        reason
    )

    return (
        text.upper()
        .replace(" ", "_")
        .replace("-", "_")
    )


def classify_existing_reason(
    reason: Any,
) -> str:
    code = reason_code(reason)

    if not code:
        return "UNKNOWN"  # Missing explanation is not evidence of safety.

    if code in SOFT_REVIEW_REASON_CODES:
        return "SOFT"

    # Do not downgrade a hard semantic failure just because its message
    # happens to mention layout or dashboard placement.
    for fragment in HARD_REASON_FRAGMENTS:
        if fragment in code:
            return "HARD"

    if (
        "LAYOUT" in code
        or "PLACEMENT" in code
        or "DASHBOARD" in code
    ):
        return "SOFT"

    for fragment in HARD_REASON_FRAGMENTS:
        if fragment in code:
            return "HARD"

    # Unknown AI reasons are not proven safe merely because they are AI-authored.
    # Only the explicitly recognized soft reasons can be cleared automatically.
    if code.startswith("AI_"):
        return "UNKNOWN"

    return "UNKNOWN"


def check_field_bindings(
    visual: dict[str, Any],
) -> list[str]:
    blockers: list[str] = []

    context = visual.get("target_context") or {}
    if not isinstance(context, dict):
        return ["INVALID_TARGET_CONTEXT"]
    fields = context.get("fields") or []
    if not isinstance(fields, list):
        return ["INVALID_FIELD_BINDING_COLLECTION"]

    for field in fields:
        if not isinstance(field, dict):
            blockers.append("INVALID_FIELD_BINDING_RECORD")
            continue
        if (
            field.get("mapping_status")
            != "PLANNED"
        ):
            blockers.append(
                "FIELD_BINDING_NOT_PLANNED:"
                + str(
                    field.get(
                        "source_field_name"
                    )
                    or field.get(
                        "source_field_id"
                    )
                    or "UNKNOWN"
                )
            )
            continue

        if not field.get(
            "target_table"
        ):
            blockers.append(
                "FIELD_TARGET_TABLE_MISSING:"
                + str(
                    field.get(
                        "source_field_name"
                    )
                    or "UNKNOWN"
                )
            )

        if not field.get(
            "target_column"
        ):
            blockers.append(
                "FIELD_TARGET_COLUMN_MISSING:"
                + str(
                    field.get(
                        "source_field_name"
                    )
                    or "UNKNOWN"
                )
            )

    return blockers


def find_dax_calculation(
    calculation: dict[str, Any],
    lookup: dict[
        str,
        dict[str, Any],
    ],
) -> dict[str, Any] | None:
    source_id = calculation.get(
        "source_calculation_id"
    )

    if (
        source_id
        and str(source_id) in lookup
    ):
        return lookup[str(source_id)]

    source_name = calculation.get(
        "source_calculation_name"
    )

    if source_name:
        found = lookup.get(
            normalize_name(
                source_name
            )
        )

        if found:
            return found

    target_name = calculation.get(
        "target_name"
    )

    if target_name:
        return lookup.get(
            normalize_name(
                target_name
            )
        )

    return None


def calculation_explicitly_referenced(
    visual: dict[str, Any],
    calculation: dict[str, Any],
) -> bool:
    """Return True only when Tableau visual evidence actually uses a calc.

    ``target_context.calculations`` is deliberately broad: it can contain
    calculations discovered anywhere in the worksheet definition, including
    calculations that are not selected by a Measure Names filter and are not
    bound to an axis/Marks channel.  Treating every contextual calculation as
    a visual dependency creates false review blockers (for example a KPI sheet
    that exposes only four specific Measure Names).  This check is grounded in
    the original shelf/Marks/filter evidence instead.
    """

    evidence = visual.get("source_visual_evidence") or {}
    source_id = str(calculation.get("source_calculation_id") or "")
    source_token = source_id[1:-1] if source_id.startswith("[") and source_id.endswith("]") else source_id
    source_name = str(calculation.get("source_calculation_name") or "")

    needles = [value for value in (source_id, source_token, source_name) if value]
    if not needles:
        return True

    # Bracketed Tableau IDs require token boundaries: Calculation_1 must not
    # match Calculation_10. Plain display names also need word boundaries.
    token_pattern = (re.compile(r"(?<![\w])" + re.escape(source_token) + r"(?![\w])")
                     if source_token else None)
    name_pattern = (re.compile(r"(?<![\w])" + re.escape(source_name) + r"(?![\w])")
                    if source_name else None)

    def contains(node: Any) -> bool:
        if isinstance(node, dict):
            return any(contains(value) for value in node.values())
        if isinstance(node, list):
            return any(contains(value) for value in node)
        if isinstance(node, str):
            return (bool(source_id and source_id in node)
                    or bool(token_pattern and token_pattern.search(node))
                    or bool(name_pattern and name_pattern.search(node)))
        return False

    # Only the actual shelf, marks, filter and Measure Names member expressions
    # bind calculations. Titles, display labels, tooltip prose, and broad
    # worksheet metadata are not dependency evidence. A label may happen to
    # mention a calculation while its value is supplied by another measure.
    bound_evidence = {
        key: evidence.get(key)
        for key in ("rows", "columns", "mark_encodings", "filters")
    }
    return contains(bound_evidence)


def calculation_is_axis_scaffold(
    visual: dict[str, Any],
    calculation: dict[str, Any],
) -> bool:
    """Return True for formula-proven Tableau layout/axis helper pills.

    The helper must occur on Rows/Columns, not on a Marks encoding or filter.
    This keeps genuine analytical WINDOW_MAX calculations review-gated while
    allowing common axis-padding/layout scaffolds to stop blocking the visual
    they merely position or scale.
    """
    formula = " ".join(str(calculation.get("source_formula") or "").split())
    if not formula:
        return False

    # A WINDOW_MAX axis is only an optional padding scaffold when the
    # worksheet separately provides a category shelf and a genuine business
    # measure on Marks. A WINDOW_MAX used as the sole analytical value must
    # remain review-gated because its partitioning is not proven.
    window_padding = bool(re.fullmatch(
        r"WINDOW_MAX\s*\(\s*(?:SUM|AVG|MIN|MAX)\s*\(\s*\[[^]]+\]\s*\)\s*\)\s*\*\s*(?:\d+(?:\.\d*)?|\.\d+)",
        formula, flags=re.IGNORECASE,
    ))
    if window_padding:
        evidence = visual.get("source_visual_evidence") or {}
        axis_text = " ".join(str(evidence.get(key) or "") for key in ("rows", "columns"))
        has_category = bool(re.search(r"\b(?:none|dimension):[^]]+", axis_text, re.IGNORECASE))
        has_measure = any(
            isinstance(item, dict)
            and str(item.get("channel") or "").upper() in {"SIZE", "TEXT", "LABEL", "COLOR", "ANGLE"}
            and re.search(r"(?:sum|avg|min|max):", str(item.get("source_column") or ""), re.IGNORECASE)
            for item in evidence.get("mark_encodings") or []
        )
        if not (has_category and has_measure):
            return False

    scaffold_formula = bool(
        window_padding
        or re.fullmatch(
            r"(?:MIN|MAX)\s*\(\s*[-+]?\d+(?:\.\d+)?\s*\)",
            formula,
            flags=re.IGNORECASE,
        )
        or re.fullmatch(r"[-+]?\d+(?:\.\d+)?", formula)
        # WINDOW_MAX depends on Tableau addressing/partitioning and may
        # represent a business measure. It is NOT safe to waive it as a
        # positional scaffold without independently proven semantics.
    )
    if not scaffold_formula:
        return False

    source_id = str(calculation.get("source_calculation_id") or "")
    source_token = (
        source_id[1:-1]
        if source_id.startswith("[") and source_id.endswith("]")
        else source_id
    )
    if not source_token:
        return False

    evidence = visual.get("source_visual_evidence") or {}
    shelf_text = " ".join(
        str(evidence.get(key) or "") for key in ("rows", "columns")
    )
    token_pattern = re.compile(r"(?<![\w])" + re.escape(source_token) + r"(?![\w])")
    if not token_pattern.search(shelf_text):
        return False

    for encoding in evidence.get("mark_encodings") or []:
        if token_pattern.search(str((encoding or {}).get("source_column") or "")):
            return False
    for source_filter in evidence.get("filters") or []:
        if token_pattern.search(str((source_filter or {}).get("source_column") or "")):
            return False

    return True


def aggregate_measure_covers_row_calculation(
    visual: dict[str, Any],
    calculation: dict[str, Any],
    dax_lookup: dict[str, dict[str, Any]],
) -> bool:
    """Permit only verified, unambiguous aggregate shelf substitutions."""
    index = aggregate_index(list({id(record): record for record in dax_lookup.values() if isinstance(record, dict)}.values()))
    return aggregate_shelf_coverage(
        visual.get("source_visual_evidence") or {},
        str(calculation.get("source_calculation_id") or ""),
        index,
    )


def refresh_visual_calculation_evidence(
    visual: dict[str, Any],
    dax_lookup: dict[str, dict[str, Any]],
) -> dict[str, int]:
    """Refresh stale AI visual-plan DAX snapshots using reviewed generation output.

    Only calculation IDs/names actually present in the visual plan are updated.
    In particular, availability is *not* inferred from a review suggestion or
    from the existence of a measure with a similar display name.
    """
    counts = {"matched": 0, "updated": 0, "unmatched": 0}
    context = visual.get("target_context")
    if not isinstance(context, dict):
        return counts
    calculations = context.get("calculations")
    if not isinstance(calculations, list):
        return counts
    for record in calculations:
        if not isinstance(record, dict):
            continue
        current = find_dax_calculation(record, dax_lookup)
        if current is None:
            counts["unmatched"] += 1
            continue
        counts["matched"] += 1
        changed = False
        for key in (
            "translation_status", "validation_status", "dax_expression",
            "artifact_dax_available", "artifact_semantic_review_required",
        ):
            if key in current and record.get(key) != current[key]:
                record[key] = current[key]
                changed = True
        availability = bool(
            current.get("translation_status") == "GENERATED"
            and current.get("dax_expression")
            and current.get("validation_status") in (None, "", "PASS", "PASSED", "VALID")
        )
        if record.get("dax_available") != availability:
            record["dax_available"] = availability
            changed = True
        if changed:
            counts["updated"] += 1
    return counts


def check_calculation_bindings(
    visual: dict[str, Any],
    dax_lookup: dict[
        str,
        dict[str, Any],
    ],
) -> list[str]:
    blockers: list[str] = []

    context = visual.get(
        "target_context",
        {},
    )

    calculations = context.get("calculations") or []
    if not isinstance(calculations, list):
        return ["INVALID_CALCULATION_BINDING_COLLECTION"]

    for calculation in calculations:
        if not isinstance(calculation, dict):
            blockers.append("INVALID_CALCULATION_BINDING_RECORD")
            continue
        if not calculation_explicitly_referenced(visual, calculation):
            continue
        if calculation_is_axis_scaffold(visual, calculation):
            continue
        if aggregate_measure_covers_row_calculation(visual, calculation, dax_lookup):
            continue

        # The visual plan is a snapshot taken before DAX review promotion.
        # Resolve against the authoritative post-review DAX plan when present:
        # otherwise valid downstream visuals can be falsely blocked by stale
        # REVIEW_REQUIRED/dax_available fields even after their DAX was fixed.
        # Never use a snapshot to *override* a current rejected DAX record.
        dax_record = find_dax_calculation(calculation, dax_lookup)
        authoritative = dax_record if dax_record is not None else calculation
        translation_status = authoritative.get("translation_status")
        dax_available = bool(authoritative.get("dax_expression")) if dax_record is not None else calculation.get("dax_available")

        if (
            translation_status
            != "GENERATED"
        ):
            if authoritative.get("artifact_dax_available") is True:
                blockers.append(
                    "CALCULATION_SEMANTIC_REVIEW_REQUIRED:"
                    + str(
                        calculation.get("source_calculation_name")
                        or calculation.get("source_calculation_id")
                        or "UNKNOWN"
                    )
                )
            else:
                blockers.append(
                    "CALCULATION_NOT_MATERIALIZABLE:"
                    + str(
                        calculation.get("source_calculation_name")
                        or calculation.get("source_calculation_id")
                        or "UNKNOWN"
                    )
                )
            continue

        if dax_available is not True:
            blockers.append(
                "CALCULATION_DAX_NOT_AVAILABLE:"
                + str(
                    calculation.get(
                        "source_calculation_name"
                    )
                    or "UNKNOWN"
                )
            )
            continue

        dax_record = (
            find_dax_calculation(
                calculation,
                dax_lookup,
            )
        )

        if not dax_record:
            blockers.append(
                "CALCULATION_DAX_RECORD_MISSING:"
                + str(
                    calculation.get(
                        "source_calculation_name"
                    )
                    or "UNKNOWN"
                )
            )
            continue

        if (
            dax_record.get(
                "translation_status"
            )
            != "GENERATED"
        ):
            blockers.append(
                "DAX_TRANSLATION_NOT_GENERATED:"
                + str(
                    calculation.get(
                        "source_calculation_name"
                    )
                    or "UNKNOWN"
                )
            )

        if not dax_record.get(
            "dax_expression"
        ):
            blockers.append(
                "DAX_EXPRESSION_MISSING:"
                + str(
                    calculation.get(
                        "source_calculation_name"
                    )
                    or "UNKNOWN"
                )
            )

        validation_status = (
            dax_record.get(
                "validation_status"
            )
        )

        if validation_status not in (
            None,
            "",
            "PASS",
            "PASSED",
            "VALID",
        ):
            blockers.append(
                "DAX_VALIDATION_NOT_PASSED:"
                + str(
                    calculation.get(
                        "source_calculation_name"
                    )
                    or "UNKNOWN"
                )
            )

    return blockers


def find_parameter_plan(
    parameter: dict[str, Any],
    lookup: dict[
        str,
        dict[str, Any],
    ],
) -> dict[str, Any] | None:
    source_id = parameter.get(
        "source_parameter_id"
    )

    if (
        source_id
        and str(source_id) in lookup
    ):
        return lookup[str(source_id)]

    source_name = parameter.get(
        "source_parameter_name"
    )

    if source_name:
        return lookup.get(
            normalize_name(
                source_name
            )
        )

    return None


def check_parameter_bindings(
    visual: dict[str, Any],
    parameter_lookup: dict[
        str,
        dict[str, Any],
    ],
) -> list[str]:
    blockers: list[str] = []

    context = visual.get(
        "target_context",
        {},
    )

    parameters = (
        context.get(
            "parameters"
        )
        or []
    )

    for parameter in parameters:
        if (
            parameter.get(
                "target_binding_status"
            )
            != "PLANNED"
        ):
            blockers.append(
                "PARAMETER_BINDING_NOT_PLANNED:"
                + str(
                    parameter.get(
                        "source_parameter_name"
                    )
                    or "UNKNOWN"
                )
            )
            continue

        model_parameter = (
            find_parameter_plan(
                parameter,
                parameter_lookup,
            )
        )

        if not model_parameter:
            blockers.append(
                "PARAMETER_MODEL_PLAN_MISSING:"
                + str(
                    parameter.get(
                        "source_parameter_name"
                    )
                    or "UNKNOWN"
                )
            )
            continue

        if (
            model_parameter.get(
                "target_binding_status"
            )
            != "PLANNED"
        ):
            blockers.append(
                "PARAMETER_TARGET_NOT_PLANNED:"
                + str(
                    parameter.get(
                        "source_parameter_name"
                    )
                    or "UNKNOWN"
                )
            )

        # A parameter's interaction UX can remain a developer-review item
        # without preventing every dependent visual from rendering.  Once the
        # disconnected parameter table/column is planned, its allowed/default
        # values are preserved, and dependent DAX uses the planned binding,
        # the visual has an executable parameter value (SELECTEDVALUE fallback
        # covers the no-slicer/default state).  Only missing target plumbing is
        # a visual materialization blocker; behavior-review flags remain in the
        # model/documentation plan as non-blocking review evidence.
        behavior_status = model_parameter.get("behavior_review_status")
        if behavior_status not in (None, "", "PLANNED", "REVIEW_REQUIRED"):
            blockers.append(
                "PARAMETER_BEHAVIOR_NOT_MATERIALIZABLE:"
                + str(parameter.get("source_parameter_name") or "UNKNOWN")
            )

    return blockers


def check_unresolved_references(
    visual: dict[str, Any],
) -> list[str]:
    unresolved = (
        visual.get(
            "target_context",
            {},
        )
        .get(
            "unresolved_references"
        )
        or []
    )

    if not unresolved:
        return []

    return [
        "UNRESOLVED_TARGET_REFERENCES:"
        + str(len(unresolved))
    ]


def is_tableau_action_filter(source_filter: dict[str, Any]) -> bool:
    """Identify Tableau dashboard action filters.

    These are interaction semantics rather than static visual filters. Power BI
    visuals cross-filter/highlight one another by default, so they should not
    block artifact materialization merely because there is no literal filter
    value to translate. They remain reviewable interaction behavior.
    """

    if source_filter.get("action_filter"):
        return True
    if any(
        isinstance(item, dict) and item.get("action_filter")
        for item in source_filter.get("group_filters", []) or []
    ):
        return True

    source_column = str(source_filter.get("source_column") or "")
    if ".[Action (" in source_column or "[Action (" in source_column:
        return True
    binding = source_filter.get("binding") or {}
    return str(binding.get("field_name") or "").startswith("Action (")


def check_filters(
    visual: dict[str, Any],
) -> list[str]:
    evidence = visual.get("source_visual_evidence", {})
    filters = evidence.get("filters") or []
    if not filters:
        return []

    blockers: list[str] = []

    for source_filter in filters:
        filter_key = source_filter.get("filter_key", "UNKNOWN")

        if is_tableau_action_filter(source_filter):
            # Dashboard action filters are implemented by Power BI visual
            # interactions/cross-filtering, not by a persisted basic filter.
            continue
        binding = source_filter.get("binding") or {}
        if str(binding.get("special_field") or "").casefold() == "measure names":
            # Measure Names selects which measures are displayed; it is not a
            # persisted Power BI filter. The artifact builder expands the
            # member bindings into explicit card/table values.
            continue
        filter_class = source_filter.get("filter_class")
        strategy = source_filter.get("target_strategy")
        status = source_filter.get("migration_status")
        binding_kind = binding.get("binding_kind")

        # Simple calculation filters can be emitted as measure-based Advanced
        # filters when review DAX is available.  They remain a semantic review
        # gate rather than being misreported as completely unavailable.
        if binding_kind == "CALCULATION" and binding.get("artifact_dax_available"):
            members = source_filter.get("members") or []
            functions = {
                str(value).strip().lower()
                for value in source_filter.get("group_functions", []) or []
                if value
            }
            if (
                filter_class == "categorical"
                and len(members) == 1
                and functions.issubset({"member", "union"})
            ):
                blockers.append(
                    f"FILTER_SEMANTIC_REVIEW_REQUIRED:{filter_key}"
                )
                continue

        if status != "PLANNED":
            blockers.append(f"FILTER_NOT_PLANNED:{filter_key}")
            continue

        if binding_kind != "FIELD":
            blockers.append(
                f"FILTER_BINDING_KIND_NOT_SUPPORTED:{filter_key}"
            )
            continue

        if binding.get("binding_status") != "PLANNED":
            blockers.append(f"FILTER_BINDING_NOT_PLANNED:{filter_key}")
            continue

        if not binding.get("target_table") or not binding.get("target_column"):
            blockers.append(f"FILTER_TARGET_BINDING_MISSING:{filter_key}")
            continue

        if filter_class == "categorical":
            functions = {
                str(value).strip().lower()
                for value in source_filter.get("group_functions", []) or []
                if value
            }
            if strategy != "POWER_BI_BASIC_FILTER":
                blockers.append(
                    f"FILTER_STRATEGY_NOT_SUPPORTED:{filter_key}"
                )
                continue
            if not source_filter.get("members"):
                # ``level-members`` with no explicit members means Tableau's
                # current selection is All. It is filter-card/control metadata,
                # not an active persisted restriction, so there is nothing to
                # materialize as a Power BI visual filter.
                # Tableau XML can wrap an unrestricted level-members
                # selection in structural `order`/`end` group nodes. These
                # nodes do not select any concrete members. Accept this only
                # when an actual level-members node is present, and no group
                # filter carries a member, action or other selection payload.
                structural = {"level-members", "order", "end"}
                groups = source_filter.get("group_filters") or []
                if (
                    "level-members" in functions
                    and functions.issubset(structural)
                    and isinstance(groups, list)
                    and all(
                        isinstance(group, dict)
                        and str(group.get("function") or "").strip().lower() in structural
                        and not group.get("member")
                        and not group.get("action_filter")
                        for group in groups
                    )
                ):
                    continue
                blockers.append(f"FILTER_MEMBERS_MISSING:{filter_key}")
                continue
            if not functions.issubset({"member", "union"}):
                blockers.append(
                    f"FILTER_FUNCTION_NOT_SUPPORTED:{filter_key}"
                )
            continue

        if filter_class == "quantitative":
            if strategy != "POWER_BI_ADVANCED_FILTER":
                blockers.append(
                    f"FILTER_STRATEGY_NOT_SUPPORTED:{filter_key}"
                )
                continue
            if source_filter.get("included_values") != "in-range":
                blockers.append(
                    f"FILTER_RANGE_MODE_NOT_SUPPORTED:{filter_key}"
                )
                continue
            if (
                source_filter.get("minimum") is None
                or source_filter.get("maximum") is None
            ):
                blockers.append(
                    f"FILTER_RANGE_BOUND_MISSING:{filter_key}"
                )
                continue
            aggregation = (binding.get("aggregation_token") or "").lower()
            if aggregation not in {"", "avg"}:
                blockers.append(
                    f"FILTER_AGGREGATION_NOT_SUPPORTED:{filter_key}:{aggregation}"
                )
            continue

        blockers.append(f"FILTER_CLASS_NOT_SUPPORTED:{filter_key}")

    return blockers



def binding_counts(visual: dict[str, Any]) -> dict[str, int]:
    """Count only well-formed bindings; malformed data never earns promotion."""
    context = visual.get("target_context") or {}
    if not isinstance(context, dict):
        return {"fields": 0, "calculations": 0, "parameters": 0}
    return {
        key: sum(isinstance(item, dict) for item in (context.get(key) or []))
        if isinstance(context.get(key), list) else 0
        for key in ("fields", "calculations", "parameters")
    }


def role_counts(visual: dict[str, Any]) -> dict[str, int]:
    context = visual.get("target_context") or {}
    if not isinstance(context, dict):
        return {"dimensions": 0, "measures": 0}
    items = []
    for key in ("fields", "calculations"):
        collection = context.get(key) or []
        if isinstance(collection, list):
            items.extend(item for item in collection if isinstance(item, dict))
    dimensions = 0
    measures = 0
    for item in items:
        role = normalize_name(item.get("source_role"))
        datatype = normalize_name(item.get("source_datatype"))
        if role in {"dimension", "discrete"}:
            dimensions += 1
        elif role in {"measure", "continuous"}:
            measures += 1
        elif datatype in {"integer", "real", "number", "decimal", "float", "double"}:
            measures += 1
        if not role and datatype in {"string", "date", "datetime", "date time", "boolean", "bool"}:
            dimensions += 1
    return {"dimensions": dimensions, "measures": measures}


def check_layered_marks(visual: dict[str, Any]) -> list[str]:
    """Require a representation for each *explicit* Tableau marks layer.

    Mixed mark classes cannot be faithfully represented by an ordinary native
    line, bar, or area chart merely because they share axes. A supported combo
    requires separately bound value series; arbitrary multi-layer combinations
    remain a developer review, not a silently simplified conversion.
    """
    evidence = visual.get("source_visual_evidence") or {}
    if not isinstance(evidence, dict):
        return []
    marks = {
        str(item).strip().casefold()
        for item in evidence.get("mark_classes") or []
        if str(item).strip() and str(item).strip().casefold() != "automatic"
    }
    if len(marks) < 2:
        return []
    target = str(visual.get("target_visual_type") or "").upper()
    if marks == {"bar", "line"} and target == "LINE_AND_CLUSTERED_COLUMN_CHART":
        return [] if role_counts(visual)["measures"] >= 2 else [
            "COMBO_CHART_REQUIRES_TWO_MEASURES"
        ]
    return ["MIXED_MARK_LAYERS_REQUIRE_EXPLICIT_RECONSTRUCTION"]


def check_visual_shape(
    visual: dict[str, Any],
) -> list[str]:
    blockers: list[str] = []

    visual_type = visual.get(
        "target_visual_type"
    )

    if (
        visual_type
        not in SUPPORTED_VISUAL_TYPES
    ):
        blockers.append(
            "TARGET_VISUAL_TYPE_NOT_SUPPORTED:"
            + str(visual_type)
        )

        return blockers

    counts = binding_counts(
        visual
    )

    total_bindings = (
        counts["fields"]
        + counts["calculations"]
    )

    evidence = visual.get(
        "source_visual_evidence",
        {},
    )

    rows = evidence.get(
        "rows"
    )

    columns = evidence.get(
        "columns"
    )

    if visual_type in {
        "TABLE",
        "MATRIX",
    }:
        if total_bindings < 1:
            blockers.append(
                "TABULAR_VISUAL_HAS_NO_BINDINGS"
            )

        return blockers

    if visual_type in {"MULTI_ROW_CARD", "KPI"}:
        measure_names = any(
            str(((item or {}).get("binding") or {}).get("special_field") or "").casefold()
            == "measure names"
            for item in evidence.get("filters", []) or []
            if isinstance(item, dict)
        )
        mark_values = any(
            str((item or {}).get("channel") or "").upper()
            in {"TEXT", "LABEL", "SIZE", "ANGLE"}
            for item in evidence.get("mark_encodings", []) or []
            if isinstance(item, dict)
        )
        if total_bindings < 1 and not measure_names and not mark_values:
            blockers.append("CARD_HAS_NO_VALUE_EVIDENCE")
        return blockers

    mark_encodings = [
        item for item in evidence.get("mark_encodings", []) or []
        if isinstance(item, dict)
    ]
    has_mark_axis_evidence = any(
        str(item.get("channel") or "").upper()
        in {"COLOR", "DETAIL", "TEXT", "LABEL", "SIZE", "ANGLE"}
        for item in mark_encodings
    )

    if (
        is_empty(rows)
        and is_empty(columns)
        and not has_mark_axis_evidence
    ):
        blockers.append(
            "CHART_HAS_NO_AXIS_EVIDENCE"
        )

    if total_bindings < 2:
        blockers.append(
            "CHART_HAS_INSUFFICIENT_BINDINGS"
        )

    roles = role_counts(
        visual
    )

    # A true X/Y scatter plot is composed of two quantitative axes. It need
    # not have a dimension/legend: Power BI can draw an aggregate point from
    # two measures. Do not waive the dimension gate for other chart families,
    # or for a scatter without both explicit quantitative Tableau axes.
    if visual_type == "SCATTER_CHART":
        x_axis = evidence.get("column_axis") or {}
        y_axis = evidence.get("row_axis") or {}
        if not (_quantitative_axis(x_axis) and _quantitative_axis(y_axis)
                and roles["measures"] >= 2):
            blockers.append("SCATTER_TWO_QUANTITATIVE_AXES_NOT_CONFIRMED")
    else:
        if roles["dimensions"] < 1:
            blockers.append("CHART_DIMENSION_NOT_CONFIRMED")

        if roles["measures"] < 1:
            blockers.append("CHART_MEASURE_NOT_CONFIRMED")

    return blockers


def check_existing_review_reasons(
    visual: dict[str, Any],
) -> list[str]:
    blockers: list[str] = []

    reasons = (
        visual.get(
            "review_reasons",
            [],
        )
        or []
    )

    for reason in reasons:
        code = reason_code(reason)
        # The agent records legacy visual families that PBIR cannot write.
        # Once deterministic mark/value evidence has normalized that family
        # to a supported target, this earlier type-only reason is superseded.
        if code.startswith("TARGET_VISUAL_TYPE_NOT_WRITABLE") and (
            visual.get("target_visual_type") in SUPPORTED_VISUAL_TYPES
        ):
            continue
        if code in REVALIDATED_REVIEW_REASON_CODES:
            # Current canonical evidence is checked by the dedicated binding,
            # filter, unresolved-reference and visual-shape checks below.
            continue

        classification = (
            classify_existing_reason(
                reason
            )
        )

        if classification == "HARD":
            blockers.append(
                "EXISTING_HARD_REVIEW_REASON:"
                + reason_code(reason)
            )

        elif (
            classification
            == "UNKNOWN"
        ):
            blockers.append(
                "UNCLASSIFIED_REVIEW_REASON:"
                + reason_code(reason)
            )

    return blockers


def _quantitative_axis(axis: Any) -> bool:
    """Only authored, quantitatively typed Tableau axes prove an X/Y measure."""
    if not isinstance(axis, dict):
        return False
    if str(axis.get("binding_kind") or "").upper() not in {"FIELD", "CALCULATION"}:
        return False
    role = str(axis.get("source_role") or "").strip().casefold()
    datatype = str(axis.get("source_datatype") or axis.get("datatype") or "").strip().casefold()
    return role in {"measure", "continuous"} or (
        not role and datatype in {"integer", "real", "number", "decimal", "float", "double"}
    )


def explicit_combo_binding_evidence(visual: dict[str, Any]) -> bool:
    """Require authored category and two distinct quantitative shelf values.

    Context dependencies are deliberately excluded: they are not proof that
    Tableau plotted those fields on separate marks layers.
    """
    evidence = visual.get("source_visual_evidence") or {}
    if not isinstance(evidence, dict):
        return False
    marks = {
        str(m).strip().casefold() for m in evidence.get("mark_classes") or []
        if str(m).strip() and str(m).strip().casefold() != "automatic"
    }
    if marks != {"bar", "line"}:
        return False
    components = []
    for key in ("row_axis_components", "column_axis_components"):
        group = evidence.get(key) or []
        if isinstance(group, list):
            components.extend(x for x in group if isinstance(x, dict))
    # Measure Values is a Tableau placeholder; the filtered membership is
    # the only reliable source for the series plotted by that placeholder.
    tokens = str(evidence.get("rows") or "") + " " + str(evidence.get("columns") or "")
    has_measure_values = "measure values" in tokens.casefold() or "multiple values" in tokens.casefold()
    if has_measure_values:
        measure_components = evidence.get("measure_names_member_bindings") or []
        if not isinstance(measure_components, list):
            return False
    else:
        measure_components = components
    measures = {
        str(x.get("source_field_id") or x.get("raw_expression") or "").strip().casefold()
        for x in measure_components if isinstance(x, dict) and _quantitative_axis(x)
        and str(x.get("binding_status") or "").upper() not in {"UNRESOLVED", "REVIEW_REQUIRED"}
    }
    measures.discard("")
    categories = [
        x for x in components
        if str(x.get("binding_kind") or "").upper() == "FIELD"
        and str(x.get("source_role") or "").casefold() in {"dimension", "discrete"}
        and str(x.get("binding_status") or "").upper() not in {"UNRESOLVED", "REVIEW_REQUIRED"}
    ]
    return len(measures) == 2 and bool(categories)


def infer_supported_visual_type(visual: dict[str, Any]) -> str | None:
    """Recover an obvious native Power BI chart type from Tableau marks.

    This is deliberately conservative and only handles mark classes whose
    native chart family is unambiguous.  Custom Shape/Gantt/table-calculation
    constructions remain review-required rather than being guessed.
    """
    current = str(visual.get("target_visual_type") or "").upper()
    # A single native line/bar chart drops an authored layer. Upgrade only
    # with sufficient shelf evidence; otherwise the layered-marks gate holds.
    if current in {"LINE_CHART", "CLUSTERED_BAR_CHART", "CLUSTERED_COLUMN_CHART", ""} and explicit_combo_binding_evidence(visual):
        return "LINE_AND_CLUSTERED_COLUMN_CHART"
    if current in SUPPORTED_VISUAL_TYPES:
        return current

    evidence = visual.get("source_visual_evidence") or {}
    marks = {
        str(item or "").strip().casefold()
        for item in evidence.get("mark_classes", []) or []
        if str(item or "").strip()
    }
    roles = role_counts(visual)
    # The planning agent may emit CARD, while the PBIR writer supports
    # MULTI_ROW_CARD. Normalize only a proven measure-only card; a textual
    # legend, a card without a value binding, or a mixed-dimension worksheet
    # must remain review-gated rather than becoming an empty Power BI card.
    if current == "CARD":
        context = visual.get("target_context") or {}
        calcs = context.get("calculations") or []
        fields = context.get("fields") or []
        value_items = [item for item in (calcs + fields)
                       if isinstance(item, dict)
                       and str(item.get("source_role") or "").casefold() in {"measure", "continuous"}]
        if (len(value_items) == 1 and roles["dimensions"] == 0
                and len(fields) + len(calcs) == 1):
            return "MULTI_ROW_CARD"
        return None
    # Tableau Text marks with exactly one quantitative value and no
    # categorical grouping can be represented as a native single-value card.
    # Require an actual Text/Label encoding: a worksheet name or the mere
    # presence of a measure must not manufacture a card.
    if marks == {"text"} and roles["measures"] == 1 and roles["dimensions"] == 0:
        encodings = evidence.get("mark_encodings") or []
        has_text_value = any(
            isinstance(item, dict)
            and str(item.get("channel") or "").upper() in {"TEXT", "LABEL"}
            for item in encodings
        )
        if has_text_value:
            return "MULTI_ROW_CARD"

    # Tableau Circle marks on two explicitly quantitative shelves are a
    # scatter, even if there is no categorical Detail/Color field. Do not
    # infer scatter from a single quantitative axis or Circle marks alone.
    row_axis = evidence.get("row_axis") or {}
    col_axis = evidence.get("column_axis") or {}
    if (marks == {"circle"} and _quantitative_axis(row_axis)
            and _quantitative_axis(col_axis) and roles["measures"] >= 2):
        return "SCATTER_CHART"

    if roles["dimensions"] < 1 or roles["measures"] < 1:
        return None

    # A native Tableau Pie mark requires a categorical slice encoding and a
    # quantitative angular/size encoding. Names or the mere existence of a
    # dimension and measure must never trigger a chart conversion.
    if marks == {"pie"}:
        encodings = [e for e in evidence.get("mark_encodings", []) or [] if isinstance(e, dict)]
        channels = {str(e.get("channel") or "").upper() for e in encodings}
        if "COLOR" in channels and ("ANGLE" in channels or "SIZE" in channels):
            return "PIE_CHART"

    if marks and marks.issubset({"bar", "automatic"}) and "bar" in marks:
        row_axis = evidence.get("row_axis") or {}
        col_axis = evidence.get("column_axis") or {}
        row_is_dimension = (
            str(row_axis.get("binding_kind") or "").upper() == "FIELD"
            and str(row_axis.get("source_role") or "").casefold() == "dimension"
        )
        col_is_dimension = (
            str(col_axis.get("binding_kind") or "").upper() == "FIELD"
            and str(col_axis.get("source_role") or "").casefold() == "dimension"
        )
        if row_is_dimension and not col_is_dimension:
            return "CLUSTERED_BAR_CHART"
        if col_is_dimension and not row_is_dimension:
            return "CLUSTERED_COLUMN_CHART"
        # Tableau's horizontal bar convention places the categorical field on
        # Rows. If compound shelf parsing obscures the opposite axis, Rows is
        # still strong orientation evidence.
        if str(evidence.get("rows") or "").strip():
            return "CLUSTERED_BAR_CHART"

    if marks and marks.issubset({"area", "automatic"}) and "area" in marks:
        # An Area mark is explicitly authored; the later shape/binding gate
        # still requires a genuine categorical axis and quantitative value.
        return "AREA_CHART"

    if marks and marks.issubset({"line", "circle", "automatic"}) and "line" in marks:
        return "LINE_CHART"

    # Automatic marks alone are not a chart decision. However, an explicit
    # time axis and a quantitative measure establish a trend without asking
    # AI to guess a target type. Do not infer from a bare date column name.
    if not marks or marks.issubset({"automatic"}):
        axes = [evidence.get("row_axis") or {}, evidence.get("column_axis") or {}]
        time_axis = any(
            isinstance(axis, dict)
            and str(axis.get("binding_kind") or "").upper() == "FIELD"
            and str(axis.get("source_role") or "").casefold() == "dimension"
            and str(axis.get("source_datatype") or axis.get("datatype") or "").casefold()
            in {"date", "datetime", "timestamp"}
            for axis in axes
        )
        if time_axis and roles["dimensions"] >= 1 and roles["measures"] >= 1:
            return "LINE_CHART"

    return None


def apply_inferred_visual_type(visual: dict[str, Any]) -> str | None:
    inferred = infer_supported_visual_type(visual)
    if not inferred:
        return None
    current = str(visual.get("target_visual_type") or "").upper()
    if current in SUPPORTED_VISUAL_TYPES and inferred == current:
        return current
    visual["target_visual_type"] = inferred
    note = (
        "Target visual type recovered deterministically from Tableau mark "
        f"class/orientation evidence as {inferred}."
    )
    notes = visual.setdefault("review_notes", [])
    if isinstance(notes, list) and note not in notes:
        notes.append(note)
    return inferred



def visual_is_constant_coordinate_scaffold(visual: dict[str, Any]) -> bool:
    """Return True for a worksheet made only from two constant coordinate axes."""
    evidence = visual.get("source_visual_evidence") or {}
    if evidence.get("mark_encodings") or evidence.get("filters"):
        return False

    calculations = visual.get("target_context", {}).get("calculations") or []
    by_id: dict[str, dict[str, Any]] = {}
    for calculation in calculations:
        source_id = str(calculation.get("source_calculation_id") or "")
        if source_id:
            by_id[source_id] = calculation
            if source_id.startswith("[") and source_id.endswith("]"):
                by_id[source_id[1:-1]] = calculation

    axis_calculations: list[dict[str, Any]] = []
    for key in ("row_axis", "column_axis"):
        axis = evidence.get(key) or {}
        if str(axis.get("binding_kind") or "").upper() != "CALCULATION":
            return False
        source_id = str(
            axis.get("source_calculation_id")
            or axis.get("source_field_id")
            or ""
        )
        source_token = source_id[1:-1] if source_id.startswith("[") and source_id.endswith("]") else source_id
        calculation = by_id.get(source_id) or by_id.get(source_token)
        if not calculation:
            return False
        formula = " ".join(str(calculation.get("source_formula") or "").split())
        if not (
            re.fullmatch(r"[-+]?\d+(?:\.\d+)?", formula)
            or re.fullmatch(
                r"(?:MIN|MAX)\s*\(\s*[-+]?\d+(?:\.\d+)?\s*\)",
                formula,
                flags=re.IGNORECASE,
            )
        ):
            return False
        axis_calculations.append(calculation)

    return len(axis_calculations) == 2


def full_page_scaffold_names(workbook: dict[str, Any]) -> set[str]:
    """Find constant-coordinate worksheets that cover essentially a dashboard."""
    result: set[str] = set()
    visuals = {
        normalize_name(v.get("source_worksheet_name")): v
        for v in workbook.get("visuals", [])
        if isinstance(v, dict) and v.get("source_worksheet_name")
    }
    for dashboard in workbook.get("dashboards", []) or []:
        source_layout = (dashboard or {}).get("source_layout") or {}
        placements = [
            p for p in source_layout.get("worksheet_placements", []) or []
            if isinstance(p, dict)
        ]
        if not placements:
            continue
        max_x = max(float(p.get("x") or 0) + float(p.get("width") or 0) for p in placements)
        max_y = max(float(p.get("y") or 0) + float(p.get("height") or 0) for p in placements)
        if max_x <= 0 or max_y <= 0:
            continue
        for placement in placements:
            name = normalize_name(placement.get("source_worksheet_name"))
            visual = visuals.get(name)
            if not visual or not visual_is_constant_coordinate_scaffold(visual):
                continue
            x = float(placement.get("x") or 0)
            y = float(placement.get("y") or 0)
            width = float(placement.get("width") or 0)
            height = float(placement.get("height") or 0)
            if (
                x <= max_x * 0.05
                and y <= max_y * 0.05
                and width >= max_x * 0.90
                and height >= max_y * 0.90
            ):
                result.add(name)
    return result


def check_index_ranking_context(visual: dict[str, Any], dax_lookup: dict[str, dict[str, Any]]) -> list[str]:
    """Keep Tableau INDEX ordering gated, including indirect DAX dependencies.

    Tableau INDEX is assigned after partitioning, addressing, sort and filter
    evaluation. A generated measure for a parent calculation is not proof that
    these view semantics were preserved. Walk the original dependency graph to
    catch INDEX embedded in aliases and Top-N filtering calculations.
    """
    evidence = visual.get("source_visual_evidence") or {}
    context = visual.get("target_context") or {}
    roots: list[dict[str, Any]] = []
    for entry in context.get("calculations") or []:
        if isinstance(entry, dict):
            roots.append(entry)
    for source_filter in evidence.get("filters") or []:
        if not isinstance(source_filter, dict):
            continue
        binding = source_filter.get("binding") or {}
        if isinstance(binding, dict) and str(binding.get("binding_kind") or "").upper() == "CALCULATION":
            roots.append(binding)
        roots.append(source_filter)
    # Calculations on axes/marks/sorts may not occur in the AI's broad context.
    for key in ("row_axis", "column_axis"):
        binding = evidence.get(key) or {}
        if isinstance(binding, dict) and str(binding.get("binding_kind") or "").upper() == "CALCULATION":
            roots.append(binding)
    for key in ("row_axis_components", "column_axis_components"):
        for binding in evidence.get(key) or []:
            if isinstance(binding, dict) and str(binding.get("binding_kind") or "").upper() == "CALCULATION":
                roots.append(binding)
    for sort in evidence.get("computed_sorts") or []:
        if isinstance(sort, dict):
            for key in ("column_binding", "using_binding"):
                binding = sort.get(key) or {}
                if isinstance(binding, dict) and str(binding.get("binding_kind") or "").upper() == "CALCULATION":
                    roots.append(binding)

    visited: set[int] = set()
    pending = roots[:]
    while pending:
        candidate = pending.pop()
        record = find_dax_calculation(candidate, dax_lookup) or candidate
        if not isinstance(record, dict) or id(record) in visited:
            continue
        visited.add(id(record))
        if any(re.search(r"\bINDEX\s*\(", str(record.get(key) or ""), re.I)
               for key in ("source_formula", "formula", "expression")):
            return ["TABLEAU_INDEX_PARTITION_ADDRESS_SORT_NOT_PROVEN"]
        for dep in record.get("dependencies") or []:
            if isinstance(dep, dict):
                pending.append(dep)
            elif isinstance(dep, str):
                pending.append({"source_calculation_id": dep})
    return []


def check_temporal_axis_grain(visual: dict[str, Any]) -> list[str]:
    """Require explicit week-bucket evidence, not merely a renamed date column.

    Tableau weekly shelves cannot be represented by raw date values. A mapped
    field called "Order Week" is not evidence of date truncation. The recognized
    ``__TableauWeek`` helper is materialized by the artifact generator; that
    helper is an ISO-Monday diagnostic pending Tableau week-start verification.
    """
    evidence = visual.get("source_visual_evidence") or {}
    if not isinstance(evidence, dict):
        return []
    blockers: list[str] = []
    for shelf in ("row", "column"):
        axis = evidence.get(f"{shelf}_axis") or {}
        components = evidence.get(f"{shelf}_axis_components") or []
        if not isinstance(components, list):
            components = []
        candidates = ([axis] if isinstance(axis, dict) else []) + components
        for component in candidates:
            if not isinstance(component, dict):
                continue
            token = str(component.get("aggregation_token") or "").casefold()
            datatype = str(component.get("source_datatype") or "").casefold()
            if token not in {"wk", "week"} or datatype not in {"date", "datetime", "date time", "date-time", "timestamp"}:
                continue
            if str(component.get("binding_kind") or "").upper() != "FIELD":
                continue
            target_name = str(component.get("target_column") or "").strip().casefold()
            generated_helper = target_name.endswith("__tableauweek")
            if not generated_helper:
                blockers.append("TABLEAU_WEEK_GRAIN_NOT_MATERIALIZED:" + str(component.get("field_name") or component.get("source_field_id") or "unknown"))
    return list(dict.fromkeys(blockers))


def resolve_visual(
    visual: dict[str, Any],
    dax_lookup: dict[
        str,
        dict[str, Any],
    ],
    parameter_lookup: dict[
        str,
        dict[str, Any],
    ],
    full_page_coordinate_scaffold: bool = False,
) -> dict[str, Any]:
    blockers: list[str] = []

    if (full_page_coordinate_scaffold
        and visual_is_constant_coordinate_scaffold(visual)
        and not check_existing_review_reasons(visual)
        and not check_unresolved_references(visual)):
        notes = visual.setdefault("review_notes", [])
        note = (
            "Worksheet is a full-dashboard constant-coordinate Tableau layout "
            "scaffold; artifact generation handles it as background/layout evidence."
        )
        if isinstance(notes, list) and note not in notes:
            notes.append(note)
        return {
            "source_worksheet_name": visual.get("source_worksheet_name"),
            "target_visual_type": visual.get("target_visual_type"),
            "original_status": visual.get("status"),
            "ai_status": visual.get("ai_status"),
            "resolution_status": "PROMOTED_TO_PLANNED",
            "blockers": [],
            "resolution_kind": "FULL_PAGE_COORDINATE_SCAFFOLD",
        }

    # Normalize native PBIR type spellings before running shape and safety gates.
    # This never guesses a chart family and preserves unknown values for review.
    original_type = visual.get("target_visual_type")
    canonical_type = canonical_visual_type(original_type)
    if canonical_type and original_type != canonical_type:
        visual["target_visual_type"] = canonical_type
    apply_inferred_visual_type(visual)

    blockers.extend(
        check_existing_review_reasons(
            visual
        )
    )

    blockers.extend(
        check_unresolved_references(
            visual
        )
    )

    blockers.extend(
        check_field_bindings(
            visual
        )
    )

    blockers.extend(
        check_calculation_bindings(
            visual,
            dax_lookup,
        )
    )

    blockers.extend(
        check_parameter_bindings(
            visual,
            parameter_lookup,
        )
    )

    blockers.extend(
        check_filters(
            visual
        )
    )

    blockers.extend(check_layered_marks(visual))

    blockers.extend(check_temporal_axis_grain(visual))

    blockers.extend(check_index_ranking_context(visual, dax_lookup))

    blockers.extend(
        check_visual_shape(
            visual
        )
    )

    blockers = list(
        dict.fromkeys(
            blockers
        )
    )

    return {
        "source_worksheet_name": (
            visual.get(
                "source_worksheet_name"
            )
        ),
        "target_visual_type": (
            visual.get(
                "target_visual_type"
            )
        ),
        "original_status": (
            visual.get(
                "status"
            )
        ),
        "ai_status": visual.get(
            "ai_status"
        ),
        "resolution_status": (
            "PROMOTED_TO_PLANNED"
            if not blockers
            else "REVIEW_REQUIRED"
        ),
        "blockers": blockers,
    }


def apply_resolution(
    visual: dict[str, Any],
    resolution: dict[str, Any],
) -> bool:
    if (
        resolution[
            "resolution_status"
        ]
        != "PROMOTED_TO_PLANNED"
    ):
        visual[
            "review_resolution"
        ] = {
            "status": (
                "REVIEW_REQUIRED"
            ),
            "blockers": (
                resolution[
                    "blockers"
                ]
            ),
            "method": (
                "DETERMINISTIC_EVIDENCE_REVIEW"
            ),
        }

        return False

    original_reasons = (
        copy.deepcopy(
            visual.get(
                "review_reasons",
                [],
            )
        )
    )

    visual["status"] = (
        "PLANNED"
    )

    visual[
        "review_resolution"
    ] = {
        "status": (
            "PROMOTED_TO_PLANNED"
        ),
        "method": (
            "DETERMINISTIC_EVIDENCE_REVIEW"
        ),
        "original_review_reasons": (
            original_reasons
        ),
        "blockers": [],
    }

    visual[
        "review_reasons"
    ] = []

    existing_notes = (
        visual.get(
            "review_notes"
        )
    )

    note = (
        "Automatically promoted after deterministic "
        "review confirmed supported visual type, "
        "resolved target bindings, generated DAX where "
        "required, resolved parameter bindings, and "
        "supported PBIR filter semantics."
    )

    if isinstance(
        existing_notes,
        list,
    ):
        if note not in existing_notes:
            existing_notes.append(
                note
            )

    elif existing_notes:
        visual[
            "review_notes"
        ] = [
            existing_notes,
            note,
        ]

    else:
        visual[
            "review_notes"
        ] = [note]

    return True


def visual_status_lookup(
    workbook: dict[str, Any],
) -> dict[str, str]:
    lookup: dict[
        str,
        str,
    ] = {}

    for visual in workbook.get(
        "visuals",
        [],
    ):
        name = visual.get(
            "source_worksheet_name"
        )

        if name:
            lookup[
                normalize_name(name)
            ] = visual.get(
                "status",
                "REVIEW_REQUIRED",
            )

    return lookup


def reconcile_dashboard_visuals(
    workbook: dict[str, Any],
) -> None:
    statuses = (
        visual_status_lookup(
            workbook
        )
    )

    for dashboard in workbook.get(
        "dashboards",
        [],
    ):
        for entry in dashboard.get(
            "visuals",
            [],
        ):
            if not isinstance(
                entry,
                dict,
            ):
                continue

            worksheet_name = (
                entry.get(
                    "source_worksheet_name"
                )
                or entry.get(
                    "worksheet_name"
                )
                or entry.get(
                    "name"
                )
            )

            if not worksheet_name:
                continue

            status = statuses.get(
                normalize_name(
                    worksheet_name
                )
            )

            if status:
                entry[
                    "status"
                ] = status


def update_summary_dict(
    summary: dict[str, Any],
    workbook: dict[str, Any],
) -> None:
    visuals = workbook.get(
        "visuals",
        [],
    )

    dashboards = workbook.get(
        "dashboards",
        [],
    )

    counts = Counter(
        visual.get("status")
        for visual in visuals
    )

    values = {
        "worksheet_count": (
            len(visuals)
        ),
        "planned_visual_count": (
            counts.get(
                "PLANNED",
                0,
            )
        ),
        "review_required_visual_count": (
            counts.get(
                "REVIEW_REQUIRED",
                0,
            )
        ),
        "unsupported_visual_count": (
            counts.get(
                "UNSUPPORTED",
                0,
            )
        ),
        "dashboard_count": (
            len(dashboards)
        ),
        "dashboard_review_required_count": (
            sum(
                1
                for dashboard
                in dashboards
                if dashboard.get(
                    "status"
                )
                == "REVIEW_REQUIRED"
            )
        ),
    }

    for key, value in values.items():
        if key in summary:
            summary[key] = value


def update_summaries(
    visual_plan: dict[str, Any],
) -> None:
    workbooks = (
        visual_plan.get(
            "workbooks",
            [],
        )
    )

    for workbook in workbooks:
        summary = workbook.get(
            "summary"
        )

        if isinstance(
            summary,
            dict,
        ):
            update_summary_dict(
                summary,
                workbook,
            )

    root_summary = (
        visual_plan.get(
            "summary"
        )
    )

    if (
        isinstance(
            root_summary,
            dict,
        )
        and len(workbooks) == 1
    ):
        update_summary_dict(
            root_summary,
            workbooks[0],
        )


def resolve_visual_reviews(
    workbook_root: str | Path,
) -> dict[str, Any]:
    root = Path(
        workbook_root
    ).resolve()

    visual_plan_path = (
        root
        / "planning"
        / "visual_plan.json"
    )

    model_plan_path = (
        root
        / "planning"
        / "model_plan.json"
    )

    dax_plan_path = (
        root
        / "generation"
        / "dax_plan.json"
    )

    if not visual_plan_path.exists():
        raise FileNotFoundError(
            f"Visual plan not found: "
            f"{visual_plan_path}"
        )

    if not model_plan_path.exists():
        raise FileNotFoundError(
            f"Model plan not found: "
            f"{model_plan_path}"
        )

    if not dax_plan_path.exists():
        raise FileNotFoundError(
            f"DAX plan not found: "
            f"{dax_plan_path}"
        )

    visual_plan = load_json(
        visual_plan_path
    )

    model_plan = load_json(
        model_plan_path
    )

    dax_plan = load_json(
        dax_plan_path
    )

    backup_path = (
        visual_plan_path.parent
        / "visual_plan.pre_review_resolution.json"
    )

    if not backup_path.exists():
        shutil.copy2(
            visual_plan_path,
            backup_path,
        )

    resolution_report: dict[
        str,
        Any,
    ] = {
        "resolution_type": (
            "DETERMINISTIC_VISUAL_REVIEW_RESOLUTION"
        ),
        "generation_status": (
            "COMPLETED"
        ),
        "workbooks": [],
        "summary": {
            "review_visuals_evaluated": 0,
            "promoted_to_planned": 0,
            "remaining_review_required": 0,
        },
    }

    for visual_workbook in (
        visual_plan.get(
            "workbooks",
            [],
        )
    ):
        workbook_name = (
            visual_workbook.get(
                "workbook_name"
            )
            or ""
        )

        model_workbook = (
            workbook_for_name(
                model_plan,
                workbook_name,
            )
        )

        dax_workbook = (
            workbook_for_name(
                dax_plan,
                workbook_name,
            )
        )

        parameter_lookup = (
            parameter_behavior_lookup(
                model_workbook
            )
        )

        dax_lookup = (
            dax_calculation_lookup(
                dax_workbook
            )
        )

        # Missing workbook-specific model or DAX evidence must never be
        # interpreted as an empty but valid migration plan.
        missing_plan_blockers = []
        if model_workbook is None:
            missing_plan_blockers.append("MODEL_WORKBOOK_NOT_FOUND")
        if dax_workbook is None:
            missing_plan_blockers.append("DAX_WORKBOOK_NOT_FOUND")

        scaffold_names = full_page_scaffold_names(visual_workbook)

        workbook_report = {
            "workbook_name": (
                workbook_name
            ),
            "review_visuals_evaluated": 0,
            "promoted_to_planned": 0,
            "remaining_review_required": 0,
            "visuals": [],
        }

        for visual in (
            visual_workbook.get(
                "visuals",
                [],
            )
        ):
            if (
                visual.get("status")
                != "REVIEW_REQUIRED"
            ):
                continue

            # Refresh calculation snapshots before eligibility checks; DAX
            # review resolution runs after the AI visual plan was authored.
            refresh_visual_calculation_evidence(visual, dax_lookup)
            resolution = resolve_visual(
                visual,
                dax_lookup,
                parameter_lookup,
                full_page_coordinate_scaffold=(
                    normalize_name(visual.get("source_worksheet_name"))
                    in scaffold_names
                ),
            )
            if missing_plan_blockers:
                resolution["blockers"] = list(dict.fromkeys(
                    resolution.get("blockers", []) + missing_plan_blockers
                ))
                resolution["resolution_status"] = "REVIEW_REQUIRED"

            workbook_report[
                "review_visuals_evaluated"
            ] += 1

            resolution_report[
                "summary"
            ][
                "review_visuals_evaluated"
            ] += 1

            promoted = (
                apply_resolution(
                    visual,
                    resolution,
                )
            )

            if promoted:
                workbook_report[
                    "promoted_to_planned"
                ] += 1

                resolution_report[
                    "summary"
                ][
                    "promoted_to_planned"
                ] += 1

            else:
                workbook_report[
                    "remaining_review_required"
                ] += 1

                resolution_report[
                    "summary"
                ][
                    "remaining_review_required"
                ] += 1

            workbook_report[
                "visuals"
            ].append(
                resolution
            )

        reconcile_dashboard_visuals(
            visual_workbook
        )

        resolution_report[
            "workbooks"
        ].append(
            workbook_report
        )

    update_summaries(
        visual_plan
    )

    write_json(
        visual_plan_path,
        visual_plan,
    )

    report_path = (
        root
        / "planning"
        / "visual_review_resolution.json"
    )

    write_json(
        report_path,
        resolution_report,
    )

    # Transparent per-calculation/worksheet blocker inventory for developer
    # remediation. This report never mutates visual eligibility or readiness.
    from visual_blocker_audit import build_visual_blocker_audit
    blocker_report = root / "planning" / "visual_blocker_audit.json"
    write_json(blocker_report, build_visual_blocker_audit(resolution_report))

    resolution_report[
        "visual_plan_path"
    ] = str(
        visual_plan_path
    )

    resolution_report[
        "resolution_report_path"
    ] = str(
        report_path
    )

    resolution_report[
        "backup_path"
    ] = str(
        backup_path
    )

    return resolution_report


def print_report(
    report: dict[str, Any],
) -> None:
    summary = report[
        "summary"
    ]

    print()
    print(
        "VISUAL REVIEW RESOLUTION"
    )

    print(
        "Evaluated     :",
        summary[
            "review_visuals_evaluated"
        ],
    )

    print(
        "Promoted      :",
        summary[
            "promoted_to_planned"
        ],
    )

    print(
        "Still review  :",
        summary[
            "remaining_review_required"
        ],
    )

    blocker_counts: Counter[
        str
    ] = Counter()

    for workbook in report.get(
        "workbooks",
        [],
    ):
        for visual in workbook.get(
            "visuals",
            [],
        ):
            for blocker in visual.get(
                "blockers",
                [],
            ):
                blocker_counts[
                    blocker.split(
                        ":",
                        1,
                    )[0]
                ] += 1

    if blocker_counts:
        print(
            "Blockers      :"
        )

        for (
            blocker,
            count,
        ) in blocker_counts.most_common():
            print(
                f" - {blocker}: "
                f"{count}"
            )

    print(
        "Resolution    :",
        report[
            "resolution_report_path"
        ],
    )


def main() -> None:
    if len(sys.argv) != 2:
        print(
            "Usage: "
            "python "
            "src/visual_review_resolver.py "
            "<workbook-output-folder>"
        )
        raise SystemExit(1)

    report = (
        resolve_visual_reviews(
            sys.argv[1]
        )
    )

    print_report(
        report
    )


if __name__ == "__main__":
    main()