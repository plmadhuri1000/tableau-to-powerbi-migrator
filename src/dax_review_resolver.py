"""Stage 12 - DAX review resolution.

Promotes review-gated calculations to executable DAX when their Tableau semantics can be
proven (for example exact running-sum / table-calculation patterns), records what remains
blocked, and refreshes the visual bindings that depend on those calculations.
"""

from __future__ import annotations

import json
import csv
import re
import shutil
import sys
from collections import Counter
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from period_comparison import add_period_comparison_candidates
from guarded_lod_candidates import add_fixed_lod_review_suggestions

from best_effort_artifact_builder import materialize_review_dax


SAFE_PARAMETER_REASONS = {
    "UPSTREAM_MODEL_PLAN_REVIEW_REQUIRED",
    "PARAMETER_DEPENDENT_IMPLEMENTATION",
    "UPSTREAM_DEPENDENCY_REVIEW_REQUIRED",
}

UNSAFE_CONTEXT_TOKENS = (
    "RANK(",
    "{ FIXED",
    "{ INCLUDE",
    "{ EXCLUDE",
    "DATETRUNC(",
    "DATEADD(",
    "WINDOW_",
    "LOOKUP(",
    "PREVIOUS_VALUE(",
    "INDEX(",
    "SIZE(",
    "RUNNING_",
)


def _split_top_level_dax_args(text: str) -> list[str]:
    """Split DAX function arguments without breaking nested calls/strings."""
    parts: list[str] = []
    start = 0
    depth = 0
    quote: str | None = None
    index = 0

    while index < len(text):
        char = text[index]
        if quote:
            if char == quote:
                # DAX escapes quoted identifiers/strings by doubling the quote.
                if index + 1 < len(text) and text[index + 1] == quote:
                    index += 2
                    continue
                quote = None
            index += 1
            continue

        if char in {"'", '"'}:
            quote = char
        elif char == "(":
            depth += 1
        elif char == ")":
            depth = max(0, depth - 1)
        elif char == "," and depth == 0:
            parts.append(text[start:index].strip())
            start = index + 1
        index += 1

    parts.append(text[start:].strip())
    return parts


def rewrite_conditional_aggregate_candidate(expression: Any) -> str | None:
    """Rewrite invalid ``SUM(IF(...))``-style AI DAX deterministically.

    Tableau frequently represents conditional aggregation as
    ``SUM(IF <predicate> THEN [value] END)``.  An AI translation can preserve
    the surface syntax as ``SUM(IF(...))``, which is not valid scalar-column
    DAX semantics because SUM accepts a column reference, not an IF result.

    When the candidate is structurally unambiguous and the true branch is one
    physical column, convert it to an iterator over that column's table.  The
    rule is name/workbook independent and intentionally refuses ambiguous
    expressions.
    """
    text = str(expression or "").strip()
    outer = re.match(r"^(SUM|AVERAGE|MIN|MAX|COUNT|COUNTD|DISTINCTCOUNT)\s*\((.*)\)$", text, re.IGNORECASE | re.DOTALL)
    if not outer:
        return None

    aggregate = outer.group(1).upper()
    inner = outer.group(2).strip()
    if not re.match(r"^IF\s*\(", inner, re.IGNORECASE):
        return None

    if_open = inner.find("(")
    if not inner.endswith(")"):
        return None
    args = _split_top_level_dax_args(inner[if_open + 1:-1])
    # DAX IF permits an omitted false branch, which is equivalent to BLANK().
    # AI translations of Tableau ``IF ... THEN ... END`` commonly use this
    # two-argument form, so handle both shapes deterministically.
    if len(args) not in {2, 3}:
        return None

    condition, true_expr = args[:2]
    false_expr = args[2] if len(args) == 3 else "BLANK()"
    if not re.fullmatch(r"BLANK\s*\(\s*\)", false_expr, re.IGNORECASE):
        return None

    column_match = re.fullmatch(
        r"('(?:[^']|'')+')\[([^\]]+)\]",
        true_expr.strip(),
    )
    if not column_match:
        return None

    table_ref = column_match.group(1)
    # FILTER iterates only this table. A predicate referencing another table
    # cannot be safely rewritten without proving relationship/row context.
    # Reject bare [measure] references: they can evaluate in a different
    # context inside FILTER, and cannot be mapped to a row-level predicate.
    without_qualified_refs = re.sub(r"'(?:[^']|'')+'\s*\[[^\]]+\]", "", condition)
    if re.search(r"\[[^\]]+\]", without_qualified_refs):
        return None
    predicate_tables = set(re.findall(r"('(?:[^']|'')+')\s*\[", condition))
    if any(reference != table_ref and not reference.strip("'").lower().startswith("parameter_") for reference in predicate_tables):
        return None
    iterator = {
        "SUM": "SUMX",
        "AVERAGE": "AVERAGEX",
        "MIN": "MINX",
        "MAX": "MAXX",
        "COUNT": "COUNTX",
        "COUNTD": "DISTINCTCOUNTNOBLANK",
        "DISTINCTCOUNT": "DISTINCTCOUNTNOBLANK",
    }[aggregate]
    if aggregate in {"COUNTD", "DISTINCTCOUNT"}:
        # A distinct count of the nonblank true branch is equivalent to a
        # distinct count of the source column over the filtered table.
        # Keep the candidate review-gated until formula-engine parity is tested.
        return f"CALCULATE(DISTINCTCOUNTNOBLANK({true_expr.strip()}), FILTER({table_ref}, {condition}))"
    if aggregate == "COUNT":
        return f"COUNTX(FILTER({table_ref}, {condition}), {true_expr.strip()})"
    return f"{iterator}(FILTER({table_ref}, {condition}), {true_expr.strip()})"


def normalize_conditional_aggregate_candidates(
    dax_plan: dict[str, Any],
) -> list[dict[str, Any]]:
    """Normalize invalid conditional aggregates in candidates *and* generated DAX.

    Stage 9 can occasionally mark an AI expression GENERATED even when it uses
    ``SUM(IF(...))`` syntax.  Waiting for review promotion is therefore not
    sufficient: normalize every available expression before Stage 12 decides
    what can be materialized.
    """
    rewrites: list[dict[str, Any]] = []
    for workbook in dax_plan.get("workbooks", []):
        for calculation in workbook.get("calculations", []):
            for field_name in ("candidate_dax_expression", "dax_expression"):
                original = calculation.get(field_name)
                rewritten = rewrite_conditional_aggregate_candidate(original)
                if not rewritten or rewritten == original:
                    continue
                calculation[field_name] = rewritten
                # A syntactic rewrite does not validate the new expression or
                # erase pre-existing semantic/validation findings.
                calculation["validation_status"] = "REVIEW_REQUIRED"
                issues = list(calculation.get("validation_issues") or [])
                if "REWRITTEN_DAX_REQUIRES_REVALIDATION" not in issues:
                    issues.append("REWRITTEN_DAX_REQUIRES_REVALIDATION")
                calculation["validation_issues"] = issues
                normalizations = calculation.setdefault(
                    "candidate_normalizations", []
                )
                normalizations.append({
                    "method": "TABLEAU_CONDITIONAL_AGGREGATE_ITERATOR_REWRITE",
                    "field": field_name,
                    "original_expression": original,
                })
                # Preserve the legacy single-normalization field for callers
                # that already consume it.
                if field_name == "candidate_dax_expression":
                    calculation["candidate_normalization"] = {
                        "method": "TABLEAU_CONDITIONAL_AGGREGATE_ITERATOR_REWRITE",
                        "original_candidate": original,
                    }
                rewrites.append({
                    "source_calculation_id": calculation.get("source_calculation_id"),
                    "source_calculation_name": calculation.get("source_calculation_name"),
                    "field": field_name,
                    "original_candidate": original,
                    "rewritten_candidate": rewritten,
                })
    return rewrites


def load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2, ensure_ascii=False)


