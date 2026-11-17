"""Source-bound COUNTD measure materialization for PBIR.

Tableau COUNTD ignores null values. An implicit Power BI DistinctCount
aggregation does not, so quantitative ctd shelf/mark pills must bind to a
DAX DISTINCTCOUNTNOBLANK measure instead of the implicit aggregation.
"""
from __future__ import annotations

import hashlib
import re
from typing import Any

_COUNTD_REF = re.compile(r'\[([^\]]+)\]\.\[(?:ctd|countd):([^:\]]+):[^\]]+\]', re.I)


def make_countd_measures(visual_plan: dict[str, Any], planned_fields: list[dict[str, Any]],
                         tables: set[str], existing_names: set[tuple[str, str]]) -> tuple[list[dict[str, Any]], dict[tuple[str, str], dict[str, str]]]:
    """Create helpers for physical COUNTD fields actually used on Tableau marks/shelves."""
    measures = []
    bindings = {}
    requested = set()
    for visual in visual_plan.get('visuals') or []:
        evidence = visual.get('source_visual_evidence') or {}
        tokens = [str(evidence.get(k) or '') for k in ('rows','columns')]
        tokens.extend(str((e or {}).get('source_column') or '') for e in evidence.get('mark_encodings') or [] if isinstance(e, dict))
        for token in tokens:
            for dsid, field in _COUNTD_REF.findall(token):
                requested.add((dsid, f'[{field}]'))
    for dsid, field_id in sorted(requested):
        mappings = [m for m in planned_fields
                    if m.get('status') == 'PLANNED'
                    and m.get('source_data_source_id') == dsid
                    and m.get('source_field_id') == field_id
                    and m.get('target_table') in tables
                    and m.get('target_field_name')]
        if len(mappings) != 1:
            continue
        mapping = mappings[0]
        table, column = str(mapping['target_table']), str(mapping['target_field_name'])
        key = (table,column)
        if key in bindings:
            continue
        fingerprint = hashlib.sha1((table+'\x00'+column).encode()).hexdigest()[:12]
        name = 'TableauCOUNTD_' + fingerprint
        used = {(str(t).casefold(), str(n).casefold()) for t,n in existing_names}
        if (table.casefold(),name.casefold()) in used:
            # Explicit collisions cannot be replaced by a possibly wrong
            # expression. Omit the helper and do not bind the implicit COUNTD.
            continue
        existing_names.add((table,name))
        expr = "'"+table.replace("'","''")+"'["+column.replace(']',']]')+"]"
        measures.append({'target_table':table, 'target_name':name,
                         'dax_expression':f'DISTINCTCOUNTNOBLANK({expr})',
                         'planned_target_object_type':'MEASURE',
                         'role':'measure', 'datatype':'integer',
                         'translation_status':'GENERATED', 'validation_status':'PASS',
                         '_internal_countd_helper':True})
        bindings[key]={'table':table, 'name':name}
    return measures, bindings
