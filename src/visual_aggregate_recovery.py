"""Materialize exact, source-authored aggregate usage of row-level period fields.

This is not a translation of a row expression into a scalar DAX measure.  An
aggregate is synthesized only at an explicit Tableau visual usage site and only
when its original row IF can be translated with the strict physical-column and
parameter contract from period_comparison.  The generated aggregate stays a
measure in the semantic model; the original row calculation stays in review.
"""
from __future__ import annotations

import hashlib
import re
from typing import Any

from period_comparison import translate_wrapped_period_aggregate
from semantic_binding_contract import aggregate_identity, AGGREGATION_ALIASES




def _translate_parameter_case_aggregate(child: dict[str, Any], aggregation: str) -> str | None:
    """Aggregate a source-authored CASE selector only at an explicit usage site.

    A Tableau row-level CASE selecting a physical numeric column cannot be
    represented by an unconditional DAX measure.  Its SUM/AVG/MIN/MAX usage,
    however, can be represented as SWITCH over column aggregates because the
    choice is constant for a given parameter selection.  This does not handle
    table-calculation percent-of-total encoding or arbitrary CASE expressions.
    """
    if aggregation not in {"sum", "avg", "min", "max"}:
        return None
    formula = str(child.get("source_formula") or "").strip()
    header = re.match(r"^CASE\s+\[Parameters\]\.\[([^\]\r\n]+)\]\s*", formula, re.I)
    if not header:
        return None
    tail = formula[header.end():]
    closing = re.search(r"\s*END\s*$", tail, re.I)
    if not closing:
        return None
    branch_text = tail[:closing.start()]
    pattern = re.compile(r"\s*WHEN\s+(['\"])([^'\"\r\n]+)\1\s+THEN\s+\[([^\]\r\n]+)\]", re.I)
    branches = []
    position = 0
    while position < len(branch_text):
        match = pattern.match(branch_text, position)
        if not match:
            return None
        branches.append((match.group(2), '[' + match.group(3) + ']'))
        position = match.end()
    if not branches or len(set(v for v, _ in branches)) != len(branches):
        return None
    parameters = [p for p in child.get("referenced_parameters") or []
                  if isinstance(p, dict) and p.get("source_parameter_id") == '[' + header.group(1) + ']']
    if len(parameters) != 1:
        return None
    parameter = parameters[0]
    if (parameter.get("target_binding_status") != "PLANNED"
            or parameter.get("target_strategy") != "POWER_BI_TEXT_SELECTOR"
            or not parameter.get("selected_value_expression")):
        return None
    allowed = parameter.get("allowed_values")
    if (not isinstance(allowed, list) or not allowed
            or set(map(str, allowed)) != {value for value, _ in branches}
            or parameter.get("default_value") not in allowed):
        return None
    referenced = {}
    for ref in child.get("referenced_fields") or []:
        if not isinstance(ref, dict):
            return None
        field_id = str(ref.get("source_field_id") or "")
        if field_id in referenced:
            return None
        referenced[field_id] = ref
    expressions = []
    tables = set()
    functions = {"sum": "SUM", "avg": "AVERAGE", "min": "MIN", "max": "MAX"}
    for value, field_id in branches:
        field = referenced.get(field_id)
        if not field or str(field.get("source_id") or "") != str(child.get("source_data_source_id") or ""):
            return None
        if (str(field.get("source_datatype") or field.get("datatype") or "").lower()
                not in {"integer", "int", "real", "float", "double", "decimal", "number", "numeric"}):
            return None
        table, column = field.get("target_table"), field.get("target_column")
        if not table or not column or field.get("mapping_status") != "PLANNED":
            return None
        tables.add(str(table))
        reference = "'" + str(table).replace("'", "''") + "'[" + str(column) + "]"
        # The bracket escape is not universally supported in DAX identifiers;
        # reject such names instead of constructing a doubtful expression.
        if ']' in str(column):
            return None
        expressions.append('"' + value.replace('"', '""') + '", ' + functions[aggregation] + '(' + reference + ')')
    if len(tables) != 1:
        return None
    return "SWITCH(" + str(parameter["selected_value_expression"]) + ", " + ", ".join(expressions) + ", BLANK())"


