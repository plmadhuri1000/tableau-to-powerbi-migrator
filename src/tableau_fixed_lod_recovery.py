"""Strict source-metadata recovery of single-table Tableau FIXED COUNTD bins.

Only a static FIXED [physical group]: COUNTD([physical value]) calculation
where both physical fields belong to one materialized table is eligible.
Follow-on Tableau numeric bins are supported only with an explicit positive
size, integer type, zero peg, and a matching recovered FIXED dependency.
Other LODs (conditional fields, relationships, expressions, dynamic sets,
context-sensitive filters) remain review-required.
"""
from __future__ import annotations

import hashlib
import re
from typing import Any

_FIXED_COUNTD = re.compile(
    r'^\s*\{\s*FIXED\s*\[([^\]]+)\]\s*:\s*COUNTD\s*\(\s*\[([^\]]+)\]\s*\)\s*\}\s*$',
    flags=re.IGNORECASE,
)


def _ref(table: str, column: str) -> str:
    return "'" + table.replace("'", "''") + "'[" + column.replace(']', ']]') + "]"


def recover_fixed_countd_bins(metadata: dict[str, Any], mappings: list[dict[str, Any]],
                               materialized: set[str], reserved: set[tuple[str, str]]) -> list[dict[str, Any]]:
    """Generate exact static DAX columns from verified physical field lineage."""
    recovered: list[dict[str, Any]] = []
    for workbook in metadata.get('workbooks') or []:
        for source in workbook.get('data_sources') or []:
            dsid = str(source.get('id') or '')
            if not dsid:
                continue
            fields = source.get('fields') or []
            candidates = {}
            for item in fields:
                if not isinstance(item, dict):
                    continue
                calculation = item.get('calculation') or {}
                attrs = calculation.get('attributes') or {}
                if attrs.get('class') != 'tableau':
                    continue
                expression = str(attrs.get('formula') or '')
                match = _FIXED_COUNTD.fullmatch(expression)
                if match is None:
                    continue
                group_id, value_id = (f'[{v}]' for v in match.groups())
                def match_mapping(field_id: str) -> list[dict[str, Any]]:
                    return [m for m in mappings if m.get('status') == 'PLANNED'
                            and m.get('source_data_source_id') == dsid
                            and m.get('source_field_id') == field_id
                            and m.get('target_table') in materialized
                            and m.get('target_field_name')]
                groups, values = match_mapping(group_id), match_mapping(value_id)
                if len(groups) != 1 or len(values) != 1:
                    continue
                group, value = groups[0], values[0]
                if group.get('target_table') != value.get('target_table'):
                    continue
                table = str(group['target_table'])
                name = str(item.get('name') or '').strip()
                source_id = str(item.get('id') or '')
                if not name or not source_id:
                    continue
                occupied = {(t.casefold(), c.casefold()) for t,c in reserved}
                if (table.casefold(), name.casefold()) in occupied:
                    name += '_' + hashlib.sha1((dsid+source_id).encode()).hexdigest()[:8]
                if (table.casefold(), name.casefold()) in occupied:
                    continue
                reserved.add((table, name))
                key = _ref(table, str(group['target_field_name']))
                val = _ref(table, str(value['target_field_name']))
                # Calculated columns run at refresh time, matching FIXED's
                # level-of-detail across ordinary view/dimension filters.
                # ALLEXCEPT restores all other fact-row filters while retaining
                # the one authored physical grouping key.
                expression = f'CALCULATE(DISTINCTCOUNTNOBLANK({val}), ALLEXCEPT(\'{table.replace("'", "''")}\', {key}))'
                result = {
                    'source_calculation_id': source_id,
                    'source_data_source_id': dsid,
                    'source_calculation_name': str(item.get('name')),
                    'target_name': name,
                    'target_table': table,
                    'planned_target_object_type': 'CALCULATED_COLUMN',
                    'datatype': 'integer', 'role': 'dimension',
                    'translation_status': 'GENERATED', 'validation_status': 'PASS',
                    'dax_expression': expression,
                    '_internal_fixed_lod_recovery': True,
                }
                recovered.append(result)
                candidates[source_id] = result
            # Numeric bins must use a recovered FIXED LOD column, not an
            # unverified expression or a measure whose filter context varies.
            for item in fields:
                if not isinstance(item, dict):
                    continue
                attrs = ((item.get('calculation') or {}).get('attributes') or {})
                if attrs.get('class') != 'bin' or str(attrs.get('decimals')) != '0':
                    continue
                dependency = str(attrs.get('formula') or '').strip()
                if dependency not in candidates:
                    continue
                if str(attrs.get('peg') or '0').strip() not in {'0', '0.0'}:
                    continue
                try:
                    size = int(str(attrs.get('size')))
                except (ValueError, TypeError):
                    continue
                if size <= 0 or size > 1000000000:
                    continue
                original = candidates[dependency]
                table = original['target_table']
                name = str(item.get('name') or '').strip()
                field_id = str(item.get('id') or '')
                if not name or not field_id:
                    continue
                occupied = {(t.casefold(), c.casefold()) for t,c in reserved}
                if (table.casefold(), name.casefold()) in occupied:
                    name += '_' + hashlib.sha1((dsid+field_id).encode()).hexdigest()[:8]
                if (table.casefold(), name.casefold()) in occupied:
                    continue
                reserved.add((table, name))
                expression = f'FLOOR({_ref(table, original["target_name"])}, {size})'
                recovered.append({
                    'source_calculation_id': field_id,
                    'source_data_source_id': dsid,
                    'source_calculation_name': str(item.get('name')),
                    'target_name': name, 'target_table': table,
                    'planned_target_object_type': 'CALCULATED_COLUMN',
                    'datatype': 'integer', 'role': 'dimension',
                    'translation_status': 'GENERATED', 'validation_status': 'PASS',
                    'dax_expression': expression,
                    '_internal_fixed_lod_bin_recovery': True,
                    '_internal_recovered_dependency': dependency,
                })
    # The current semantic model's calculation identity lookup uses only
    # source_calculation_id; reject duplicate namespaced identities until the
    # entire DAX planning contract supports fully qualified keys.
    counts = {}
    for r in recovered:
        counts[r['source_calculation_id']] = counts.get(r['source_calculation_id'], 0) + 1
    unique = [r for r in recovered if counts[r['source_calculation_id']] == 1]
    valid = {r['source_calculation_id'] for r in unique if r.get('_internal_fixed_lod_recovery')}
    return [r for r in unique if not r.get('_internal_fixed_lod_bin_recovery')
            or r.get('_internal_recovered_dependency') in valid]


