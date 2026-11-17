"""Review-only suggestions for year-filtered distinct counts (PY/CY customers and orders).

Pattern: a Tableau calculation of the form
    IF YEAR([Date]) = [Parameters].[P] THEN [Column] END
that is used as a distinct count. The suggestion uses the year-parameter expression that the
same workbook already translated for its CY/PY measures, so it stays consistent with them.

A suggestion is never promoted into the model automatically: it is stored with
semantic_equivalence_proven = False and the calculation keeps its REVIEW status.
"""
from __future__ import annotations

import re
from typing import Any

PERIOD_DISTINCT = re.compile(
    r"IF\s+YEAR\s*\(\s*\[(?P<date>[^\]]+)\]\s*\)\s*=\s*\[Parameters\]\.\[(?P<param>[^\]]+)\]"
    r"(?:\s*-\s*(?P<offset>\d+))?\s*"
    r"THEN\s*\[(?P<col>[^\]]+)\]\s*END",
    re.IGNORECASE,
)
METHOD = "REVIEW_ONLY_PERIOD_DISTINCT_COUNT"


def _formula(calc: dict[str, Any]) -> str:
    return " ".join(str(calc.get("source_formula") or "").split())


def _parameter_expression(calculations: list[dict[str, Any]], param: str) -> str | None:
    """The year-parameter expression already translated in this workbook, e.g. SELECTEDVALUE(...)."""
    wanted = f"[Parameters].[{param}]".casefold()
    for calc in calculations:
        if _formula(calc).casefold() == wanted and calc.get("candidate_dax_expression"):
            return str(calc["candidate_dax_expression"])
    return None


def _field_reference(calc: dict[str, Any], source_name: str) -> tuple[str, str] | None:
    """(table, column) for a field this calculation references, from the plan's referenced_fields."""
    wanted = source_name.strip().casefold()
    for field in calc.get("referenced_fields") or []:
        if not isinstance(field, dict):
            continue
        names = {str(field.get("source_field_name") or "").strip("[]").casefold(),
                 str(field.get("target_column") or "").casefold()}
        if wanted in names and field.get("target_table") and field.get("target_column"):
            return str(field["target_table"]), str(field["target_column"])
    return None


def add_period_distinct_review_suggestions(dax_plan: dict[str, Any]) -> list[dict[str, Any]]:
    """Attach review-only distinct-count suggestions to matching calculations. Returns what was added."""
    added: list[dict[str, Any]] = []
    for workbook in dax_plan.get("workbooks", []) or []:
        calculations = [c for c in workbook.get("calculations", []) or [] if isinstance(c, dict)]
        for calc in calculations:
            if calc.get("candidate_dax_expression") or calc.get("review_suggestion_dax_expression"):
                continue
            match = PERIOD_DISTINCT.fullmatch(_formula(calc))
            if not match:
                continue
            param_expr = _parameter_expression(calculations, match.group("param"))
            if param_expr and match.group("offset"):
                param_expr = f"({param_expr} - {int(match.group('offset'))})"
            col, date = match.group("col"), match.group("date")
            col_ref = _field_reference(calc, col)
            date_ref = _field_reference(calc, date)
            if not param_expr or not col_ref or not date_ref or col_ref[0] != date_ref[0]:
                continue
            table = col_ref[0]
            dax = (
                f"CALCULATE(DISTINCTCOUNTNOBLANK('{table}'[{col_ref[1]}]), "
                f"FILTER('{table}', YEAR('{table}'[{date_ref[1]}]) = {param_expr}))"
            )
            calc["review_suggestion_dax_expression"] = dax
            calc["review_suggestion_context"] = {
                "method": METHOD,
                "axis_reference": "",
                "semantic_equivalence_proven": False,
                "review_notes": (
                    f"Counts distinct {col} for the year selected in the parameter. Confirm the date "
                    "column and that the Tableau calculation is only used as a distinct count."
                ),
            }
            added.append({"source_calculation_name": calc.get("source_calculation_name"), "method": METHOD})
    return added
