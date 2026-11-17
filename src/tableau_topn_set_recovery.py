"""Source-verified categorical Tableau set recovery for simple Pie Marks.

Only an explicit global top/bottom set, ranked by SUM of a physical numeric
column, is eligible. A generated membership column reflects the fixed set
computed at source refresh: no workbook-dependent grouping rules are encoded
in the accelerator. Ties at the cutoff or context-sensitive filters are not
silently approximated.
"""
from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
import csv
from decimal import Decimal, InvalidOperation
import hashlib
from pathlib import Path
import re
from typing import Any


def _source_groups(metadata: dict[str, Any]):
    for workbook in metadata.get('workbooks') or []:
        for datasource in workbook.get('data_sources') or []:
            dsid = str(datasource.get('id') or '')
            if not dsid:
                continue
            fields = datasource.get('fields') or []
            for group in datasource.get('groups') or []:
                yield dsid, fields, group


def _source_group_spec(group: dict[str, Any]) -> tuple[str, str, str, int, str] | None:
    """Return (set ID, member ID, metric ID, N, top/bottom)."""
    if not isinstance(group, dict) or group.get('tag') != 'group':
        return None
    attrs = group.get('attributes') or {}
    gid = attrs.get('name')
    outer = group.get('children') or []
    if not gid or len(outer) != 1 or outer[0].get('tag') != 'groupfilter':
        return None
    end = outer[0].get('attributes') or {}
    levels1 = outer[0].get('children') or []
    if len(levels1) != 1 or levels1[0].get('tag') != 'groupfilter':
        return None
    order = levels1[0].get('attributes') or {}
    levels2 = levels1[0].get('children') or []
    if len(levels2) != 1 or levels2[0].get('tag') != 'groupfilter':
        return None
    leaf = levels2[0].get('attributes') or {}
    if (end.get('function') != 'end' or end.get('end') not in ('top','bottom')
            or end.get('units') != 'records' or order.get('function') != 'order'
            or leaf.get('function') != 'level-members'):
        return None
    count = str(end.get('count') or '')
    if not count.isdecimal() or not 0 < int(count) <= 10000:
        return None
    direction = str(order.get('direction') or '').upper()
    if direction not in ('ASC','DESC') or (end.get('end') == 'top') != (direction == 'DESC'):
        return None
    m = re.fullmatch(r'SUM\s*\(\s*(\[[^\]\r\n]+\])\s*\)',str(order.get('expression') or ''),re.I)
    member_id = leaf.get('level')
    if not m or not re.fullmatch(r'\[[^\]\r\n]+\]',str(member_id or '')):
        return None
    return str(gid), str(member_id), m.group(1), int(count), str(end['end'])


def _labels_from_calculation(fields: list[dict[str, Any]], set_id: str):
    # Only literal binary group labels are supported; no nested calculations.
    pattern = re.compile(
        r"^IF\s+" + re.escape(set_id) +
        r"\s+THEN\s+(['\"])(.*?)\1\s+ELSE\s+(['\"])(.*?)\3\s+END\s*$",
        re.I | re.S,
    )
    matches = []
    for f in fields:
        formula = str(((f.get('calculation') or {}).get('attributes') or {}).get('formula') or '')
        m = pattern.fullmatch(formula.strip())
        if m and m.group(2) != m.group(4) and f.get('id'):
            matches.append((f, m.group(2), m.group(4)))
    return matches[0] if len(matches) == 1 else None


def _column_mapping(planned_fields: list[dict[str, Any]], dsid: str, field_id: str):
    matches = [f for f in planned_fields if isinstance(f, dict)
               and f.get('status') == 'PLANNED'
               and f.get('source_data_source_id') == dsid
               and f.get('source_field_id') == field_id
               and f.get('target_table') and f.get('target_field_name')]
    return matches[0] if len(matches) == 1 else None


def _dax_text(value: str) -> str:
    return '"' + value.replace('"','""') + '"'


def _select_global_members(source_csv: Path, key: str, numeric: str, count: int, end: str):
    totals: dict[str, Decimal] = defaultdict(lambda: Decimal(0))
    try:
        with source_csv.open(newline='', encoding='utf-8-sig') as stream:
            rows = csv.DictReader(stream)
            if not rows.fieldnames or key not in rows.fieldnames or numeric not in rows.fieldnames:
                return None
            for row in rows:
                value, metric = row.get(key), row.get(numeric)
                if value in (None, ''):
                    return None
                if metric not in ('',None):
                    value_number = Decimal(metric)
                    if not value_number.is_finite():
                        return None
                    totals[value] += value_number
                if len(totals) > 200000:
                    return None
    except (OSError, InvalidOperation, ValueError):
        return None
    if not totals:
        return None
    ranked = sorted(totals.items(), key=lambda item:(-item[1] if end=='top' else item[1],item[0]))
    if count < len(ranked) and ranked[count-1][1] == ranked[count][1]:
        # Tableau tie handling can vary by data engine. Do not invent how
        # many customers to include at an exactly tied cutoff.
        return None
    return {key for key,_ in ranked[:count]}


