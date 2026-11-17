"""Evidence-preserving Tableau Top-N recovery for validated dynamic measures.

A Tableau groupfilter may use a parameter-selected aggregate in its order
clause.  PBIR's subquery TopN OrderBy cannot safely reference a DAX measure;
compile an exact RANKX predicate as a model measure and filter on that measure
instead.  The Tableau end-count and order expression must be present in the
canonical workbook.  No ranking information is invented.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import re
from typing import Any


def enrich_topn_evidence(visual_plan: dict, canonical_doc: dict) -> dict:
    """Recover top-N metadata dropped by earlier plan versions from raw Tableau XML.

    Matching requires the same source worksheet and filter column. The original
    canonical groupfilter tree is used only to supply exact missing attributes.
    Newer plans with complete metadata are left unchanged.
    """
    result = deepcopy(visual_plan)
    cbooks = canonical_doc.get("workbooks") or []
    if len(cbooks) != 1 or not isinstance(cbooks[0], dict):
        return result
    by_name: dict[str, list] = {}
    for worksheet in cbooks[0].get("worksheets") or []:
        name = worksheet.get("name")
        if name and name not in by_name:
            by_name[name] = worksheet.get("filters") or []
        elif name:
            by_name[name] = []  # duplicate worksheet name: refuse to guess
    for visual in result.get("visuals") or []:
        evidence = visual.get("source_visual_evidence") or {}
        filters = evidence.get("filters") or []
        source_filters = by_name.get(visual.get("source_worksheet_name")) or []
        for dest in filters:
            if not isinstance(dest, dict):
                continue
            matches = [src for src in source_filters
                       if isinstance(src, dict)
                       and src.get("column") == dest.get("source_column")]
            if len(matches) != 1:
                continue
            src = matches[0]
            groups = dest.get("group_filters") or []
            raw = src.get("raw_filter") or {}
            if not (len(groups) == len(src.get("group_filters") or []) == 3
                    and {str(g.get('function') or '').lower() for g in groups}
                    == {'end', 'order', 'level-members'}):
                continue
            # The normalized canonical version may be old. Recover attributes
            # from the raw groupfilter tree and verify the nesting sequence.
            sequence = []
            def traverse(node: Any) -> None:
                if not isinstance(node, dict):
                    return
                if node.get('tag') == 'groupfilter':
                    sequence.append(node.get('attributes') or {})
                for child in node.get('children') or []:
                    traverse(child)
            traverse(raw)
            if len(sequence) != len(groups):
                continue
            if any(s.get('function') != d.get('function') for s, d in zip(sequence, groups)):
                continue
            for attrs, group in zip(sequence, groups):
                for key in ('count', 'end', 'units', 'expression', 'direction'):
                    if group.get(key) in (None, '') and attrs.get(key) is not None:
                        group[key] = attrs[key]
    return result


def recover_rank_measure(visual: dict[str, Any], measures: list[dict[str, Any]],
                         planned_fields: list[dict[str, Any]], valid_tables: set[str]) -> dict[str, Any] | None:
    """Return a verified RANKX Top-N helper measure for one worksheet.

    Only a source-authored TopN where the sort expression names one already
    validated model measure is accepted. Source category and measure must be
    unambiguous and the top-N must have explicit count, direction, and level.
    """
    evidence = visual.get('source_visual_evidence') or {}
    filters = evidence.get('filters') or []
    for source_filter in filters:
        if not isinstance(source_filter, dict):
            continue
        groups = source_filter.get('group_filters') or []
        if not isinstance(groups, list) or len(groups) != 3 or any(not isinstance(g, dict) for g in groups):
            continue
        ends = [g for g in groups if g.get('function') == 'end']
        orders = [g for g in groups if g.get('function') == 'order']
        levels = [g for g in groups if g.get('function') == 'level-members']
        if len(ends) != 1 or len(orders) != 1 or len(levels) != 1:
            continue
        end, order, level = ends[0], orders[0], levels[0]
        count_str = str(end.get('count') or '')
        if not count_str.isdecimal() or not 0 < int(count_str) <= 100000:
            continue
        direction = str(order.get('direction') or '').upper()
        if (end.get('units') != 'records' or end.get('end') not in ('top', 'bottom')
                or direction not in ('ASC', 'DESC')
                or (end['end'] == 'top') != (direction == 'DESC')):
            continue
        if source_filter.get('members') or source_filter.get('action_filter'):
            continue
        binding = source_filter.get('binding') or {}
        if (binding.get('binding_kind') != 'FIELD' or binding.get('binding_status') != 'PLANNED'
                or binding.get('special_field') or binding.get('aggregation_token') not in (None, 'none')):
            continue
        table, column = binding.get('target_table'), binding.get('target_column')
        data_source, field_id = binding.get('source_id'), binding.get('source_field_id')
        if not all((table, column, data_source, field_id)) or table not in valid_tables or ']' in column:
            continue
        if level.get('level') != '[none:' + str(field_id).strip('[]') + ':nk]':
            # A Tableau field can carry an ordinal type token; permit it only
            # when it still references precisely the same physical field.
            token = re.fullmatch(r'\[(?:none):([^:\]\r\n]+):(nk|ok)\]', str(level.get('level') or ''))
            if not token or '[' + token.group(1) + ']' != field_id:
                continue
        axes = (evidence.get('row_axis_components') or []) + (evidence.get('column_axis_components') or [])
        if not any(isinstance(a, dict) and a.get('source_id') == data_source
                   and a.get('source_field_id') == field_id for a in axes):
            continue
        candidates = [f for f in planned_fields if f.get('status') == 'PLANNED'
                      and f.get('source_data_source_id') == data_source
                      and f.get('source_field_id') == field_id
                      and f.get('target_table') == table
                      and f.get('target_field_name') == column]
        if len(candidates) != 1:
            continue
        expression = str(order.get('expression') or '')
        if not re.fullmatch(r'\[[^\]\r\n]+\]', expression):
            continue
        matching = [m for m in measures if m.get('source_calculation_id') == expression
                    and m.get('translation_status') == 'GENERATED'
                    and str(m.get('validation_status') or '').upper() in {'PASS','PASSED'}
                    and m.get('planned_target_object_type') in {'MEASURE','PARAMETER_DEPENDENT'}
                    and m.get('dax_expression') and m.get('target_name')]
        if len(matching) != 1:
            continue
        target = matching[0]
        measure_name = str(target['target_name'])
        if ']' in measure_name:
            continue
        key = str(visual.get('visual_key') or '')
        if not key:
            continue
        fingerprint = hashlib.sha1((key + data_source + field_id + expression + count_str).encode()).hexdigest()[:12]
        target_name = '__Tableau TopN ' + fingerprint
        if any(str(m.get('target_name') or '').casefold() == target_name.casefold() for m in measures):
            continue
        column_ref = "'" + str(table).replace("'", "''") + "'[" + str(column) + "]"
        dax = ("VAR __rank = RANKX(ALLSELECTED(" + column_ref + "), [" + measure_name + "]"
               + ", , " + direction + ", SKIP) RETURN IF(__rank <= " + count_str + ", 1, 0)")
        return {'visual_key': key, 'filter_key': source_filter.get('filter_key'),
                'target_name': target_name,
                'measure': {'target_name': target_name, 'source_formula': '', 'dax_expression': dax,
                            'role': 'measure', 'planned_target_object_type': 'MEASURE',
                            'translation_status': 'GENERATED', 'validation_status': 'PASS',
                            '_internal_topn_visual_key': key,
                            '_internal_topn_filter_key': source_filter.get('filter_key')}}
    return None