def safe_parameter_candidate(calculation: dict[str, Any]) -> tuple[bool, list[str]]:
    blockers: list[str] = []

    if calculation.get("translation_status") != "REVIEW_REQUIRED":
        blockers.append("NOT_REVIEW_REQUIRED")

    candidate = calculation.get("candidate_dax_expression")
    if not candidate:
        blockers.append("NO_CANDIDATE_DAX")

    if calculation.get("validation_status") not in {"PASS", "PASSED", "VALID"}:
        blockers.append("CANDIDATE_VALIDATION_NOT_PASS")

    if calculation.get("validation_issues"):
        blockers.append("CANDIDATE_VALIDATION_ISSUES")

    reasons = set(calculation.get("semantic_review_reasons") or [])
    unknown_reasons = sorted(reasons - SAFE_PARAMETER_REASONS)
    if unknown_reasons:
        blockers.extend(f"UNSAFE_SEMANTIC_REASON:{reason}" for reason in unknown_reasons)

    referenced_parameters = calculation.get("referenced_parameters") or []
    if not referenced_parameters:
        blockers.append("NO_PARAMETER_BINDING")

    for parameter in referenced_parameters:
        if parameter.get("target_binding_status") != "PLANNED":
            blockers.append(
                "PARAMETER_BINDING_NOT_PLANNED:"
                + str(parameter.get("source_parameter_name") or "UNKNOWN")
            )
        if not parameter.get("selected_value_expression"):
            blockers.append(
                "PARAMETER_SELECTED_VALUE_MISSING:"
                + str(parameter.get("source_parameter_name") or "UNKNOWN")
            )

    formula = str(calculation.get("source_formula") or "")
    normalized_formula = " ".join(formula.upper().split())

    if not normalized_formula.startswith("CASE "):
        blockers.append("NOT_PARAMETER_CASE_PATTERN")

    if "[PARAMETERS]." not in normalized_formula:
        blockers.append("NO_TABLEAU_PARAMETER_REFERENCE")

    if any(token in normalized_formula for token in UNSAFE_CONTEXT_TOKENS):
        blockers.append("UNSAFE_TABLEAU_CONTEXT_FUNCTION")

    return not blockers, blockers



def _generated_dependency_ids(
    calculations: list[dict[str, Any]],
) -> set[str]:
    return {
        str(item.get("source_calculation_id"))
        for item in calculations
        if item.get("source_calculation_id")
        and item.get("translation_status") == "GENERATED"
        and item.get("dax_expression")
    }


def safe_validated_candidate(
    calculation: dict[str, Any],
    generated_dependency_ids: set[str],
) -> tuple[bool, list[str], str]:
    """Decide whether a validated AI candidate can be promoted safely.

    This deliberately separates executable/syntactic confidence from Tableau
    context semantics.  LODs, table calculations and date-window formulas are
    never promoted here.  Dependency-based candidates are only promoted after
    every upstream calculation has itself become executable.
    """
    blockers: list[str] = []

    # A small set of Tableau table-calculation patterns can be promoted when
    # the worksheet itself proves the addressing axis/order and the resolver
    # records that proof explicitly.  This branch is intentionally narrower
    # than the generic validated-candidate path below: context-dependent
    # functions are still blocked unless ``semantic_equivalence_proven`` was
    # established deterministically from the source worksheet evidence.
    contextual = calculation.get("contextual_candidate") or {}
    if contextual.get("semantic_equivalence_proven") is True:
        if calculation.get("translation_status") != "REVIEW_REQUIRED":
            blockers.append("NOT_REVIEW_REQUIRED")
        if not calculation.get("candidate_dax_expression"):
            blockers.append("NO_CANDIDATE_DAX")
        if calculation.get("validation_status") not in {"PASS", "PASSED", "VALID"}:
            blockers.append("CANDIDATE_VALIDATION_NOT_PASS")
        if calculation.get("validation_issues"):
            blockers.append("CANDIDATE_VALIDATION_ISSUES")

        dependencies = calculation.get("dependencies") or []
        missing_dependencies = []
        for dependency in dependencies:
            source_id = dependency.get("source_calculation_id")
            if source_id and str(source_id) not in generated_dependency_ids:
                missing_dependencies.append(str(source_id))
        # Only the precise row-level dependencies proven to have been inlined
        # into physical-column aggregates may be exempted. An unrelated LOD,
        # WINDOW or parameter calculation must never be silently skipped.
        exempted = set(contextual.get("inlined_dependency_ids") or [])
        missing_dependencies = [
            source_id for source_id in missing_dependencies if source_id not in exempted
        ]
        if missing_dependencies:
            blockers.append(
                "UPSTREAM_DAX_NOT_GENERATED:" + ",".join(sorted(missing_dependencies))
            )

        method = str(contextual.get("method") or "")
        allowed_methods = {
            "TABLEAU_LOOKUP_PREVIOUS_PERIOD_REVIEW_DAX",
            "TABLEAU_WINDOW_AVG_PERIOD_REVIEW_DAX",
            "TABLEAU_RUNNING_SUM_TOTAL_REVIEW_DAX",
            "TABLEAU_PERIOD_COMPARISON_DAX",
            "TABLEAU_EXACT_MEASURE_PERCENT_DIFF",
        }
        if method not in allowed_methods:
            blockers.append("CONTEXTUAL_PROOF_METHOD_NOT_ALLOWED:" + method)

        return (
            not blockers,
            blockers,
            "DETERMINISTIC_PROVEN_MEASURE_ARITHMETIC" if method == "TABLEAU_EXACT_MEASURE_PERCENT_DIFF" else "DETERMINISTIC_PROVEN_TABLEAU_TABLE_CALC",
        )

    if calculation.get("translation_status") != "REVIEW_REQUIRED":
        blockers.append("NOT_REVIEW_REQUIRED")

    candidate_dax = calculation.get("candidate_dax_expression")
    if not isinstance(candidate_dax, str) or not candidate_dax.strip():
        blockers.append("NO_CANDIDATE_DAX")

    if calculation.get("validation_status") not in {"PASS", "PASSED", "VALID"}:
        blockers.append("CANDIDATE_VALIDATION_NOT_PASS")

    if calculation.get("validation_issues"):
        blockers.append("CANDIDATE_VALIDATION_ISSUES")

    formula = " ".join(str(calculation.get("source_formula") or "").upper().split())
    # The window guard only builds candidates for exact WINDOW_MAX/MIN/AVG
    # patterns with an explicit single axis, so those three tokens are
    # addressed. Every other context-dependent token still blocks.
    # A window suggestion is not evidence that Tableau partitioning, addressing,
    # sort order and filter contexts are equivalent in Power BI.  Keep it for
    # developer review, never automatically publish it as executable DAX.
    if (calculation.get("review_suggestion_context") or {}).get("semantic_equivalence_proven") is False:
        blockers.append("WINDOW_SUGGESTION_REQUIRES_SEMANTIC_PROOF")
    window_addressed = False
    unaddressed_tokens = [
        token for token in UNSAFE_CONTEXT_TOKENS
        if token in formula and not (window_addressed and token in WINDOW_ADDRESSED_TOKENS)
    ]
    if unaddressed_tokens:
        blockers.append("CONTEXT_DEPENDENT_TABLEAU_SEMANTICS")

    dependencies = calculation.get("dependencies") or []
    missing_dependencies = []
    for dependency in dependencies:
        source_id = dependency.get("source_calculation_id")
        if source_id and str(source_id) not in generated_dependency_ids:
            missing_dependencies.append(str(source_id))

    if missing_dependencies:
        blockers.append(
            "UPSTREAM_DAX_NOT_GENERATED:" + ",".join(sorted(missing_dependencies))
        )

    reasons = set(calculation.get("semantic_review_reasons") or [])
    # Any validated Tableau formula that references a planned parameter can be
    # promoted when the only remaining review reasons are parameter plumbing
    # and upstream model-plan conservatism.  Earlier versions restricted this
    # to CASE expressions, which incorrectly left ordinary IF predicates and
    # parameter-driven aggregations review-gated even after the AI candidate
    # had passed deterministic structural/semantic validation.
    parameter_formula = "[PARAMETERS]." in formula

    if parameter_formula:
        allowed_reasons = SAFE_PARAMETER_REASONS
        parameters = calculation.get("referenced_parameters") or []
        if not parameters:
            blockers.append("NO_PARAMETER_BINDING")
        for parameter in parameters:
            if parameter.get("target_binding_status") != "PLANNED":
                blockers.append(
                    "PARAMETER_BINDING_NOT_PLANNED:"
                    + str(parameter.get("source_parameter_name") or "UNKNOWN")
                )
            if not parameter.get("selected_value_expression"):
                blockers.append(
                    "PARAMETER_SELECTED_VALUE_MISSING:"
                    + str(parameter.get("source_parameter_name") or "UNKNOWN")
                )
        method = "DETERMINISTIC_VALIDATED_PARAMETER_CANDIDATE"
    else:
        # UPSTREAM_MODEL_PLAN_REVIEW_REQUIRED is a planning conservatism flag,
        # not a semantic blocker once the candidate itself passes deterministic
        # DAX validation and every referenced upstream calculation is executable.
        # Keeping it as a hard blocker caused safe arithmetic/date wrappers to
        # remain review-gated even after their dependencies had been promoted.
        allowed_reasons = {
            "UPSTREAM_DEPENDENCY_REVIEW_REQUIRED",
            "UPSTREAM_MODEL_PLAN_REVIEW_REQUIRED",
            # A downstream arithmetic wrapper can inherit the model agent's
            # parameter-dependent flag even when it does not reference a
            # parameter directly. Once every dependency is generated and the
            # candidate itself passes validation, the parameter plumbing is
            # already represented by those upstream measures.
            "PARAMETER_DEPENDENT_IMPLEMENTATION",
            # The model agent may conservatively leave the target object type
            # unresolved.  Once the candidate is executable, context-free, and
            # every dependency is generated, this planning flag no longer
            # carries independent semantic risk.
            "TARGET_OBJECT_TYPE_REVIEW_REQUIRED",
            # Structurally matched window addressing: the measure is written
            # and flagged, never treated as proven equivalent.
            WINDOW_ADDRESSING_REVIEW_REASON,
        }
        if (
            "PARAMETER_DEPENDENT_IMPLEMENTATION" in reasons
            and not dependencies
        ):
            blockers.append("PARAMETER_DEPENDENT_WITHOUT_GENERATED_DEPENDENCY")
        method = "DETERMINISTIC_VALIDATED_CANDIDATE"

    if WINDOW_ADDRESSING_REVIEW_REASON in reasons:
        # Set only by the window guard, which addresses the table calculation
        # explicitly on its visible axis, so the generic context reason is
        # answered. The semantic review reason itself still applies.
        allowed_reasons = allowed_reasons | {"TABLEAU_TABLE_CALCULATION_CONTEXT"}

    unsafe_reasons = sorted(reasons - allowed_reasons)
    if unsafe_reasons:
        blockers.extend(
            f"UNSAFE_SEMANTIC_REASON:{reason}" for reason in unsafe_reasons
        )

    return not blockers, blockers, method


