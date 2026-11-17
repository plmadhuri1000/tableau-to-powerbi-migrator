"""Best-effort preparation of the plans used for artifact generation.

Turns review-gated DAX and visual plans into generator-ready plans (for example
``materialize_review_dax`` and ``prepare_filter_for_artifact``) without clearing their
review flags. Used by the runtime-safe builder (Stage 15).
"""

from __future__ import annotations

import copy
import json
import math
import os
import re
import tempfile
import subprocess
import sys
from collections import Counter
from pathlib import Path
from typing import Any
from process_utils import no_window_kwargs


SAFE_FILTER_STRATEGIES = {
    "POWER_BI_ADVANCED_FILTER",
    "POWER_BI_BASIC_FILTER",
}

REVIEW_VISUAL_TYPES = {
    "CLUSTERED_BAR_CHART",
    "CLUSTERED_COLUMN_CHART",
    "LINE_CHART",
    "TABLE",
    "MATRIX",
    "PIE_CHART",
    "DONUT_CHART",
    "AREA_CHART",
    # KPI/card-style Tableau sheets are still emitted in review mode.  When
    # the PBIR generator cannot safely reproduce the native card type, its
    # existing review fallback emits a table so the business values remain
    # visible instead of silently disappearing.
    "KPI",
    "MULTI_ROW_CARD",
    "SCATTER_CHART",
    "FILLED_MAP",
    "LINE_AND_CLUSTERED_COLUMN_CHART",
}


def load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict) or not isinstance(data.get("workbooks"), list):
        raise ValueError(f"Invalid plan structure (expected workbooks list): {path}")
    return data


def write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # Atomic replacement avoids half-written planning files on failure.
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2, ensure_ascii=False, allow_nan=False)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def normalize(value: Any) -> str:
    if value is None:
        return ""

    text = str(value).strip().lower()
    text = text.replace("[", "").replace("]", "")
    text = re.sub(r"\s+", " ", text)
    return text


def tmdl_measure_ref(name: str) -> str:
    return f"[{name}]"


def quote_table(name: str) -> str:
    return "'" + str(name).replace("'", "''") + "'"


def column_ref(table: str, column: str) -> str:
    escaped_column = str(column).replace("]", "]]")
    return f"{quote_table(table)}[{escaped_column}]"


def build_field_lookup(
    model_workbook: dict[str, Any],
) -> dict[str, str]:
    lookup: dict[str, str] = {}

    for field in model_workbook.get("field_mappings", []):
        table = field.get("target_table")
        column = field.get("target_field_name") or field.get("target_column")

        if not table or not column:
            continue

        target = column_ref(table, column)

        aliases = {
            field.get("source_field_id"),
            field.get("source_field_name"),
            field.get("source_physical_column"),
            field.get("target_field_name"),
        }

        for alias in aliases:
            key = normalize(alias)
            if key:
                lookup[key] = target

    return lookup


def build_parameter_lookup(
    dax_workbook: dict[str, Any],
) -> dict[str, str]:
    lookup: dict[str, str] = {}

    for parameter in dax_workbook.get("parameter_bindings", []):
        expression = parameter.get("selected_value_expression")

        if not expression:
            table = parameter.get("target_table")
            column = parameter.get("target_column")

            if table and column:
                expression = (
                    f"SELECTEDVALUE({column_ref(table, column)})"
                )

        if not expression:
            continue

        aliases = {
            parameter.get("source_parameter_id"),
            parameter.get("source_parameter_name"),
            parameter.get("target_reference"),
        }

        for alias in aliases:
            key = normalize(alias)
            if key:
                lookup[key] = expression

    return lookup


def build_calculation_lookup(
    dax_workbook: dict[str, Any],
) -> tuple[
    dict[str, dict[str, Any]],
    dict[str, str],
]:
    record_lookup: dict[str, dict[str, Any]] = {}
    measure_lookup: dict[str, str] = {}

    for calculation in dax_workbook.get("calculations", []):
        target_name = calculation.get("target_name")

        if not target_name:
            continue

        aliases = {
            calculation.get("source_calculation_id"),
            calculation.get("source_calculation_name"),
            target_name,
        }

        for alias in aliases:
            key = normalize(alias)
            if key:
                record_lookup[key] = calculation
                measure_lookup[key] = tmdl_measure_ref(target_name)

    return record_lookup, measure_lookup


def resolve_bracket_reference(
    token: str,
    field_lookup: dict[str, str],
    measure_lookup: dict[str, str],
) -> str | None:
    key = normalize(token)

    if key in measure_lookup:
        return measure_lookup[key]

    if key in field_lookup:
        return field_lookup[key]

    return None


def _dax_executable_text(expression: str) -> str:
    """Mask DAX string literals and comments before scanning for Tableau syntax.

    This does not prove a DAX candidate is executable; it only avoids
    false positives caused by words inside quoted strings or comments.
    """
    result: list[str] = []
    pos = 0
    while pos < len(expression):
        ch = expression[pos]
        if ch == '"':
            result.append(' ')
            pos += 1
            while pos < len(expression):
                if expression[pos] == '"':
                    pos += 1
                    if pos < len(expression) and expression[pos] == '"':
                        pos += 1
                        continue
                    break
                pos += 1
            continue
        if expression.startswith('--', pos) or expression.startswith('//', pos):
            end = expression.find('\n', pos)
            pos = len(expression) if end < 0 else end
            result.append(' ')
            continue
        if expression.startswith('/*', pos):
            end = expression.find('*/', pos + 2)
            pos = len(expression) if end < 0 else end + 2
            result.append(' ')
            continue
        result.append(ch)
        pos += 1
    return ''.join(result)