def translate_parameter_case_aggregate_measure(child: dict[str, Any]) -> str | None:
    """Translate an explicitly aggregated Tableau CASE parameter selector.

    Supports a strict list of simple SUM/AVG/MIN/MAX/COUNTD branches, only
    when the selector is a validated Power BI text parameter and each physical
    binding belongs to its originating data source. Unlike a row-level CASE,
    this is a directly executable DAX measure. Other expressions and ELSE
    branches are intentionally left for semantic review.
    """
    formula = str(child.get("source_formula") or "").strip()
    head = re.match(r"^CASE\s+\[Parameters\]\.\[([^\]\r\n]+)\]", formula, re.I)
    if not head:
        return None
    rest = formula[head.end():]
    end = re.search(r"\s*END\s*$", rest, re.I)
    if not end:
        return None
    statements = rest[:end.start()]
    branch_re = re.compile(
        r"\s*WHEN\s+(['\"])([^'\"\r\n]+)\1\s+THEN\s+"
        r"(SUM|AVG|AVERAGE|MIN|MAX|COUNTD)\s*\(\s*\[([^\]\r\n]+)\]\s*\)",
        re.I,
    )
    branches: list[tuple[str, str, str]] = []
    pos = 0
    while pos < len(statements):
        match = branch_re.match(statements, pos)
        if match is None:
            return None
        branches.append((match.group(2), match.group(3).upper(), "[" + match.group(4) + "]"))
        pos = match.end()
    if not branches or len({v for v, _, _ in branches}) != len(branches):
        return None
    params = [p for p in child.get("referenced_parameters") or []
              if isinstance(p, dict) and p.get("source_parameter_id") == "[" + head.group(1) + "]"]
    if len(params) != 1:
        return None
    param = params[0]
    allowed = param.get("allowed_values")
    if (param.get("target_strategy") != "POWER_BI_TEXT_SELECTOR"
            or param.get("target_binding_status") != "PLANNED"
            or not isinstance(allowed, list)
            or set(map(str, allowed)) != {v for v, _, _ in branches}
            or param.get("default_value") not in allowed
            or not str(param.get("selected_value_expression") or "").startswith("SELECTEDVALUE(")):
        return None
    source = str(child.get("source_data_source_id") or "")
    fields: dict[str, dict[str, Any]] = {}
    for field in child.get("referenced_fields") or []:
        if not isinstance(field, dict):
            return None
        field_id = str(field.get("source_field_id") or "")
        if not field_id or field_id in fields:
            return None
        fields[field_id] = field
    functions = {"SUM": "SUM", "AVG": "AVERAGE", "AVERAGE": "AVERAGE",
                 "MIN": "MIN", "MAX": "MAX", "COUNTD": "DISTINCTCOUNTNOBLANK"}
    parts = []
    tables = set()
    for choice, func, field_id in branches:
        field = fields.get(field_id)
        if not field or field.get("mapping_status") != "PLANNED":
            return None
        if source and str(field.get("source_id") or "") != source:
            return None
        dtype = str(field.get("source_datatype") or field.get("datatype") or "").lower()
        if func != "COUNTD" and dtype not in {"integer", "int", "real", "float", "double", "decimal", "number", "numeric"}:
            return None
        table, column = str(field.get("target_table") or ""), str(field.get("target_column") or "")
        if not table or not column or "]" in column:
            return None
        tables.add(table)
        reference = "'" + table.replace("'", "''") + "'[" + column + "]"
        parts.append('"' + choice.replace('"', '""') + '", ' + functions[func] + "(" + reference + ")")
    if len(tables) != 1:
        return None
    return "SWITCH(" + str(param["selected_value_expression"]) + ", " + ", ".join(parts) + ", BLANK())"


