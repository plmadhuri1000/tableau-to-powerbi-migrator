"""Deterministic reconstruction of explicit Tableau categorical-bin groups.

A Tableau group with an explicit source column, member-to-label mapping and
fallback label can be represented as a DAX *calculated column*. Unsupported
sets, unnamed/default groups, cross-source groups and conflicting assignments
remain in review; never infer groups from captions or visual context.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any


def _literal(value: Any) -> str | None:
    """Decode a Tableau quoted string literal, rejecting expressions."""
    if not isinstance(value, str) or not value.startswith('"') or not value.endswith('"'):
        return None
    try:
        decoded = json.loads(value)
    except (ValueError, TypeError):
        return None
    return decoded if isinstance(decoded, str) else None


def _dax_text(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def recover_categorical_groups(metadata: dict[str, Any], field_mappings: list[dict[str, Any]], materialized_tables: set[str], reserved_names: set[tuple[str, str]]) -> list[dict[str, Any]]:
    """Create columns only for fully specified, unambiguous categorical groups.

    The physical source field has to be uniquely mapped within the same Tableau
    datasource. Duplicate labels or overlapping members are never guessed.
    """
    items: list[dict[str, Any]] = []
    for workbook in metadata.get('workbooks') or []:
        if not isinstance(workbook, dict):
            continue
        for source in workbook.get('data_sources') or []:
            if not isinstance(source, dict):
                continue
            dsid = str(source.get('id') or '')
            if not dsid:
                continue
            for field in source.get('fields') or []:
                if not isinstance(field, dict):
                    continue
                definition = field.get('calculation') or {}
                attrs = definition.get('attributes') or {}
                if attrs.get('class') != 'categorical-bin':
                    continue
                base_id = attrs.get('column')
                group_id = field.get('id')
                if not isinstance(base_id, str) or not isinstance(group_id, str):
                    continue
                matches = [mapping for mapping in field_mappings
                           if mapping.get('status') == 'PLANNED'
                           and mapping.get('source_data_source_id') == dsid
                           and mapping.get('source_field_id') == base_id
                           and mapping.get('target_table') in materialized_tables
                           and mapping.get('target_field_name')]
                if len(matches) != 1:
                    continue
                base = matches[0]
                if str(base.get('datatype') or '').casefold() not in {'string', 'text'}:
                    continue
                default = _literal(attrs.get('default'))
                if default is None:
                    continue
                bins = definition.get('children') or []
                if not isinstance(bins, list) or not bins:
                    continue
                clauses: list[tuple[str, list[str]]] = []
                seen_members: set[str] = set()
                seen_labels: set[str] = set()
                valid = True
                for entry in bins:
                    if not isinstance(entry, dict) or entry.get('tag') != 'bin':
                        valid = False; break
                    if str((entry.get('attributes') or {}).get('default-name') or '').casefold() != 'false':
                        valid = False; break
                    label = _literal((entry.get('attributes') or {}).get('value'))
                    raw_members = entry.get('children') or []
                    if label is None or label in seen_labels or not isinstance(raw_members, list) or not raw_members:
                        valid = False; break
                    seen_labels.add(label)
                    members: list[str] = []
                    for member in raw_members:
                        if not isinstance(member, dict) or member.get('tag') != 'value':
                            valid = False; break
                        value = _literal(member.get('text'))
                        if value is None or value in seen_members:
                            valid = False; break
                        seen_members.add(value)
                        members.append(value)
                    if not valid:
                        break
                    clauses.append((label, members))
                if not valid:
                    continue
                table = str(base['target_table'])
                physical_name = str(base['target_field_name'])
                preferred = str(field.get('name') or '').strip()
                if not preferred:
                    continue
                # Never overwrite a physical column or a previously generated
                # field. Identical Tableau captions get a stable source ID suffix.
                used = {(t.casefold(), n.casefold()) for t,n in reserved_names}
                name = preferred
                if (table.casefold(), name.casefold()) in used:
                    name += ' ' + hashlib.sha1((dsid + group_id).encode()).hexdigest()[:8]
                if (table.casefold(), name.casefold()) in used:
                    continue
                reserved_names.add((table, name))
                column_ref = "'" + table.replace("'", "''") + "'[" + physical_name.replace(']', ']]') + "]"
                comparisons = []
                for label, members in clauses:
                    membership = ', '.join(_dax_text(v) for v in members)
                    comparisons.append(f'{column_ref} IN {{ {membership} }}, {_dax_text(label)}')
                expression = 'SWITCH(TRUE(),\n    ' + ',\n    '.join(comparisons) + f',\n    {_dax_text(default)})'
                items.append({
                    'source_calculation_id': group_id,
                    'source_data_source_id': dsid,
                    'source_calculation_name': preferred,
                    'source_formula': 'TABLEAU_CATEGORICAL_BIN',
                    'target_name': name,
                    'target_table': table,
                    'planned_target_object_type': 'CALCULATED_COLUMN',
                    'datatype': 'string',
                    'role': 'dimension',
                    'translation_status': 'GENERATED',
                    'validation_status': 'PASS',
                    'dax_expression': expression,
                    '_internal_group_recovery': True,
                })
    # The current PBIP semantic binding contract identifies Tableau fields by
    # source ID alone. Two data sources with the same group ID are ambiguous;
    # neither can be safely referenced through that contract.
    counts: dict[str, int] = {}
    for item in items:
        key = str(item['source_calculation_id'])
        counts[key] = counts.get(key, 0) + 1
    return [item for item in items if counts[str(item['source_calculation_id'])] == 1]


def bind_recovered_groups(visual_plan: dict[str, Any], recovered: list[dict[str, Any]]) -> dict[str, Any]:
    """Rebind source shelf identities and promote only otherwise-safe views."""
    from copy import deepcopy
    output = deepcopy(visual_plan)
    group_map = {(str(c['source_data_source_id']),str(c['source_calculation_id'])): c for c in recovered}
    for visual in output.get('visuals') or []:
        if not isinstance(visual, dict):
            continue
        evidence = visual.get('source_visual_evidence') or {}
        changed = 0
        for key in ('row_axis','column_axis'):
            nodes = [evidence.get(key)]
            nodes += list(evidence.get(key + '_components') or [])
            for node in nodes:
                if not isinstance(node, dict) or str(node.get('binding_kind') or '').upper() != 'FIELD':
                    continue
                match = group_map.get((str(node.get('source_id') or ''), str(node.get('source_field_id') or '')))
                if not match:
                    continue
                node.update(target_table=match['target_table'], target_column=match['target_name'],
                            target_reference=f"'{match['target_table']}'[{match['target_name']}]",
                            binding_status='PLANNED')
                changed += 1
        if not changed:
            continue
        ctx = visual.setdefault('target_context', {})
        fields = ctx.setdefault('fields', [])
        for (sid, fid), group in group_map.items():
            if not any(isinstance(node,dict) and node.get('source_id') == sid
                       and node.get('source_field_id') == fid
                       for key in ('row_axis_components','column_axis_components')
                       for node in evidence.get(key) or []):
                continue
            fresh = {'kind':'FIELD','source_id':sid,'source_field_id':fid,
                     'source_field_name':group['source_calculation_name'],
                     'source_datatype':'string','source_role':'dimension',
                     'target_table':group['target_table'],'target_column':group['target_name'],
                     'target_reference':f"'{group['target_table']}'[{group['target_name']}]",
                     'mapping_status':'PLANNED'}
            # target_context is applied after canonical evidence in binding_index.
            # Replace a stale REVIEW_REQUIRED mapping there; simply appending
            # the new evidence can leave the old unresolved field authoritative.
            fields[:] = [x for x in fields if not (isinstance(x,dict)
                         and x.get('source_field_id') == fid and x.get('source_id') == sid)]
            fields.append(fresh)
        # Only the very narrow original failure (an otherwise simple, unfiltered
        # visual whose sole issue was this group binding) is fully recovered.
        # Do NOT promote layered/filter-dependent or other review-gated views.
        reasons = set(visual.get('review_reasons') or [])
        nodes = list(evidence.get('row_axis_components') or []) + list(evidence.get('column_axis_components') or [])
        fully_bound = bool(nodes) and all(isinstance(n,dict) and n.get('binding_status') == 'PLANNED' for n in nodes)
        basic_marks = set(str(m).casefold() for m in evidence.get('mark_classes') or []) <= {'automatic','bar'}
        if (visual.get('status') == 'REVIEW_REQUIRED'
                and reasons == {'AXIS_TARGET_BINDING_MISSING'}
                and fully_bound and basic_marks
                and not evidence.get('filters') and not evidence.get('reference_lines')
                and not evidence.get('computed_sorts')
                and str(visual.get('target_visual_type') or '') in {'CLUSTERED_COLUMN_CHART','CLUSTERED_BAR_CHART'}):
            visual['status'] = 'PLANNED'
            visual['developer_review_required'] = False
            visual['review_reasons'] = []
            visual['review_notes'] = []
            visual['review_resolution'] = {'status':'RESOLVED','method':'SOURCE_CATEGORICAL_GROUP_RECONSTRUCTION','blockers':[]}
            visual.pop('artifact_generation_status', None)
            visual.pop('artifact_suppression_reason', None)
    return output