def candidate_is_usable(calculation: dict[str, Any]) -> bool:
    """Conservatively accept candidate DAX for an explicitly review-gated preview.

    The preview never constitutes Tableau semantic parity; candidates with
    failed validation or residual Tableau functions must not be executed.
    """
    candidate = calculation.get('candidate_dax_expression')
    if not isinstance(candidate, str) or not candidate.strip():
        return False
    if calculation.get('validation_issues'):
        return False
    for status_key in ('structural_validation_status', 'validation_status'):
        if str(calculation.get(status_key) or '').upper() in {
            'FAILED', 'FAIL', 'INVALID', 'ERROR', 'BLOCKED'
        }:
            return False
    executable = _dax_executable_text(candidate)
    if re.search(
        r'(?i)\b(?:WINDOW_(?:SUM|AVG|MAX|MIN|COUNT|STDEV|VAR)|'
        r'RUNNING_(?:SUM|AVG|COUNT|MAX|MIN)|LOOKUP|PREVIOUS_VALUE|'
        r'SIZE|FIRST|LAST|INDEX|TOTAL|ATTR|ZN|IFNULL|'
        r'COUNTD|DATEPARSE|DATETRUNC)\s*\(', executable
    ):
        return False
    if re.search(r'(?i)\{\s*(?:FIXED|INCLUDE|EXCLUDE)\b', executable):
        return False
    return True


def translate_fixed_latest_year(
    formula: str,
    field_lookup: dict[str, str],
) -> str | None:
    normalized_formula = " ".join(formula.split())

    if "{ FIXED" not in normalized_formula.upper():
        return None

    aggregator_match = re.search(
        r"\b(SUM|AVG)\s*\(",
        formula,
        flags=re.IGNORECASE,
    )

    then_match = re.search(
        r"\bTHEN\s+\[([^\]]+)\]",
        formula,
        flags=re.IGNORECASE,
    )

    date_match = re.search(
        r"YEAR\s*\(\s*\[([^\]]+)\]\s*\)",
        formula,
        flags=re.IGNORECASE,
    )

    if not aggregator_match or not then_match or not date_match:
        return None

    source_aggregator = aggregator_match.group(1).upper()
    metric_token = then_match.group(1)
    date_token = date_match.group(1)

    metric_ref = field_lookup.get(normalize(metric_token))
    date_ref = field_lookup.get(normalize(date_token))

    if not metric_ref or not date_ref:
        return None

    metric_table_match = re.match(r"'([^']+(?:''[^']*)*)'\[", metric_ref)

    if not metric_table_match:
        return None

    metric_table = metric_table_match.group(1).replace("''", "'")

    year_offset = -1 if re.search(
        r"MAX\s*\(\s*YEAR\s*\([^)]*\)\s*-\s*1\s*\)",
        formula,
        flags=re.IGNORECASE,
    ) else 0

    dax_aggregator = (
        "AVERAGE"
        if source_aggregator == "AVG"
        else "SUM"
    )

    target_year = (
        "__LatestYear - 1"
        if year_offset == -1
        else "__LatestYear"
    )

    return (
        "VAR __LatestYear =\n"
        f"    MAXX(ALL({quote_table(metric_table)}), "
        f"YEAR({date_ref}))\n"
        "VAR __TargetYear =\n"
        f"    {target_year}\n"
        "RETURN\n"
        "    CALCULATE(\n"
        f"        {dax_aggregator}({metric_ref}),\n"
        f"        FILTER(ALL({quote_table(metric_table)}), "
        f"YEAR({date_ref}) = __TargetYear)\n"
        "    )"
    )


def translate_last_12_months(
    formula: str,
    field_lookup: dict[str, str],
) -> str | None:
    upper_formula = formula.upper()

    if (
        "DATETRUNC('MONTH'" not in upper_formula
        or "DATEADD('MONTH',-11" not in upper_formula.replace(" ", "")
    ):
        return None

    date_match = re.search(
        r"DATETRUNC\s*\(\s*'month'\s*,\s*\[([^\]]+)\]\s*\)",
        formula,
        flags=re.IGNORECASE,
    )

    if not date_match:
        return None

    date_ref = field_lookup.get(normalize(date_match.group(1)))

    if not date_ref:
        return None

    table_match = re.match(r"'([^']+(?:''[^']*)*)'\[", date_ref)

    if not table_match:
        return None

    table_name = table_match.group(1).replace("''", "'")

    return (
        "VAR __LatestDate =\n"
        f"    MAXX(ALL({quote_table(table_name)}), {date_ref})\n"
        "VAR __LatestMonth =\n"
        "    DATE(YEAR(__LatestDate), MONTH(__LatestDate), 1)\n"
        "VAR __CurrentDate =\n"
        f"    MAX({date_ref})\n"
        "VAR __CurrentMonth =\n"
        "    DATE(YEAR(__CurrentDate), MONTH(__CurrentDate), 1)\n"
        "RETURN\n"
        "    IF(\n"
        "        __CurrentMonth >= EDATE(__LatestMonth, -11)\n"
        "            && __CurrentMonth <= __LatestMonth,\n"
        "        1,\n"
        "        0\n"
        "    )"
    )


def translate_percent_change(
    formula: str,
    measure_lookup: dict[str, str],
) -> str | None:
    compact = " ".join(formula.split())

    if "/" not in compact or "-" not in compact:
        return None

    refs = re.findall(
        r"SUM\s*\(\s*\[([^\]]+)\]\s*\)",
        formula,
        flags=re.IGNORECASE,
    )

    if len(refs) < 3:
        return None

    left = measure_lookup.get(normalize(refs[0]))
    right = measure_lookup.get(normalize(refs[1]))
    denominator = measure_lookup.get(normalize(refs[2]))

    if not left or not right or not denominator:
        return None

    if right != denominator:
        return None

    return f"DIVIDE({left} - {right}, {denominator})"


