"""Deterministic translation of parameter-driven period aggregates.

Covers one exact, generic Tableau pattern: an aggregate whose argument is a conditional on
the year of a date column compared with a numeric parameter, optionally shifted by a constant::

    SUM(IF YEAR([Date]) = [Parameters].[P] - 1 THEN [Amount] END)
    COUNTD(IF YEAR([Date]) = [Parameters].[P] THEN [Customer ID] END)

Translated to DAX with the parameter's selected value and a row filter that keeps the
user's other filters::

    CALCULATE(SUM('T'[Amount]), FILTER('T', YEAR('T'[Date]) = SELECTEDVALUE('P'[Value]) - 1))

Only this exact shape is translated.  A row-level conditional that Tableau aggregates later
in another calculation (for example ``IF YEAR([Date]) = [Parameters].[P] THEN [Id] END``
consumed by ``COUNTD``) has no aggregate of its own, so it is left for review: its meaning
depends on the consumer.
"""

from __future__ import annotations

import re
from typing import Any

_PATTERN = re.compile(
    r"^(?P<agg>SUM|AVG|COUNT|COUNTD|MIN|MAX)\s*\(\s*IF\s+YEAR\s*\(\s*\[(?P<date>[^\]]+)\]\s*\)\s*=\s*"
    r"\[Parameters\]\.\[(?P<param>[^\]]+)\]\s*(?:(?P<op>[+-])\s*(?P<k>\d+))?\s+THEN\s+"
    r"\[(?P<arg>[^\]]+)\]\s+(?:ELSE\s+NULL\s+)?END\s*\)$",
    re.IGNORECASE,
)
_DAX_AGG = {
    "SUM": "SUM",
    "AVG": "AVERAGE",
    "COUNT": "COUNTA",
    "COUNTD": "DISTINCTCOUNTNOBLANK",
    "MIN": "MIN",
    "MAX": "MAX",
}
METHOD = "TABLEAU_PERIOD_COMPARISON_DAX"
PROOF = [
    "EXACT_YEAR_PARAMETER_AGGREGATE_PATTERN",
    "PLANNED_NUMERIC_PARAMETER",
    "SINGLE_DATE_COLUMN",
]


# Tableau permits either side of an equality to hold the parameter.  The
# reversed form is mathematically identical for the exact YEAR comparison,
# but do not reorder inequalities, arbitrary expressions, or other date parts.
_REVERSED_YEAR_CONDITION = re.compile(
    r"^(?P<prefix>(?:IF\s+)?)(?P<parameter>\[Parameters\]\.\[[^\]]+\]"
    r"(?:\s*[+-]\s*\d+)?)\s*=\s*"
    r"(?P<year>YEAR\s*\(\s*\[[^\]]+\]\s*\))(?P<suffix>\s+THEN\s+.*)$",
    re.IGNORECASE,
)


def _normalize_year_equality(formula: str) -> str:
    """Normalize only a complete IF condition with commuted YEAR equality."""
    text = " ".join(str(formula or "").split())
    # The aggregate case has an IF inside parentheses; find that exact segment.
    if_match = re.search(r"\bIF\s+", text, re.IGNORECASE)
    if if_match is None:
        return text
    head, tail = text[:if_match.start()], text[if_match.start():]
    match = _REVERSED_YEAR_CONDITION.fullmatch(tail)
    if match is None:
        return text
    return (head + match.group("prefix") + match.group("year") + " = "
            + match.group("parameter") + match.group("suffix"))


def _row_period_match(formula: str):
    return _ROW_CONDITIONAL.fullmatch(_normalize_year_equality(formula))


def _field(fields: list[dict[str, Any]], column: str) -> dict[str, Any] | None:
    """Resolve a Tableau *source* field, not its potentially renamed PBIX column.

    The canonical source ID is authoritative. A target-column fallback is safe
    only when a source identity is absent; otherwise it could bind a different
    Tableau field that happens to share the renamed Power BI column name.
    Ambiguous matches must remain in review, not be guessed.
    """
    wanted = column.strip().casefold()
    candidates = [
        f for f in fields
        if isinstance(f, dict) and f.get("target_reference") and f.get("mapping_status") in (None, "PLANNED")
    ]
    def source_match(f: dict[str, Any]) -> bool:
        source_id = str(f.get("source_field_id") or "").strip().strip("[]").casefold()
        source_name = str(f.get("source_field_name") or "").strip().strip("[]").casefold()
        return wanted in {source_id, source_name}
    matches = [f for f in candidates if source_match(f)]
    if len(matches) == 1:
        return matches[0]
    if matches:
        return None
    # Older plans sometimes have only target metadata. Do not fall back to a
    # target name if the source identity is present and disagrees.
    fallback = [
        f for f in candidates
        if not f.get("source_field_id") and not f.get("source_field_name")
        and str(f.get("target_column") or "").strip().casefold() == wanted
    ]
    return fallback[0] if len(fallback) == 1 else None


