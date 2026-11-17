"""Stage 20: conservative numerical parity validation.

The validator is deliberately two-layered:

1. Data materialization parity compares materialized Tableau extract tables with
   the CSV data actually embedded in the generated semantic model.
2. Static calculation parity evaluates a conservative subset of Tableau and DAX
   expressions over the same local data. Unsupported/context-sensitive formulas
   remain REVIEW_REQUIRED rather than being guessed.

This stage does *not* pretend to execute the Power BI formula engine. If a
``validation/powerbi_runtime_values.json`` snapshot is present, those runtime
values are also compared. Otherwise runtime validation is reported as NOT_RUN.
"""

from __future__ import annotations

import ast
import csv
import json
import math
import os
import re
import sys
import review_gate
from tableau_aggregate_eval import evaluate_grand_total
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any


ABS_TOLERANCE = Decimal(os.getenv("TABLEAU_MIGRATION_PARITY_ABS_TOLERANCE", "0.000001"))
REL_TOLERANCE = Decimal(os.getenv("TABLEAU_MIGRATION_PARITY_REL_TOLERANCE", "0.000001"))
ROUNDING_TOLERANCE = Decimal(os.getenv("TABLEAU_MIGRATION_PARITY_ROUNDING_TOLERANCE", "0.01"))
MAX_DETAIL_ROWS = int(os.getenv("TABLEAU_MIGRATION_PARITY_MAX_DETAIL_ROWS", "100"))


_CONTEXT_SENSITIVE_SOURCE = re.compile(
    r"\b(?:WINDOW_[A-Z0-9_]*|LOOKUP|INDEX|SIZE|RANK(?:_[A-Z0-9_]*)?|RUNNING_[A-Z0-9_]*|"
    r"PREVIOUS_VALUE|FIRST|LAST)\s*\(",
    re.IGNORECASE,
)
_LOD_SOURCE = re.compile(r"\{\s*(?:FIXED|INCLUDE|EXCLUDE)\b", re.IGNORECASE)


@dataclass
class EvalResult:
    supported: bool
    value: Any = None
    reason: str | None = None


def load_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"Expected JSON object in {path}, got {type(payload).__name__}")
    return payload


def save_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _strip_quotes(name: str) -> str:
    name = name.strip()
    if len(name) >= 2 and name[0] == "'" and name[-1] == "'":
        return name[1:-1].replace("''", "'")
    return name


def _norm_formula(value: str | None) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _as_decimal(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, Decimal):
        return value
    if isinstance(value, (int, float)):
        if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
            return None
        return Decimal(str(value))
    text = str(value).strip()
    if not text:
        return None
    text = text.replace(",", "")
    try:
        return Decimal(text)
    except InvalidOperation:
        return None


def _parse_scalar(value: str) -> Any:
    text = (value or "").strip()
    if text == "":
        return None
    low = text.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    numeric = _as_decimal(text)
    if numeric is not None:
        return numeric
    return text