def _translate_case_branch_expression(
    expression: str,
    field_lookup: dict[str, str],
    measure_lookup: dict[str, str],
) -> str | None:
    '''Translate a deliberately small, deterministic Tableau expression subset.'''
    text = " ".join(expression.strip().split())

    def replace_aggregation(match: re.Match[str]) -> str:
        agg = match.group(1).upper()
        token = match.group(2)
        field = field_lookup.get(normalize(token))
        if field:
            dax_agg = {
                "AVG": "AVERAGE",
                "SUM": "SUM",
                "MIN": "MIN",
                "MAX": "MAX",
                "COUNT": "COUNT",
            }.get(agg, agg)
            return f"{dax_agg}({field})"

        measure = measure_lookup.get(normalize(token))
        if measure and agg in {"SUM", "AVG", "MIN", "MAX"}:
            return measure

        return match.group(0)

    text = re.sub(
        r"\b(SUM|AVG|MIN|MAX|COUNT)\s*\(\s*\[([^\]]+)\]\s*\)",
        replace_aggregation,
        text,
        flags=re.IGNORECASE,
    )

    unresolved: list[str] = []

    def replace_reference(match: re.Match[str]) -> str:
        token = match.group(1)
        measure = measure_lookup.get(normalize(token))
        if measure:
            return measure
        field = field_lookup.get(normalize(token))
        if field:
            return field
        unresolved.append(token)
        return match.group(0)

    text = re.sub(r"\[([^\]]+)\]", replace_reference, text)
    if unresolved:
        return None

    if re.fullmatch(r"'[^']*'", text):
        return '"' + text[1:-1].replace('"', '""') + '"'

    if re.search(
        r"\b(?:STR|DATETRUNC|DATEADD|WINDOW_[A-Z_]*|LOOKUP|RANK|RUNNING_[A-Z_]*)\s*\(",
        text,
        flags=re.IGNORECASE,
    ):
        return None

    return text


def translate_parameter_case(
    formula: str,
    field_lookup: dict[str, str],
    parameter_lookup: dict[str, str],
    measure_lookup: dict[str, str] | None = None,
) -> str | None:
    measure_lookup = measure_lookup or {}

    match = re.search(
        r"CASE\s+\[Parameters\]\.\[([^\]]+)\](.*?)END",
        formula,
        flags=re.IGNORECASE | re.DOTALL,
    )
    if not match:
        return None

    parameter_expression = parameter_lookup.get(normalize(match.group(1)))
    if not parameter_expression:
        return None

    body = match.group(2)
    branches = re.findall(
        r"WHEN\s+'([^']+)'\s+THEN\s+(.+?)(?=\s+WHEN\s+'|\s+ELSE\s+|$)",
        body,
        flags=re.IGNORECASE | re.DOTALL,
    )
    else_match = re.search(
        r"\bELSE\s+(.+)$",
        body,
        flags=re.IGNORECASE | re.DOTALL,
    )
    if not branches:
        return None

    translated_branches: list[tuple[str, str]] = []
    for value, expression in branches:
        translated = _translate_case_branch_expression(
            expression, field_lookup, measure_lookup
        )
        if translated is None:
            return None
        translated_branches.append((value, translated))

    else_expression = None
    if else_match:
        else_expression = _translate_case_branch_expression(
            else_match.group(1).strip(), field_lookup, measure_lookup
        )
        if else_expression is None:
            return None

    lines = ["SWITCH(", f"    {parameter_expression},"]
    for value, expression in translated_branches:
        escaped_value = value.replace('"', '""')
        lines.append(f'    "{escaped_value}", {expression},')
    lines.append(
        f"    {else_expression}" if else_expression is not None else "    BLANK()"
    )
    lines.append(")")
    return "\n".join(lines)


def translate_simple_field_display(
    formula: str,
    field_lookup: dict[str, str],
) -> str | None:
    '''Translate common single-field display measures without AI.'''
    compact = " ".join(formula.split())

    currency = re.fullmatch(
        r'''["']\$\s*["']\s*\+\s*STR\s*\(\s*ROUND\s*\(\s*SUM\s*\(\s*\[([^\]]+)\]\s*\)\s*/\s*1000\s*,\s*(\d+)\s*\)\s*\)\s*\+\s*["']\s*k["']''',
        compact,
        flags=re.IGNORECASE,
    )
    if currency:
        field = field_lookup.get(normalize(currency.group(1)))
        if not field:
            return None
        decimals = int(currency.group(2))
        fmt = "0" if decimals == 0 else "0." + ("0" * decimals)
        return (
            '"$ " & FORMAT(ROUND(DIVIDE(SUM('
            + field
            + f'), 1000), {decimals}), "{fmt}") & " k"'
        )

    percent = re.fullmatch(
        r'''STR\s*\(\s*ROUND\s*\(\s*AVG\s*\(\s*\[([^\]]+)\]\s*\)\s*\*\s*100\s*,\s*(\d+)\s*\)\s*\)\s*\+\s*["']\s*%["']''',
        compact,
        flags=re.IGNORECASE,
    )
    if percent:
        field = field_lookup.get(normalize(percent.group(1)))
        if not field:
            return None
        decimals = int(percent.group(2))
        fmt = "0" if decimals == 0 else "0." + ("0" * decimals)
        return (
            f'FORMAT(ROUND(AVERAGE({field}) * 100, {decimals}), "{fmt}") & " %"'
        )

    return None


def translate_dependency_display(
    formula: str,
    measure_lookup: dict[str, str],
) -> str | None:
    """Translate common display wrappers over already materialized measures.

    Tableau permits aggregate wrappers around calculated fields that are
    already aggregate-like. DAX measures are scalar in the current filter
    context, so SUM/AVG wrappers over a measure must be removed rather than
    emitted as invalid aggregation-over-measure expressions.
    """
    compact = " ".join(formula.split())

    currency_patterns = (
        r'''["']\$\s*["']\s*\+\s*STR\s*\(\s*ROUND\s*\(\s*SUM\s*\(\s*\[([^\]]+)\]\s*\)\s*/\s*1000\s*,\s*(\d+)\s*\)\s*\)\s*\+\s*["']\s*k["']''',
        r'''["']\$\s*["']\s*\+\s*STR\s*\(\s*ROUND\s*\(\s*SUM\s*\(\s*\[([^\]]+)\]\s*/\s*1000\s*\)\s*,\s*(\d+)\s*\)\s*\)\s*\+\s*["']\s*k["']''',
    )
    for pattern in currency_patterns:
        match = re.fullmatch(pattern, compact, flags=re.IGNORECASE)
        if not match:
            continue
        measure = measure_lookup.get(normalize(match.group(1)))
        if not measure:
            return None
        decimals = int(match.group(2))
        fmt = "0" if decimals == 0 else "0." + ("0" * decimals)
        return (
            f'"$ " & FORMAT(ROUND(DIVIDE({measure}, 1000), {decimals}), '
            f'"{fmt}") & " k"'
        )

    percent = re.fullmatch(
        r'''STR\s*\(\s*ROUND\s*\(\s*AVG\s*\(\s*\[([^\]]+)\]\s*\)\s*\*\s*100\s*,\s*(\d+)\s*\)\s*\)\s*\+\s*["']\s*%["']''',
        compact,
        flags=re.IGNORECASE,
    )
    if percent:
        measure = measure_lookup.get(normalize(percent.group(1)))
        if not measure:
            return None
        decimals = int(percent.group(2))
        fmt = "0" if decimals == 0 else "0." + ("0" * decimals)
        return (
            f'FORMAT(ROUND({measure} * 100, {decimals}), "{fmt}") & " %"'
        )

    return None