def _parameter(parameters: list[dict[str, Any]], name: str) -> dict[str, Any] | None:
    wanted = f"[{name}]"
    matches = [p for p in parameters if isinstance(p, dict) and str(p.get("source_parameter_id")) == wanted]
    return matches[0] if len(matches) == 1 else None


def translate_period_aggregate(
    formula: str,
    referenced_fields: list[dict[str, Any]],
    referenced_parameters: list[dict[str, Any]],
) -> str | None:
    """DAX for the exact period-aggregate pattern, or None when the pattern does not apply."""

    text = " ".join(str(formula or "").split())
    match = _PATTERN.fullmatch(_normalize_year_equality(text))
    if not match:
        return None

    date_field = _field(referenced_fields, match.group("date"))
    arg_field = _field(referenced_fields, match.group("arg"))
    if not date_field or not arg_field:
        return None
    if date_field.get("target_table") != arg_field.get("target_table"):
        return None  # the filter and the aggregated column must come from one table

    if match.group("agg").upper() in {"MIN", "MAX"}:
        # MIN/MAX of a typed numeric/date field is well defined in both tools.
        # A string collation could differ between Tableau and Power BI; do not
        # guess when the source type is unavailable or textual.
        source_type = str(arg_field.get("source_datatype") or arg_field.get("datatype") or "").casefold()
        if source_type not in {"integer", "int", "real", "float", "double", "decimal", "number", "date", "datetime", "timestamp"}:
            return None

    parameter = _parameter(referenced_parameters, match.group("param"))
    if not parameter:
        return None
    if parameter.get("target_binding_status") != "PLANNED":
        return None
    if parameter.get("target_strategy") != "POWER_BI_NUMERIC_PARAMETER":
        return None  # only numeric (integer year) parameters are compared as numbers

    table = str(date_field["target_table"])
    table_ref = "'" + table.replace("'", "''") + "'"
    offset = ""
    if match.group("op"):
        offset = f" {match.group('op')} {int(match.group('k'))}"

    aggregate = _DAX_AGG[match.group("agg").upper()]
    # Tableau parameters have an explicit current/default value.  Power BI's
    # disconnected parameter slicer can begin with no selected filter, in which
    # case SELECTEDVALUE without a fallback is BLANK and all period comparisons
    # become blank.  Apply the original numeric default only when supplied and
    # proven valid against the parameter's allowed discrete values/range.
    reference = parameter["target_reference"]
    selected = f"SELECTEDVALUE({reference})"
    default = parameter.get("default_value")
    if type(default) is int and 1000 <= default <= 9999:
        allowed = parameter.get("allowed_values")
        year_is_allowed = (allowed is None or
                           (isinstance(allowed, list) and default in allowed))
        bounds = parameter.get("range")
        if isinstance(bounds, dict):
            lower = bounds.get("min", bounds.get("minimum"))
            upper = bounds.get("max", bounds.get("maximum"))
            if isinstance(lower, (int, float)) and default < lower:
                year_is_allowed = False
            if isinstance(upper, (int, float)) and default > upper:
                year_is_allowed = False
        if year_is_allowed:
            # A disconnected Tableau parameter represents exactly one year. In
            # Power BI, a multi-select slicer must not silently fall back to
            # the Tableau default and report incorrect CY/PY totals.
            # Only an unfiltered slicer uses the source workbook default.
            selected = (
                f"IF(HASONEVALUE({reference}), SELECTEDVALUE({reference}), "
                f"IF(ISFILTERED({reference}), BLANK(), {default}))"
            )
    return (
        f"CALCULATE({aggregate}({arg_field['target_reference']}), "
        f"FILTER({table_ref}, YEAR({date_field['target_reference']}) = {selected}{offset}))"
    )