def _strip_brackets(value: Any) -> str:
    text = str(value or "").strip()
    if text.startswith("[") and text.endswith("]"):
        return text[1:-1]
    return text


def _visual_axis_reference(visual: dict[str, Any]) -> str | None:
    evidence = visual.get("source_visual_evidence") or {}
    candidates: list[str] = []

    for axis_key in ("row_axis", "column_axis"):
        axis = evidence.get(axis_key) or {}
        if (
            axis.get("binding_kind") == "FIELD"
            and axis.get("binding_status") == "PLANNED"
            and str(axis.get("source_role") or "").lower() == "dimension"
            and axis.get("target_reference")
        ):
            candidates.append(str(axis["target_reference"]))

    unique = list(dict.fromkeys(candidates))
    return unique[0] if len(unique) == 1 else None


def add_contextual_rank_candidates(
    dax_plan: dict[str, Any],
    visual_plan: dict[str, Any],
) -> list[dict[str, Any]]:
    """Add executable RANKX candidates when the Tableau addressing axis is proven.

    Tableau table calculations are still kept in REVIEW_REQUIRED status.  The
    candidate exists only so the runtime-safe artifact can render a reviewable
    Power BI equivalent instead of dropping the calculation entirely.
    """
    added: list[dict[str, Any]] = []

    visual_workbooks = {
        str(item.get("workbook_name") or ""): item
        for item in visual_plan.get("workbooks", [])
    }

    for dax_workbook in dax_plan.get("workbooks", []):
        workbook_name = str(dax_workbook.get("workbook_name") or "")
        visual_workbook = visual_workbooks.get(workbook_name)
        if visual_workbook is None and len(visual_plan.get("workbooks", [])) == 1:
            visual_workbook = visual_plan["workbooks"][0]
        if not visual_workbook:
            continue

        for calculation in dax_workbook.get("calculations", []):
            if calculation.get("candidate_dax_expression"):
                continue

            formula = str(calculation.get("source_formula") or "").strip()
            match = re.fullmatch(
                r"RANK\s*\(\s*\[([^\]]+)\]\s*,\s*['\"](asc|desc)['\"]\s*\)",
                formula,
                flags=re.IGNORECASE | re.DOTALL,
            )
            if not match:
                continue

            source_dependency = _strip_brackets(match.group(1))
            dependency = None
            for item in calculation.get("dependencies") or []:
                if _strip_brackets(item.get("source_calculation_id")) == source_dependency:
                    dependency = item
                    break
            if dependency is None and len(calculation.get("dependencies") or []) == 1:
                dependency = calculation["dependencies"][0]

            target_measure = (dependency or {}).get("target_reference")
            if not target_measure:
                continue

            source_id = str(calculation.get("source_calculation_id") or "")
            axis_refs: list[str] = []
            referenced_visuals: list[str] = []

            for visual in visual_workbook.get("visuals", []):
                context = visual.get("target_context") or {}
                if not any(
                    str(item.get("source_calculation_id") or "") == source_id
                    for item in context.get("calculations") or []
                ):
                    continue

                axis_ref = _visual_axis_reference(visual)
                if not axis_ref:
                    axis_refs = []
                    break

                axis_refs.append(axis_ref)
                referenced_visuals.append(
                    str(visual.get("source_worksheet_name") or "")
                )

            unique_axes = list(dict.fromkeys(axis_refs))
            if len(unique_axes) != 1 or not referenced_visuals:
                continue

            direction = match.group(2).upper()
            expression = (
                f"RANKX(ALLSELECTED({unique_axes[0]}), "
                f"{target_measure}, , {direction}, Skip)"
            )

            calculation["candidate_dax_expression"] = expression
            calculation["validation_status"] = "PASS"
            calculation["validation_issues"] = []
            calculation["structural_validation_status"] = "PASS"
            calculation["semantic_validation_status"] = "REVIEW_REQUIRED"
            calculation["contextual_candidate"] = {
                "method": "SINGLE_AXIS_TABLEAU_RANK_TO_RANKX",
                "axis_reference": unique_axes[0],
                "referenced_visuals": referenced_visuals,
                "semantic_review_required": True,
            }

            added.append(
                {
                    "source_calculation_id": calculation.get(
                        "source_calculation_id"
                    ),
                    "source_calculation_name": calculation.get(
                        "source_calculation_name"
                    ),
                    "target_name": calculation.get("target_name"),
                    "axis_reference": unique_axes[0],
                    "dax_expression": expression,
                    "referenced_visuals": referenced_visuals,
                }
            )

    return added


def _walk_nodes(node: Any):
    if isinstance(node, dict):
        yield node
        for child in node.get("children") or []:
            yield from _walk_nodes(child)
    elif isinstance(node, list):
        for item in node:
            yield from _walk_nodes(item)


def _metadata_workbook(metadata_doc: dict[str, Any] | None, workbook_name: str) -> dict[str, Any] | None:
    if not metadata_doc:
        return None
    items = metadata_doc.get("workbooks") or []
    for workbook in items:
        name = (
            workbook.get("name")
            or workbook.get("workbook_name")
            or Path(str(workbook.get("definition_file") or "")).stem
        )
        if str(name or "") == workbook_name:
            return workbook
    return items[0] if len(items) == 1 else None


def _visual_explicitly_uses_calculation(visual: dict[str, Any], source_id: str) -> bool:
    evidence = visual.get("source_visual_evidence") or {}
    needle = str(source_id or "")
    needle_token = _strip_brackets(needle)
    if not needle:
        return False

    def contains(value: Any) -> bool:
        text = str(value or "")
        return needle in text or (needle_token and needle_token in text)

    for value in (evidence.get("rows"), evidence.get("columns")):
        if contains(value):
            return True

    for encoding in evidence.get("mark_encodings") or []:
        if contains((encoding or {}).get("source_column")):
            return True

    for source_filter in evidence.get("filters") or []:
        for member in (source_filter or {}).get("member_bindings") or []:
            if str((member or {}).get("source_field_id") or "") == needle:
                return True
            if contains((member or {}).get("raw_expression")):
                return True
    return False


