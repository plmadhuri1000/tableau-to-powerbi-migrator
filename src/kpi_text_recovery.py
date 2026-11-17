"""Exact Tableau period comparison text KPI → native Power BI measures.

Only a text-only worksheet whose source authors explicitly supplied the
current/previous-year aggregate comparison, numeric growth formula, and
conditional label is eligible. DAX is derived from physical fields rather
than AI guesses. Secondary worksheet axes, filters, and unsupported marks keep
normal review gates.
"""
from __future__ import annotations

from copy import deepcopy
import re
from typing import Any

from period_comparison import translate_wrapped_period_aggregate


def _source_fields_with_types(calculation: dict, planned_fields: list[dict]):
    enriched = deepcopy(calculation)
    refs = []
    for ref in calculation.get('referenced_fields') or []:
        if not isinstance(ref,dict):
            return None
        ref = dict(ref)
        if not (ref.get('source_datatype') or ref.get('datatype')):
            matches = [f for f in planned_fields
                       if f.get('status') == 'PLANNED'
                       and f.get('source_data_source_id') == ref.get('source_id')
                       and f.get('source_field_id') == ref.get('source_field_id')
                       and f.get('target_table') == ref.get('target_table')
                       and f.get('target_field_name') == ref.get('target_column')]
            if len(matches) == 1:
                ref['source_datatype'] = matches[0].get('datatype')
        refs.append(ref)
    enriched['referenced_fields'] = refs
    return enriched


def _literal(value: str) -> str:
    return '"' + value.replace('"','""') + '"'


def _source_calculation_ids(visual: dict[str, Any]):
    # Tableau's MARKS > TEXT is the only permitted value evidence. We do not
    # infer a KPI from the context's broader calculation dependencies.
    evidence = visual.get('source_visual_evidence') or {}
    encodings = evidence.get('mark_encodings') or []
    if (evidence.get('rows') or evidence.get('columns') or evidence.get('filters')
            or evidence.get('reference_lines') or evidence.get('computed_sorts')
            or set(evidence.get('mark_classes') or []) != {'Line'}):
        return None
    texts = [e for e in encodings if isinstance(e,dict) and e.get('channel') in ('TEXT','LABEL')]
    colors = [e for e in encodings if isinstance(e,dict) and e.get('channel') == 'COLOR']
    if len(texts) != 2 or len(colors) != 1:
        return None
    # One scalar label plus one explicitly aggregated quantitative value.
    source_label = re.compile(r'^\[([^\]]+)\]\.\[usr:([^:\]]+):nk\]$')
    source_value = re.compile(r'^\[([^\]]+)\]\.\[sum:([^:\]]+):qk\]$')
    label_match = next((m for x in texts if (m := source_label.fullmatch(str(x.get('source_column') or '')))),None)
    value_match = next((m for x in texts if (m := source_value.fullmatch(str(x.get('source_column') or '')))),None)
    if not label_match or not value_match or label_match.group(1) != value_match.group(1):
        return None
    color_match = source_label.fullmatch(str(colors[0].get('source_column') or ''))
    if not color_match or color_match.groups() != label_match.groups():
        return None
    return label_match.group(1), '['+label_match.group(2)+']', '['+value_match.group(2)+']'