# Tableau frequently separates a row-level conditional from its aggregate:
#   [CY Customer] = IF YEAR([Date]) = [Parameters].[Year] THEN [ID] END
#   COUNTD([CY Customer])
# The row expression must NOT become a SELECTEDVALUE measure. Instead its
# consuming aggregate can be converted to a filtered physical-column aggregate.
_ROW_CONDITIONAL = re.compile(
    r"^IF\s+YEAR\s*\(\s*\[(?P<date>[^\]]+)\]\s*\)\s*=\s*"
    r"\[Parameters\]\.\[(?P<param>[^\]]+)\]\s*"
    r"(?:(?P<op>[+-])\s*(?P<k>\d+))?\s+THEN\s+"
    r"\[(?P<arg>[^\]]+)\]\s+(?:ELSE\s+NULL\s+)?END$", re.IGNORECASE
)
_WRAPPED_AGG = re.compile(r"^\{?\s*(?P<agg>COUNTD|COUNT|SUM|AVG|MIN|MAX)\s*\(\s*(?P<ref>\[[^\]]+\])\s*\)\s*\}?$", re.IGNORECASE)


# A FIXED latest-year expression is a row-level calculation in Tableau. It
# becomes a Power BI measure only at a proven aggregate usage site. The FIXED
# year is evaluated independently of report dimension filters, while the
# aggregate preserves normal category and date filters.
_FIXED_YEAR_ROW = re.compile(
    r"^IF\s+YEAR\s*\(\s*\[(?P<date>[^\]]+)\]\s*\)\s*=\s*"
    r"\{\s*FIXED\s*:\s*MAX\s*\(\s*YEAR\s*\(\s*\[(?P<fixed_date>[^\]]+)\]\s*\)\s*\)"
    r"\s*(?P<offset>-\s*1)?\s*\}\s+THEN\s+\[(?P<arg>[^\]]+)\]"
    r"\s+(?:ELSE\s+NULL\s+)?END$", re.IGNORECASE,
)


def _translate_fixed_latest_year_aggregate(child: dict[str, Any], agg: str) -> str | None:
    match = _FIXED_YEAR_ROW.fullmatch(" ".join(str(child.get("source_formula") or "").split()))
    if not match or match.group("date").casefold() != match.group("fixed_date").casefold():
        return None
    date = _field(child.get("referenced_fields") or [], match.group("date"))
    metric = _field(child.get("referenced_fields") or [], match.group("arg"))
    if not date or not metric or not date.get("target_table") or date.get("target_table") != metric.get("target_table"):
        return None
    date_ref, metric_ref = date.get("target_reference"), metric.get("target_reference")
    table = str(date["target_table"]).replace("'", "''")
    if not re.fullmatch(r"'(?:(?:[^']|'')+)'\[[^\]]+\]", str(date_ref)):
        return None
    if not re.fullmatch(r"'(?:(?:[^']|'')+)'\[[^\]]+\]", str(metric_ref)):
        return None
    if str(date.get("source_id") or "") != str(metric.get("source_id") or ""):
        return None
    agg = agg.upper()
    if agg in {"MIN", "MAX", "SUM", "AVG"}:
        dtype = str(metric.get("source_datatype") or metric.get("datatype") or "").casefold()
        if dtype not in {"integer", "int", "real", "float", "double", "decimal", "number"}:
            return None
    dax_agg = _DAX_AGG.get(agg)
    if not dax_agg:
        return None
    offset = " - 1" if match.group("offset") else ""
    return (
        f"VAR __LatestYear = MAXX(ALL('{table}'), YEAR({date_ref}))\n"
        f"RETURN CALCULATE({dax_agg}({metric_ref}), "
        f"KEEPFILTERS(FILTER(ALL({date_ref}), YEAR({date_ref}) = __LatestYear{offset})))"
    )