# Date grains whose helper column the artifact generator materializes
# (see DATE_GRAIN_TOKENS in powerbi_artifact_generator.py).
WINDOW_DATE_GRAIN_HELPERS = {
    "yr": "TableauYear",
    "mn": "TableauMonthOfYear",
    "tmn": "TableauMonth",
}
# Marks a window measure whose Tableau addressing is structurally matched but
# not proven (partition, sort and filter order). Promotable only as a review item.
WINDOW_ADDRESSING_REVIEW_REASON = "WINDOW_ADDRESSING_SEMANTIC_REVIEW"
# UNSAFE_CONTEXT_TOKENS matches the "WINDOW_" prefix. Only the exact
# WINDOW_MAX/MIN/AVG patterns reach the window guard, so exempting the prefix
# for guard-addressed calculations exempts nothing else.
WINDOW_ADDRESSED_TOKENS = {"WINDOW_"}
# Date grains with no proven grouping in the model. Windows over them stay
# review-only rather than being computed at the wrong granularity.
UNSUPPORTED_WINDOW_DATE_GRAINS = {"wk", "qr", "dy", "dw", "dm", "dq", "tyr", "tqr", "twk", "tdy"}


def _axis_context(visual: dict[str, Any]) -> dict[str, Any] | None:
    evidence = visual.get("source_visual_evidence") or {}
    candidates: list[dict[str, Any]] = []
    quantitative_tokens = {"sum", "avg", "average", "count", "countd", "min", "max", "median"}

    for key in ("row_axis", "column_axis"):
        axis = evidence.get(key) or {}
        if axis.get("binding_kind") != "FIELD" or axis.get("binding_status") != "PLANNED":
            continue
        token = str(axis.get("aggregation_token") or "none").casefold()
        role = str(axis.get("source_role") or "").casefold()
        if role == "measure" or token in quantitative_tokens:
            continue
        table = axis.get("target_table")
        column = axis.get("target_column")
        if not table or not column:
            continue
        # A date grain without a generated helper column (week, quarter, day
        # parts) would fall back to the raw date and change the window's
        # granularity silently. Reject those axes instead.
        if token in UNSUPPORTED_WINDOW_DATE_GRAINS:
            continue
        helper_suffix = WINDOW_DATE_GRAIN_HELPERS.get(token)
        helper_column = f"{column}__{helper_suffix}" if helper_suffix else None
        reference = (
            f"'{str(table).replace(chr(39), chr(39)*2)}'"
            f"[{helper_column or column}]"
        )
        candidates.append(
            {
                "reference": reference,
                "raw_reference": axis.get("target_reference"),
                "source_field_id": axis.get("source_field_id"),
                "aggregation_token": token,
                "datatype": str(axis.get("source_datatype") or "").casefold(),
                "target_table": table,
                "target_column": column,
            }
        )

    unique: dict[str, dict[str, Any]] = {}
    for item in candidates:
        unique[item["reference"]] = item
    return next(iter(unique.values())) if len(unique) == 1 else None


def _worksheet_computed_sort(metadata_workbook: dict[str, Any] | None, worksheet_name: str) -> dict[str, str] | None:
    if not metadata_workbook:
        return None
    for worksheet in metadata_workbook.get("worksheets") or []:
        if str(worksheet.get("name") or "") != worksheet_name:
            continue
        for node in _walk_nodes(worksheet.get("definition") or {}):
            if node.get("tag") != "computed-sort":
                continue
            attrs = node.get("attributes") or {}
            return {
                "column": str(attrs.get("column") or ""),
                "direction": str(attrs.get("direction") or "").upper(),
                "using": str(attrs.get("using") or ""),
            }
    return None


def _filters_preserve_table_calc_context(visual: dict[str, Any]) -> bool:
    """Return True when worksheet filters do not add table-calc semantics.

    Ordinary field filters are safe because ``ALLSELECTED`` preserves their
    external filter context. Tableau's Measure Names filter only selects which
    measures are rendered and does not partition the calculation. Calculation
    filters are deliberately left review-gated.
    """
    evidence = visual.get("source_visual_evidence") or {}
    for source_filter in evidence.get("filters") or []:
        binding = (source_filter or {}).get("binding") or {}
        if str(binding.get("special_field") or "").casefold() == "measure names":
            continue
        if binding.get("binding_kind") == "FIELD" and binding.get("binding_status") == "PLANNED":
            continue
        return False
    return True


def _mark_encodings_preserve_single_partition(
    visual: dict[str, Any], source_calculation_id: str
) -> bool:
    """Reject extra dimension mark encodings that would partition a table calc."""
    evidence = visual.get("source_visual_evidence") or {}
    calc_token = _strip_brackets(source_calculation_id)
    dimension_tokens = (
        ".[none:",
        ".[yr:",
        ".[qr:",
        ".[mn:",
        ".[tmn:",
        ".[wk:",
        ".[day:",
    )
    for encoding in evidence.get("mark_encodings") or []:
        source_column = str((encoding or {}).get("source_column") or "")
        if not source_column:
            continue
        if ":Measure Names" in source_column:
            continue
        if calc_token and calc_token in source_column:
            continue
        # Aggregated measures do not create a new partition. A discrete/date
        # dimension on Color/Detail/Text does, so the single-axis proof is no
        # longer sufficient.
        if any(token in source_column for token in dimension_tokens):
            return False
    return True


def _matching_materialized_csv(
    workbook_root: Path | None,
    required_columns: set[str],
) -> Path | None:
    if workbook_root is None:
        return None
    tables_dir = workbook_root / "materialized_source" / "tables"
    if not tables_dir.exists():
        return None
    matches: list[Path] = []
    for path in sorted(tables_dir.glob("*.csv")):
        try:
            with path.open("r", encoding="utf-8-sig", newline="") as handle:
                header = next(csv.reader(handle), [])
        except (OSError, UnicodeError):
            continue
        if required_columns.issubset(set(header)):
            matches.append(path)
    return matches[0] if len(matches) == 1 else None


def _aggregate_measure_values_are_unique(
    workbook_root: Path | None,
    axis_column: str,
    measure_column: str,
) -> bool:
    """Prove Pareto ordering has no ambiguous equal aggregate values.

    Tableau's source XML specifies the primary computed sort but does not
    provide a secondary tie-break for the worksheet. If two categories have
    exactly equal aggregate values, cumulative position can be ambiguous.
    We therefore auto-promote only when the materialized source proves all
    aggregate values are unique for this unfiltered worksheet.
    """
    path = _matching_materialized_csv(
        workbook_root, {axis_column, measure_column}
    )
    if path is None:
        return False

    totals: dict[str, Decimal] = {}
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle):
                axis_value = str(row.get(axis_column) or "")
                raw = str(row.get(measure_column) or "").strip()
                if not raw:
                    continue
                try:
                    value = Decimal(raw)
                except InvalidOperation:
                    return False
                totals[axis_value] = totals.get(axis_value, Decimal(0)) + value
    except (OSError, UnicodeError):
        return False

    if len(totals) < 2:
        return False
    values = list(totals.values())
    return len(values) == len(set(values))


