"""Source-proven Tableau CASE dimension selector → Power BI field parameter.

A field parameter, not a static DAX column, is necessary to reproduce an
interactive Tableau parameter that switches the categorical axis. The exact
case branches and parameter domain must agree. Only one-table, finite text
selection with a resolvable aggregate, and explicit percent-of-total, qualify.
"""
from __future__ import annotations
from copy import deepcopy
import re
from typing import Any

_ID = r'\[[^\]]+\]'
_HEADER = re.compile(r'^CASE\s+\[Parameters\]\.(' + _ID + r')\s+', re.I)
_BRANCH = re.compile(r'''^WHEN\s+(["'])(.*?)\1\s+THEN\s+('''+_ID+r')\s*',re.I|re.S)
_AXIS = re.compile(r'^\[([^\]]+)\]\.\[none:([^:\]]+):nk\]$')
_VALUE = re.compile(r'^\[([^\]]+)\]\.\[pcto:usr:([^:\]]+):qk\]$')
_TEXT = re.compile(r'^\[([^\]]+)\]\.\[sum:([^:\]]+):qk\]$')

def parse_case_fields(formula: str):
    text = ' '.join(str(formula or '').split())
    head = _HEADER.match(text)
    if not head:
        return None
    parameter_id = head.group(1)
    remains = text[head.end():]
    branches = []
    while remains and not remains.upper().startswith('END'):
        m = _BRANCH.match(remains)
        if not m:
            return None
        branches.append((m.group(2),m.group(3)))
        remains = remains[m.end():].lstrip()
    if remains.upper() != 'END' or len(branches) < 2 or len(branches) > 15:
        return None
    if len({label.casefold() for label,_ in branches}) != len(branches):
        return None
    return parameter_id,branches


def identify_field_parameters(calculations: list[dict],visuals: list[dict],
                               fields: list[dict], parameters: list[dict],
                               known_measures: list[dict], table_names: set[str]):
    """Return exact worksheet specs, never infer selector choices from AI text."""
    candidates = {}
    for c in calculations:
        if not isinstance(c,dict) or not c.get('source_calculation_id'):
            continue
        key = (str(c.get('source_data_source_id') or ''),str(c['source_calculation_id']))
        candidates.setdefault(key,[]).append(c)
    result = {}
    measure_names = {str(m.get('target_name') or ''):m for m in known_measures}
    parameter_by_id = {str(p.get('source_parameter_id')):p for p in parameters}
    for v in visuals:
        if not isinstance(v,dict) or v.get('status') != 'REVIEW_REQUIRED':
            continue
        evidence=v.get('source_visual_evidence') or {}
        row=_AXIS.fullmatch(str(evidence.get('rows') or ''))
        col=_VALUE.fullmatch(str(evidence.get('columns') or ''))
        if not row or not col or row.group(1)!=col.group(1):
            continue
        if (evidence.get('filters') or evidence.get('computed_sorts') or evidence.get('reference_lines')
                or evidence.get('tooltip_sheet_references') or set(evidence.get('mark_classes') or [])!={'Automatic'}):
            continue
        encodings=evidence.get('mark_encodings') or []
        if len(encodings) != 2:
            continue
        color=next((e for e in encodings if e.get('channel')=='COLOR'),None)
        label=next((e for e in encodings if e.get('channel')=='TEXT'),None)
        if not color or not label or not _TEXT.fullmatch(str(label.get('source_column') or '')):
            continue
        sid=row.group(1)
        calc_ids=[x for x in candidates.get((sid,'['+row.group(2)+']'),[])]
        metric_ids=candidates.get((sid,'['+col.group(2)+']'),[])
        if len(calc_ids)!=1 or len(metric_ids)!=1:
            continue
        parsed=parse_case_fields(calc_ids[0].get('source_formula'))
        if not parsed or not metric_ids[0].get('dax_expression') or str(metric_ids[0].get('target_name') or '') not in measure_names:
            continue
        param_id,branches=parsed
        parameter=parameter_by_id.get(param_id)
        if not parameter or parameter.get('datatype') not in ('string','text') or parameter.get('domain_type')!='list':
            continue
        if not str(color.get('source_column') or '').replace(' ','').endswith(('[Parameters].'+param_id).replace(' ','')):
            continue
        source_values=parameter.get('allowed_values') or []
        if len(source_values)!=len(branches) or set(source_values)!={x[0] for x in branches}:
            continue
        if parameter.get('default_value') not in source_values or parameter.get('target_binding_status')!='PLANNED':
            continue
        resolved=[]
        for label_name,source_id in branches:
            fs=[x for x in fields if x.get('status')=='PLANNED'
                and x.get('source_data_source_id')==sid
                and x.get('source_field_id')==source_id
                and x.get('target_table') in table_names
                and str(x.get('datatype') or '').casefold() in ('string','text')]
            if len(fs)!=1:
                break
            resolved.append({'label':label_name,'table':fs[0]['target_table'],'column':fs[0]['target_field_name']})
        if len(resolved)!=len(branches):
            continue
        if len({(x['table'],x['column']) for x in resolved})!=len(resolved):
            continue
        if len({x['table'] for x in resolved})!=1:
            continue
        # The plotted measure uses a single, fully generated semantic measure.
        measure=measure_names[metric_ids[0]['target_name']]
        if not measure.get('dax_expression') or measure.get('translation_status')!='GENERATED':
            continue
        value_table=resolved[0]['table']
        # Only category fields on the same physical table can be safely cleared
        # with ALLSELECTED when computing Tableau's table percent of total.
        spec={
            'visual_key':str(v.get('visual_key')),
            'source_parameter_id':param_id,
            'parameter_table':str(parameter['target_table']),
            'parameter_column':str(parameter['target_column']),
            'entries':resolved,
            'measure_name':str(measure['target_name']),
            'measure_table':measure.get('target_table'),
            'value_table':value_table,
            'pct_measure_name':'Tableau Total Share '+str(v.get('visual_key')),
            'text_column':_TEXT.fullmatch(str(label.get('source_column') or '')).group(2),
            'source_data_source_id':sid,
        }
        result[spec['visual_key']]=spec
    # Two candidate worksheets must not assign conflicting fields to one
    # parameter table; an ambiguous parameter remains a normal review case.
    by_table={}
    for spec in result.values():
        by_table.setdefault(spec['parameter_table'],[]).append(spec)
    for group in by_table.values():
        if len({tuple((i['label'],i['table'],i['column']) for i in s['entries']) for s in group})>1:
            for s in group:result.pop(s['visual_key'],None)
    return result