def translate_wrapped_period_aggregate(
    calculation: dict[str, Any],
    source_calculations: dict[str, dict[str, Any]],
) -> str | None:
    """Translate a proven aggregate(row-level IF) without a scalar ID measure.

    COUNTD, COUNT, SUM, AVG, MIN and MAX are supported when the source explicitly requests
    that aggregate and the original conditional resolves to two unique physical
    columns in one table and one planned numeric parameter. Tableau COUNT counts
    non-null rows even for text columns, hence DAX COUNTA (not numeric COUNT).
    Other aggregates stay review-gated. Bindings come from the referenced source calculation.
    """
    outer = _WRAPPED_AGG.fullmatch(" ".join(str(calculation.get("source_formula") or "").split()))
    if not outer or outer.group("agg").upper() not in {"COUNTD", "SUM", "COUNT", "AVG", "MIN", "MAX"}:
        return None
    child = source_calculations.get(outer.group("ref"))
    if not child:
        return None
    inner = _row_period_match(" ".join(str(child.get("source_formula") or "").split()))
    if not inner:
        return _translate_fixed_latest_year_aggregate(child, outer.group("agg"))
    # Reuse the existing exact-pattern translator and its checks for unique,
    # same-table physical fields and a planned numeric parameter.
    formula = (
        f"{outer.group('agg').upper()}(IF YEAR([{inner.group('date')}]) = "
        f"[Parameters].[{inner.group('param')}]"
        + (f" {inner.group('op')} {inner.group('k')}" if inner.group('op') else "")
        + f" THEN [{inner.group('arg')}] END)"
    )
    return translate_period_aggregate(
        formula, child.get("referenced_fields") or [],
        child.get("referenced_parameters") or [],
    )


_PERIOD_PERCENT_DIFF = re.compile(
    r"^\(\s*COUNTD\s*\(\s*(\[[^\]]+\])\s*\)\s*-\s*"
    r"COUNTD\s*\(\s*(\[[^\]]+\])\s*\)\s*\)\s*/\s*"
    r"COUNTD\s*\(\s*(\[[^\]]+\])\s*\)$", re.IGNORECASE
)


def translate_period_distinct_count_difference(
    calculation: dict[str, Any],
    source_calculations: dict[str, dict[str, Any]],
) -> str | None:
    """Convert (COUNTD(CY) - COUNTD(PY))/COUNTD(PY) when each is proven.

    The denominator must reference the same source calculation as the
    subtrahend; otherwise the formula is not the recognized comparison.
    """
    formula = " ".join(str(calculation.get("source_formula") or "").split())
    m = _PERIOD_PERCENT_DIFF.fullmatch(formula)
    if not m or m.group(2) != m.group(3):
        return None
    current = translate_wrapped_period_aggregate(
        {"source_formula": f"COUNTD({m.group(1)})"}, source_calculations
    )
    previous = translate_wrapped_period_aggregate(
        {"source_formula": f"COUNTD({m.group(2)})"}, source_calculations
    )
    if not current or not previous:
        return None
    # A ratio only compares periods of one metric on the same date axis and
    # disconnected parameter. Different source bindings can produce plausible
    # but semantically unrelated numbers; keep those cases in review.
    current_child = source_calculations.get(m.group(1)) or {}
    previous_child = source_calculations.get(m.group(2)) or {}
    cy = _row_period_match(" ".join(str(current_child.get("source_formula") or "").split()))
    py = _row_period_match(" ".join(str(previous_child.get("source_formula") or "").split()))
    if not cy or not py:
        return None
    if (cy.group("date").casefold(), cy.group("param").casefold(), cy.group("arg").casefold()) != (
        py.group("date").casefold(), py.group("param").casefold(), py.group("arg").casefold()
    ):
        return None
    cy_date = _field(current_child.get("referenced_fields") or [], cy.group("date"))
    py_date = _field(previous_child.get("referenced_fields") or [], py.group("date"))
    cy_arg = _field(current_child.get("referenced_fields") or [], cy.group("arg"))
    py_arg = _field(previous_child.get("referenced_fields") or [], py.group("arg"))
    cy_param = _parameter(current_child.get("referenced_parameters") or [], cy.group("param"))
    py_param = _parameter(previous_child.get("referenced_parameters") or [], py.group("param"))
    if any(x is None for x in (cy_date, py_date, cy_arg, py_arg, cy_param, py_param)):
        return None
    if (cy_date["target_reference"] != py_date["target_reference"] or
        cy_arg["target_reference"] != py_arg["target_reference"] or
        cy_param["target_reference"] != py_param["target_reference"]):
        return None
    offset = lambda x: int(x.group("k") or 0) * (-1 if x.group("op") == "-" else 1)
    if offset(cy) == offset(py):
        return None  # identical periods are not a period-over-period comparison
    return f"DIVIDE(({current}) - ({previous}), ({previous}))"