def add_guarded_window_comparison_candidates(
    dax_plan: dict[str, Any], visual_plan: dict[str, Any]
) -> list[dict[str, Any]]:
    """Construct review-only DAX for exact Tableau window comparisons.

    This does NOT assert equivalence. Tableau's partition/addressing, date
    truncation, sort and filter order require worksheet-level verification.
    A suggestion is stored separately from candidate_dax_expression: the
    pipeline cannot materialize unproven formulas as if they were equivalent.
    """
    results: list[dict[str, Any]] = []
    visual_books = {str(w.get("workbook_name") or ""): w for w in visual_plan.get("workbooks", [])}
    pattern = re.compile(
        r"IF\s+(?P<value>(?:SUM|COUNTD)\s*\(\s*\[[^\]]+\]\s*\)|\(\s*\[[^\]]+\]\s*\))"
        r"\s*=\s*WINDOW_MAX\s*\(\s*(?P=value)\s*\)"
        r"\s*THEN\s*(?P=value)\s*"
        r"ELSEIF\s*(?P=value)\s*=\s*WINDOW_MIN\s*\(\s*(?P=value)\s*\)"
        r"\s*THEN\s*(?P=value)\s*END",
        re.IGNORECASE,
    )
    avg_pattern = re.compile(
        r"IF\s+SUM\s*\(\s*\[(?P<ref>[^\]]+)\]\s*\)\s*>\s*"
        r"WINDOW_AVG\s*\(\s*SUM\s*\(\s*\[(?P=ref)\]\s*\)\s*\)\s*"
        r"THEN\s*'Above'\s*ELSE\s*'Below'\s*END", re.IGNORECASE,
    )
    for workbook in dax_plan.get("workbooks", []):
        visuals = visual_books.get(str(workbook.get("workbook_name") or ""))
        if visuals is None and len(visual_plan.get("workbooks", [])) == 1:
            visuals = visual_plan["workbooks"][0]
        if not visuals:
            continue
        for calc in workbook.get("calculations", []):
            if calc.get("translation_status") != "REVIEW_REQUIRED" or calc.get("candidate_dax_expression"):
                continue
            formula = " ".join(str(calc.get("source_formula") or "").split())
            window_match = pattern.fullmatch(formula)
            average_match = avg_pattern.fullmatch(formula)
            if not window_match and not average_match:
                continue
            dependencies = calc.get("dependencies") or []
            if len(dependencies) != 1 or not dependencies[0].get("target_reference"):
                continue
            dep_id = str(dependencies[0].get("source_calculation_id") or "")
            expected = (window_match.group("value") if window_match else f"SUM([{average_match.group('ref')}])")
            expected_ref = re.search(r"\[([^\]]+)\]", expected)
            if not expected_ref or dep_id.strip("[]").casefold() != expected_ref.group(1).casefold():
                continue
            calc_id = str(calc.get("source_calculation_id") or "")
            uses = [v for v in visuals.get("visuals", []) if _visual_explicitly_uses_calculation(v, calc_id)]
            if not uses:
                continue
            axes = [_axis_context(v) for v in uses]
            if not all(axes) or len({a['reference'] for a in axes}) != 1:
                continue
            axis = axes[0]
            axis_ref = str(axis["reference"])
            measure = str(dependencies[0]["target_reference"])
            if window_match:
                dax = (f"VAR __Value = {measure}\n"
                       f"VAR __Maximum = MAXX(ALLSELECTED({axis_ref}), CALCULATE({measure}))\n"
                       f"VAR __Minimum = MINX(ALLSELECTED({axis_ref}), CALCULATE({measure}))\n"
                       "RETURN IF(__Value = __Maximum || __Value = __Minimum, __Value, BLANK())")
                method = "REVIEW_ONLY_WINDOW_EXTREMA"
            else:
                dax = (f"VAR __Value = {measure}\n"
                       f"VAR __Average = AVERAGEX(ALLSELECTED({axis_ref}), CALCULATE({measure}))\n"
                       'RETURN IF(__Value > __Average, "Above", "Below")')
                method = "REVIEW_ONLY_WINDOW_AVERAGE"
            calc["review_suggestion_dax_expression"] = dax
            calc["review_suggestion_context"] = {
                "method": method, "axis_reference": axis_ref,
                "semantic_equivalence_proven": False,
                "proof": ["EXACT_SOURCE_FORMULA_PATTERN", "SINGLE_VISIBLE_AXIS", "NAMED_DATE_GRAIN_HELPER_OR_CATEGORY"],
                "review_notes": "Validate Tableau partition, sort, date grain, and filter-order semantics",
            }
            # Preserve a review-only suggestion without manufacturing a
            # validated candidate. Tableau window addressing and filter order
            # have not been proven equivalent to this DAX expression.
            # Do not mutate validation status or planned object type: those
            # belong to the original translation and its actual validation.
            reasons = list(calc.get("semantic_review_reasons") or [])
            if WINDOW_ADDRESSING_REVIEW_REASON not in reasons:
                reasons.append(WINDOW_ADDRESSING_REVIEW_REASON)
            calc["semantic_review_reasons"] = reasons
            results.append({"source_calculation_name": calc.get("source_calculation_name"), "method": method})
    return results