def _year(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.year
    text = str(value).strip()
    if not text:
        return None
    for candidate in (text, text.replace("Z", "+00:00")):
        try:
            return datetime.fromisoformat(candidate).year
        except ValueError:
            pass
    match = re.match(r"^(\d{4})[-/]", text)
    return int(match.group(1)) if match else None


def _value_for_json(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return value


def _compare_values(source: Any, target: Any) -> tuple[str, dict[str, Any]]:
    s_num = _as_decimal(source)
    t_num = _as_decimal(target)
    if s_num is not None and t_num is not None:
        diff = abs(s_num - t_num)
        scale = max(abs(s_num), abs(t_num), Decimal("1"))
        threshold = max(ABS_TOLERANCE, REL_TOLERANCE * scale)
        detail = {
            "absolute_difference": float(diff),
            "effective_tolerance": float(threshold),
        }
        if diff <= threshold:
            return "MATCH", detail
        if diff <= ROUNDING_TOLERANCE:
            return "MATCH_WITH_ROUNDING", detail
        return "MISMATCH", detail
    if source == target:
        return "MATCH", {}
    return "MISMATCH", {}


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def _column_signature(rows: list[dict[str, str]], column: str) -> dict[str, Any]:
    values = [row.get(column) for row in rows]
    nonblank = [v for v in values if v not in (None, "")]
    numeric_values = [_as_decimal(v) for v in nonblank]
    numeric = bool(nonblank) and all(v is not None for v in numeric_values)
    sig: dict[str, Any] = {
        "row_count": len(rows),
        "nonblank_count": len(nonblank),
        "distinct_count": len(set(nonblank)),
    }
    if numeric:
        nums = [v for v in numeric_values if v is not None]
        sig.update(
            {
                "numeric": True,
                "sum": float(sum(nums, Decimal("0"))),
                "min": float(min(nums)) if nums else None,
                "max": float(max(nums)) if nums else None,
            }
        )
    else:
        sig["numeric"] = False
    return sig


def _manifest_tables(source_manifest: dict[str, Any]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for hyper in source_manifest.get("hyper_files", []):
        for table in hyper.get("tables", []):
            item = dict(table)
            item["archive_member"] = hyper.get("archive_member")
            result.append(item)
    return result


def _local_materialized_csv(workbook_folder: Path, table: dict[str, Any]) -> Path | None:
    raw = str(table.get("csv_file") or "")
    candidates: list[Path] = []
    if raw:
        candidates.append(Path(raw))
        candidates.append(workbook_folder / "materialized_source" / "tables" / Path(raw.replace("\\", "/")).name)
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return None


def _semantic_data_dir(workbook_folder: Path) -> Path | None:
    roots = sorted((workbook_folder / "powerbi_artifact").glob("*.SemanticModel"))
    for root in roots:
        data = root / "Data"
        if data.exists():
            return data
    return None


def _embedded_csv_for_table(data_dir: Path | None, target_table: str) -> Path | None:
    if data_dir is None:
        return None
    candidates = sorted(data_dir.glob(f"{target_table}__*.csv"))
    if len(candidates) == 1:
        return candidates[0]
    exact = data_dir / target_table
    if exact.exists():
        return exact
    return None


def _table_mapped_columns(model_wb: dict[str, Any], target_table: str) -> list[str]:
    columns = []
    for item in model_wb.get("field_mappings", []):
        if item.get("target_table") != target_table:
            continue
        if item.get("status") != "PLANNED":
            continue
        source_col = item.get("source_physical_column")
        target_col = item.get("target_field_name")
        if source_col and target_col and source_col == target_col:
            columns.append(source_col)
        elif target_col:
            columns.append(target_col)
    return sorted(set(columns))


def _match_manifest_table(
    tables: list[dict[str, Any]], mapped_columns: list[str]
) -> tuple[dict[str, Any] | None, str | None]:
    wanted = set(mapped_columns)
    if not wanted:
        return None, "NO_MAPPED_COLUMNS"
    scored: list[tuple[int, int, dict[str, Any]]] = []
    for table in tables:
        cols = {str(c.get("name")) for c in table.get("columns", []) if c.get("name")}
        overlap = len(wanted & cols)
        missing = len(wanted - cols)
        if overlap:
            scored.append((overlap, -missing, table))
    if not scored:
        return None, "NO_SOURCE_TABLE_WITH_MAPPED_COLUMNS"
    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    best = scored[0]
    ties = [x for x in scored if x[:2] == best[:2]]
    if len(ties) > 1:
        return None, "AMBIGUOUS_SOURCE_TABLE_MATCH"
    if best[0] < len(wanted):
        return None, "INCOMPLETE_SOURCE_COLUMN_COVERAGE"
    return best[2], None


def validate_data_materialization(
    workbook_folder: Path,
    source_manifest: dict[str, Any],
    model_plan: dict[str, Any],
) -> list[dict[str, Any]]:
    workbooks = model_plan.get("workbooks", [])
    model_wb = workbooks[0] if workbooks else {}
    manifest_tables = _manifest_tables(source_manifest)
    data_dir = _semantic_data_dir(workbook_folder)
    checks: list[dict[str, Any]] = []

    for mapping in model_wb.get("tables", []):
        target_table = mapping.get("target_table")
        if not target_table or mapping.get("status") != "PLANNED":
            continue
        mapped_columns = _table_mapped_columns(model_wb, target_table)
        source_table, source_reason = _match_manifest_table(manifest_tables, mapped_columns)
        target_csv = _embedded_csv_for_table(data_dir, target_table)
        item: dict[str, Any] = {
            "target_table": target_table,
            "mapped_column_count": len(mapped_columns),
            "status": "REVIEW_REQUIRED",
            "issues": [],
        }
        if source_table is None:
            item["issues"].append(source_reason or "SOURCE_TABLE_NOT_RESOLVED")
            checks.append(item)
            continue
        source_csv = _local_materialized_csv(workbook_folder, source_table)
        if source_csv is None:
            item["issues"].append("SOURCE_CSV_NOT_FOUND")
            checks.append(item)
            continue
        if target_csv is None:
            item["issues"].append("TARGET_SEMANTIC_DATA_CSV_NOT_FOUND")
            item["source_csv"] = str(source_csv)
            checks.append(item)
            continue

        source_rows = _read_csv(source_csv)
        target_rows = _read_csv(target_csv)
        item.update(
            {
                "source_csv": str(source_csv),
                "target_csv": str(target_csv),
                "source_row_count": len(source_rows),
                "target_row_count": len(target_rows),
                "column_checks": [],
            }
        )
        if len(source_rows) != len(target_rows):
            item["issues"].append("ROW_COUNT_MISMATCH")

        source_cols = set(source_rows[0].keys()) if source_rows else set(mapped_columns)
        target_cols = set(target_rows[0].keys()) if target_rows else set(mapped_columns)
        for column in mapped_columns:
            col_item: dict[str, Any] = {"column": column}
            if column not in source_cols:
                col_item["status"] = "MISMATCH"
                col_item["reason"] = "SOURCE_COLUMN_MISSING"
                item["issues"].append(f"SOURCE_COLUMN_MISSING:{column}")
            elif column not in target_cols:
                col_item["status"] = "MISMATCH"
                col_item["reason"] = "TARGET_COLUMN_MISSING"
                item["issues"].append(f"TARGET_COLUMN_MISSING:{column}")
            else:
                source_sig = _column_signature(source_rows, column)
                target_sig = _column_signature(target_rows, column)
                col_item["source_signature"] = source_sig
                col_item["target_signature"] = target_sig
                if source_sig == target_sig:
                    col_item["status"] = "MATCH"
                else:
                    col_item["status"] = "MISMATCH"
                    item["issues"].append(f"COLUMN_SIGNATURE_MISMATCH:{column}")
            item["column_checks"].append(col_item)

        item["status"] = "MATCH" if not item["issues"] else "MISMATCH"
        checks.append(item)
    return checks


_TMDL_PROPERTY = re.compile(
    r"^\s*(lineageTag|formatString|displayFolder|isHidden|description|annotation|changedProperty|"
    r"dataCategory|isDataTypeInferred|summarizeBy|sourceColumn|dataType|kpi|extendedProperty)\b"
)


def _parse_tmdl_measures(workbook_folder: Path) -> dict[str, str]:
    """Return {measure name: DAX expression} from the generated TMDL tables.

    Handles both ``measure X = <expr>`` on one line and the multi-line form::

        measure 'X' =
                VAR ...
                RETURN ...
            lineageTag: ...

    where the expression lines are indented deeper than the property lines.
    """

    result: dict[str, str] = {}
    roots = sorted((workbook_folder / "powerbi_artifact").glob("*.SemanticModel"))
    if not roots:
        return result
    tables_dir = roots[0] / "definition" / "tables"
    if not tables_dir.exists():
        return result
    header = re.compile(r"^(?P<indent>\s*)measure\s+(?P<n>'(?:''|[^'])*'|[^=]+?)\s*=\s*(?P<expr>.*?)\s*$")
    for path in sorted(tables_dir.glob("*.tmdl")):
        lines = path.read_text(encoding="utf-8-sig").splitlines()
        index = 0
        while index < len(lines):
            match = header.match(lines[index])
            index += 1
            if not match:
                continue
            name = _strip_quotes(match.group("n").strip())
            base_indent = len(match.group("indent"))
            parts = [match.group("expr")] if match.group("expr") else []
            while index < len(lines):
                line = lines[index]
                if not line.strip():
                    index += 1
                    continue
                indent = len(line) - len(line.lstrip())
                if _TMDL_PROPERTY.match(line) or indent < base_indent + 2:
                    break
                parts.append(line.strip())
                index += 1
            expression = " ".join(part for part in parts if part).strip()
            if expression:
                result[name] = expression
    return result


def _parameter_defaults(canonical: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    by_id: dict[str, Any] = {}
    by_name: dict[str, Any] = {}
    for wb in canonical.get("workbooks", []):
        for parameter in wb.get("parameters", []):
            by_id[str(parameter.get("id"))] = parameter.get("default_value")
            by_name[str(parameter.get("name"))] = parameter.get("default_value")
    return by_id, by_name


def _rows_by_target_table(workbook_folder: Path, model_plan: dict[str, Any]) -> dict[str, list[dict[str, str]]]:
    data_dir = _semantic_data_dir(workbook_folder)
    result: dict[str, list[dict[str, str]]] = {}
    model_wbs = model_plan.get("workbooks", [])
    model_wb = model_wbs[0] if model_wbs else {}
    for mapping in model_wb.get("tables", []):
        table = mapping.get("target_table")
        if not table:
            continue
        csv_path = _embedded_csv_for_table(data_dir, table)
        if csv_path and csv_path.exists():
            result[table] = _read_csv(csv_path)
    return result


def _calc_field_lookup(calc: dict[str, Any]) -> dict[str, tuple[str, str]]:
    result: dict[str, tuple[str, str]] = {}
    for field in calc.get("referenced_fields", []):
        table = field.get("target_table")
        column = field.get("target_column")
        if not table or not column:
            continue
        for key in (field.get("source_field_id"), field.get("source_field_name"), column):
            if not key:
                continue
            text = str(key).strip()
            result[text.casefold()] = (table, column)
            result[text.strip("[]").casefold()] = (table, column)
    return result


def _resolve_field(calc: dict[str, Any], token: str) -> tuple[str, str] | None:
    lookup = _calc_field_lookup(calc)
    key = token.strip().strip("[]").casefold()
    return lookup.get(key) or lookup.get(f"[{key}]")


def _aggregate(rows: list[dict[str, str]], column: str, function: str) -> Any:
    values = [row.get(column) for row in rows if row.get(column) not in (None, "")]
    function = function.upper()
    if function == "COUNT":
        return Decimal(len(values))
    if function in {"COUNTD", "DISTINCTCOUNT"}:
        return Decimal(len(set(values)))
    nums = [_as_decimal(v) for v in values]
    if not values or any(v is None for v in nums):
        return None
    numbers = [v for v in nums if v is not None]
    if function == "SUM":
        return sum(numbers, Decimal("0"))
    if function in {"AVG", "AVERAGE"}:
        return sum(numbers, Decimal("0")) / Decimal(len(numbers)) if numbers else None
    if function == "MIN":
        return min(numbers) if numbers else None
    if function == "MAX":
        return max(numbers) if numbers else None
    return None


def _source_year_filtered_sum(
    formula: str,
    calc: dict[str, Any],
    rows_by_table: dict[str, list[dict[str, str]]],
    param_defaults_by_id: dict[str, Any],
) -> EvalResult:
    pattern = re.compile(
        r"^SUM\s*\(\s*IF\s+YEAR\s*\(\s*\[(?P<date>[^\]]+)\]\s*\)\s*=\s*"
        r"\[Parameters\]\.\[(?P<param>[^\]]+)\]\s*(?P<offset>[+-]\s*\d+)?\s+"
        r"THEN\s+\[(?P<value>[^\]]+)\]\s*(?:ELSE\s+NULL\s*)?END\s*\)\s*$",
        re.IGNORECASE,
    )
    match = pattern.match(_norm_formula(formula))
    if not match:
        return EvalResult(False, reason="UNSUPPORTED_SOURCE_EXPRESSION")
    date_ref = _resolve_field(calc, match.group("date"))
    value_ref = _resolve_field(calc, match.group("value"))
    if date_ref is None or value_ref is None or date_ref[0] != value_ref[0]:
        return EvalResult(False, reason="SOURCE_FIELD_BINDING_UNRESOLVED")
    default = param_defaults_by_id.get(f"[{match.group('param')}]", param_defaults_by_id.get(match.group("param")))
    if default is None:
        return EvalResult(False, reason="SOURCE_PARAMETER_DEFAULT_MISSING")
    try:
        target_year = int(default)
    except (TypeError, ValueError):
        return EvalResult(False, reason="SOURCE_PARAMETER_DEFAULT_NOT_INTEGER")
    offset = match.group("offset")
    if offset:
        target_year += int(offset.replace(" ", ""))
    table, date_col = date_ref
    _, value_col = value_ref
    rows = rows_by_table.get(table)
    if rows is None:
        return EvalResult(False, reason="SOURCE_TARGET_TABLE_DATA_MISSING")
    total = Decimal("0")
    found_numeric = False
    for row in rows:
        if _year(row.get(date_col)) != target_year:
            continue
        number = _as_decimal(row.get(value_col))
        if number is not None:
            total += number
            found_numeric = True
    return EvalResult(True, total if found_numeric else Decimal("0"))


def evaluate_source_scalar(
    calc: dict[str, Any],
    rows_by_table: dict[str, list[dict[str, str]]],
    param_defaults_by_id: dict[str, Any],
    calc_by_id: dict[str, dict[str, Any]],
    source_cache: dict[str, EvalResult],
    stack: set[str] | None = None,
) -> EvalResult:
    calc_id = str(calc.get("source_calculation_id") or calc.get("source_calculation_name") or "")
    if calc_id in source_cache:
        return source_cache[calc_id]
    stack = set(stack or set())
    if calc_id in stack:
        return EvalResult(False, reason="SOURCE_CALCULATION_CYCLE")
    stack.add(calc_id)
    formula = _norm_formula(calc.get("source_formula"))
    if not formula:
        result = EvalResult(False, reason="SOURCE_FORMULA_MISSING")
    elif _CONTEXT_SENSITIVE_SOURCE.search(formula):
        result = EvalResult(False, reason="TABLEAU_TABLE_CALCULATION_CONTEXT")
    elif _LOD_SOURCE.search(formula):
        result = EvalResult(False, reason="TABLEAU_LOD_FILTER_CONTEXT")
    elif re.fullmatch(r"[-+]?\d+(?:\.\d+)?", formula):
        result = EvalResult(True, Decimal(formula))
    elif formula.upper() == "TRUE":
        result = EvalResult(True, True)
    elif formula.upper() == "FALSE":
        result = EvalResult(True, False)
    else:
        const_match = re.fullmatch(r"(?i)(?:MIN|MAX)\s*\(\s*([-+]?\d+(?:\.\d+)?)\s*\)", formula)
        if const_match:
            result = EvalResult(True, Decimal(const_match.group(1)))
        else:
            agg_match = re.fullmatch(
                r"(?i)(SUM|AVG|AVERAGE|MIN|MAX|COUNT|COUNTD)\s*\(\s*\[([^\]]+)\]\s*\)", formula
            )
            if agg_match:
                ref = _resolve_field(calc, agg_match.group(2))
                if ref is None:
                    result = EvalResult(False, reason="SOURCE_FIELD_BINDING_UNRESOLVED")
                else:
                    table, column = ref
                    rows = rows_by_table.get(table)
                    if rows is None:
                        result = EvalResult(False, reason="SOURCE_TARGET_TABLE_DATA_MISSING")
                    else:
                        value = _aggregate(rows, column, agg_match.group(1))
                        result = EvalResult(value is not None, value, None if value is not None else "SOURCE_AGGREGATE_NOT_NUMERIC")
            else:
                result = _source_year_filtered_sum(formula, calc, rows_by_table, param_defaults_by_id)
                if not result.supported:
                    # Conservative dependent-measure arithmetic. Only calculation IDs are substituted;
                    # field references outside supported aggregate patterns remain unsupported.
                    refs = re.findall(r"\[([^\]]+)\]", formula)
                    replacements: dict[str, Any] = {}
                    unresolved = False
                    for ref in refs:
                        key = f"[{ref}]"
                        dep = calc_by_id.get(key)
                        if dep is None:
                            unresolved = True
                            break
                        dep_result = evaluate_source_scalar(dep, rows_by_table, param_defaults_by_id, calc_by_id, source_cache, stack)
                        if not dep_result.supported or _as_decimal(dep_result.value) is None:
                            unresolved = True
                            break
                        replacements[key] = dep_result.value
                    if refs and not unresolved:
                        expr = formula
                        for key, value in sorted(replacements.items(), key=lambda x: len(x[0]), reverse=True):
                            expr = expr.replace(key, str(value))
                        expr = expr.replace("(", "(").replace(")", ")")
                        if re.fullmatch(r"[0-9eE+\-*/().\s]+", expr):
                            try:
                                node = ast.parse(expr, mode="eval")
                                allowed = (
                                    ast.Expression, ast.BinOp, ast.UnaryOp, ast.Add, ast.Sub,
                                    ast.Mult, ast.Div, ast.USub, ast.UAdd, ast.Constant, ast.Load,
                                )
                                if all(isinstance(n, allowed) for n in ast.walk(node)):
                                    value = eval(compile(node, "<source-parity>", "eval"), {"__builtins__": {}}, {})
                                    result = EvalResult(True, Decimal(str(value)))
                            except Exception:
                                pass
    source_cache[calc_id] = result
    return result


def _dax_table_column(match: re.Match[str]) -> tuple[str, str]:
    return match.group("table").replace("''", "'"), match.group("column")


def _dax_selected_default(text: str) -> Any:
    raw = text.strip()
    if raw.startswith('"') and raw.endswith('"'):
        return raw[1:-1].replace('""', '"')
    num = _as_decimal(raw)
    return num if num is not None else raw


def _dax_year_filter_value(default: Any, offset: str | None) -> int | None:
    num = _as_decimal(default)
    if num is None:
        return None
    value = int(num)
    if offset:
        value += int(offset.replace(" ", ""))
    return value


def _dax_split_args(text: str) -> list[str] | None:
    """Split the arguments of one top-level function call, e.g. DIVIDE(a, b, c). None if not a call."""

    match = re.fullmatch(r"(?i)DIVIDE\s*\((.*)\)", text.strip(), flags=re.S)
    if not match:
        return None
    body = match.group(1)
    args, depth, current, in_string = [], 0, "", False
    for ch in body:
        if ch == '"':
            in_string = not in_string
        if not in_string:
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
            elif ch == "," and depth == 0:
                args.append(current.strip())
                current = ""
                continue
        current += ch
    args.append(current.strip())
    if depth != 0 or len(args) not in (2, 3):
        return None
    return args


def _dax_divide_args(expression: str) -> list[str] | None:
    return _dax_split_args(expression)


def evaluate_dax_scalar(
    expression: str,
    rows_by_table: dict[str, list[dict[str, str]]],
    measure_expressions: dict[str, str],
    dax_cache: dict[str, EvalResult],
    measure_name: str | None = None,
    stack: set[str] | None = None,
) -> EvalResult:
    if measure_name and measure_name in dax_cache:
        return dax_cache[measure_name]
    stack = set(stack or set())
    if measure_name:
        if measure_name in stack:
            return EvalResult(False, reason="DAX_MEASURE_CYCLE")
        stack.add(measure_name)
    expr = _norm_formula(expression)
    result: EvalResult
    if not expr:
        result = EvalResult(False, reason="DAX_EXPRESSION_MISSING")
    elif re.fullmatch(r"[-+]?\d+(?:\.\d+)?", expr):
        result = EvalResult(True, Decimal(expr))
    elif expr.upper() == "TRUE()":
        result = EvalResult(True, True)
    elif expr.upper() == "FALSE()":
        result = EvalResult(True, False)
    elif _dax_divide_args(expr) is not None:
        parts = _dax_divide_args(expr)
        numerator = evaluate_dax_scalar(parts[0], rows_by_table, measure_expressions, dax_cache, None, stack)
        denominator = evaluate_dax_scalar(parts[1], rows_by_table, measure_expressions, dax_cache, None, stack)
        if not (numerator.supported and denominator.supported):
            result = EvalResult(False, reason=numerator.reason or denominator.reason or "DAX_DIVIDE_OPERAND_NOT_EVALUABLE")
        else:
            num, den = _as_decimal(numerator.value), _as_decimal(denominator.value)
            if num is None or den is None:
                result = EvalResult(False, reason="DAX_DIVIDE_OPERAND_NOT_NUMERIC")
            elif den == 0:
                alternative = evaluate_dax_scalar(parts[2], rows_by_table, measure_expressions, dax_cache, None, stack) if len(parts) > 2 else None
                if alternative is not None and alternative.supported:
                    result = alternative
                else:
                    result = EvalResult(False, reason="DAX_DIVIDE_BY_ZERO_WITHOUT_ALTERNATIVE")
            else:
                result = EvalResult(True, num / den)
    else:
        agg = re.fullmatch(
            r"(?i)(SUM|AVERAGE|MIN|MAX|COUNT|DISTINCTCOUNT)\s*\(\s*'(?P<table>(?:''|[^'])+)'\[(?P<column>[^\]]+)\]\s*\)",
            expr,
        )
        if agg:
            table, column = _dax_table_column(agg)
            rows = rows_by_table.get(table)
            value = _aggregate(rows or [], column, agg.group(1)) if rows is not None else None
            result = EvalResult(value is not None, value, None if value is not None else "DAX_TABLE_OR_COLUMN_NOT_EVALUABLE")
        else:
            calc = re.fullmatch(
                r"(?i)CALCULATE\s*\(\s*SUM\s*\(\s*'(?P<table>(?:''|[^'])+)'\[(?P<value>[^\]]+)\]\s*\)\s*,\s*"
                r"YEAR\s*\(\s*'(?P=table)'\[(?P<date>[^\]]+)\]\s*\)\s*=\s*"
                r"SELECTEDVALUE\s*\(\s*'[^']+'\[[^\]]+\]\s*,\s*(?P<default>[^\)]+)\)\s*(?P<offset>[+-]\s*\d+)?\s*\)",
                expr,
            )
            sumx_filter = re.fullmatch(
                r"(?i)SUMX\s*\(\s*FILTER\s*\(\s*'(?P<table>(?:''|[^'])+)'\s*,\s*"
                r"YEAR\s*\(\s*'(?P=table)'\[(?P<date>[^\]]+)\]\s*\)\s*=\s*"
                r"SELECTEDVALUE\s*\(\s*'[^']+'\[[^\]]+\]\s*,\s*(?P<default>[^\)]+)\)\s*(?P<offset>[+-]\s*\d+)?\s*\)\s*,\s*"
                r"'(?P=table)'\[(?P<value>[^\]]+)\]\s*\)",
                expr,
            )
            sumx_if = re.fullmatch(
                r"(?i)SUMX\s*\(\s*'(?P<table>(?:''|[^'])+)'\s*,\s*IF\s*\(\s*"
                r"YEAR\s*\(\s*'(?P=table)'\[(?P<date>[^\]]+)\]\s*\)\s*=\s*"
                r"SELECTEDVALUE\s*\(\s*'[^']+'\[[^\]]+\]\s*,\s*(?P<default>[^\)]+)\)\s*(?P<offset>[+-]\s*\d+)?\s*,\s*"
                r"'(?P=table)'\[(?P<value>[^\]]+)\]\s*\)\s*\)",
                expr,
            )
            year_match = calc or sumx_filter or sumx_if
            if year_match:
                table = year_match.group("table").replace("''", "'")
                rows = rows_by_table.get(table)
                year_value = _dax_year_filter_value(_dax_selected_default(year_match.group("default")), year_match.group("offset"))
                if rows is None or year_value is None:
                    result = EvalResult(False, reason="DAX_YEAR_FILTER_CONTEXT_NOT_EVALUABLE")
                else:
                    total = Decimal("0")
                    for row in rows:
                        if _year(row.get(year_match.group("date"))) != year_value:
                            continue
                        num = _as_decimal(row.get(year_match.group("value")))
                        if num is not None:
                            total += num
                    result = EvalResult(True, total)
            else:
                values_sum = re.fullmatch(
                    r"(?i)SUMX\s*\(\s*VALUES\s*\(\s*'(?P<table>(?:''|[^'])+)'\[(?P<dim>[^\]]+)\]\s*\)\s*,\s*"
                    r"CALCULATE\s*\(\s*SUM\s*\(\s*'(?P=table)'\[(?P<value>[^\]]+)\]\s*\)\s*\)\s*\)",
                    expr,
                )
                if values_sum:
                    table = values_sum.group("table").replace("''", "'")
                    rows = rows_by_table.get(table)
                    value = _aggregate(rows or [], values_sum.group("value"), "SUM") if rows is not None else None
                    result = EvalResult(value is not None, value, None if value is not None else "DAX_VALUES_SUM_NOT_EVALUABLE")
                else:
                    # Measure-only arithmetic / DIVIDE. Column references make this unsafe for scalar emulation.
                    if re.search(r"'[^']+'\[[^\]]+\]", expr):
                        result = EvalResult(False, reason="DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE")
                    else:
                        work = expr
                        divide_pattern = re.compile(r"(?i)DIVIDE\s*\(([^,]+),([^\)]+)\)")
                        # Resolve simple DIVIDE recursively by evaluating arguments after measure substitution.
                        refs = re.findall(r"\[([^\]]+)\]", work)
                        unresolved = False
                        for ref in sorted(set(refs), key=len, reverse=True):
                            dep_expr = measure_expressions.get(ref)
                            if dep_expr is None:
                                unresolved = True
                                break
                            dep_result = evaluate_dax_scalar(dep_expr, rows_by_table, measure_expressions, dax_cache, ref, stack)
                            dep_num = _as_decimal(dep_result.value) if dep_result.supported else None
                            if dep_num is None:
                                unresolved = True
                                break
                            work = work.replace(f"[{ref}]", str(dep_num))
                        if unresolved:
                            result = EvalResult(False, reason="DAX_DEPENDENCY_NOT_EVALUABLE")
                        else:
                            # Iteratively reduce DIVIDE(a,b) where a/b are arithmetic-only.
                            for _ in range(10):
                                match = divide_pattern.search(work)
                                if not match:
                                    break
                                try:
                                    num = _safe_numeric_eval(match.group(1))
                                    den = _safe_numeric_eval(match.group(2))
                                except Exception:
                                    unresolved = True
                                    break
                                replacement = "0" if den == 0 else str(num / den)
                                work = work[: match.start()] + replacement + work[match.end() :]
                            if unresolved or not re.fullmatch(r"[0-9eE+\-*/().\s]+", work):
                                result = EvalResult(False, reason="DAX_EXPRESSION_NOT_SUPPORTED_BY_STATIC_EMULATOR")
                            else:
                                try:
                                    result = EvalResult(True, Decimal(str(_safe_numeric_eval(work))))
                                except Exception:
                                    result = EvalResult(False, reason="DAX_EXPRESSION_NOT_SUPPORTED_BY_STATIC_EMULATOR")
    if measure_name:
        dax_cache[measure_name] = result
    return result


def _safe_numeric_eval(expr: str) -> float:
    node = ast.parse(expr, mode="eval")
    allowed = (
        ast.Expression,
        ast.BinOp,
        ast.UnaryOp,
        ast.Add,
        ast.Sub,
        ast.Mult,
        ast.Div,
        ast.USub,
        ast.UAdd,
        ast.Constant,
        ast.Load,
    )
    if not all(isinstance(n, allowed) for n in ast.walk(node)):
        raise ValueError("Unsafe expression")
    return float(eval(compile(node, "<parity>", "eval"), {"__builtins__": {}}, {}))


def _tableau_aggregate_value(
    calc: dict[str, Any],
    rows_by_table: dict[str, list[dict[str, str]]],
    param_by_id: dict[str, Any],
) -> tuple[Any, str | None]:
    """Tableau-side grand total for an aggregate formula, from the workbook's own rows.

    Only formulas whose fields all come from one table are evaluated.  Source names are
    mapped to the materialized column names through the calculation's referenced fields.
    """

    fields = [f for f in calc.get("referenced_fields") or [] if f.get("target_table") and f.get("target_column")]
    tables = {str(f["target_table"]) for f in fields}
    if len(tables) != 1:
        return None, "NOT_SINGLE_TABLE_FORMULA"
    table = tables.pop()
    rows = rows_by_table.get(table) or []
    if not rows:
        return None, "SOURCE_TABLE_DATA_MISSING"

    alias: dict[str, str] = {}
    for f in fields:
        source_name = str(f.get("source_field_name") or "").strip("[]")
        if source_name:
            alias[source_name] = str(f["target_column"])
    aligned = []
    for row in rows:
        new_row = dict(row)
        for source_name, target in alias.items():
            if target in row:
                new_row[source_name] = row[target]
        aligned.append(new_row)

    parameters = {str(key).strip("[]").split("].[")[-1].strip("[]"): value for key, value in param_by_id.items()}
    value, reason = evaluate_grand_total(
        str(calc.get("source_formula") or ""),
        aligned,
        set(aligned[0].keys()),
        parameters,
    )
    return value, reason


def _verdict(item: dict[str, Any], source_result: EvalResult, dax_result: EvalResult) -> tuple[str, str]:
    """One explicit verdict per calculation, with the reason.

    CONFIRMED            both sides computed, values equal, no semantic review flag
    MATCH_NEEDS_REVIEW   values equal on the default context, but the calculation is review-flagged
    MISMATCH             both sides computed, values differ
    NOT_EVALUABLE        at least one side could not be computed (the reason says which side)
    """

    status = item.get("status")
    if status == "MISMATCH":
        return "MISMATCH", "VALUES_DIFFER"
    if status in ("MATCH", "MATCH_WITH_ROUNDING"):
        return "CONFIRMED", "BOTH_SIDES_COMPUTED_AND_EQUAL"
    if source_result.supported and dax_result.supported:
        return "MATCH_NEEDS_REVIEW", "DEFAULT_CONTEXT_MATCH_ONLY"
    sides = []
    if not source_result.supported:
        sides.append("TABLEAU:" + str(source_result.reason or "NOT_COMPUTED"))
    if not dax_result.supported:
        sides.append("POWERBI:" + str(dax_result.reason or "NOT_COMPUTED"))
    return "NOT_EVALUABLE", "; ".join(sides) or "NOT_COMPUTED"


def validate_calculations(
    workbook_folder: Path,
    canonical: dict[str, Any],
    model_plan: dict[str, Any],
    dax_plan: dict[str, Any],
) -> list[dict[str, Any]]:
    rows_by_table = _rows_by_target_table(workbook_folder, model_plan)
    tmdl_measures = _parse_tmdl_measures(workbook_folder)
    param_by_id, _ = _parameter_defaults(canonical)
    dax_wbs = dax_plan.get("workbooks", [])
    dax_wb = dax_wbs[0] if dax_wbs else {}
    calculations = dax_wb.get("calculations", [])
    calc_by_id = {
        str(c.get("source_calculation_id")): c
        for c in calculations
        if c.get("source_calculation_id")
    }
    measure_exprs = dict(tmdl_measures)
    for calc in calculations:
        name = calc.get("target_name") or calc.get("source_calculation_name")
        expr = calc.get("artifact_dax_expression") or calc.get("dax_expression") or calc.get("candidate_dax_expression")
        if name and expr and name not in measure_exprs:
            measure_exprs[str(name)] = str(expr)

    source_cache: dict[str, EvalResult] = {}
    dax_cache: dict[str, EvalResult] = {}
    results: list[dict[str, Any]] = []
    for calc in calculations:
        target_name = str(calc.get("target_name") or calc.get("source_calculation_name") or "")
        source_formula = str(calc.get("source_formula") or "")
        expression = tmdl_measures.get(target_name) or calc.get("artifact_dax_expression") or calc.get("dax_expression")
        if not expression:
            # Calculated columns and deliberately deferred calculations are not scalar parity candidates here.
            continue
        if not source_formula.strip() or "[" not in source_formula:
            # No Tableau formula, or a constant with no field reference (for example a placeholder
            # measure that returns 1).  Such a comparison proves nothing about the workbook's data.
            results.append({
                "target_name": target_name,
                "status": "NOT_APPLICABLE",
                "verdict": "NOT_APPLICABLE",
                "verdict_reason": "NO_TABLEAU_FORMULA" if not source_formula.strip() else "CONSTANT_FORMULA_NO_DATA_REFERENCE",
            })
            continue
        item: dict[str, Any] = {
            "source_calculation_id": calc.get("source_calculation_id"),
            "source_calculation_name": calc.get("source_calculation_name"),
            "target_name": target_name,
            "source_formula": source_formula,
            "artifact_dax_expression": expression,
            "semantic_review_required": bool(calc.get("artifact_semantic_review_required")),
        }
        source_result = evaluate_source_scalar(calc, rows_by_table, param_by_id, calc_by_id, source_cache)
        source_method = "STATIC_SOURCE_EVALUATION"
        if not source_result.supported:
            aggregate_value, aggregate_reason = _tableau_aggregate_value(calc, rows_by_table, param_by_id)
            if aggregate_value is not None:
                source_result = EvalResult(True, aggregate_value)
                source_method = "TABLEAU_AGGREGATE_EVALUATOR"
            elif aggregate_reason:
                source_result = EvalResult(False, reason=source_result.reason or aggregate_reason)
        dax_result = evaluate_dax_scalar(str(expression), rows_by_table, measure_exprs, dax_cache, target_name)
        item["source_evaluation"] = {
            "supported": source_result.supported,
            "value": _value_for_json(source_result.value),
            "reason": source_result.reason,
            "method": source_method,
        }
        item["target_static_evaluation"] = {
            "supported": dax_result.supported,
            "value": _value_for_json(dax_result.value),
            "reason": dax_result.reason,
        }
        if source_result.supported and dax_result.supported:
            status, detail = _compare_values(source_result.value, dax_result.value)
            item.update(detail)
            if calc.get("artifact_semantic_review_required"):
                item["status"] = "REVIEW_REQUIRED"
                item["static_default_context_match"] = status in {"MATCH", "MATCH_WITH_ROUNDING"}
                item["reason"] = "STATIC_DEFAULT_CONTEXT_MATCH_DOES_NOT_PROVE_TABLEAU_CONTEXT_EQUIVALENCE"
            else:
                item["status"] = status
        else:
            item["status"] = "REVIEW_REQUIRED"
            item["reason"] = source_result.reason or dax_result.reason or "STATIC_EVALUATION_NOT_SUPPORTED"
        item["verdict"], item["verdict_reason"] = _verdict(item, source_result, dax_result)
        results.append(item)
    return results


def validate_runtime_snapshot(
    workbook_folder: Path,
    calculation_checks: list[dict[str, Any]],
) -> dict[str, Any]:
    path = workbook_folder / "validation" / "powerbi_runtime_values.json"
    if not path.exists():
        return {
            "status": "NOT_RUN",
            "runtime_checked": False,
            "reason": "No Power BI runtime value snapshot was supplied. Static parity does not execute the Power BI formula engine.",
            "checks": [],
        }
    payload = load_json(path)
    measures = payload.get("measures", {})
    if isinstance(measures, list):
        measures = {str(x.get("target_name")): x.get("value") for x in measures if x.get("target_name")}
    # Optional ground truth copied from Tableau itself (for example the grand total
    # shown by "View Data" / a crosstab export).  It lets context-sensitive
    # measures (LOD / table calcs) that the static evaluator cannot compute be
    # compared against a real Tableau number.
    tableau_expected = payload.get("tableau_expected", {}) or {}
    if isinstance(tableau_expected, list):
        tableau_expected = {str(x.get("target_name")): x.get("value") for x in tableau_expected if x.get("target_name")}
    checks = []
    by_name = {str(x.get("target_name")): x for x in calculation_checks}
    for name, runtime_value in measures.items():
        if name in tableau_expected and tableau_expected[name] is not None:
            expected = tableau_expected[name]
            status, detail = _compare_values(expected, runtime_value)
            checks.append({
                "target_name": name,
                "expected_source_value": expected,
                "expected_source": "TABLEAU_USER_SUPPLIED",
                "power_bi_runtime_value": runtime_value,
                "status": status,
                **detail,
            })
            continue
        static = by_name.get(str(name))
        if not static or not static.get("source_evaluation", {}).get("supported"):
            checks.append({"target_name": name, "status": "REVIEW_REQUIRED", "reason": "SOURCE_EXPECTED_VALUE_NOT_STATICALLY_EVALUABLE"})
            continue
        expected = static["source_evaluation"]["value"]
        status, detail = _compare_values(expected, runtime_value)
        checks.append({"target_name": name, "expected_source_value": expected, "expected_source": "STATIC_SOURCE_EVALUATION", "power_bi_runtime_value": runtime_value, "status": status, **detail})
    mismatch_count = sum(1 for x in checks if x.get("status") == "MISMATCH")
    review_count = sum(1 for x in checks if x.get("status") == "REVIEW_REQUIRED")
    status = "FAIL" if mismatch_count else ("PASS_WITH_REVIEW" if review_count else "PASS")
    return {
        "status": status,
        "runtime_checked": True,
        "snapshot_file": str(path),
        "checks": checks,
        "summary": {
            "checked_count": len(checks),
            "match_count": sum(1 for x in checks if x.get("status") in {"MATCH", "MATCH_WITH_ROUNDING"}),
            "tableau_supplied_count": sum(1 for x in checks if x.get("expected_source") == "TABLEAU_USER_SUPPLIED"),
            "mismatch_count": mismatch_count,
            "review_required_count": review_count,
        },
    }


VERDICT_ORDER = ("CONFIRMED", "MATCH_NEEDS_REVIEW", "MISMATCH", "NOT_EVALUABLE", "NOT_APPLICABLE")


def _verdict_counts(calc_checks: list[dict[str, Any]]) -> dict[str, int]:
    counts = {verdict: 0 for verdict in VERDICT_ORDER}
    for item in calc_checks:
        verdict = str(item.get("verdict") or "NOT_EVALUABLE")
        counts[verdict] = counts.get(verdict, 0) + 1
    return counts


def _summarize(data_checks: list[dict[str, Any]], calc_checks: list[dict[str, Any]], runtime: dict[str, Any]) -> dict[str, Any]:
    data_matches = sum(1 for x in data_checks if x.get("status") == "MATCH")
    data_mismatches = sum(1 for x in data_checks if x.get("status") == "MISMATCH")
    data_review = sum(1 for x in data_checks if x.get("status") == "REVIEW_REQUIRED")
    calc_matches = sum(1 for x in calc_checks if x.get("status") in {"MATCH", "MATCH_WITH_ROUNDING"})
    calc_mismatches = sum(1 for x in calc_checks if x.get("status") == "MISMATCH")
    calc_review = sum(1 for x in calc_checks if x.get("status") == "REVIEW_REQUIRED")
    mismatch_count = data_mismatches + calc_mismatches + int(runtime.get("summary", {}).get("mismatch_count", 0))
    review_count = data_review + calc_review + int(runtime.get("summary", {}).get("review_required_count", 0))
    if mismatch_count:
        status = "FAIL"
    elif runtime.get("runtime_checked") and runtime.get("status") == "PASS" and not review_count:
        status = "PASS"
    else:
        status = "PASS_WITH_REVIEW"
    return {
        "status": status,
        "validation_mode": "STATIC_EMULATION_PLUS_OPTIONAL_POWER_BI_RUNTIME_SNAPSHOT",
        "data_tables_checked": len(data_checks),
        "data_table_matches": data_matches,
        "data_table_mismatches": data_mismatches,
        "data_table_review_required": data_review,
        "calculation_checks": len(calc_checks),
        "calculation_matches": calc_matches,
        "calculation_mismatches": calc_mismatches,
        "calculation_review_required": calc_review,
        "verdicts": _verdict_counts(calc_checks),
        "total_mismatch_count": mismatch_count,
        "total_review_required_count": review_count,
        "runtime_checked": bool(runtime.get("runtime_checked")),
        "runtime_status": runtime.get("status", "NOT_RUN"),
        "runtime_checks": int(runtime.get("summary", {}).get("checked_count", 0)),
        "runtime_matches": int(runtime.get("summary", {}).get("match_count", 0)),
        "runtime_tableau_supplied": int(runtime.get("summary", {}).get("tableau_supplied_count", 0)),
    }


def _write_markdown_report(workbook_folder: Path, payload: dict[str, Any]) -> Path:
    summary = payload["summary"]
    path = workbook_folder / "documentation" / "numerical_parity_report.md"
    lines = [
        "# Numerical Parity Validation",
        "",
        f"- Status: **{summary['status']}**",
        f"- Validation mode: `{summary['validation_mode']}`",
        f"- Data tables checked: {summary['data_tables_checked']}",
        f"- Data table mismatches: {summary['data_table_mismatches']}",
        f"- Calculations statically checked: {summary['calculation_checks']}",
        f"- Calculation static matches: {summary['calculation_matches']}",
        f"- Calculation mismatches: {summary['calculation_mismatches']}",
        f"- Review-required calculation checks: {summary['calculation_review_required']}",
        f"- Power BI runtime queried/snapshot checked: {'YES' if summary['runtime_checked'] else 'NO'}",
        "",
        "## Evidence Categories",
        "",
        "- **Static materialization:** compares locally available source and generated model data.",
        "- **Static calculation evaluation:** checks only formulas and filter contexts supported by",
        "  the local evaluator. It does not execute the Power BI DAX engine.",
        "- **Runtime parity:** requires a Power BI execution result or an explicitly supplied",
        "  runtime snapshot. Do not infer runtime success from static checks.",
        "- **Not evaluable:** a missing input, unsupported expression or absent context prevents",
        "  a conclusion; it is not evidence of a match or mismatch.",
        "",
        "## Recommended Validation Procedure",
        "",
        "1. Investigate every mismatch, preserving the original source and output values.",
        "2. Review complex calculations at grouped and filtered levels, not grand totals alone.",
        "3. Verify partition/addressing, LOD scope, date logic and parameter dependencies.",
        "4. Capture the Power BI runtime output when runtime parity is required.",
        "5. Record evidence and a reviewer decision for every unresolved item.",
        "",
        "## Interpretation",
        "",
        "Static parity validates source materialization and a conservative subset of Tableau/DAX semantics over the local data. It does not claim that the Power BI formula engine was executed unless a runtime snapshot is explicitly supplied.",
        "",
    ]
    mismatches = [x for x in payload.get("calculation_checks", []) if x.get("status") == "MISMATCH"]
    if mismatches:
        lines.extend(["## Calculation mismatches", ""])
        for item in mismatches[:MAX_DETAIL_ROWS]:
            lines.append(f"- **{item.get('target_name')}**: source={item.get('source_evaluation', {}).get('value')} target={item.get('target_static_evaluation', {}).get('value')}")
        lines.append("")
    verdicts = payload.get("summary", {}).get("verdicts") or {}
    if verdicts:
        lines.extend(["## Verdict per calculation", ""])
        lines.append("| Verdict | Count | Meaning |")
        lines.append("|---|---:|---|")
        meanings = {
            "CONFIRMED": "both sides computed and equal; no review flag",
            "MATCH_NEEDS_REVIEW": "both sides computed and equal on the default context, but review is still required",
            "MISMATCH": "both sides computed and different",
            "NOT_EVALUABLE": "one side could not be computed; the reason is listed below",
            "NOT_APPLICABLE": "no Tableau formula to compare",
        }
        for verdict in VERDICT_ORDER:
            lines.append(f"| {verdict} | {verdicts.get(verdict, 0)} | {meanings[verdict]} |")
        lines.append("")
        lines.extend(["| Calculation | Verdict | Reason |", "|---|---|---|"])
        for item in payload.get("calculation_checks", []):
            lines.append(
                f"| {str(item.get('target_name'))[:50]} | {item.get('verdict', 'NOT_EVALUABLE')} | "
                f"{str(item.get('verdict_reason') or item.get('reason') or '')[:110]} |"
            )
        lines.append("")
    reviews = [x for x in payload.get("calculation_checks", []) if x.get("status") == "REVIEW_REQUIRED"]
    if reviews:
        lines.extend(["## Review required", ""])
        for item in reviews[:MAX_DETAIL_ROWS]:
            lines.append(f"- **{item.get('target_name')}**: {item.get('reason') or item.get('source_evaluation', {}).get('reason') or item.get('target_static_evaluation', {}).get('reason')}")
        lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def _update_documentation_manifest(workbook_folder: Path, payload: dict[str, Any], report_path: Path) -> None:
    path = workbook_folder / "documentation" / "documentation_manifest.json"
    manifest = load_json(path)
    if not manifest:
        return
    summary = payload["summary"]
    manifest["numerical_parity"] = summary
    documents = manifest.setdefault("documents", {})
    documents["numerical_parity_report"] = str(report_path)
    review_items = manifest.setdefault("review_items", [])
    # Drop any stale parity item so re-running Stage 20 (for example after a
    # runtime snapshot is supplied) always reflects the current result.
    review_items[:] = [
        x for x in review_items
        if not (isinstance(x, dict) and x.get("issue_id") == "NUMERICAL_PARITY_MISMATCH")
    ]
    if summary.get("total_mismatch_count", 0) > 0:
        review_items.append(
            {
                "priority": "HIGH",
                "category": "NUMERICAL_PARITY",
                "title": "Numerical parity mismatch",
                "reason": "Stage 20 detected one or more numerical parity mismatches between source expectations and generated target semantics/data.",
                "developer_action": "Open validation/numerical_parity.json, inspect every MISMATCH check and fix the DAX/data mapping, or sign off with a documented reason.",
                "deployment_blocker": True,
                "affected_objects": [
                    str(x.get("target_name"))
                    for x in payload.get("calculation_checks", [])
                    if x.get("status") == "MISMATCH"
                ],
                "source": "Numerical Parity Validation",
                "issue_id": "NUMERICAL_PARITY_MISMATCH",
                "code": "NUMERICAL_PARITY_MISMATCH",
            }
        )
    gate = review_gate.refresh_manifest_gate(manifest, workbook_root=workbook_folder)
    if gate["status"] == review_gate.GATE_BLOCKED and summary.get("total_mismatch_count", 0) > 0:
        gate["reason"] = "Numerical parity mismatch requires developer review."
    save_json(path, manifest)


def validate_numerical_parity(workbook_folder: str | Path) -> dict[str, Any]:
    workbook_folder = Path(workbook_folder)
    canonical = load_json(workbook_folder / "canonical" / "canonical.json")
    model_plan = load_json(workbook_folder / "planning" / "model_plan.json")
    dax_plan = load_json(workbook_folder / "generation" / "dax_plan.json")
    source_manifest = load_json(workbook_folder / "materialized_source" / "source_manifest.json")

    data_checks = validate_data_materialization(workbook_folder, source_manifest, model_plan)
    calculation_checks = validate_calculations(workbook_folder, canonical, model_plan, dax_plan)
    runtime = validate_runtime_snapshot(workbook_folder, calculation_checks)
    summary = _summarize(data_checks, calculation_checks, runtime)
    payload = {
        "validation_type": "NUMERICAL_PARITY_VALIDATION",
        "schema_version": "1.0",
        "generation_status": "COMPLETED",
        "summary": summary,
        "data_materialization_checks": data_checks,
        "calculation_checks": calculation_checks,
        "power_bi_runtime_validation": runtime,
        "rules": {
            "absolute_tolerance": float(ABS_TOLERANCE),
            "relative_tolerance": float(REL_TOLERANCE),
            "rounding_tolerance": float(ROUNDING_TOLERANCE),
            "static_emulation_is_not_power_bi_runtime_execution": True,
            "context_sensitive_tableau_semantics_remain_review_required": True,
        },
    }
    validation_path = workbook_folder / "validation" / "numerical_parity.json"
    save_json(validation_path, payload)
    report_path = _write_markdown_report(workbook_folder, payload)
    _update_documentation_manifest(workbook_folder, payload, report_path)
    payload["validation_file"] = str(validation_path)
    payload["report_file"] = str(report_path)
    return payload


def print_summary(payload: dict[str, Any]) -> None:
    s = payload.get("summary", {})
    print("NUMERICAL PARITY VALIDATION")
    print(f"Status          : {s.get('status', 'UNKNOWN')}")
    print(f"Mode            : STATIC + OPTIONAL RUNTIME SNAPSHOT")
    print(f"Data tables     : {s.get('data_tables_checked', 0)} checked, {s.get('data_table_mismatches', 0)} mismatches")
    print(f"Calculations    : {s.get('calculation_checks', 0)} checked")
    print(f"  matches       : {s.get('calculation_matches', 0)}")
    print(f"  mismatches    : {s.get('calculation_mismatches', 0)}")
    print(f"  review        : {s.get('calculation_review_required', 0)}")
    print(f"Runtime checked : {'YES' if s.get('runtime_checked') else 'NO'}")
    if not s.get("runtime_checked"):
        print("Runtime note    : Static parity does not execute the Power BI formula engine.")
    print(f"Report          : {payload.get('report_file')}")


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("Usage: python numerical_parity_validator.py <workbook-output-folder>")
    payload = validate_numerical_parity(sys.argv[1])
    print_summary(payload)


if __name__ == "__main__":
    main()