# Aggregate-level period variance: (SUM(CY) - SUM(PY)) / SUM(PY).
# The row-level IF expressions are inlined into the aggregates instead of
# promoted as scalar measures. Only a fully proven, single-source comparison
# of the SAME metric and parameter is eligible.
_PERIOD_SUM_PERCENT_DIFF = re.compile(
    r"^\(\s*SUM\s*\(\s*(\[[^\]]+\])\s*\)\s*-\s*"
    r"SUM\s*\(\s*(\[[^\]]+\])\s*\)\s*\)\s*/\s*"
    r"SUM\s*\(\s*(\[[^\]]+\])\s*\)$", re.IGNORECASE
)


def translate_period_sum_difference(
    calculation: dict[str, Any], source_calculations: dict[str, dict[str, Any]]
) -> str | None:
    """Translate exact SUM-period percent variance with source-binding proof.

    A direct expression with different denominator, same period, different
    metric, mismatched physical tables, or mismatched year parameter remains
    review-required. This does not assume Tableau calc names imply semantics.
    """
    formula = " ".join(str(calculation.get("source_formula") or "").split())
    match = _PERIOD_SUM_PERCENT_DIFF.fullmatch(formula)
    if not match or match.group(2) != match.group(3):
        return None
    current_ref, previous_ref = match.group(1), match.group(2)
    if current_ref == previous_ref:
        return None
    children = [source_calculations.get(ref) for ref in (current_ref, previous_ref)]
    if any(not isinstance(child, dict) for child in children):
        return None
    signatures = []
    physical_bindings = []
    for child in children:
        inner = _row_period_match(
            " ".join(str(child.get("source_formula") or "").split())
        )
        if not inner:
            return None
        fields = child.get("referenced_fields") or []
        date = _field(fields, inner.group("date"))
        value = _field(fields, inner.group("arg"))
        parameter = _parameter(child.get("referenced_parameters") or [], inner.group("param"))
        if not date or not value or not parameter:
            return None
        if date.get("target_table") != value.get("target_table"):
            return None
        offset = int(inner.group("k") or 0) * (-1 if inner.group("op") == "-" else 1)
        signatures.append((inner.group("date").casefold(), inner.group("param").casefold(), inner.group("arg").casefold(), offset))
        physical_bindings.append((date.get("target_reference"), value.get("target_reference"), parameter.get("target_reference"), date.get("source_id"), value.get("source_id")))
    if signatures[0][:3] != signatures[1][:3] or signatures[0][3] == signatures[1][3]:
        return None
    if physical_bindings[0] != physical_bindings[1]:
        return None
    current = translate_wrapped_period_aggregate(
        {"source_formula": f"SUM({current_ref})"}, source_calculations
    )
    previous = translate_wrapped_period_aggregate(
        {"source_formula": f"SUM({previous_ref})"}, source_calculations
    )
    if not current or not previous:
        return None
    return f"DIVIDE(({current}) - ({previous}), ({previous}))"


# Exact algebraic pattern only: SUM(period row expression) divided by
# COUNTD(period row expression). Inlining both avoids treating the intermediate
# Tableau row-level IF as an invalid scalar DAX measure. No other operation,
# arbitrary expressions, or unproven field bindings are rewritten.
_PERIOD_SUM_PER_DISTINCT = re.compile(
    r"^SUM\s*\(\s*(\[[^\]]+\])\s*\)\s*/\s*COUNTD\s*\(\s*(\[[^\]]+\])\s*\)$",
    re.IGNORECASE,
)