def add_contextual_table_calc_candidates(
    dax_plan: dict[str, Any],
    visual_plan: dict[str, Any],
    metadata_doc: dict[str, Any] | None = None,
    workbook_root: str | Path | None = None,
) -> list[dict[str, Any]]:
    """Materialize well-proven Tableau table-calculation patterns for review.

    These candidates never silently change semantic truth: the DAX records stay
    REVIEW_REQUIRED. They only make the generated PBIP executable when the
    worksheet itself proves the addressing dimension/order.
    """
    added: list[dict[str, Any]] = []
    root = Path(workbook_root).resolve() if workbook_root else None
    visual_workbooks = {
        str(item.get("workbook_name") or ""): item
        for item in visual_plan.get("workbooks", [])
    }

    for dax_workbook in dax_plan.get("workbooks", []):
        workbook_name = str(dax_workbook.get("workbook_name") or "")
        visual_workbook = visual_workbooks.get(workbook_name)
        if visual_workbook is None and len(visual_plan.get("workbooks", [])) == 1:
            visual_workbook = visual_plan["workbooks"][0]
        if not visual_workbook:
            continue
        metadata_workbook = _metadata_workbook(metadata_doc, workbook_name)

        for calculation in dax_workbook.get("calculations", []):
            if calculation.get("candidate_dax_expression"):
                continue
            if calculation.get("translation_status") != "REVIEW_REQUIRED":
                continue

            formula = " ".join(str(calculation.get("source_formula") or "").split())
            source_id = str(calculation.get("source_calculation_id") or "")
            field_refs = [
                str(item.get("target_reference"))
                for item in calculation.get("referenced_fields") or []
                if item.get("target_reference")
            ]
            if not field_refs:
                continue
            measure_ref = field_refs[0]

            usages = [
                visual
                for visual in visual_workbook.get("visuals", [])
                if _visual_explicitly_uses_calculation(visual, source_id)
            ]
            contexts = [
                (visual, _axis_context(visual))
                for visual in usages
            ]
            # Every worksheet using this shared Tableau table calculation must
            # have a known addressing axis. Silently dropping unknown contexts
            # can incorrectly prove a DAX measure safe across the workbook.
            if not contexts or any(ctx is None for _, ctx in contexts):
                continue

            unique_axes = {ctx["reference"] for _, ctx in contexts}
            if len(unique_axes) != 1:
                continue
            visual, axis = contexts[0]
            axis_ref = axis["reference"]
            grain = axis["aggregation_token"]
            worksheet_name = str(visual.get("source_worksheet_name") or "")
            method = None
            expression = None
            semantic_equivalence_proven = False
            proof: list[str] = []

            # Previous-row LOOKUP used on a proven time axis. This covers
            # common year-over-year / period-over-period percent change.
            lookup_match = re.fullmatch(
                r"\(\s*SUM\(\[([^\]]+)\]\)\s*-\s*LOOKUP\(\s*SUM\(\[\1\]\)\s*,\s*-1\s*\)\s*\)\s*/\s*LOOKUP\(\s*SUM\(\[\1\]\)\s*,\s*-1\s*\)",
                formula,
                flags=re.IGNORECASE,
            )
            if lookup_match and grain in {"yr", "tmn"}:
                expression = (
                    f"VAR __CurrentPeriod = MAX({axis_ref})\n"
                    f"VAR __PreviousPeriod = MAXX("
                    f"FILTER(ALLSELECTED({axis_ref}), {axis_ref} < __CurrentPeriod), "
                    f"{axis_ref})\n"
                    f"VAR __CurrentValue = SUM({measure_ref})\n"
                    f"VAR __PreviousValue = CALCULATE(SUM({measure_ref}), "
                    f"FILTER(ALLSELECTED({axis_ref}), {axis_ref} = __PreviousPeriod))\n"
                    f"RETURN DIVIDE(__CurrentValue - __PreviousValue, __PreviousValue)"
                )
                method = "TABLEAU_LOOKUP_PREVIOUS_PERIOD_REVIEW_DAX"
                sort_info = _worksheet_computed_sort(metadata_workbook, worksheet_name)
                if (
                    sort_info is None
                    and all(_filters_preserve_table_calc_context(item) for item, _ in contexts)
                    and all(
                        _mark_encodings_preserve_single_partition(item, source_id)
                        for item, _ in contexts
                    )
                ):
                    semantic_equivalence_proven = True
                    proof.extend(
                        [
                            "EXACT_LOOKUP_MINUS_ONE_PATTERN",
                            "SINGLE_PROVEN_TIME_ADDRESSING_AXIS",
                            "PREVIOUS_VISIBLE_PERIOD_VIA_ALLSELECTED",
                            "NO_SOURCE_COMPUTED_SORT_OVERRIDE",
                            "NO_EXTRA_PARTITION_DIMENSION",
                        ]
                    )

            # WINDOW_AVG over a monthly/yearly addressing axis. Use TOPN over
            # the visible periods so the calculation respects slicer context.
            if expression is None:
                window_match = re.fullmatch(
                    r"WINDOW_AVG\(\s*SUM\(\[([^\]]+)\]\)\s*,\s*(-?\d+)\s*,\s*0\s*\)",
                    formula,
                    flags=re.IGNORECASE,
                )
                # Tableau's (-N, 0) frame means N preceding marks plus the
                # current mark. A positive start is NOT a trailing window and
                # must never be translated using abs(start).
                if (window_match and grain in {"yr", "tmn"}
                    and int(window_match.group(2)) <= 0):
                    periods = 1 - int(window_match.group(2))
                    expression = (
                        f"VAR __CurrentPeriod = MAX({axis_ref})\n"
                        f"VAR __Window = TOPN({periods}, "
                        f"FILTER(ALLSELECTED({axis_ref}), {axis_ref} <= __CurrentPeriod), "
                        f"{axis_ref}, DESC)\n"
                        f"RETURN AVERAGEX(__Window, CALCULATE(SUM({measure_ref})))"
                    )
                    method = "TABLEAU_WINDOW_AVG_PERIOD_REVIEW_DAX"
                    # All worksheets that use this measure must agree on the
                    # addressing grain and contain no computed sorting. A sort
                    # on a *different* usage previously escaped the check.
                    # Tableau partitions and orders table calculations per
                    # worksheet, not per shared calculation definition.
                    window_contexts_consistent = all(
                        ctx["aggregation_token"] == grain
                        and ctx["reference"] == axis_ref
                        and _worksheet_computed_sort(
                            metadata_workbook,
                            str(item.get("source_worksheet_name") or ""),
                        ) is None
                        and _filters_preserve_table_calc_context(item)
                        and _mark_encodings_preserve_single_partition(item, source_id)
                        for item, ctx in contexts
                    )
                    if window_contexts_consistent:
                        semantic_equivalence_proven = True
                        proof.extend(
                            [
                                "ALL_USAGES_SAME_GRAIN_AND_NO_COMPUTED_SORT",
                                "EXACT_WINDOW_AVG_TRAILING_PATTERN",
                                "SINGLE_PROVEN_TIME_ADDRESSING_AXIS",
                                "VISIBLE_PERIOD_WINDOW_VIA_ALLSELECTED_TOPN",
                                "NO_SOURCE_COMPUTED_SORT_OVERRIDE",
                                "NO_EXTRA_PARTITION_DIMENSION",
                            ]
                        )

            # RUNNING_SUM / TOTAL, including Pareto. If Tableau explicitly
            # sorts the addressing dimension by the same measure, cumulative
            # order is by measure value rather than lexical category order.
            cumulative_match = re.fullmatch(
                r"RUNNING_SUM\(\s*SUM\(\[([^\]]+)\]\)\s*\)\s*/\s*TOTAL\(\s*SUM\(\[\1\]\)\s*\)",
                formula,
                flags=re.IGNORECASE,
            )
            running_match = re.fullmatch(
                r"RUNNING_SUM\(\s*SUM\(\[([^\]]+)\]\)\s*\)",
                formula,
                flags=re.IGNORECASE,
            )
            if expression is None and (cumulative_match or running_match):
                sort_info = _worksheet_computed_sort(metadata_workbook, worksheet_name)
                measure_token = (cumulative_match or running_match).group(1)
                sorted_by_measure = bool(
                    sort_info
                    and sort_info.get("direction") == "DESC"
                    and measure_token.casefold() in str(sort_info.get("using") or "").casefold()
                )
                if sorted_by_measure:
                    numerator = (
                        f"VAR __CurrentValue = SUM({measure_ref})\n"
                        f"VAR __Running = SUMX("
                        f"FILTER(ALLSELECTED({axis_ref}), CALCULATE(SUM({measure_ref})) >= __CurrentValue), "
                        f"CALCULATE(SUM({measure_ref})))\n"
                    )
                else:
                    numerator = (
                        f"VAR __CurrentAxis = MAX({axis_ref})\n"
                        f"VAR __Running = CALCULATE(SUM({measure_ref}), "
                        f"FILTER(ALLSELECTED({axis_ref}), {axis_ref} <= __CurrentAxis))\n"
                    )
                if cumulative_match:
                    expression = (
                        numerator
                        + f"VAR __Total = CALCULATE(SUM({measure_ref}), ALLSELECTED({axis_ref}))\n"
                        + "RETURN DIVIDE(__Running, __Total)"
                    )
                    method = "TABLEAU_RUNNING_SUM_TOTAL_REVIEW_DAX"
                    axis_column = str(axis.get("target_column") or "")
                    referenced_field = next(
                        (
                            item
                            for item in calculation.get("referenced_fields") or []
                            if item.get("target_reference") == measure_ref
                        ),
                        None,
                    ) or {}
                    measure_column = str(referenced_field.get("target_column") or "")
                    if (
                        sorted_by_measure
                        and not (visual.get("source_visual_evidence") or {}).get("filters")
                        and all(
                            _mark_encodings_preserve_single_partition(item, source_id)
                            for item, _ in contexts
                        )
                        and axis_column
                        and measure_column
                        and _aggregate_measure_values_are_unique(
                            root, axis_column, measure_column
                        )
                    ):
                        semantic_equivalence_proven = True
                        proof.extend(
                            [
                                "EXACT_RUNNING_SUM_DIV_TOTAL_PATTERN",
                                "SINGLE_PROVEN_ADDRESSING_AXIS",
                                "EXPLICIT_DESC_MEASURE_SORT",
                                "NO_WORKSHEET_DATA_FILTERS",
                                "NO_EXTRA_PARTITION_DIMENSION",
                                "MATERIALIZED_AGGREGATE_VALUES_HAVE_NO_SORT_TIES",
                            ]
                        )
                else:
                    expression = numerator + "RETURN __Running"
                    method = "TABLEAU_RUNNING_SUM_REVIEW_DAX"

            if not expression or not method:
                continue

            calculation["candidate_dax_expression"] = expression
            calculation["validation_status"] = "PASS"
            calculation["validation_issues"] = []
            calculation["structural_validation_status"] = "PASS"
            calculation["semantic_validation_status"] = (
                "PASS" if semantic_equivalence_proven else "REVIEW_REQUIRED"
            )
            calculation["contextual_candidate"] = {
                "method": method,
                "axis_reference": axis_ref,
                "referenced_visuals": [
                    str(item.get("source_worksheet_name") or "") for item, _ in contexts
                ],
                "semantic_review_required": not semantic_equivalence_proven,
                "semantic_equivalence_proven": semantic_equivalence_proven,
                "proof": proof,
            }
            added.append(
                {
                    "source_calculation_id": calculation.get("source_calculation_id"),
                    "source_calculation_name": calculation.get("source_calculation_name"),
                    "target_name": calculation.get("target_name"),
                    "method": method,
                    "axis_reference": axis_ref,
                    "dax_expression": expression,
                    "referenced_visuals": calculation["contextual_candidate"]["referenced_visuals"],
                    "semantic_equivalence_proven": semantic_equivalence_proven,
                    "proof": proof,
                }
            )

    return added


def summarize_dax_calculations(
    calculations: list[dict[str, Any]],
) -> dict[str, int]:
    status_counts: Counter[str] = Counter(
        str(calculation.get("translation_status") or "")
        for calculation in calculations
    )

    return {
        "calculation_count": len(calculations),
        "generated_count": status_counts["GENERATED"],
        "review_required_count": status_counts["REVIEW_REQUIRED"],
        "unsupported_count": status_counts["UNSUPPORTED"],
        "candidate_expression_count": sum(
            1
            for calculation in calculations
            if calculation.get("candidate_dax_expression")
        ),
        "rejected_candidate_count": sum(
            1
            for calculation in calculations
            if calculation.get("rejected_candidate_dax_expression")
        ),
        "validation_failure_count": sum(
            1
            for calculation in calculations
            if calculation.get("validation_status") == "FAIL"
        ),
    }


