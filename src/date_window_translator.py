"""Generic translation of 'last complete N months' date-window flags.

Recognised shape (any calculation name, any date column, any month count N):

    [Date] >= DATEADD("month", -N, DATETRUNC("month", {MAX([Date])}))
    AND [Date] < DATETRUNC("month", {MAX([Date])})

The window is computed from the data's own latest date at refresh time, not from fixed
dates. The output is a DAX calculated column, marked review-only: a person confirms it
before anything depends on it.
"""
from __future__ import annotations

import re
from typing import Any

METHOD = "REVIEW_ONLY_DATE_WINDOW_FLAG"

_FORMULA = re.compile(
    r"""^\s*\[(?P<date1>[^\]]+)\]\s*>=\s*DATEADD\s*\(\s*["']month["']\s*,\s*-\s*(?P<n>\d+)\s*,\s*"""
    r"""DATETRUNC\s*\(\s*["']month["']\s*,\s*\{\s*MAX\s*\(\s*\[(?P<date2>[^\]]+)\]\s*\)\s*\}\s*\)\s*\)\s*"""
    r"""AND\s*\[(?P<date3>[^\]]+)\]\s*<\s*DATETRUNC\s*\(\s*["']month["']\s*,\s*\{\s*MAX\s*\(\s*\[(?P<date4>[^\]]+)\]\s*\)\s*\}\s*\)\s*$""",
    re.IGNORECASE | re.DOTALL,
)


def normalise(formula: str) -> str:
    return " ".join(str(formula or "").split())


def match_window_flag(formula: str) -> dict[str, Any] | None:
    """Return the date column and month count if the formula has the window shape, else None."""
    match = _FORMULA.match(normalise(formula))
    if not match:
        return None
    dates = {match.group("date1"), match.group("date2"), match.group("date3"), match.group("date4")}
    if len(dates) != 1:  # all four references must be the same date column
        return None
    return {"date_column": dates.pop(), "months_back": int(match.group("n"))}


def window_flag_dax(table: str, date_column: str, months_back: int) -> str:
    """DAX calculated-column expression for the window, computed from the table's own latest date."""
    t = f"'{table}'"
    d = f"{t}[{date_column}]"
    return (
        f"VAR MaxDate = CALCULATE(MAX({d}), ALL({t}))\n"
        f"VAR StartOfMonth = DATE(YEAR(MaxDate), MONTH(MaxDate), 1)\n"
        f"RETURN AND({d} >= EDATE(StartOfMonth, -{months_back}), {d} < StartOfMonth)"
    )


def add_date_window_review_suggestions(dax_plan: dict[str, Any]) -> list[dict[str, Any]]:
    """Attach review-only window-flag suggestions. Calculations that already have a formula are left alone."""
    added: list[dict[str, Any]] = []
    for workbook in dax_plan.get("workbooks", []) or []:
        calculations = [c for c in workbook.get("calculations", []) or [] if isinstance(c, dict)]
        for calc in calculations:
            if calc.get("candidate_dax_expression") or calc.get("review_suggestion_dax_expression"):
                continue
            shape = match_window_flag(calc.get("source_formula") or "")
            if not shape:
                continue
            ref = _date_reference(calc, shape["date_column"])
            if not ref:
                continue
            table, column = ref
            calc["review_suggestion_dax_expression"] = window_flag_dax(table, column, shape["months_back"])
            calc["review_suggestion_context"] = {
                "method": METHOD,
                "axis_reference": "",
                "semantic_equivalence_proven": False,
                "review_notes": (
                    f"Flags rows in the last {shape['months_back']} complete month(s) of "
                    f"'{table}'[{column}], using the latest date in the data. Confirm the window "
                    "and that the Tableau calculation uses the same month definition."
                ),
            }
            added.append({"source_calculation_name": calc.get("source_calculation_name"), "method": METHOD})
    return added


def _date_reference(calc: dict[str, Any], source_name: str) -> tuple[str, str] | None:
    wanted = source_name.strip().casefold()
    for field in calc.get("referenced_fields") or []:
        if not isinstance(field, dict):
            continue
        names = {str(field.get("source_field_name") or "").strip("[]").casefold(),
                 str(field.get("target_column") or "").casefold()}
        if wanted in names and field.get("target_table") and field.get("target_column"):
            return str(field["target_table"]), str(field["target_column"])
    return None