def recover_topn_set_columns(metadata: dict[str, Any], planned_fields: list[dict[str, Any]],
                             source_paths: dict[str, Path], valid_tables: set[str],
                             reserved_names: set[tuple[str,str]]) -> list[dict[str, Any]]:
    recovered = []
    for dsid, fields, group in _source_groups(metadata):
        spec = _source_group_spec(group)
        if spec is None:
            continue
        set_id, member_id, metric_id, count, direction = spec
        labels = _labels_from_calculation(fields, set_id)
        if labels is None:
            continue
        calc_field, in_label, out_label = labels
        key_mapping = _column_mapping(planned_fields, dsid, member_id)
        metric_mapping = _column_mapping(planned_fields, dsid, metric_id)
        if not key_mapping or not metric_mapping:
            continue
        table = str(key_mapping['target_table'])
        if (table != metric_mapping['target_table'] or table not in valid_tables
                or str(key_mapping.get('datatype') or '').lower() not in {'string','text'}
                or str(metric_mapping.get('datatype') or '').lower()
                not in {'real','double','decimal','number','numeric','integer','int','float'}):
            continue
        key_column, metric_column = str(key_mapping['target_field_name']), str(metric_mapping['target_field_name'])
        if ']' in key_column:
            continue
        source_path = Path(source_paths.get(table) or '')
        if not source_path.is_file():
            continue
        members = _select_global_members(source_path, key_column, metric_column, count, direction)
        if members is None or len(members)>10000:
            continue
        name = str(calc_field.get('name') or '').strip()
        used = {(t.casefold(), n.casefold()) for t,n in reserved_names}
        if not name or (table.casefold(),name.casefold()) in used:
            name = 'Tableau Set ' + hashlib.sha1((dsid+set_id).encode()).hexdigest()[:10]
        if (table.casefold(),name.casefold()) in used:
            continue
        reserved_names.add((table,name))
        ref = "'" + table.replace("'","''") + "'[" + key_column + "]"
        literal_members = ', '.join(_dax_text(member) for member in sorted(members))
        expression = (f'IF({ref} IN {{ {literal_members} }}, '
                      + _dax_text(in_label) + ', ' + _dax_text(out_label) + ')')
        recovered.append({
            'source_calculation_id': str(calc_field['id']),
            'source_data_source_id': dsid, 'source_set_id': set_id,
            'source_calculation_name': str(calc_field.get('name') or ''),
            'target_name': name, 'target_table': table,
            'dax_expression': expression, 'role':'dimension', 'datatype':'string',
            'planned_target_object_type':'CALCULATED_COLUMN',
            'translation_status':'GENERATED','validation_status':'PASS',
            '_internal_topn_set_recovery': True,
            '_recovered_set_members': len(members),
        })
    return recovered


def bind_recovered_topn_sets(visual_plan: dict[str, Any], recovered: list[dict[str, Any]]) -> dict[str, Any]:
    result = deepcopy(visual_plan)
    mapping = {(str(item['source_data_source_id']),str(item['source_set_id'])):item for item in recovered}
    for visual in result.get('visuals') or []:
        if (not isinstance(visual,dict) or visual.get('status') != 'REVIEW_REQUIRED'
                or visual.get('target_visual_type') != 'PIE_CHART'):
            continue
        e = visual.get('source_visual_evidence') or {}
        if (e.get('rows') or e.get('columns') or e.get('filters') or e.get('reference_lines')
                or e.get('computed_sorts') or set(e.get('mark_classes') or []) != {'Pie'}):
            continue
        enc = e.get('mark_encodings') or []
        colors = [item for item in enc if isinstance(item,dict) and item.get('channel')=='COLOR']
        # The Color mark carries the selected set, not an arbitrary contextual
        # dependency. The source formula supplies the displayed membership labels.
        if len(colors)!=1:
            continue
        m = re.fullmatch(r'\[([^\]]+)\]\.\[io:([^:\]]+):nk\]',str(colors[0].get('source_column') or ''))
        if not m:
            continue
        selected = mapping.get((m.group(1),'['+m.group(2)+']'))
        if not selected:
            continue
        # Keep the source's explicit quantitative mark, never fill it from
        # unrelated Tooltip or dependency fields.
        numeric = [item for item in enc if isinstance(item,dict)
                   and item.get('channel') in {'ANGLE','SIZE','TEXT','LABEL'}
                   and re.search(r'\.(?:\[)(?:sum|avg|ctd|cnt):[^\]]+:qk\]$',str(item.get('source_column') or ''),re.I)]
        if len(numeric)!=1:
            continue
        source_id = str(selected['source_data_source_id'])
        field_id = '[__TABLEAU_SET_CATEGORY_' + hashlib.sha1((source_id+selected['source_set_id']).encode()).hexdigest()[:12] + ']'
        fresh = dict(kind='FIELD', source_id=source_id,source_field_id=field_id,
                     source_field_name=selected['source_calculation_name'], source_datatype='string',
                     source_role='dimension', target_table=selected['target_table'],
                     target_column=selected['target_name'],
                     target_reference=f"'{selected['target_table']}'[{selected['target_name']}]",
                     mapping_status='PLANNED')
        visual.setdefault('target_context',{}).setdefault('fields',[]).append(fresh)
        colors[0]['source_column'] = f'[{source_id}].[none:{field_id.strip("[]")}:nk]'
        # The computed label is the same set classification already represented
        # by Color; remove duplicate textual category marks. Numeric TEXT stays.
        e['mark_encodings'] = [item for item in enc if not (
            item is not colors[0] and item.get('channel') in ('TEXT','LABEL')
            and str(selected['source_calculation_id']).strip('[]') in str(item.get('source_column') or '')
        )]
        visual['status']='PLANNED';visual['developer_review_required']=False
        visual['review_reasons']=[];visual['review_notes']=[]
        visual['review_resolution']={'status':'RESOLVED','method':'SOURCE_GLOBAL_TOPN_SET_MEMBERSHIP','blockers':[]}
        visual.pop('artifact_generation_status',None)
        visual.pop('artifact_suppression_reason',None)
    return result