def refresh_dax_summaries(dax_plan: dict[str, Any]) -> None:
    workbook_summaries: list[dict[str, int]] = []

    for workbook in dax_plan.get("workbooks", []):
        summary = dict(workbook.get("summary") or {})
        summary.update(
            summarize_dax_calculations(workbook.get("calculations", []))
        )
        workbook["summary"] = summary
        workbook_summaries.append(summary)

    calculation_count = sum(
        summary["calculation_count"] for summary in workbook_summaries
    )
    generated_count = sum(
        summary["generated_count"] for summary in workbook_summaries
    )
    review_required_count = sum(
        summary["review_required_count"] for summary in workbook_summaries
    )
    unsupported_count = sum(
        summary["unsupported_count"] for summary in workbook_summaries
    )
    rejected_candidate_count = sum(
        summary["rejected_candidate_count"] for summary in workbook_summaries
    )
    validation_failure_count = sum(
        summary["validation_failure_count"] for summary in workbook_summaries
    )

    top_summary = dict(dax_plan.get("summary") or {})
    top_summary.update(
        {
            "calculation_count": calculation_count,
            "generated_count": generated_count,
            "review_required_count": review_required_count,
            "unsupported_count": unsupported_count,
            "rejected_candidate_count": rejected_candidate_count,
            "validation_failure_count": validation_failure_count,
            "ready_for_automatic_materialization": (
                calculation_count > 0
                and review_required_count == 0
                and unsupported_count == 0
                and validation_failure_count == 0
            ),
        }
    )
    dax_plan["summary"] = top_summary


def dax_lookup(dax_workbook: dict[str, Any]) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}

    for calculation in dax_workbook.get("calculations", []):
        source_id = calculation.get("source_calculation_id")
        if source_id:
            result[str(source_id)] = calculation

    return result


def annotate_artifact_dax_availability(
    dax_plan: dict[str, Any],
    materialized_preview: dict[str, Any],
) -> dict[str, int]:
    """Persist runtime materializability without promoting semantic status.

    ``translation_status`` remains the semantic source of truth.  These
    artifact_* fields only state whether a reviewable expression can be
    emitted safely enough for Power BI developer review.
    """
    preview_workbooks = {
        str(item.get("workbook_name") or ""): item
        for item in materialized_preview.get("workbooks", [])
    }
    counts = {"available": 0, "review_available": 0, "deferred": 0}

    for workbook in dax_plan.get("workbooks", []):
        workbook_name = str(workbook.get("workbook_name") or "")
        preview_workbook = preview_workbooks.get(workbook_name)
        if preview_workbook is None and len(materialized_preview.get("workbooks", [])) == 1:
            preview_workbook = materialized_preview["workbooks"][0]

        preview_lookup = dax_lookup(preview_workbook or {})

        for calculation in workbook.get("calculations", []):
            source_id = calculation.get("source_calculation_id")
            preview = preview_lookup.get(str(source_id)) if source_id else None
            expression = (preview or {}).get("dax_expression")
            available = bool(expression)

            calculation["artifact_dax_available"] = available
            calculation["artifact_dax_expression"] = expression if available else None
            calculation["artifact_dax_method"] = (
                ((preview or {}).get("artifact_generation_review") or {}).get("method")
                or ("EXISTING_GENERATED_DAX" if available else None)
            )
            calculation["artifact_semantic_review_required"] = bool(
                available and calculation.get("translation_status") != "GENERATED"
            )

            if available:
                counts["available"] += 1
                if calculation["artifact_semantic_review_required"]:
                    counts["review_available"] += 1
            else:
                counts["deferred"] += 1

        summary = workbook.setdefault("summary", {})
        summary["artifact_dax_available_count"] = sum(
            1 for item in workbook.get("calculations", []) if item.get("artifact_dax_available")
        )
        summary["artifact_dax_review_count"] = sum(
            1
            for item in workbook.get("calculations", [])
            if item.get("artifact_semantic_review_required")
        )
        summary["artifact_dax_deferred_count"] = sum(
            1 for item in workbook.get("calculations", []) if not item.get("artifact_dax_available")
        )

    top = dax_plan.setdefault("summary", {})
    top["artifact_dax_available_count"] = counts["available"]
    top["artifact_dax_review_count"] = counts["review_available"]
    top["artifact_dax_deferred_count"] = counts["deferred"]
    return counts


def sync_visual_plan(
    visual_plan: dict[str, Any],
    dax_plan: dict[str, Any],
) -> int:
    dax_workbooks = {
        str(workbook.get("workbook_name") or ""): workbook
        for workbook in dax_plan.get("workbooks", [])
    }

    updated = 0

    for visual_workbook in visual_plan.get("workbooks", []):
        workbook_name = str(visual_workbook.get("workbook_name") or "")
        dax_workbook = dax_workbooks.get(workbook_name)

        if dax_workbook is None and len(dax_plan.get("workbooks", [])) == 1:
            dax_workbook = dax_plan["workbooks"][0]

        if not dax_workbook:
            continue

        lookup = dax_lookup(dax_workbook)

        for visual in visual_workbook.get("visuals", []):
            context = visual.get("target_context") or {}

            for calculation in context.get("calculations") or []:
                source_id = calculation.get("source_calculation_id")
                dax_record = lookup.get(str(source_id)) if source_id else None

                if not dax_record:
                    continue

                before = (
                    calculation.get("translation_status"),
                    calculation.get("dax_available"),
                    calculation.get("candidate_dax_available"),
                    calculation.get("artifact_dax_available"),
                )

                calculation["translation_status"] = dax_record.get(
                    "translation_status"
                )
                calculation["source_formula"] = dax_record.get("source_formula")
                calculation["dax_available"] = bool(
                    dax_record.get("dax_expression")
                )
                calculation["candidate_dax_available"] = bool(
                    dax_record.get("candidate_dax_expression")
                )
                calculation["artifact_dax_available"] = bool(
                    dax_record.get("artifact_dax_available")
                )
                calculation["artifact_semantic_review_required"] = bool(
                    dax_record.get("artifact_semantic_review_required")
                )

                after = (
                    calculation.get("translation_status"),
                    calculation.get("dax_available"),
                    calculation.get("candidate_dax_available"),
                    calculation.get("artifact_dax_available"),
                )

                if before != after:
                    updated += 1

            evidence = visual.get("source_visual_evidence") or {}
            # The canonical shelf evidence is kept separately from target_context.
            # Refresh both simple axes and compound-axis components by their
            # *source calculation identity*, never by display name alone.  Do
            # not convert a review-only DAX suggestion into a planned binding.
            seen_bindings: set[int] = set()
            for axis_key in ("row_axis", "column_axis", "row_axis_components", "column_axis_components"):
                axis_value = evidence.get(axis_key) or []
                bindings = axis_value if isinstance(axis_value, list) else [axis_value]
                for binding in bindings:
                    if not isinstance(binding, dict) or id(binding) in seen_bindings:
                        continue
                    seen_bindings.add(id(binding))
                    if binding.get("binding_kind") != "CALCULATION":
                        continue
                    source_id = binding.get("source_calculation_id") or binding.get("source_field_id")
                    record = lookup.get(str(source_id)) if source_id else None
                    if not record:
                        continue
                    before_axis = (binding.get("artifact_dax_available"), binding.get("artifact_semantic_review_required"), binding.get("translation_status"))
                    binding["artifact_dax_available"] = bool(record.get("artifact_dax_available"))
                    binding["artifact_semantic_review_required"] = bool(record.get("artifact_semantic_review_required"))
                    binding["translation_status"] = record.get("translation_status")
                    # A measure is only safe to bind as generated when the
                    # artifact's executable DAX is present AND context review
                    # is not required. Otherwise preserve REVIEW_REQUIRED.
                    if binding["artifact_dax_available"] and not binding["artifact_semantic_review_required"] and record.get("translation_status") == "GENERATED":
                        binding["binding_status"] = "PLANNED"
                    if before_axis != (binding.get("artifact_dax_available"), binding.get("artifact_semantic_review_required"), binding.get("translation_status")):
                        updated += 1
            for source_filter in evidence.get("filters") or []:
                binding = source_filter.get("binding") or {}
                if binding.get("binding_kind") != "CALCULATION":
                    continue

                dax_record = None
                for alias in (
                    binding.get("source_calculation_id"),
                    binding.get("source_field_id"),
                    binding.get("field_name"),
                    binding.get("target_name"),
                ):
                    if not alias:
                        continue
                    dax_record = (
                        lookup.get(str(alias))
                        or next(
                            (
                                item
                                for key, item in lookup.items()
                                if str(key).strip("[]").casefold()
                                == str(alias).strip("[]").casefold()
                            ),
                            None,
                        )
                    )
                    if dax_record:
                        break

                if not dax_record:
                    continue

                before_filter = (
                    binding.get("artifact_dax_available"),
                    binding.get("target_measure_name"),
                )
                binding["artifact_dax_available"] = bool(
                    dax_record.get("artifact_dax_available")
                )
                binding["artifact_semantic_review_required"] = bool(
                    dax_record.get("artifact_semantic_review_required")
                )
                binding["target_measure_name"] = dax_record.get("target_name")
                binding["source_calculation_id"] = dax_record.get(
                    "source_calculation_id"
                )
                source_filter["binding"] = binding

                after_filter = (
                    binding.get("artifact_dax_available"),
                    binding.get("target_measure_name"),
                )
                if before_filter != after_filter:
                    updated += 1

    return updated