def field_parameter_tmdl(parameter:dict, entries:list[dict], measures:list[dict],
                         measure_lines_fn,tid_fn,lineage_fn):
    table=str(parameter['target_table'])
    col=str(parameter['target_column'])
    order_col=col+' Order';field_col=col+' Fields'
    quoted=lambda s:"'"+str(s).replace("'","''")+"'"
    string=lambda s:'"'+str(s).replace('"','""')+'"'
    # NAMEOF requires a real semantic-model field reference, not a label.
    def column_ref(entry):
        return quoted(entry['table']) + '[' + str(entry['column']).replace(']', ']]') + ']'
    tuples=',\n\t\t\t\t'.join(
        f'({string(e["label"])}, NAMEOF({column_ref(e)}), {i})'
        for i,e in enumerate(entries)
    )
    header=[f'table {tid_fn(table)}',f'\tlineageTag: {lineage_fn()}', '',
        f'\tcolumn {tid_fn(order_col)}','\t\tdataType: int64','\t\tisHidden',
        '\t\tformatString: 0','\t\tsummarizeBy: sum','\t\tsourceColumn: [Value3]','',
        f'\tcolumn {tid_fn(field_col)}','\t\tdataType: string','\t\tisHidden',
        '\t\tsummarizeBy: none','\t\tsourceColumn: [Value2]',
        f'\t\tsortByColumn: {tid_fn(order_col)}',
        '\t\textendedProperty ParameterMetadata = {"version":3,"kind":2}','',
        f'\tcolumn {tid_fn(col)}','\t\tdataType: string','\t\tsummarizeBy: none',
        '\t\tsourceColumn: [Value1]', f'\t\tsortByColumn: {tid_fn(order_col)}',
        '\t\trelatedColumnDetails',f'\t\t\tgroupByColumn: {tid_fn(field_col)}','']
    for measure in measures:header.extend(measure_lines_fn(measure))
    header.extend([f'\tpartition {tid_fn(table)} = calculated', '\t\tmode: import',
        '\t\tsource =','\t\t\t{', '\t\t\t\t'+tuples,'\t\t\t}', '',
        '\tannotation PBI_ResultType = Table',''])
    return '\n'.join(header)


def bind_field_parameter_visuals(visual_plan:dict, specs:dict):
    result=deepcopy(visual_plan)
    for v in result.get('visuals') or []:
        spec=specs.get(str(v.get('visual_key')))
        if not spec:continue
        v['_field_parameter_spec']=spec
        v['status']='PLANNED'
        v['target_visual_type']='CLUSTERED_BAR_CHART'
        v['developer_review_required']=False
        v['review_reasons']=[];v['review_notes']=[]
        v['review_resolution']={'status':'RESOLVED','method':'EXACT_PARAMETER_FIELD_PCTO','blockers':[]}
        v.pop('artifact_generation_status',None)
        v.pop('artifact_suppression_reason',None)
    return result


def field_parameter_query_state(spec:dict, column_projection_fn,measure_projection_fn):
    concrete=[]
    for e in spec['entries']:
        p=column_projection_fn(e['table'],e['column'],False)
        if not p:return None
        p['displayName']=e['label']
        concrete.append(p)
    bucket={'projections':concrete,'fieldParameters':[{
        'parameterExpr':{'Column':{'Expression':{'SourceRef':{'Entity':spec['parameter_table']}},
                                     'Property':spec['parameter_column']}},
        'index':0,'length':len(concrete)}]}
    value=measure_projection_fn(spec)
    if not value:return None
    return {'Category':bucket,'Y':{'projections':[value]}}