def translate_parameter_measure_predicate(
    formula: str,
    measure_lookup: dict[str, str],
    parameter_lookup: dict[str, str],
) -> str | None:
    """Translate simple boolean measure/parameter predicates deterministically.

    Only direct comparisons joined by AND/OR are accepted. More complex
    parameter expressions remain review-gated.
    """
    if "[PARAMETERS]." not in formula.upper():
        return None

    result = " ".join(formula.split())
    unresolved = False
    parameter_placeholders: dict[str, str] = {}

    def replace_parameter(match: re.Match[str]) -> str:
        nonlocal unresolved
        expression = parameter_lookup.get(normalize(match.group(1)))
        if not expression:
            unresolved = True
            return match.group(0)
        placeholder = f"__TABLEAU_PARAMETER_{len(parameter_placeholders)}__"
        parameter_placeholders[placeholder] = expression
        return placeholder

    result = re.sub(
        r"\[Parameters\]\.\[([^\]]+)\]",
        replace_parameter,
        result,
        flags=re.IGNORECASE,
    )

    def replace_measure(match: re.Match[str]) -> str:
        nonlocal unresolved
        measure = measure_lookup.get(normalize(match.group(1)))
        if not measure:
            unresolved = True
            return match.group(0)
        return measure

    result = re.sub(r"\[([^\]]+)\]", replace_measure, result)
    if unresolved:
        return None

    for placeholder, expression in parameter_placeholders.items():
        result = result.replace(placeholder, expression)

    if re.search(r"[^A-Za-z0-9_\[\]().,'\" <>!=&|+*/-]", result):
        return None

    result = re.sub(r"\bOR\b", "||", result, flags=re.IGNORECASE)
    result = re.sub(r"\bAND\b", "&&", result, flags=re.IGNORECASE)
    return result


def translate_dependency_average(
    formula: str,
    measure_lookup: dict[str, str],
) -> str | None:
    '''Make aggregate-over-measure average wrappers executable in DAX.'''
    match = re.fullmatch(
        r"\s*SUM\s*\(\s*\[([^\]]+)\]\s*\)\s*/\s*COUNT\s*\(\s*\[([^\]]+)\]\s*\)\s*",
        formula,
        flags=re.IGNORECASE | re.DOTALL,
    )
    if not match or normalize(match.group(1)) != normalize(match.group(2)):
        return None
    return measure_lookup.get(normalize(match.group(1)))


def translate_simple_concat(
    formula: str,
    measure_lookup: dict[str, str],
) -> str | None:
    if "STR(" not in formula.upper():
        return None

    result = formula
    bracket_tokens = re.findall(r"\[([^\]]+)\]", result)
    for token in sorted(set(bracket_tokens), key=len, reverse=True):
        measure = measure_lookup.get(normalize(token))
        if not measure:
            return None
        result = result.replace(f"[{token}]", measure)

    result = re.sub(
        r"STR\s*\(\s*(\[[^\]]+\])\s*\)",
        r'FORMAT(\1, "General Number")',
        result,
        flags=re.IGNORECASE,
    )
    if "STR(" in result.upper():
        return None

    result = re.sub(
        r"'([^']*)'",
        lambda match: '"' + match.group(1).replace('"', '""') + '"',
        result,
    )
    result = re.sub(r"\s*\+\s*", " & ", result)
    return result.strip()

def best_effort_dax(
    calculation: dict[str, Any],
    field_lookup: dict[str, str],
    measure_lookup: dict[str, str],
    parameter_lookup: dict[str, str],
) -> tuple[str | None, str]:
    existing = calculation.get("dax_expression")

    if existing:
        return existing, "EXISTING_GENERATED_DAX"

    if candidate_is_usable(calculation):
        return (
            calculation["candidate_dax_expression"],
            "VALIDATED_CANDIDATE_WITH_SEMANTIC_REVIEW",
        )

    formula = str(calculation.get("source_formula") or "")

    translators = (
        (
            "PARAMETER_CASE_REVIEW_TRANSLATION",
            lambda: translate_parameter_case(
                formula,
                field_lookup,
                parameter_lookup,
                measure_lookup,
            ),
        ),
        (
            "FIXED_LOD_REVIEW_TRANSLATION",
            lambda: translate_fixed_latest_year(
                formula,
                field_lookup,
            ),
        ),
        (
            "LAST_12_MONTHS_REVIEW_TRANSLATION",
            lambda: translate_last_12_months(
                formula,
                field_lookup,
            ),
        ),
        (
            "SIMPLE_FIELD_DISPLAY_TRANSLATION",
            lambda: translate_simple_field_display(
                formula,
                field_lookup,
            ),
        ),
        (
            "DEPENDENCY_DISPLAY_REVIEW_TRANSLATION",
            lambda: translate_dependency_display(
                formula,
                measure_lookup,
            ),
        ),
        (
            "PARAMETER_MEASURE_PREDICATE_REVIEW_TRANSLATION",
            lambda: translate_parameter_measure_predicate(
                formula,
                measure_lookup,
                parameter_lookup,
            ),
        ),
        (
            "DEPENDENCY_AVERAGE_REVIEW_TRANSLATION",
            lambda: translate_dependency_average(
                formula,
                measure_lookup,
            ),
        ),
        (
            "PERCENT_CHANGE_REVIEW_TRANSLATION",
            lambda: translate_percent_change(
                formula,
                measure_lookup,
            ),
        ),
        (
            "STRING_CONCAT_REVIEW_TRANSLATION",
            lambda: translate_simple_concat(
                formula,
                measure_lookup,
            ),
        ),
    )

    for method, translator in translators:
        dax = translator()

        if dax:
            return dax, method

    return None, "NO_SAFE_REVIEW_TRANSLATION"