def recover_kpi_text_measures(calculations: list[dict[str, Any]],
                              visuals: list[dict[str, Any]],
                              planned_fields: list[dict[str, Any]],
                              existing_measures: list[dict[str,Any]]) -> tuple[list[dict[str, Any]],set[str]]:
    """Return source-proven current/PY/growth/label measures and qualified view keys."""
    by_id: dict[tuple[str,str],list[dict]] = {}
    for calc in calculations:
        if isinstance(calc,dict) and calc.get('source_calculation_id'):
            by_id.setdefault((str(calc.get('source_data_source_id') or ''),str(calc['source_calculation_id'])),[]).append(calc)
    used_names = {str(x.get('target_name') or '').casefold() for x in existing_measures}
    output: list[dict[str,Any]] = []
    qualified: set[str] = set()
    for visual in visuals:
        if not isinstance(visual,dict) or visual.get('status') != 'REVIEW_REQUIRED':
            continue
        selected = _source_calculation_ids(visual)
        if selected is None:
            continue
        dsid, label_id, row_id = selected
        def calc(fid):
            matches = by_id.get((dsid,fid)) or []
            return matches[0] if len(matches)==1 else None
        label = calc(label_id)
        row = calc(row_id)
        if not label or not row:
            continue
        # The source label must be a strict, literal threshold comparison of
        # two referenced aggregates, and a percent ratio of those aggregates.
        formula = ' '.join(str(label.get('source_formula') or '').split())
        regex = re.compile(
            r'^IF\s+(\[[^\]]+\])\s*>\s*(\[[^\]]+\])\s+THEN\s+'
            r'(["\'])([^"\']*)\3\s*\+\s*STR\s*\(\s*ROUND\s*\(\s*'
            r'(\[[^\]]+\])\s*\*\s*100\s*,\s*2\s*\)\s*\)\s*\+\s*(["\'])([^"\']*)\6'
            r'\s+ELSE\s+(["\'])([^"\']*)\8\s*\+\s*STR\s*\(\s*ROUND\s*\(\s*'
            r'\5\s*\*\s*100\s*,\s*2\s*\)\s*\)\s*\+\s*(["\'])([^"\']*)\10\s+END$',
            re.I,
        )
        match = regex.fullmatch(formula)
        if not match:
            continue
        current_id, prev_id, growth_id = match.group(1),match.group(2),match.group(5)
        current, previous, growth = calc(current_id),calc(prev_id),calc(growth_id)
        if not current or not previous or not growth:
            continue
        aggregate = re.compile(r'^SUM\s*\(\s*(\[[^\]]+\])\s*\)$',re.I)
        curr_match = aggregate.fullmatch(str(current.get('source_formula') or '').strip())
        prev_match = aggregate.fullmatch(str(previous.get('source_formula') or '').strip())
        if not curr_match or not prev_match or curr_match.group(1) != row_id:
            continue
        curr_row, prev_row = calc(curr_match.group(1)),calc(prev_match.group(1))
        if not curr_row or not prev_row:
            continue
        curr_row = _source_fields_with_types(curr_row,planned_fields)
        prev_row = _source_fields_with_types(prev_row,planned_fields)
        if not curr_row or not prev_row:
            continue
        curr_dax = translate_wrapped_period_aggregate({'source_formula':'{SUM('+curr_match.group(1)+')}'}, {curr_match.group(1):curr_row})
        prev_dax = translate_wrapped_period_aggregate({'source_formula':'{SUM('+prev_match.group(1)+')}'}, {prev_match.group(1):prev_row})
        if not curr_dax or not prev_dax:
            continue
        expr = re.fullmatch(r'\(\s*'+re.escape(current_id)+r'\s*-\s*'+re.escape(prev_id)
                            +r'\s*\)\s*/\s*'+re.escape(prev_id),
                            str(growth.get('source_formula') or '').strip())
        if not expr:
            continue
        names = [str(x.get('target_name') or '') for x in (current,previous,growth,label)]
        if not all(names) or len(set(n.casefold() for n in names)) != 4 or any(n.casefold() in used_names or ']' in n for n in names):
            continue
        cur,prev,pct,lbl = names
        growth_dax = f'DIVIDE([{cur}] - [{prev}], [{prev}])'
        label_dax = (f'IF([{cur}] > [{prev}], '
                     + _literal(match.group(4)) + ' & FORMAT(ROUND(['+pct+'] * 100, 2), "0.##") & '+_literal(match.group(7))
                     + ', ' + _literal(match.group(9)) + ' & FORMAT(ROUND(['+pct+'] * 100, 2), "0.##") & '+_literal(match.group(11)) + ')')
        entries = ((current,curr_dax),(previous,prev_dax),(growth,growth_dax),(label,label_dax))
        for entry,dax in entries:
            output.append({'source_calculation_id':entry['source_calculation_id'],
                           'source_data_source_id':dsid,'source_calculation_name':entry['source_calculation_name'],
                           'source_formula':entry['source_formula'],'target_name':entry['target_name'],
                           'target_table':None,'role':'measure',
                           'planned_target_object_type':'MEASURE','translation_status':'GENERATED',
                           'validation_status':'PASS','dax_expression':dax,
                           '_internal_kpi_text_recovery':True})
        used_names.update(n.casefold() for n in names)
        qualified.add(str(visual.get('visual_key') or ''))
    return output,qualified


def bind_recovered_kpi_text(visual_plan: dict[str,Any], qualified: set[str],
                            calc_map: dict[str,dict[str,Any]]) -> dict[str,Any]:
    output=deepcopy(visual_plan)
    for visual in output.get('visuals') or []:
        if not isinstance(visual,dict) or str(visual.get('visual_key') or '') not in qualified:
            continue
        selected = _source_calculation_ids(visual)
        if not selected:
            continue
        dsid,label_id,row_id = selected
        if label_id not in calc_map or calc_map[label_id].get('object_type')!='MEASURE':
            continue
        # Original row-level SUM is already recovered through the aggregate
        # usage site. If not present, keep this worksheet review-gated.
        # Stage 13 aggregate lookup resolves it by source formula separately.
        original_context = (visual.get('target_context') or {}).get('calculations') or []
        if not any(x.get('source_calculation_id')==row_id for x in original_context):
            continue
        visual['status']='PLANNED';visual['developer_review_required']=False
        visual['review_reasons']=[];visual['review_notes']=[]
        visual['review_resolution']={'status':'RESOLVED','method':'EXACT_PERIOD_TEXT_KPI','blockers':[]}
        visual.pop('artifact_generation_status',None)
        visual.pop('artifact_suppression_reason',None)
    return output
