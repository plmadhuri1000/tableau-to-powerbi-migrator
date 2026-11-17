"""Carry Tableau field presentation metadata into the generated semantic model.

Tableau stores a default number format (``default-format``) and a geographic
``semantic-role`` per field.  Neither used to reach the Power BI model, so margins
showed as ``0.12`` instead of ``12.4%`` and geographic columns had no data category.

This step runs right after the artifact is generated and edits the TMDL in place:

* ``formatString``  from the Tableau default format (only formats we can map with
  confidence; the rest are listed in the report instead of guessed)
* ``dataCategory``  from the Tableau semantic role (Country, State, City, ZIP)

It never overwrites a property that is already present.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

CATEGORY_BY_ROLE = {
    "country": "Country",
    "state": "StateOrProvince",
    "city": "City",
    "zipcode": "PostalCode",
    "county": "County",
}

# Tableau currency formats carry a Windows locale id (1033 = en-US).  Only the
# locales listed here are mapped; others are reported as unmapped.
CURRENCY_BY_LCID = {"1033": r"\$"}


def role_to_category(semantic_role: Any) -> str | None:
    match = re.match(r"\s*\[([^\]]+)\]", str(semantic_role or ""))
    return CATEGORY_BY_ROLE.get(match.group(1).casefold()) if match else None


def tableau_format_to_tmdl(fmt: Any) -> str | None:
    """Map a Tableau default format to a Power BI format string, or None if unsure."""

    text = str(fmt or "").strip()
    if not text or text.startswith("*"):  # '*00000' = zero-padded text, not a number format
        return None

    percent = re.fullmatch(r"p(\d*(?:\.\d+)?)%", text, flags=re.IGNORECASE)
    if percent:
        digits = percent.group(1)
        return f"{digits or '0'}%"

    number = re.fullmatch(r"n(.+)", text)
    if number and re.search(r"[#0]", number.group(1)):
        return number.group(1)

    currency_locale = re.fullmatch(r"[cC](\d{4,5})%?", text)
    if currency_locale:
        symbol = CURRENCY_BY_LCID.get(currency_locale.group(1))
        # Tableau's standard currency shows two decimals when none are specified.
        return f"{symbol}#,0.00" if symbol else None

    currency_short = re.fullmatch(r"c,(\d)", text)
    if currency_short:
        places = int(currency_short.group(1))
        return r"\$#,0" + (("." + "0" * places) if places else "")

    return None


def collect_field_properties(metadata: dict[str, Any]) -> dict[str, dict[str, str]]:
    """{bare field name: {'format': ..., 'semantic_role': ...}} from metadata.json."""

    found: dict[str, dict[str, str]] = {}

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            name = node.get("name")
            if isinstance(name, str) and ("default-format" in node or "semantic-role" in node):
                bare = name.strip("[]")
                entry = found.setdefault(bare, {})
                if node.get("default-format"):
                    entry.setdefault("format", str(node["default-format"]))
                if node.get("semantic-role"):
                    entry.setdefault("semantic_role", str(node["semantic-role"]))
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    if not isinstance(metadata, dict):
        raise ValueError("Tableau metadata must be an object")
    walk(metadata)
    return found


_HEADER = re.compile(r"^\t(measure|column)\s+('(?:''|[^'])*'|[^=\s]+(?:\s[^=\s]+)*?)(\s*=.*)?\s*$")
_OBJECT_START = re.compile(r"^\t\S")


def _unquote(name: str) -> str:
    name = name.strip()
    if len(name) >= 2 and name[0] == name[-1] == "'":
        return name[1:-1].replace("''", "'")
    return name


def enrich_tmdl_text(
    text: str,
    properties_by_name: dict[str, dict[str, str]],
) -> tuple[str, list[dict[str, str]]]:
    """Insert formatString / dataCategory lines.  Returns (new_text, changes)."""

    lines = text.split("\n")
    out: list[str] = []
    changes: list[dict[str, str]] = []
    i = 0
    while i < len(lines):
        header = _HEADER.match(lines[i].rstrip("\r"))
        if not header:
            out.append(lines[i])
            i += 1
            continue

        kind, raw_name = header.group(1), header.group(2)
        name = _unquote(raw_name)
        j = i + 1
        while j < len(lines) and not _OBJECT_START.match(lines[j]):
            j += 1
        block = lines[i:j]
        # Trailing blank lines belong between objects, not inside the block.
        trailing = []
        while block and not block[-1].strip():
            trailing.insert(0, block.pop())

        props = properties_by_name.get(name, {})
        additions: list[str] = []
        block_text = "\n".join(block)
        fmt = tableau_format_to_tmdl(props.get("format"))
        if fmt and "formatString:" not in block_text:
            additions.append(f"\t\tformatString: {fmt}")
            changes.append({"object": name, "kind": kind, "property": "formatString", "value": fmt})
        category = role_to_category(props.get("semantic_role"))
        if kind == "column" and category and "dataCategory:" not in block_text:
            additions.append(f"\t\tdataCategory: {category}")
            changes.append({"object": name, "kind": kind, "property": "dataCategory", "value": category})

        if additions:
            at = next((k for k, line in enumerate(block) if line.strip().startswith("lineageTag:")), len(block))
            block[at:at] = additions
        out.extend(block + trailing)
        i = j
    return "\n".join(out), changes


def enrich_semantic_model(workbook_root: str | Path) -> dict[str, Any]:
    root = Path(workbook_root)
    metadata_path = root / "metadata" / "metadata.json"
    if not metadata_path.exists():
        return {"status": "SKIPPED", "reason": "metadata.json not found", "changes": []}
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    properties = collect_field_properties(metadata)

    # Calculated fields are stored under their Tableau id; the model uses target names.
    dax_path = root / "generation" / "dax_plan.json"
    if dax_path.exists():
        dax = json.loads(dax_path.read_text(encoding="utf-8"))
        for workbook in dax.get("workbooks", []):
            for calc in workbook.get("calculations", []):
                source_id = str(calc.get("source_calculation_id") or "").strip("[]")
                target = calc.get("target_name")
                if target and source_id in properties:
                    properties.setdefault(str(target), properties[source_id])

    changes: list[dict[str, str]] = []
    unmapped: list[dict[str, str]] = []
    for tmdl in sorted(root.glob("powerbi_artifact/*.SemanticModel/definition/tables/*.tmdl")):
        original = tmdl.read_text(encoding="utf-8-sig")
        updated, table_changes = enrich_tmdl_text(original, properties)
        if table_changes:
            tmdl.write_text(updated, encoding="utf-8")
            changes.extend({"table": tmdl.stem, **c} for c in table_changes)

    changed_objects = {c["object"] for c in changes if c["property"] == "formatString"}
    for name, props in properties.items():
        fmt = props.get("format")
        if fmt and name not in changed_objects and tableau_format_to_tmdl(fmt) is None and not str(fmt).startswith("*"):
            unmapped.append({"field": name, "tableau_format": fmt})

    report = {
        "status": "APPLIED" if changes else "NOTHING_TO_APPLY",
        "formats_applied": sum(1 for c in changes if c["property"] == "formatString"),
        "data_categories_applied": sum(1 for c in changes if c["property"] == "dataCategory"),
        "unmapped_formats": unmapped,
        "changes": changes,
        "assumptions": [
            "Tableau currency formats without explicit decimals are mapped to 2 decimals.",
            "Tableau format 'c,N' is mapped to a US-dollar format with N decimals.",
        ],
    }
    out = root / "generation" / "model_enrichment.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report