def workbook_for_name(
    document: dict[str, Any],
    workbook_name: str,
) -> dict[str, Any] | None:
    workbooks = document.get("workbooks") or []
    matches = [w for w in workbooks if isinstance(w, dict) and w.get("workbook_name") == workbook_name]
    if len(matches) > 1:
        raise ValueError(f"Ambiguous workbook name in plan: {workbook_name!r}")
    if matches:
        return matches[0]
    # Single-workbook older plans may lack the workbook_name key; never
    # use a *different* named workbook as an implicit fallback.
    if len(workbooks) == 1 and isinstance(workbooks[0], dict) and not workbooks[0].get("workbook_name"):
        return workbooks[0]
    return None


def _filter_functions(source_filter: dict[str, Any]) -> set[str]:
    return {
        str(function).strip().lower()
        for function in source_filter.get("group_functions", []) or []
        if function
    }


def _lookup_filter_calculation(
    binding: dict[str, Any],
    dax_lookup: dict[str, dict[str, Any]],
) -> dict[str, Any] | None:
    for alias in (
        binding.get("source_field_id"),
        binding.get("source_calculation_id"),
        binding.get("field_name"),
        binding.get("target_name"),
        binding.get("target_reference"),
    ):
        key = normalize(alias)
        if key and key in dax_lookup:
            return dax_lookup[key]
    return None


def prepare_filter_for_artifact(
    source_filter: dict[str, Any],
    dax_lookup: dict[str, dict[str, Any]],
) -> dict[str, Any] | None:
    """Return a runtime-safe visual filter or ``None`` when it must defer.

    Field filters are copied directly when their Tableau semantics map to a
    supported PBIR filter.  Simple single-value calculation filters are also
    kept when the calculation has executable review DAX; they remain marked
    as developer-review objects and never silently become semantically
    approved.
    """
    if not isinstance(source_filter, dict):
        return None
    candidate = copy.deepcopy(source_filter)
    binding = candidate.get("binding") or {}
    if not isinstance(binding, dict):
        return None
    kind = binding.get("binding_kind")
    functions = _filter_functions(candidate)

    if kind == "FIELD":
        common = (
            candidate.get("migration_status") == "PLANNED"
            and candidate.get("target_strategy") in SAFE_FILTER_STRATEGIES
            and binding.get("binding_status") == "PLANNED"
            and bool(binding.get("target_table"))
            and bool(binding.get("target_column"))
        )
        if not common:
            return None

        if candidate.get("filter_class") == "quantitative":
            if not (
                candidate.get("target_strategy") == "POWER_BI_ADVANCED_FILTER"
                and candidate.get("included_values") == "in-range"
                and candidate.get("minimum") is not None
                and candidate.get("maximum") is not None
                and (binding.get("aggregation_token") or "").lower() in {"", "avg"}
            ):
                return None
            return candidate

        if candidate.get("filter_class") == "categorical":
            if not (
                candidate.get("target_strategy") == "POWER_BI_BASIC_FILTER"
                and bool(candidate.get("members"))
                and functions.issubset({"member", "union"})
            ):
                return None
            return candidate

        return None

    if kind == "CALCULATION":
        # A validated DAX measure can also be used as an Advanced visual
        # filter.  Numeric BETWEEN predicates are supported only when Tableau
        # supplied both bounds; they are *not* replaced by an unfiltered KPI.
        # Retain the review gate because Tableau filter ordering can differ.
        members = candidate.get("members") or []
        dax_record = _lookup_filter_calculation(binding, dax_lookup)
        is_scalar = (
            candidate.get("filter_class") == "categorical"
            and len(members) == 1
            and functions.issubset({"member", "union"})
        )
        is_range = (
            candidate.get("filter_class") == "quantitative"
            and candidate.get("included_values") == "in-range"
            and candidate.get("minimum") is not None
            and candidate.get("maximum") is not None
            and not members
            and not functions
            and str(binding.get("source_datatype") or "").casefold()
            in {"integer", "int", "real", "float", "double", "decimal", "number", "numeric"}
        )
        if not (is_scalar or is_range) or not dax_record or not dax_record.get("dax_expression"):
            return None
        if is_range:
            from decimal import Decimal, InvalidOperation
            try:
                lower = Decimal(str(candidate["minimum"]))
                upper = Decimal(str(candidate["maximum"]))
            except (InvalidOperation, TypeError, ValueError):
                return None
            if not (lower.is_finite() and upper.is_finite() and lower <= upper):
                return None

        candidate["original_migration_status"] = candidate.get("migration_status")
        candidate["original_target_strategy"] = candidate.get("target_strategy")
        candidate["migration_status"] = "PLANNED"
        candidate["target_strategy"] = "POWER_BI_ADVANCED_FILTER"
        candidate["artifact_generation_review_required"] = True
        binding["artifact_dax_available"] = True
        binding["target_measure_name"] = dax_record.get("target_name")
        binding["source_calculation_id"] = dax_record.get("source_calculation_id")
        binding["binding_status"] = "PLANNED"
        candidate["binding"] = binding
        return candidate

    return None


def safe_filter_for_artifact(
    source_filter: dict[str, Any],
    dax_lookup: dict[str, dict[str, Any]] | None = None,
) -> bool:
    return prepare_filter_for_artifact(source_filter, dax_lookup or {}) is not None



