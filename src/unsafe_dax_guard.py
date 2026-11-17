"""Guards against two silent failures seen in real Power BI output.

1. A measure that reads a data column with SELECTEDVALUE returns a single value (or blank)
   whenever several rows are in context.  Tableau's equivalent aggregates those rows, so the
   translation is wrong, not merely unverified.  Such a calculation is treated as NOT
   converted, so its visuals are dropped and reported, instead of showing an ID or blank.

2. Tableau text can refer to a parameter (``<[Parameters].[Parameter 1]>``).  Power BI text
   boxes cannot evaluate that, so the raw reference would be printed.  It is removed.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

_DATA_SELECTEDVALUE = re.compile(r"SELECTEDVALUE\(\s*'(?!Parameter)[^']+'\[[^\]]+\]")
_PARAMETER_REFERENCE = re.compile(r"<\s*\[Parameters\]\.\[[^\]]+\]\s*>")
UNSAFE_REASON = "SELECTEDVALUE_OF_DATA_COLUMN"


def reads_data_column_as_single_value(expression: Any) -> bool:
    if not isinstance(expression, str):
        return False
    # Do not flag SELECTEDVALUE-like text within DAX string literals.
    without_strings = re.sub(r'"(?:[^"]|"")*"', '""', expression)
    return bool(_DATA_SELECTEDVALUE.search(without_strings))


def mark_unsafe_calculations(calculations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drop the DAX of calculations that read a data column as a single value.  Returns the list."""

    removed: list[dict[str, Any]] = []
    for calc in calculations:
        if not any(
            reads_data_column_as_single_value(calc.get(key))
            for key in ("dax_expression", "artifact_dax_expression", "candidate_dax_expression")
        ):
            continue
        for key in ("dax_expression", "artifact_dax_expression", "candidate_dax_expression"):
            calc[key] = None
        calc["artifact_dax_available"] = False
        calc["artifact_semantic_review_required"] = True
        blockers = calc.setdefault("blockers", [])
        if UNSAFE_REASON not in blockers:
            blockers.append(UNSAFE_REASON)
        removed.append({"target_name": calc.get("target_name"), "reason": UNSAFE_REASON})
    return removed


def strip_parameter_references(text: str) -> str:
    """Remove Tableau parameter references from static text; tidy the separator left behind."""

    cleaned = _PARAMETER_REFERENCE.sub("", text).replace("\u2b24", " ")
    cleaned = re.sub(r"\s*\|\s*$", "", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip()
    return cleaned


def close_over_unavailable_dependencies(calculations: list[dict[str, Any]]) -> set[str]:
    """Names of calculations with no working DAX, including those that refer to them.

    A calculated column or measure whose DAX refers to ``[Name]`` of a calculation that has
    no DAX is itself broken: it fails when the model refreshes.  Such calculations have
    their broken DAX removed here, so they are not written into the model, and their names
    are returned so visuals that use them can be withheld.
    """

    def has_dax(calc: dict[str, Any]) -> bool:
        return bool(calc.get("dax_expression") or calc.get("artifact_dax_expression"))

    def name_of(calc: dict[str, Any]) -> str:
        return str(calc.get("source_calculation_name") or calc.get("target_name") or "").strip()

    unavailable = {
        name_of(c)
        for c in calculations
        if not has_dax(c) and c.get("planned_target_object_type") != "PARAMETER"
    }
    unavailable.discard("")
    changed = True
    while changed:
        changed = False
        for calc in calculations:
            if not has_dax(calc) or name_of(calc) in unavailable:
                continue
            expression = str(calc.get("artifact_dax_expression") or calc.get("dax_expression") or "")
            # Only bare [name] references are calculation references.  A column written as
            # 'Table'[name] or Table[name] is qualified by its table and is not one.
            refs = set(re.findall(r"(?<![\w'])\[([^\[\]]+)\]", expression))
            if any(ref.strip() in unavailable for ref in refs):
                unavailable.add(name_of(calc))
                changed = True
    for calc in calculations:
        if name_of(calc) in unavailable and has_dax(calc):
            for key in ("dax_expression", "artifact_dax_expression", "candidate_dax_expression"):
                calc[key] = None
            calc["artifact_dax_available"] = False
            calc.setdefault("blockers", []).append("DEPENDS_ON_NOT_CONVERTED_CALCULATION")
    return unavailable


def clean_report_json_strings(report_root: Path) -> int:
    """Apply strip_parameter_references to every string in the generated report JSON files.

    Visual legend and series titles can carry the same raw Tableau reference as text boxes;
    this makes the cleanup apply everywhere, not only to text boxes.  Returns files changed.
    """

    import json

    changed = 0
    for path in report_root.rglob("*.json"):
        try:
            raw = path.read_text(encoding="utf-8-sig")
        except OSError:
            continue
        if "Parameters]" not in raw and "\u2b24" not in raw:
            continue
        try:
            data = json.loads(raw)
        except ValueError:
            continue

        def collapse_paragraph(paragraph: dict[str, Any]) -> dict[str, Any]:
            """Join the runs of a paragraph and remove parameter references across run boundaries.

            Tableau can split one reference over several runs ("<", "[Parameters].[P]", "> Sales").
            """

            runs = paragraph.get("textRuns")
            if not isinstance(runs, list) or not runs:
                return paragraph
            joined = "".join(str(run.get("value", "")) for run in runs)
            if "Parameters]" not in joined and "\u2b24" not in joined:
                return paragraph
            cleaned = strip_parameter_references(joined)
            first = dict(runs[0])
            first["value"] = cleaned
            return {**paragraph, "textRuns": [first]}

        def walk(node: Any) -> Any:
            if isinstance(node, dict) and isinstance(node.get("paragraphs"), list):
                node = {**node, "paragraphs": [collapse_paragraph(pg) if isinstance(pg, dict) else pg for pg in node["paragraphs"]]}
            if isinstance(node, dict):
                return {k: walk(v) for k, v in node.items()}
            if isinstance(node, list):
                return [walk(v) for v in node]
            if isinstance(node, str) and ("Parameters]" in node or "\u2b24" in node):
                return strip_parameter_references(node)
            return node

        cleaned = walk(data)
        if cleaned != data:
            path.write_text(json.dumps(cleaned, indent=2, ensure_ascii=False), encoding="utf-8")
            changed += 1
    return changed


_CASE_ON_PARAMETER = re.compile(r"CASE\s*\[Parameters\]", re.IGNORECASE)
_DATA_FIELD_BRANCH = re.compile(r"THEN\s*\[([^\]]+)\]", re.IGNORECASE)


def is_dimension_switch(source_formula: Any) -> bool:
    """True when a CASE on a parameter returns different data fields (a dimension switch).

    Such a calculation changes the dimension shown, which a measure cannot do. A switch that
    returns different measures (for example SUM of one column in one branch and SUM of another in
    the next) is not a dimension switch and is handled as a measure.
    """

    text = " ".join(str(source_formula or "").split())
    if not _CASE_ON_PARAMETER.search(text):
        return False
    branches = [b for b in _DATA_FIELD_BRANCH.findall(text) if not b.lower().startswith("calculation")]
    return len(branches) >= 2
