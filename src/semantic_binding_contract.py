"""Shared, conservative Tableau aggregate-to-DAX binding contract.

Only a generated and positively validated aggregate can substitute for a
row-level calculation used under an explicit Tableau shelf aggregation.
"""
from __future__ import annotations
import re
from typing import Any

AGGREGATION_ALIASES = {"ctd": "countd", "distinctcount": "countd", "countd": "countd", "cnt": "count", "count": "count", "sum": "sum", "avg": "avg", "min": "min", "max": "max"}
_FORMULA = re.compile(r"\{\s*(COUNTD|COUNT|SUM|AVG|MIN|MAX)\s*\(\s*(\[[^\]]+\])\s*\)\s*\}", re.I)
_TOKEN = re.compile(r"\[[^\]]+\]\.\[([a-z]+):([^:\]]+):[^\]]+\]", re.I)


def aggregate_identity(formula: Any) -> tuple[str, str] | None:
    match = _FORMULA.fullmatch(str(formula or '').strip())
    return (match.group(2), match.group(1).lower()) if match else None


def approved(record: dict[str, Any]) -> bool:
    return (record.get('translation_status') == 'GENERATED'
            and bool(str(record.get('dax_expression') or '').strip())
            and record.get('validation_status') in (None, '', 'PASS', 'PASSED', 'VALID'))


def aggregate_index(records: list[dict[str, Any]], *, require_target: bool = False) -> dict[tuple[str, str], dict[str, Any]]:
    """Reject ambiguous aggregates even if the first match is valid."""
    found: dict[tuple[str, str], dict[str, Any]] = {}
    ambiguous: set[tuple[str, str]] = set()
    for record in records:
        if not isinstance(record, dict) or not approved(record):
            continue
        identity = aggregate_identity(record.get('source_formula'))
        if not identity:
            continue
        if require_target and (not record.get('table') or not record.get('name') or record.get('object_type') != 'MEASURE'):
            continue
        if identity in found:
            ambiguous.add(identity)
        else:
            found[identity] = record
    for identity in ambiguous:
        found.pop(identity, None)
    return found


def aggregate_shelf_coverage(evidence: dict[str, Any], source_id: str, available: dict[tuple[str, str], dict[str, Any]]) -> bool:
    """All usages of a calculation must have equivalent aggregate measures.

    A bare reference or a different aggregation prevents substitution. Only
    shelf, marks and filter expressions are considered, not display labels.
    """
    if not isinstance(evidence, dict) or not isinstance(available, dict):
        return False
    if not isinstance(source_id, str) or not (source_id.startswith('[') and source_id.endswith(']')):
        return False
    raw_id = source_id[1:-1]
    nodes = [evidence.get('rows'), evidence.get('columns')]
    for key in ('mark_encodings', 'filters'):
        entries = evidence.get(key)
        if entries is None:
            continue
        if not isinstance(entries, list):
            return False  # malformed evidence must never authorize a substitution
        for item in entries:
            if not isinstance(item, dict):
                return False
            nodes.append(item.get('source_column'))
    seen = False
    for node in nodes:
        value = str(node or '')
        for match in _TOKEN.finditer(value):
            if match.group(2) != raw_id:
                continue
            seen = True
            aggregate = AGGREGATION_ALIASES.get(match.group(1).lower())
            if not aggregate or (source_id, aggregate) not in available:
                return False
        # A raw bracketed reference outside a recognized Tableau token is
        # ambiguous and must not be silently considered covered.
        scrubbed = _TOKEN.sub('', value)
        if source_id in scrubbed:
            return False
    return seen


def verified_measure_target(target: dict[str, Any]) -> bool:
    """Only a physically emitted, positively validated measure is a PBIR target."""
    if not isinstance(target, dict) or target.get("object_type") not in (None, "MEASURE"):
        return False
    if not isinstance(target.get("table"), str) or not target["table"].strip() or not isinstance(target.get("name"), str) or not target["name"].strip():
        return False
    if target.get("translation_status") not in (None, "GENERATED"):
        return False
    return str(target.get("validation_status") or "").strip().upper() not in {"FAIL", "FAILED", "INVALID", "ERROR", "REVIEW_REQUIRED", "BLOCKED", "PENDING", "SKIPPED", "NOT_VALIDATED", "NOT_ASSESSED", "UNVERIFIED", "UNKNOWN"}