def sync_visual_calculations(
    visual: dict[str, Any],
    dax_lookup: dict[str, dict[str, Any]],
) -> tuple[int, list[dict[str, Any]]]:
    context = visual.get("target_context") or {}
    if not isinstance(context, dict):
        return 0, [{"reason": "INVALID_TARGET_CONTEXT"}]
    calculations = context.get("calculations") or []
    if not isinstance(calculations, list):
        return 0, [{"reason": "INVALID_CALCULATIONS_COLLECTION"}]

    kept: list[dict[str, Any]] = []
    omitted: list[dict[str, Any]] = []
    updated = 0

    for calculation in calculations:
        if not isinstance(calculation, dict):
            omitted.append({"reason": "MALFORMED_CALCULATION"})
            continue
        source_id = calculation.get("source_calculation_id")
        source_name = calculation.get("source_calculation_name")

        dax_record = None

        if source_id:
            dax_record = dax_lookup.get(normalize(source_id))

        if dax_record is None and source_name:
            dax_record = dax_lookup.get(normalize(source_name))

        if dax_record and dax_record.get("dax_expression"):
            calculation["translation_status"] = "GENERATED"
            calculation["dax_available"] = True
            calculation["artifact_generation_review_required"] = (
                dax_record.get("artifact_generation_review_required", False)
            )
            kept.append(calculation)
            updated += 1
        else:
            omitted.append(
                {
                    "source_calculation_id": source_id,
                    "source_calculation_name": source_name,
                    "reason": "NO_REVIEW_DAX_AVAILABLE",
                }
            )

    context["calculations"] = kept
    visual["target_context"] = context

    return updated, omitted


def build_dax_alias_lookup(
    dax_workbook: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}

    for calculation in dax_workbook.get("calculations", []):
        if not isinstance(calculation, dict):
            continue
        for alias in (
            calculation.get("source_calculation_id"),
            calculation.get("source_calculation_name"),
            calculation.get("target_name"),
        ):
            key = normalize(alias)
            if key:
                result[key] = calculation

    return result


def update_visual_summaries(visual_plan: dict[str, Any]) -> None:
    for workbook in visual_plan.get("workbooks", []):
        visuals = workbook.get("visuals", [])
        counts = Counter(visual.get("status") for visual in visuals)

        summary = workbook.get("summary")

        if isinstance(summary, dict):
            if "worksheet_count" in summary:
                summary["worksheet_count"] = len(visuals)
            if "planned_visual_count" in summary:
                summary["planned_visual_count"] = counts.get("PLANNED", 0)
            if "review_required_visual_count" in summary:
                summary["review_required_visual_count"] = counts.get(
                    "REVIEW_REQUIRED",
                    0,
                )
            if "unsupported_visual_count" in summary:
                summary["unsupported_visual_count"] = counts.get(
                    "UNSUPPORTED",
                    0,
                )

    if len(visual_plan.get("workbooks", [])) == 1:
        root_summary = visual_plan.get("summary")
        workbook_summary = visual_plan["workbooks"][0].get("summary")

        if isinstance(root_summary, dict) and isinstance(workbook_summary, dict):
            for key in (
                "worksheet_count",
                "planned_visual_count",
                "review_required_visual_count",
                "unsupported_visual_count",
            ):
                if key in root_summary and key in workbook_summary:
                    root_summary[key] = workbook_summary[key]