def translate_period_sum_per_distinct(
    calculation: dict[str, Any],
    source_calculations: dict[str, dict[str, Any]],
) -> str | None:
    formula = " ".join(str(calculation.get("source_formula") or "").split())
    match = _PERIOD_SUM_PER_DISTINCT.fullmatch(formula)
    if not match:
        return None
    numerator = translate_wrapped_period_aggregate(
        {"source_formula": f"SUM({match.group(1)})"}, source_calculations
    )
    denominator = translate_wrapped_period_aggregate(
        {"source_formula": f"COUNTD({match.group(2)})"}, source_calculations
    )
    if not numerator or not denominator:
        return None
    # Both periods must use the same year predicate and numeric parameter.
    # Never automatically divide current-year sales by prior-year customers.
    def period_signature(ref: str) -> tuple[str, str, str, str] | None:
        child = source_calculations.get(ref)
        if not child:
            return None
        inner = _row_period_match(" ".join(str(child.get("source_formula") or "").split()))
        if not inner:
            return None
        return (inner.group("date"), inner.group("param"), inner.group("op") or "", inner.group("k") or "")

    if period_signature(match.group(1)) != period_signature(match.group(2)):
        return None
    # The same Tableau alias is not proof of the same physical date/table:
    # the two row expressions may originate from different data sources.
    # Their resolved date, value and parameter bindings must agree as well.
    left = source_calculations.get(match.group(1)) or {}
    right = source_calculations.get(match.group(2)) or {}
    left_bindings = left.get("referenced_fields") or []
    right_bindings = right.get("referenced_fields") or []
    date_name = (period_signature(match.group(1)) or (None,))[0]
    left_date = _field(left_bindings, date_name) if date_name else None
    right_date = _field(right_bindings, date_name) if date_name else None
    if not left_date or not right_date or left_date.get("target_reference") != right_date.get("target_reference"):
        return None
    left_params = left.get("referenced_parameters") or []
    right_params = right.get("referenced_parameters") or []
    param_name = (period_signature(match.group(1)) or (None, None))[1]
    lp = _parameter(left_params, param_name) if param_name else None
    rp = _parameter(right_params, param_name) if param_name else None
    if not lp or not rp or lp.get("target_reference") != rp.get("target_reference"):
        return None
    return f"DIVIDE(({numerator}), ({denominator}))"


# For workbooks that put both conditional aggregates directly into a ratio,
# retain the same narrow semantic proof as the separate row-expression variant.
# A full-match is intentional: nested LODs, additional filters and table calcs
# must continue through developer review.
_DIRECT_RATIO = re.compile(
    r"^SUM\s*\(\s*(IF\s+YEAR\s*\([^()]*\)\s*=\s*\[Parameters\]\.\[[^\]]+\]\s*(?:[+-]\s*\d+)?\s+THEN\s+\[[^\]]+\]\s+(?:ELSE\s+NULL\s+)?END)\s*\)\s*/\s*"
    r"COUNTD\s*\(\s*(IF\s+YEAR\s*\([^()]*\)\s*=\s*\[Parameters\]\.\[[^\]]+\]\s*(?:[+-]\s*\d+)?\s+THEN\s+\[[^\]]+\]\s+(?:ELSE\s+NULL\s+)?END)\s*\)$",
    re.IGNORECASE,
)


def translate_direct_period_ratio(calculation: dict[str, Any]) -> str | None:
    """Translate SUM(IF period THEN amount)/COUNTD(IF same period THEN id).

    Both aggregates must resolve against the same physical table and have
    identical date/parameter/offset predicates. No fallback guesses are made.
    """
    formula = " ".join(str(calculation.get("source_formula") or "").split())
    match = _DIRECT_RATIO.fullmatch(formula)
    if not match:
        return None
    numerator, denominator = match.groups()
    a, b = _row_period_match(numerator), _row_period_match(denominator)
    if not a or not b:
        return None
    signature = lambda m: (m.group("date"), m.group("param"), m.group("op") or "", int(m.group("k") or 0) * (-1 if m.group("op") == "-" else 1))
    if signature(a) != signature(b):
        return None
    fields = calculation.get("referenced_fields") or []
    parameters = calculation.get("referenced_parameters") or []
    amount = _field(fields, a.group("arg"))
    identity = _field(fields, b.group("arg"))
    date = _field(fields, a.group("date"))
    if not amount or not identity or not date:
        return None
    if len({amount.get("target_table"), identity.get("target_table"), date.get("target_table")}) != 1:
        return None
    first = translate_period_aggregate(f"SUM({numerator})", fields, parameters)
    second = translate_period_aggregate(f"COUNTD({denominator})", fields, parameters)
    if not first or not second:
        return None
    return f"DIVIDE(({first}), ({second}))"


_MEASURE_PERCENT_DIFF = re.compile(
    r"^\(\s*SUM\s*\(\s*(\[[^\]]+\])\s*\)\s*-\s*"
    r"SUM\s*\(\s*(\[[^\]]+\])\s*\)\s*\)\s*/\s*"
    r"SUM\s*\(\s*(\[[^\]]+\])\s*\)$", re.IGNORECASE
)