def bind_recovered_fixed_lod(visual_plan: dict[str, Any], recovered: list[dict[str, Any]]) -> dict[str, Any]:
    """Rebind recovered source calculations in the report's in-memory plan.

    Promote only a single-layer chart with a categorical recovered bin,
    a physical quantitative aggregate, and explicitly unrestricted filters.
    Never promote dynamic sets, calculated mark layers, or sorted/top-N views.
    """
    from copy import deepcopy
    doc = deepcopy(visual_plan)
    recovered_by_id = {(str(r['source_data_source_id']), str(r['source_calculation_id'])): r for r in recovered}
    for v in doc.get('visuals') or []:
        if not isinstance(v, dict):
            continue
        evidence = v.get('source_visual_evidence') or {}
        matched = set()
        for key in ('row_axis', 'column_axis'):
            nodes = [evidence.get(key)] + list(evidence.get(key + '_components') or [])
            for node in nodes:
                if not isinstance(node, dict):
                    continue
                ident = (str(node.get('source_id') or ''), str(node.get('source_calculation_id') or node.get('source_field_id') or ''))
                recovery = recovered_by_id.get(ident)
                if not recovery:
                    continue
                node.update(binding_kind='FIELD', binding_status='PLANNED',
                            target_table=recovery['target_table'], target_column=recovery['target_name'],
                            target_reference=_ref(recovery['target_table'], recovery['target_name']))
                matched.add(ident)
        if not matched:
            continue
        fields = v.setdefault('target_context', {}).setdefault('fields', [])
        calculations = v['target_context'].setdefault('calculations', [])
        for identity in matched:
            recovery = recovered_by_id[identity]
            sid, fid = identity
            fields[:] = [f for f in fields if not (f.get('source_id') == sid and f.get('source_field_id') == fid)]
            calculations[:] = [f for f in calculations if not (f.get('source_id') == sid and
                              f.get('source_calculation_id') == fid)]
            fields.append({'kind':'FIELD', 'source_id':sid, 'source_field_id':fid,
                           'source_field_name':recovery['source_calculation_name'],
                           'source_role':'dimension', 'source_datatype':recovery['datatype'],
                           'target_table':recovery['target_table'],
                           'target_column':recovery['target_name'],
                           'target_reference':_ref(recovery['target_table'], recovery['target_name']),
                           'mapping_status':'PLANNED'})
        for source_filter in evidence.get('filters') or []:
            if not isinstance(source_filter, dict):
                continue
            binding = source_filter.get('binding') or {}
            ident = (str(binding.get('source_id') or ''),str(binding.get('source_calculation_id') or binding.get('source_field_id') or ''))
            if ident in matched:
                recovery = recovered_by_id[ident]
                binding.update(binding_kind='FIELD', binding_status='PLANNED',
                               target_table=recovery['target_table'], target_column=recovery['target_name'],
                               target_reference=_ref(recovery['target_table'], recovery['target_name']))
                if source_filter.get('group_functions') == ['level-members'] and not source_filter.get('members') and not source_filter.get('action_filter'):
                    source_filter.update(migration_status='PLANNED', review_reason=None)
        nodes = list(evidence.get('row_axis_components') or []) + list(evidence.get('column_axis_components') or [])
        no_op_filters = all(
            str(f.get('filter_class')) == 'categorical'
            and f.get('group_functions') == ['level-members']
            and not f.get('members') and not f.get('action_filter')
            for f in evidence.get('filters') or []
        )
        safe_reasons = {'AXIS_CALCULATION_REVIEW_REQUIRED','FILTER_CALCULATION_REVIEW_REQUIRED', 'AXIS_BINDING_UNRESOLVED'}
        reasons = set(v.get('review_reasons') or [])
        only_recovered_bins = any(recovered_by_id[x].get('_internal_fixed_lod_bin_recovery') for x in matched)
        basic_marks = set(str(x).casefold() for x in evidence.get('mark_classes') or []) <= {'automatic', 'bar'}
        if (v.get('status') == 'REVIEW_REQUIRED' and only_recovered_bins
                and bool(nodes) and all(n.get('binding_status') in {'PLANNED','GENERATED'} for n in nodes)
                and reasons <= safe_reasons and no_op_filters and basic_marks
                and not evidence.get('computed_sorts') and not evidence.get('reference_lines')
                and str(v.get('target_visual_type')) in {'CLUSTERED_COLUMN_CHART','CLUSTERED_BAR_CHART'}
                and all(str(m.get('channel') or '').upper() in {'TEXT','LABEL','TOOLTIP'}
                        for m in evidence.get('mark_encodings') or [])):
            v.update(status='PLANNED',developer_review_required=False,review_reasons=[],review_notes=[],
                     review_resolution={'status':'RESOLVED','method':'EXACT_PHYSICAL_FIXED_COUNTD_BIN','blockers':[]})
            v.pop('artifact_suppression_reason', None)
            v.pop('artifact_generation_status', None)
    return doc
