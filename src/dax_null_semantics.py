"""Match Tableau's null handling for conditional counts.

Tableau's ``COUNTD(IF <cond> THEN [x] END)`` returns 0 when no row matches.  The equivalent
``CALCULATE(DISTINCTCOUNT(...), FILTER(...))`` returns BLANK in DAX, and a Power BI visual drops
a category whose measure is BLANK, so a group with no matches disappears from a chart while
Tableau shows it with 0.

Rule: when the Tableau formula uses COUNT / COUNTD, a ``CALCULATE`` whose first
argument is a count aggregation gets ``+ 0``.  Nothing else is touched.
"""

from __future__ import annotations

import re
from typing import Any

COUNT_FUNCTIONS = ("DISTINCTCOUNTNOBLANK", "DISTINCTCOUNT", "COUNTROWS", "COUNTA", "COUNTX", "COUNT")
_CALC = re.compile(r"\bCALCULATE\s*\(", re.IGNORECASE)
_COUNT_FIRST_ARG = re.compile(r"\s*(?:" + "|".join(COUNT_FUNCTIONS) + r")\s*\(", re.IGNORECASE)
_SOURCE_COUNT = re.compile(r"\bCOUNTD?\s*\(", re.IGNORECASE)


def _matching_paren(text: str, open_index: int) -> int:
    """Index of the ')' closing the '(' at open_index, ignoring strings; -1 if unbalanced."""

    depth = 0
    in_string = False
    i = open_index
    while i < len(text):
        ch = text[i]
        if in_string:
            if ch == '"':
                if i + 1 < len(text) and text[i + 1] == '"':
                    i += 1
                else:
                    in_string = False
        elif ch == '"':
            in_string = True
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1


def coalesce_conditional_counts(expression: str) -> tuple[str, int]:
    """Wrap count-based CALCULATE calls as ``(CALCULATE(...) + 0)``.  Returns (text, n)."""

    result: list[str] = []
    position = 0
    changed = 0
    while True:
        match = _CALC.search(expression, position)
        if not match:
            result.append(expression[position:])
            break
        open_index = match.end() - 1
        close_index = _matching_paren(expression, open_index)
        if close_index < 0:
            result.append(expression[position:])
            break
        inner = expression[open_index + 1 : close_index]
        already = re.match(r"\s*\+\s*0\b", expression[close_index + 1 :]) is not None
        wrapped_already = expression[:match.start()].rstrip().endswith("(") and already
        if _COUNT_FIRST_ARG.match(inner) and not already and not wrapped_already:
            result.append(expression[position : match.start()])
            result.append("(" + expression[match.start() : close_index + 1] + " + 0)")
            changed += 1
        else:
            result.append(expression[position : close_index + 1])
        position = close_index + 1
    return "".join(result), changed


def apply_tableau_count_semantics(dax_plan: dict[str, Any]) -> list[dict[str, Any]]:
    """Apply the rule to measures whose Tableau source formula counts rows."""

    applied: list[dict[str, Any]] = []
    for workbook in dax_plan.get("workbooks", []):
        if not isinstance(workbook, dict):
            continue
        for calc in workbook.get("calculations", []):
            if not isinstance(calc, dict):
                continue
            object_type = (
                calc.get("planned_target_object_type")
                or calc.get("target_object_type")
                or calc.get("role")
                or ""
            )
            if str(object_type).casefold() != "measure":
                continue
            if not _SOURCE_COUNT.search(str(calc.get("source_formula") or "")):
                continue
            touched = 0
            for key in ("dax_expression", "artifact_dax_expression", "candidate_dax_expression"):
                expression = calc.get(key)
                if isinstance(expression, str) and expression:
                    updated, count = coalesce_conditional_counts(expression)
                    if count:
                        calc[key] = updated
                        touched = max(touched, count)
            if touched:
                applied.append(
                    {
                        "target_name": calc.get("target_name"),
                        "rule": "TABLEAU_COUNT_RETURNS_ZERO_NOT_BLANK",
                        "calculate_calls_wrapped": touched,
                    }
                )
    return applied