def translate_measure_percent_difference(
    calculation: dict[str, Any], source_calculations: dict[str, dict[str, Any]]
) -> str | None:
    """Translate exact Tableau (SUM(A)-SUM(B))/SUM(B) over proven measures.

    Never use this for row-level conditional expressions or arbitrary SUM
    arguments. Dependency promotion remains mandatory in the review resolver.
    """
    formula = " ".join(str(calculation.get("source_formula") or "").split())
    match = _MEASURE_PERCENT_DIFF.fullmatch(formula)
    if not match or match.group(2) != match.group(3):
        return None
    a, b = source_calculations.get(match.group(1)), source_calculations.get(match.group(2))
    if not a or not b or a is b:
        return None
    dependencies = {str(d.get("source_calculation_id")) for d in calculation.get("dependencies") or []}
    if dependencies != {match.group(1), match.group(2)}:
        return None
    if any(item.get("planned_target_object_type") not in {"MEASURE", "PARAMETER_DEPENDENT"} for item in (a, b)):
        return None
    if any(not item.get("target_reference") for item in (a, b)):
        return None
    # The upstream calculations must themselves be legitimate aggregated
    # DAX measures; unsafe row-level conditionals cannot be reused as scalars.
    if any(
        not item.get("dax_expression") or item.get("translation_status") != "GENERATED"
        for item in (a, b)
    ):
        return None
    first, second = a["target_reference"], b["target_reference"]
    return f"DIVIDE(({first} - {second}), {second})"


def add_period_comparison_candidates(dax_plan: dict[str, Any]) -> list[dict[str, Any]]:
    """Attach a proven candidate to every calculation that matches the pattern.

    The candidate is promoted later by the standard contextual-proof gate; this function only
    proposes it.  Calculations already generated, or not matching the pattern, are untouched.
    """

    added: list[dict[str, Any]] = []
    for workbook in dax_plan.get("workbooks", []):
        source_calculations = {
            str(c.get("source_calculation_id")): c
            for c in workbook.get("calculations", [])
            if c.get("source_calculation_id")
        }
        for calc in workbook.get("calculations", []):
            if calc.get("translation_status") != "REVIEW_REQUIRED":
                continue
            dax = translate_period_aggregate(
                calc.get("source_formula") or "",
                calc.get("referenced_fields") or [],
                calc.get("referenced_parameters") or [],
            ) or translate_wrapped_period_aggregate(calc, source_calculations) or translate_period_distinct_count_difference(calc, source_calculations) or translate_period_sum_difference(calc, source_calculations) or translate_period_sum_per_distinct(calc, source_calculations) or translate_direct_period_ratio(calc) or translate_measure_percent_difference(calc, source_calculations)
            if not dax:
                continue
            calc["candidate_dax_expression"] = dax
            calc["validation_status"] = "PASS"
            calc["validation_issues"] = []
            inlined = bool(
                translate_wrapped_period_aggregate(calc, source_calculations)
                or translate_period_distinct_count_difference(calc, source_calculations) or translate_period_sum_difference(calc, source_calculations) or translate_period_sum_per_distinct(calc, source_calculations) or translate_direct_period_ratio(calc)
            )
            exact_measure_ratio = translate_measure_percent_difference(calc, source_calculations) is not None
            # Record precisely which Tableau dependencies were replaced by
            # physical-column aggregate expressions. A boolean alone must
            # never exempt unrelated missing dependencies from validation.
            inlined_ids = []
            if inlined:
                for dependency in calc.get("dependencies") or []:
                    source_id = str(dependency.get("source_calculation_id") or "")
                    if not source_id:
                        continue
                    child = source_calculations.get(source_id)
                    if child and _row_period_match(
                        " ".join(str(child.get("source_formula") or "").split())
                    ):
                        inlined_ids.append(source_id)
            calc["contextual_candidate"] = {
                "inlined_dependency_ids": sorted(set(inlined_ids)),
                "method": "TABLEAU_EXACT_MEASURE_PERCENT_DIFF" if exact_measure_ratio else METHOD,
                "semantic_equivalence_proven": True,
                "source_aggregation_inlined": inlined,
                "proof": list(PROOF) + (["INLINED_ROW_CONDITIONAL_AGGREGATES"] if inlined else []),
            }
            added.append({"target_name": calc.get("target_name"), "method": calc["contextual_candidate"]["method"]})
    return added