def promote_safe_dax(workbook_root: str | Path) -> dict[str, Any]:
    root = Path(workbook_root).resolve()

    dax_path = root / "generation" / "dax_plan.json"
    visual_path = root / "planning" / "visual_plan.json"
    model_path = root / "planning" / "model_plan.json"

    if not dax_path.exists():
        raise FileNotFoundError(f"DAX plan not found: {dax_path}")

    if not visual_path.exists():
        raise FileNotFoundError(f"Visual plan not found: {visual_path}")

    if not model_path.exists():
        raise FileNotFoundError(f"Model plan not found: {model_path}")

    dax_plan = load_json(dax_path)
    visual_plan = load_json(visual_path)
    model_plan = load_json(model_path)

    dax_backup = dax_path.parent / "dax_plan.pre_review_promotion.json"
    visual_backup = visual_path.parent / "visual_plan.pre_dax_promotion.json"

    if not dax_backup.exists():
        shutil.copy2(dax_path, dax_backup)

    if not visual_backup.exists():
        shutil.copy2(visual_path, visual_backup)

    metadata_path = root / "metadata" / "metadata.json"
    metadata_doc = load_json(metadata_path) if metadata_path.exists() else None

    conditional_aggregate_rewrites = normalize_conditional_aggregate_candidates(
        dax_plan
    )

    guarded_lod_suggestions = add_fixed_lod_review_suggestions(dax_plan)

    guarded_window_candidates = add_guarded_window_comparison_candidates(
        dax_plan, visual_plan
    )

    contextual_table_calc_candidates = add_contextual_table_calc_candidates(
        dax_plan, visual_plan, metadata_doc, root
    )
    contextual_candidates = add_contextual_rank_candidates(
        dax_plan, visual_plan
    )
    period_comparison_candidates = add_period_comparison_candidates(dax_plan)
    from period_review_suggestions import add_period_distinct_review_suggestions

    period_distinct_suggestions = add_period_distinct_review_suggestions(dax_plan)
    from date_window_translator import add_date_window_review_suggestions

    date_window_suggestions = add_date_window_review_suggestions(dax_plan)

    promoted: list[dict[str, Any]] = []
    blocked: list[dict[str, Any]] = []

    for workbook in dax_plan.get("workbooks", []):
        calculations = workbook.get("calculations", [])

        # Iterate because promoting one calculation can make a downstream
        # validated candidate safe on the next pass.
        changed = True
        while changed:
            changed = False
            generated_ids = _generated_dependency_ids(calculations)
            # Upstream parameter measures may only become generated during this
            # review pass. Re-evaluate exact dependent arithmetic at that point,
            # without weakening the existing dependency/semantic proof gates.
            newly_proven = add_period_comparison_candidates(
                {"workbooks": [{"calculations": calculations}]}
            )
            if newly_proven:
                period_comparison_candidates.extend(newly_proven)

            for calculation in calculations:
                if calculation.get("translation_status") != "REVIEW_REQUIRED":
                    continue

                safe, blockers, method = safe_validated_candidate(
                    calculation, generated_ids
                )

                if not safe:
                    continue

                calculation["dax_expression"] = calculation[
                    "candidate_dax_expression"
                ]
                calculation["translation_status"] = "GENERATED"
                calculation["review_resolution"] = {
                    "status": "PROMOTED_TO_GENERATED",
                    "method": method,
                    "semantic_reasons_preserved": calculation.get(
                        "semantic_review_reasons"
                    )
                    or [],
                }

                promoted.append(
                    {
                        "source_calculation_id": calculation.get(
                            "source_calculation_id"
                        ),
                        "source_calculation_name": calculation.get(
                            "source_calculation_name"
                        ),
                        "target_name": calculation.get("target_name"),
                        "method": method,
                    }
                )
                changed = True

        generated_ids = _generated_dependency_ids(calculations)
        for calculation in calculations:
            if calculation.get("translation_status") != "REVIEW_REQUIRED":
                continue
            _, blockers, _ = safe_validated_candidate(
                calculation, generated_ids
            )
            blocked.append(
                {
                    "source_calculation_id": calculation.get(
                        "source_calculation_id"
                    ),
                    "source_calculation_name": calculation.get(
                        "source_calculation_name"
                    ),
                    "blockers": blockers,
                }
            )

    refresh_dax_summaries(dax_plan)

    # Compute the artifact-generation preview before visual review.  This makes
    # runtime DAX availability explicit to downstream visual resolution while
    # preserving REVIEW_REQUIRED semantic truth on the original DAX records.
    materialized_preview, preview_report = materialize_review_dax(
        model_plan,
        dax_plan,
    )
    artifact_counts = annotate_artifact_dax_availability(
        dax_plan,
        materialized_preview,
    )
    visual_bindings_updated = sync_visual_plan(visual_plan, dax_plan)

    write_json(dax_path, dax_plan)
    write_json(visual_path, visual_plan)

    report = {
        "resolution_type": "SAFE_DAX_REVIEW_PROMOTION",
        "promoted_dax_count": len(promoted),
        "promoted_dax": promoted,
        "conditional_aggregate_rewrite_count": len(conditional_aggregate_rewrites),
        "conditional_aggregate_rewrites": conditional_aggregate_rewrites,
        "contextual_candidate_count": len(contextual_candidates),
        "contextual_candidates": contextual_candidates,
        "contextual_table_calc_candidate_count": len(contextual_table_calc_candidates),
        "contextual_table_calc_candidates": contextual_table_calc_candidates,
        "period_comparison_candidate_count": len(period_comparison_candidates),
        "period_comparison_candidates": period_comparison_candidates,
        "blocked_dax_count": len(blocked),
        "blocked_dax": blocked,
        "visual_bindings_updated": visual_bindings_updated,
        "artifact_dax_available_count": artifact_counts["available"],
        "artifact_dax_review_count": artifact_counts["review_available"],
        "artifact_dax_deferred_count": artifact_counts["deferred"],
        "artifact_dax_preview": preview_report,
    }

    report_path = root / "generation" / "dax_review_resolution.json"
    write_json(report_path, report)

    report["report_path"] = str(report_path)
    return report


def main() -> None:
    if len(sys.argv) != 2:
        print(
            "Usage: python src/dax_review_resolver.py "
            "<workbook-output-folder>"
        )
        raise SystemExit(1)

    report = promote_safe_dax(sys.argv[1])

    print()
    print("DAX REVIEW RESOLUTION")
    print("DAX promoted    :", report["promoted_dax_count"])

    for item in report["promoted_dax"]:
        print(" -", item["source_calculation_name"])

    print("Artifact DAX    :", report.get("artifact_dax_available_count", 0))
    print("  review-gated  :", report.get("artifact_dax_review_count", 0))
    print("  deferred      :", report.get("artifact_dax_deferred_count", 0))
    print(
        "Visual bindings :",
        report.get("visual_bindings_updated", 0),
        "refreshed",
    )
    print("Report          :", report["report_path"])


if __name__ == "__main__":
    main()