def materialize_visual_period_aggregates(
    calculations: list[dict[str, Any]],
    visuals: list[dict[str, Any]],
    existing_measures: list[dict[str, Any]],
    planned_fields: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    # Source field IDs are unique only within a Tableau datasource.  Reusing
    # one ID in two joined/published sources must never pick the last match.
    by_id: dict[str, dict[str, Any]] = {}
    ambiguous_ids: set[str] = set()
    for calc in calculations:
        if not isinstance(calc, dict) or not calc.get("source_calculation_id"):
            continue
        source_id = str(calc["source_calculation_id"])
        if source_id in by_id:
            ambiguous_ids.add(source_id)
        else:
            by_id[source_id] = {**calc, "referenced_fields": list(calc.get("referenced_fields") or [])}
    for source_id in ambiguous_ids:
        del by_id[source_id]
    if not by_id:
        return []
    # Enrich absent DAX-plan types only from a unique, physical Tableau
    # source-field mapping. Never infer numeric types from display names.
    typed_fields: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for mapping in planned_fields or []:
        if not isinstance(mapping, dict) or mapping.get("status") != "PLANNED":
            continue
        key = (str(mapping.get("source_data_source_id") or ""),
               str(mapping.get("source_field_id") or ""))
        typed_fields.setdefault(key, []).append(mapping)
    if typed_fields:
        for calc in by_id.values():
            enriched = []
            for ref in calc.get("referenced_fields") or []:
                if not isinstance(ref, dict):
                    enriched.append(ref)
                    continue
                if ref.get("datatype") or ref.get("source_datatype"):
                    enriched.append(ref)
                    continue
                candidates = typed_fields.get((str(ref.get("source_id") or ""),
                                               str(ref.get("source_field_id") or "")), [])
                if len(candidates) != 1:
                    enriched.append(ref)
                    continue
                match = candidates[0]
                if (str(match.get("target_table") or "") != str(ref.get("target_table") or "")
                    or str(match.get("target_field_name") or "") != str(ref.get("target_column") or "")):
                    enriched.append(ref)
                    continue
                enriched.append({**ref, "source_datatype": match.get("datatype")})
            # The dictionary is a local copy: do not change the DAX plan's
            # review state or source metadata during artifact generation.
            calc["referenced_fields"] = enriched

    existing = {aggregate_identity(m.get("source_formula")) for m in existing_measures}
    reserved_names = {
        str(m.get("target_name") or "").casefold() for m in calculations + existing_measures
        if isinstance(m, dict)
    }
    wanted: set[tuple[str, str]] = set()

    def add_binding(binding: Any) -> None:
        if not isinstance(binding, dict):
            return
        if str(binding.get("binding_kind") or "").upper() != "CALCULATION":
            return
        source_id = str(binding.get("source_field_id") or "")
        aggregation = AGGREGATION_ALIASES.get(str(binding.get("aggregation_token") or "").lower())
        calculation = by_id.get(source_id)
        if not calculation:
            return
        # The planner normally supplies the datasource on each shelf/member
        # binding.  When supplied, it must match the source of the calculation.
        binding_source = str(binding.get("source_id") or binding.get("source_data_source_id") or "")
        actual_source = str(calculation.get("source_data_source_id") or "")
        if binding_source and actual_source and binding_source != actual_source:
            return
        if aggregation in {"countd", "count", "sum", "avg", "min", "max"}:
            wanted.add((source_id, aggregation))

    # Mark-card encodings carry authored usage evidence even when Tableau has
    # no Rows/Columns shelf (for example a text KPI or a pie angle). Never use
    # TOOLTIP or LOD encodings: those are contextual, not visible values.
    mark_expression = re.compile(
        r"^\[([^\]\r\n]+)\]\.\[(sum|avg|ctd|cnt|min|max):([^\]\r\n]+):(?:qk|ok|nk)\]$",
        re.IGNORECASE,
    )
    def add_mark_encoding(encoding: Any) -> None:
        if not isinstance(encoding, dict):
            return
        if str(encoding.get("channel") or "").upper() not in {"TEXT", "LABEL", "ANGLE", "SIZE", "COLOR"}:
            return
        match = mark_expression.fullmatch(str(encoding.get("source_column") or "").strip())
        if not match:
            return
        data_source, aggregation, source_name = match.groups()
        # Only quantitative aggregated colors are recoverable as measures.
        # Discrete color legends may represent categorical memberships and
        # must not be transformed into an arbitrary scalar measure.
        if str(encoding.get("channel") or "").upper() == "COLOR" and not str(encoding.get("source_column") or "").lower().endswith(":qk]"):
            return
        source_id = "[" + source_name + "]"
        calculation = by_id.get(source_id)
        if not calculation:
            return
        # Match the originating Tableau datasource where the DAX plan carries
        # that identity, so identical field names in joined sources stay safe.
        actual_source = str(calculation.get("source_data_source_id") or "")
        if actual_source and actual_source != data_source:
            return
        canonical = AGGREGATION_ALIASES.get(aggregation.casefold())
        if canonical in {"countd", "count", "sum", "avg", "min", "max"}:
            wanted.add((source_id, canonical))

    for visual in visuals:
        if not isinstance(visual, dict):
            continue
        evidence = visual.get("source_visual_evidence") or {}
        if not isinstance(evidence, dict):
            continue
        for encoding in evidence.get("mark_encodings") or []:
            add_mark_encoding(encoding)
        # These are source-authored visual usage sites, not the context's
        # broad list of all calculated fields in the workbook.
        for component in (evidence.get("row_axis_components") or []) + (evidence.get("column_axis_components") or []):
            add_binding(component)
        # Stage 15 preserves Tableau Measure Names selections here when
        # stripping non-executable Tableau filters from the runtime plan.
        for member in evidence.get("measure_names_member_bindings") or []:
            add_binding(member)
        for source_filter in evidence.get("filters") or []:
            if not isinstance(source_filter, dict):
                continue
            if str((source_filter.get("binding") or {}).get("special_field") or "").casefold() != "measure names":
                continue
            for member in source_filter.get("member_bindings") or []:
                add_binding(member)

    result = []
    for source_id, aggregation in sorted(wanted):
        if (source_id, aggregation) in existing:
            continue
        child = by_id[source_id]
        # Do not synthesize an aggregate for a generated measure or a non-row
        # expression: SUM(measure) is not generally equivalent to SUM(row).
        if child.get("translation_status") == "GENERATED":
            continue
        source_formula = "{" + aggregation.upper() + "(" + source_id + ")}" 
        dax = translate_wrapped_period_aggregate(
            {"source_formula": source_formula}, by_id
        )
        if not dax:
            dax = _translate_parameter_case_aggregate(child, aggregation)
        if not dax:
            continue
        fingerprint = hashlib.sha1((source_id + ":" + aggregation).encode()).hexdigest()[:10]
        target_name = "Tableau " + aggregation.upper() + " " + fingerprint
        if target_name.casefold() in reserved_names:
            continue
        reserved_names.add(target_name.casefold())
        result.append({
            "source_calculation_id": "[__VISUAL_AGGREGATE_" + fingerprint + "]",
            "source_calculation_name": target_name,
            "source_formula": source_formula,
            "target_name": target_name,
            "target_table": None,
            "role": "measure",
            "planned_target_object_type": "MEASURE",
            "translation_status": "GENERATED",
            "validation_status": "PASS",
            "dax_expression": dax,
            "_internal_visual_aggregate": True,
        })
        existing.add((source_id, aggregation))
    return result