def materialize_review_dax(
    model_plan: dict[str, Any],
    dax_plan: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Build an executable DAX preview without changing semantic review truth.

    The returned plan is a deep copy in which structurally usable review
    candidates are materialized as measures for artifact generation.  The
    source plan is never mutated.  Callers can therefore distinguish
    semantic confidence (``translation_status`` in the persisted DAX plan)
    from runtime materializability (this preview).
    """
    temp_dax = copy.deepcopy(dax_plan)
    report: dict[str, Any] = {
        "review_dax": [],
        "summary": {
            "review_dax_generated": 0,
            "review_dax_unresolved": 0,
        },
    }

    for dax_workbook in temp_dax.get("workbooks", []):
        workbook_name = str(dax_workbook.get("workbook_name") or "")
        model_workbook = workbook_for_name(model_plan, workbook_name)

        if not model_workbook:
            continue

        field_lookup = build_field_lookup(model_workbook)
        parameter_lookup = build_parameter_lookup(dax_workbook)

        # Multiple passes allow downstream review calculations to resolve
        # measures materialized in an earlier pass.  The bounded pass count
        # prevents malformed cyclic dependency graphs from looping forever.
        calculation_count = max(1, len(dax_workbook.get("calculations", [])))
        for _ in range(calculation_count):
            changed = False
            _, measure_lookup = build_calculation_lookup(dax_workbook)

            for calculation in dax_workbook.get("calculations", []):
                if calculation.get("dax_expression"):
                    continue

                original_status = calculation.get("translation_status")
                dax, method = best_effort_dax(
                    calculation,
                    field_lookup,
                    measure_lookup,
                    parameter_lookup,
                )

                if not dax:
                    continue

                calculation["dax_expression"] = dax
                calculation["translation_status"] = "GENERATED"
                calculation["artifact_generation_review_required"] = (
                    original_status != "GENERATED"
                )
                if original_status != "GENERATED":
                    calculation["artifact_generation_review"] = {
                        "method": method,
                        "original_translation_status": original_status,
                        "semantic_review_reasons": calculation.get(
                            "semantic_review_reasons"
                        )
                        or [],
                    }
                    report["review_dax"].append(
                        {
                            "workbook_name": workbook_name,
                            "source_calculation_id": calculation.get(
                                "source_calculation_id"
                            ),
                            "source_calculation_name": calculation.get(
                                "source_calculation_name"
                            ),
                            "target_name": calculation.get("target_name"),
                            "method": method,
                            "status": "GENERATED_WITH_REVIEW",
                        }
                    )
                    report["summary"]["review_dax_generated"] += 1
                changed = True

            if not changed:
                break

        for calculation in dax_workbook.get("calculations", []):
            if not calculation.get("dax_expression"):
                report["review_dax"].append(
                    {
                        "workbook_name": workbook_name,
                        "source_calculation_id": calculation.get(
                            "source_calculation_id"
                        ),
                        "source_calculation_name": calculation.get(
                            "source_calculation_name"
                        ),
                        "target_name": calculation.get("target_name"),
                        "method": "NONE",
                        "status": "DEFERRED_TO_DEVELOPER",
                    }
                )
                report["summary"]["review_dax_unresolved"] += 1

    return temp_dax, report


def _tableau_small_multiple_pie_fallback(visual: dict[str, Any]) -> bool:
    """Return True when a Tableau multi-pane pie needs a safer PBI fallback.

    Tableau can render several pie panes in one worksheet by combining a
    categorical shelf with a Color dimension.  Standard Power BI pie/donut
    visuals do not preserve that pane structure directly.  For review-mode
    artifact generation, a clustered column chart retains both dimensions and
    the quantitative mark instead of collapsing one of them or rendering a
    misleading single pie.
    """

    if str(visual.get("target_visual_type") or "") not in {
        "PIE_CHART",
        "DONUT_CHART",
    }:
        return False

    evidence = visual.get("source_visual_evidence") or {}
    mark_classes = [
        str(value).casefold()
        for value in (evidence.get("mark_classes") or [])
        if value
    ]
    if sum(value == "pie" for value in mark_classes) < 2:
        return False

    axes = [evidence.get("row_axis"), evidence.get("column_axis")]
    has_categorical_axis = any(
        isinstance(axis, dict)
        and str(axis.get("binding_status") or "").upper() == "PLANNED"
        and str(axis.get("source_role") or "").casefold() == "dimension"
        for axis in axes
    )
    if not has_categorical_axis:
        return False

    context = visual.get("target_context") or {}
    dimension_ids = {
        str(item.get("source_field_id"))
        for item in context.get("fields", []) or []
        if isinstance(item, dict)
        and str(item.get("source_role") or "").casefold() == "dimension"
        and item.get("source_field_id")
    }

    for encoding in evidence.get("mark_encodings", []) or []:
        if not isinstance(encoding, dict):
            continue
        if str(encoding.get("channel") or "").upper() != "COLOR":
            continue
        raw = str(encoding.get("source_column") or "")
        for source_id in dimension_ids:
            field_name = source_id.strip("[]")
            if source_id in raw or f":{field_name}:" in raw:
                return True

    return False


def prepare_best_effort_plans(
    root: Path,
) -> tuple[
    dict[str, Any],
    dict[str, Any],
    dict[str, Any],
]:
    model_plan = load_json(root / "planning" / "model_plan.json")
    dax_plan = load_json(root / "generation" / "dax_plan.json")
    visual_plan = load_json(root / "planning" / "visual_plan.json")

    temp_dax, dax_report = materialize_review_dax(model_plan, dax_plan)
    temp_visual = copy.deepcopy(visual_plan)

    report: dict[str, Any] = {
        "generation_mode": "BEST_EFFORT_WITH_DEVELOPER_REVIEW",
        "review_dax": dax_report["review_dax"],
        "visuals": [],
        "summary": {
            "review_dax_generated": dax_report["summary"]["review_dax_generated"],
            "review_dax_unresolved": dax_report["summary"]["review_dax_unresolved"],
            "review_visuals_forced_for_artifact": 0,
            "deferred_filters": 0,
            "omitted_calculations": 0,
        },
    }

    for visual_workbook in temp_visual.get("workbooks", []):
        workbook_name = str(visual_workbook.get("workbook_name") or "")
        dax_workbook = workbook_for_name(temp_dax, workbook_name)

        if not dax_workbook:
            # Absence of calculation evidence must never turn a review-only
            # visual into a PLANNED visual. Preserve it in the coverage audit.
            for visual in visual_workbook.get("visuals", []):
                if isinstance(visual, dict) and visual.get("status") == "REVIEW_REQUIRED":
                    visual["artifact_generation_status"] = "SUPPRESSED_WITH_DEVELOPER_REVIEW"
                    visual["artifact_suppression_reason"] = "MISSING_WORKBOOK_DAX_PLAN"
                    visual["developer_review_required"] = True
                    report["visuals"].append({
                        "workbook_name": workbook_name,
                        "worksheet": visual.get("source_worksheet_name"),
                        "artifact_status": "DEFERRED_TO_DEVELOPER",
                        "reason": "MISSING_WORKBOOK_DAX_PLAN",
                    })
            continue

        dax_lookup = build_dax_alias_lookup(dax_workbook)

        for visual in visual_workbook.get("visuals", []):
            if not isinstance(visual, dict):
                continue
            original_status = visual.get("status")

            if original_status != "REVIEW_REQUIRED":
                continue

            visual_type = visual.get("target_visual_type")

            if visual_type not in REVIEW_VISUAL_TYPES:
                # This is an intentional artifact-generation suppression, not
                # an accidental coverage loss.  Persist the decision into the
                # temporary visual plan so the generator can record exact
                # worksheet coverage in artifact_manifest.json.  Stage 17 then
                # compares generated visuals against only the renderable
                # worksheet set while still surfacing the source visual as
                # developer review.
                visual["artifact_generation_status"] = (
                    "SUPPRESSED_WITH_DEVELOPER_REVIEW"
                )
                visual["artifact_suppression_reason"] = (
                    "TARGET_VISUAL_TYPE_NOT_MATERIALIZABLE"
                )
                visual["developer_review_required"] = True

                report["visuals"].append(
                    {
                        "worksheet": visual.get("source_worksheet_name"),
                        "artifact_status": "DEFERRED_TO_DEVELOPER",
                        "reason": "TARGET_VISUAL_TYPE_NOT_MATERIALIZABLE",
                    }
                )
                continue

            evidence = visual.get("source_visual_evidence") or {}
            original_filters = evidence.get("filters") or []
            if not isinstance(evidence, dict) or not isinstance(original_filters, list):
                visual["artifact_generation_status"] = "SUPPRESSED_WITH_DEVELOPER_REVIEW"
                visual["artifact_suppression_reason"] = "MALFORMED_SOURCE_VISUAL_EVIDENCE"
                visual["developer_review_required"] = True
                report["visuals"].append({
                    "workbook_name": workbook_name,
                    "worksheet": visual.get("source_worksheet_name"),
                    "artifact_status": "DEFERRED_TO_DEVELOPER",
                    "reason": "MALFORMED_SOURCE_VISUAL_EVIDENCE",
                })
                continue

            # Measure Names is Tableau visual semantics, not a persisted filter
            # in Power BI. Preserve its explicit member bindings before unsafe
            # filters are stripped so multi-value cards/tables retain the exact
            # selected measures and source aggregations.
            measure_names_members: list[dict[str, Any]] = []
            for source_filter in original_filters:
                if not isinstance(source_filter, dict):
                    continue
                binding = source_filter.get("binding") or {}
                if not isinstance(binding, dict):
                    continue
                if str(binding.get("special_field") or "").casefold() == "measure names":
                    measure_names_members.extend(
                        item for item in (source_filter.get("member_bindings") or [])
                        if isinstance(item, dict)
                    )
            if measure_names_members:
                evidence["measure_names_member_bindings"] = measure_names_members

            kept_filters: list[dict[str, Any]] = []
            deferred_filters: list[dict[str, Any]] = []

            for source_filter in original_filters:
                prepared_filter = prepare_filter_for_artifact(
                    source_filter,
                    dax_lookup,
                )
                if prepared_filter is None:
                    deferred_filters.append(source_filter)
                else:
                    kept_filters.append(prepared_filter)

            evidence["filters"] = kept_filters
            evidence["filter_count"] = len(kept_filters)
            visual["source_visual_evidence"] = evidence

            _, omitted_calculations = sync_visual_calculations(
                visual,
                dax_lookup,
            )

            if _tableau_small_multiple_pie_fallback(visual):
                visual["artifact_original_visual_type"] = visual.get(
                    "target_visual_type"
                )
                visual["target_visual_type"] = "CLUSTERED_COLUMN_CHART"
                visual["artifact_visual_type_override_reason"] = (
                    "TABLEAU_MULTI_PANE_PIE_REVIEW_FALLBACK"
                )

            visual["original_migration_status"] = original_status
            visual["artifact_generation_status"] = "GENERATED_WITH_REVIEW"
            visual["developer_review_required"] = True
            visual["status"] = "PLANNED"

            visual["artifact_generation_review"] = {
                "original_review_reasons": copy.deepcopy(
                    visual.get("review_reasons") or []
                ),
                "deferred_filters": deferred_filters,
                "omitted_calculations": omitted_calculations,
                "note": (
                    "This visual is materialized for the Power BI developer "
                    "as a best-effort implementation. Deferred Tableau "
                    "semantics must be validated before production use."
                ),
            }

            report["summary"]["review_visuals_forced_for_artifact"] += 1
            report["summary"]["deferred_filters"] += len(deferred_filters)
            report["summary"]["omitted_calculations"] += len(
                omitted_calculations
            )

            report["visuals"].append(
                {
                    "worksheet": visual.get("source_worksheet_name"),
                    "target_visual_type": visual_type,
                    "artifact_status": "GENERATED_WITH_REVIEW",
                    "deferred_filter_count": len(deferred_filters),
                    "omitted_calculation_count": len(omitted_calculations),
                    "original_review_reasons": copy.deepcopy(
                        visual.get("review_reasons") or []
                    ),
                    "deferred_filters": deferred_filters,
                    "omitted_calculations": omitted_calculations,
                }
            )

        # Dashboard entries must retain their underlying worksheet status;
        # blanket PLANNED promotion hides suppressed/unsupported visuals.
        for dashboard in visual_workbook.get("dashboards", []):
            if not isinstance(dashboard, dict):
                continue
            for entry in dashboard.get("visuals", []):
                if isinstance(entry, dict) and entry.get("status") == "PLANNED":
                    continue

    update_visual_summaries(temp_visual)

    return temp_dax, temp_visual, report


def run_generator(root: Path, project_root: Path) -> str:
    generator = project_root / "src" / "powerbi_artifact_generator.py"

    if not generator.exists():
        raise FileNotFoundError(
            f"Artifact generator not found: {generator}"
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

    output = (process.stdout or "") + (process.stderr or "")

    if process.returncode != 0:
        raise RuntimeError(
            "Power BI artifact generation failed.\n" + output
        )

    return output.strip()


def build_best_effort_artifact(
    workbook_root: str | Path,
) -> dict[str, Any]:
    root = Path(workbook_root).resolve()
    project_root = Path(__file__).resolve().parents[1]

    dax_path = root / "generation" / "dax_plan.json"
    visual_path = root / "planning" / "visual_plan.json"

    if not dax_path.exists():
        raise FileNotFoundError(f"DAX plan not found: {dax_path}")

    if not visual_path.exists():
        raise FileNotFoundError(f"Visual plan not found: {visual_path}")

    original_dax = dax_path.read_bytes()
    original_visual = visual_path.read_bytes()

    temp_dax, temp_visual, report = prepare_best_effort_plans(root)

    report_path = root / "generation" / "best_effort_artifact_review.json"

    try:
        write_json(dax_path, temp_dax)
        write_json(visual_path, temp_visual)

        generator_output = run_generator(root, project_root)

        report["generation_status"] = "GENERATED_WITH_DEVELOPER_REVIEW"
        report["artifact_generator_output"] = generator_output
        report["pbip_expected_path"] = str(
            root
            / "powerbi_artifact"
            / f"{root.name}.pbip"
        )

        write_json(report_path, report)

    finally:
        dax_path.write_bytes(original_dax)
        visual_path.write_bytes(original_visual)

    report["report_path"] = str(report_path)
    return report


def main() -> None:
    if len(sys.argv) != 2:
        print(
            "Usage: python src/best_effort_artifact_builder.py "
            "<workbook-output-folder>"
        )
        raise SystemExit(1)

    report = build_best_effort_artifact(sys.argv[1])
    summary = report["summary"]

    print()
    print("BEST-EFFORT POWER BI ARTIFACT")
    print("Status              :", report["generation_status"])
    print(
        "Review DAX generated:",
        summary["review_dax_generated"],
    )
    print(
        "Review DAX deferred :",
        summary["review_dax_unresolved"],
    )
    print(
        "Review visuals built:",
        summary["review_visuals_forced_for_artifact"],
    )
    print(
        "Deferred filters    :",
        summary["deferred_filters"],
    )
    print(
        "Omitted calculations:",
        summary["omitted_calculations"],
    )
    print("Review report       :", report["report_path"])
    print()
    print(report["artifact_generator_output"])


if __name__ == "__main__":
    main()
