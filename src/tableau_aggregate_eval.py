"""Evaluate Tableau aggregate formulas over the workbook's own data.

Used by the numerical parity check to obtain a Tableau-side value for calculations the
existing static evaluator cannot handle.  Scope is deliberately narrow:

* the formula's outermost value is an aggregate (SUM, AVG, MIN, MAX, COUNT, COUNTD) over a
  row-level expression, optionally combined with arithmetic between aggregates;
* row-level expressions use physical columns of ONE table, numbers, strings, + - * /,
  comparisons, AND/OR/NOT, IF / ELSEIF / ELSE / END, and YEAR / MONTH of a date column;
* parameters resolve to their default values.

Anything else returns ``None`` with a reason, so the caller records "not evaluable" rather
than guessing.  A result is a grand total over the whole table (no level-of-detail scope,
no table calculation addressing), which is exactly the context the parity check compares.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

_TOKEN = re.compile(
    r"\s*(?:(?P<num>\d+(?:\.\d+)?)|(?P<str>\"(?:[^\"]|\"\")*\")|(?P<field>\[[^\]]+\](?:\.\[[^\]]+\])?)"
    r"|(?P<op><=|>=|<>|[=<>+\-*/(),{}:])|(?P<word>[A-Za-z_][A-Za-z_0-9]*))"
)
AGGREGATES = {"SUM", "AVG", "MIN", "MAX", "COUNT", "COUNTD"}
ROW_FUNCTIONS = {"YEAR", "MONTH", "ABS", "ROUND"}


class Unsupported(Exception):
    pass


def _field_name(text: str) -> str:
    """'[Field]' -> 'Field'; '[Parameters].[P]' -> 'Parameters.P'."""

    parts = re.findall(r"\[([^\]]+)\]", text)
    return ".".join(parts)


def _tokenize(text: str) -> list[tuple[str, str]]:
    tokens: list[tuple[str, str]] = []
    pos = 0
    text = text.strip()
    while pos < len(text):
        match = _TOKEN.match(text, pos)
        if not match or match.end() == pos:
            raise Unsupported("UNSUPPORTED_TOKEN")
        pos = match.end()
        kind = match.lastgroup
        if kind == "num":
            tokens.append(("num", match.group("num")))
        elif kind == "str":
            tokens.append(("str", match.group("str")[1:-1].replace('""', '"')))
        elif kind == "field":
            tokens.append(("field", _field_name(match.group("field"))))
        elif kind == "op":
            tokens.append(("op", match.group("op")))
        else:
            tokens.append(("word", match.group("word").upper()))
    return tokens


class _Parser:
    """Recursive descent parser producing a small AST of tuples."""

    def __init__(self, tokens: list[tuple[str, str]]):
        self.tokens = tokens
        self.i = 0

    def peek(self) -> tuple[str, str] | None:
        return self.tokens[self.i] if self.i < len(self.tokens) else None

    def take(self, kind: str | None = None, value: str | None = None) -> tuple[str, str]:
        token = self.peek()
        if token is None or (kind and token[0] != kind) or (value and token[1] != value):
            raise Unsupported("UNEXPECTED_TOKEN")
        self.i += 1
        return token

    def parse(self) -> Any:
        node = self.expr()
        if self.peek() is not None:
            raise Unsupported("TRAILING_TOKENS")
        return node

    def expr(self) -> Any:
        return self.or_expr()

    def or_expr(self) -> Any:
        node = self.and_expr()
        while self.peek() == ("word", "OR"):
            self.take()
            node = ("or", node, self.and_expr())
        return node

    def and_expr(self) -> Any:
        node = self.not_expr()
        while self.peek() == ("word", "AND"):
            self.take()
            node = ("and", node, self.not_expr())
        return node

    def not_expr(self) -> Any:
        if self.peek() == ("word", "NOT"):
            self.take()
            return ("not", self.not_expr())
        return self.cmp()

    def cmp(self) -> Any:
        node = self.add()
        token = self.peek()
        if token and token[0] == "op" and token[1] in {"=", "<>", "<", "<=", ">", ">="}:
            self.take()
            node = ("cmp", token[1], node, self.add())
        return node

    def add(self) -> Any:
        node = self.mul()
        while self.peek() and self.peek()[0] == "op" and self.peek()[1] in {"+", "-"}:
            op = self.take()[1]
            node = ("bin", op, node, self.mul())
        return node

    def mul(self) -> Any:
        node = self.unary()
        while self.peek() and self.peek()[0] == "op" and self.peek()[1] in {"*", "/"}:
            op = self.take()[1]
            node = ("bin", op, node, self.unary())
        return node

    def unary(self) -> Any:
        if self.peek() == ("op", "-"):
            self.take()
            return ("neg", self.unary())
        return self.primary()

    def primary(self) -> Any:
        token = self.take()
        kind, value = token
        if kind == "num":
            return ("const", Decimal(value))
        if kind == "str":
            return ("const", value)
        if kind == "field":
            return ("field", value)
        if kind == "op" and value == "(":
            node = self.expr()
            self.take("op", ")")
            return node
        if kind == "op" and value == "{":
            # Level of detail.  Only the grand-total forms {AGG(...)} and {FIXED : AGG(...)} are
            # evaluated; dimensional scopes such as {FIXED [Dim] : ...} are refused.
            if self.peek() == ("word", "FIXED"):
                self.take()
                if self.peek() == ("op", ":"):
                    self.take()
                else:
                    raise Unsupported("LOD_DIMENSIONAL_SCOPE_NOT_SUPPORTED")
            node = self.expr()
            self.take("op", "}")
            return ("lod", node)
        if kind == "word" and value == "IF":
            return self.if_expr()
        if kind == "word" and value in AGGREGATES | ROW_FUNCTIONS:
            self.take("op", "(")
            args = [self.expr()]
            while self.peek() == ("op", ","):
                self.take()
                args.append(self.expr())
            self.take("op", ")")
            return ("call", value, args)
        raise Unsupported("UNSUPPORTED_FUNCTION_OR_TOKEN")

    def if_expr(self) -> Any:
        branches = []
        condition = self.expr()
        self.take("word", "THEN")
        branches.append((condition, self.expr()))
        otherwise = None
        while True:
            token = self.peek()
            if token == ("word", "ELSEIF"):
                self.take()
                condition = self.expr()
                self.take("word", "THEN")
                branches.append((condition, self.expr()))
            elif token == ("word", "ELSE"):
                self.take()
                otherwise = self.expr()
            elif token == ("word", "END"):
                self.take()
                return ("if", branches, otherwise)
            else:
                raise Unsupported("UNTERMINATED_IF")


def _to_decimal(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, Decimal):
        return value if value.is_finite() else None
    if isinstance(value, (int, float)):
        parsed = Decimal(str(value))
        return parsed if parsed.is_finite() else None
    text = str(value).strip().replace(",", "")
    if not text:
        return None
    try:
        parsed = Decimal(text)
        return parsed if parsed.is_finite() else None
    except InvalidOperation:
        return None


def _to_date(value: Any) -> date | None:
    if isinstance(value, date):
        return value
    text = str(value or "").strip()
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%d/%m/%Y", "%Y-%m-%d %H:%M:%S", "%m/%d/%Y %H:%M"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def _row_value(node: Any, row: dict[str, str], params: dict[str, Any], table_columns: set[str]) -> Any:
    kind = node[0]
    if kind == "const":
        return node[1]
    if kind == "field":
        name = node[1]
        if name.startswith("Parameters."):
            key = name.split(".", 1)[1]
            if key not in params:
                raise Unsupported("PARAMETER_DEFAULT_MISSING:" + key)
            return params[key]
        if name not in table_columns:
            raise Unsupported("FIELD_NOT_IN_TABLE:" + name)
        return row.get(name)
    if kind == "neg":
        value = _to_decimal(_row_value(node[1], row, params, table_columns))
        return None if value is None else -value
    if kind == "bin":
        left = _to_decimal(_row_value(node[2], row, params, table_columns))
        right = _to_decimal(_row_value(node[3], row, params, table_columns))
        if left is None or right is None:
            return None
        if node[1] == "+":
            return left + right
        if node[1] == "-":
            return left - right
        if node[1] == "*":
            return left * right
        return None if right == 0 else left / right
    if kind == "cmp":
        left = _row_value(node[2], row, params, table_columns)
        right = _row_value(node[3], row, params, table_columns)
        ldec, rdec = _to_decimal(left), _to_decimal(right)
        if ldec is not None and rdec is not None:
            left, right = ldec, rdec
        if left is None or right is None:
            return None
        return {"=": left == right, "<>": left != right, "<": left < right,
                "<=": left <= right, ">": left > right, ">=": left >= right}[node[1]]
    if kind == "and":
        a = _row_value(node[1], row, params, table_columns)
        b = _row_value(node[2], row, params, table_columns)
        return None if a is None or b is None else bool(a) and bool(b)
    if kind == "or":
        a = _row_value(node[1], row, params, table_columns)
        b = _row_value(node[2], row, params, table_columns)
        return None if a is None or b is None else bool(a) or bool(b)
    if kind == "not":
        a = _row_value(node[1], row, params, table_columns)
        return None if a is None else not bool(a)
    if kind == "if":
        for condition, result in node[1]:
            if _row_value(condition, row, params, table_columns) is True:
                return _row_value(result, row, params, table_columns)
        return None if node[2] is None else _row_value(node[2], row, params, table_columns)
    if kind == "lod":
        raise Unsupported("LOD_INSIDE_ROW_EXPRESSION_NOT_SUPPORTED")
    if kind == "call":
        name, args = node[1], node[2]
        if name in ("YEAR", "MONTH"):
            value = _to_date(_row_value(args[0], row, params, table_columns))
            if value is None:
                return None
            return Decimal(value.year if name == "YEAR" else value.month)
        if name == "ABS":
            value = _to_decimal(_row_value(args[0], row, params, table_columns))
            return None if value is None else abs(value)
        if name == "ROUND":
            value = _to_decimal(_row_value(args[0], row, params, table_columns))
            places = int(_to_decimal(_row_value(args[1], row, params, table_columns)) or 0) if len(args) > 1 else 0
            return None if value is None else round(value, places)
    raise Unsupported("UNSUPPORTED_ROW_EXPRESSION")


def _aggregate(name: str, values: list[Any]) -> Any:
    if name == "COUNT":
        return Decimal(sum(1 for v in values if v is not None))
    if name == "COUNTD":
        return Decimal(len({str(v) for v in values if v is not None}))
    numbers = [d for d in (_to_decimal(v) for v in values) if d is not None]
    if not numbers:
        return None
    if name == "SUM":
        return sum(numbers, Decimal(0))
    if name == "AVG":
        return sum(numbers, Decimal(0)) / Decimal(len(numbers))
    if name == "MIN":
        return min(numbers)
    if name == "MAX":
        return max(numbers)
    raise Unsupported("UNSUPPORTED_AGGREGATE")


def _grand_total(node: Any, rows: list[dict[str, str]], params: dict[str, Any], table_columns: set[str]) -> Any:
    if node[0] == "call" and node[1] in AGGREGATES:
        argument = node[2][0]
        if node[1] in ("COUNT", "COUNTD") and len(node[2]) != 1:
            raise Unsupported("UNSUPPORTED_AGGREGATE_ARGUMENTS")
        values = [_row_value(argument, row, params, table_columns) for row in rows]
        return _aggregate(node[1], values)
    if node[0] == "const":
        return node[1]
    if node[0] == "bin":
        left = _to_decimal(_grand_total(node[2], rows, params, table_columns))
        right = _to_decimal(_grand_total(node[3], rows, params, table_columns))
        if left is None or right is None:
            return None
        if node[1] == "+":
            return left + right
        if node[1] == "-":
            return left - right
        if node[1] == "*":
            return left * right
        return None if right == 0 else left / right
    if node[0] == "neg":
        value = _to_decimal(_grand_total(node[1], rows, params, table_columns))
        return None if value is None else -value
    if node[0] == "lod":
        return _grand_total(node[1], rows, params, table_columns)
    raise Unsupported("NOT_A_PURE_AGGREGATE_FORMULA")


def evaluate_grand_total(
    formula: str,
    rows: list[dict[str, str]],
    table_columns: set[str],
    parameter_defaults: dict[str, Any],
) -> tuple[Decimal | None, str | None]:
    """(value, None) when evaluable, (None, reason) otherwise."""

    if not rows:
        return None, "NO_DATA_ROWS"
    try:
        tree = _Parser(_tokenize(formula)).parse()
        value = _to_decimal(_grand_total(tree, rows, parameter_defaults, table_columns))
    except Unsupported as exc:
        return None, str(exc)
    if value is None:
        return None, "NO_NUMERIC_RESULT"
    return value, None
