"""Read-only Tableau pre-migration inventory and Excel report. No AI or migration stages."""
from __future__ import annotations
from pathlib import Path
from io import BytesIO
import json
from collections import Counter

from discovery import discover_file
from metadata_extractor import extract
from canonical_model_builder import build_canonical_model
from canonical_validator import validate_canonical_model
from knowledge_graph_builder import build_knowledge_graph
from complexity_assessment import assess_complexity


def _value(v):
    if isinstance(v, (dict, list, tuple)):
        return json.dumps(v, ensure_ascii=False, default=str)[:30000]
    if v is None:
        return ""
    return v if isinstance(v, (str, int, float, bool)) else str(v)


def _records(items, keys=None):
    out=[]
    for item in items or []:
        if not isinstance(item,dict):
            out.append({'Value':_value(item)})
        else:
            out.append({k:_value(v) for k,v in item.items() if keys is None or k in keys})
    return out


def _rows(items, workbook_name=None, parent=None):
    result=[]
    for item in items or []:
        if isinstance(item,dict):
            row={'Workbook':workbook_name} if workbook_name else {}
            if parent: row['Parent']=parent
            row.update({k:_value(v) for k,v in item.items()})
            result.append(row)
    return result




def analyze(path):
    path=Path(path)
    discovery=discover_file(path)
    metadata=extract(path)
    canonical=build_canonical_model(metadata)
    validation=validate_canonical_model(metadata,canonical)
    graph=build_knowledge_graph(canonical)
    complexity=assess_complexity(canonical,graph)
    sheets={}
    wb_meta=metadata.get('workbooks',[])
    wb_canon=canonical.get('workbooks',[])
    counts={}
    for key in ('worksheets', 'dashboards', 'data_sources', 'parameters', 'calculations', 'fields'):
        counts[key] = sum(len(w.get(key, []) or []) for w in wb_canon)
    # Relationships belong to canonical data sources, NOT canonical workbooks.
    # Count source-defined relationships, including unresolved ones, without
    # confusing this inventory with Power BI relationships successfully emitted.
    counts['relationships'] = sum(
        len(ds.get('relationships', []) or [])
        for workbook in wb_canon
        for ds in workbook.get('data_sources', []) or []
    )
    parsed_relationship_count = sum(
        len(ds.get('relationships', []) or [])
        for workbook in wb_meta
        for ds in workbook.get('data_sources', []) or []
    )
    # Single, workbook-specific count overview. Counts are derived only from parsed
    # canonical inventory; diagnostic totals are explicitly labeled separately.
    count_rows = [
        {'Section':'Workbook', 'Metric':'Workbook definitions', 'Count':len(wb_meta), 'Source':'Metadata parser'},
    ]
    for key in ('worksheets','dashboards','data_sources','parameters','calculations','fields','relationships'):
        count_rows.append({'Section':'Tableau inventory','Metric':key.replace('_',' ').title(),
                           'Count':counts[key], 'Source':'Canonical workbook inventory'})
    # Tableau worksheet filters are nested under worksheets; group definitions
    # are nested under data sources. The workbook-level `actions` is an XML
    # node dictionary, not a list, so `len(actions)` is not an action count.
    worksheet_filters = sum(len(sheet.get('filters', []) or [])
                            for w in wb_meta for sheet in w.get('worksheets', []) or [])
    source_groups = sum(len(ds.get('groups', []) or [])
                        for w in wb_meta for ds in w.get('data_sources', []) or [])
    count_rows.extend([
        {'Section':'Additional inventory', 'Metric':'Worksheet filter definitions',
         'Count':worksheet_filters, 'Source':'Metadata parser / worksheets'},
        {'Section':'Additional inventory', 'Metric':'Data-source group definitions',
         'Count':source_groups, 'Source':'Metadata parser / data sources'},
    ])
    for key in ('stories','sets'):
        if any(key in w for w in wb_meta):
            count_rows.append({'Section':'Additional inventory','Metric':key.title(),
                               'Count':sum(len(w.get(key,[]) or []) for w in wb_meta),
                               'Source':'Metadata parser'})
    stats=graph.get('statistics',{}) or {}
    for metric, statkey in (('Graph nodes','node_count'),('Graph edges','edge_count')):
        count_rows.append({'Section':'Dependency graph','Metric':metric,
                           'Count':stats.get(statkey,'NOT REPORTED'), 'Source':'Graph statistics'})
    packaged=discovery.get('packaged_files',None)
    hyper=discovery.get('hyper_files',None)
    for metric, items in (('Packaged files',packaged),('Hyper extracts',hyper)):
        if isinstance(items,list):
            count_rows.append({'Section':'Source package','Metric':metric,'Count':len(items),
                               'Source':'Discovery'})
    count_rows.extend([
        {'Section':'Assessment','Metric':'Canonical validation','Count':validation.get('overall_status','NOT ASSESSED'),'Source':'Canonical validator'},
        {'Section':'Assessment','Metric':'Graph quality','Count':graph.get('diagnostics',{}).get('quality_status','NOT ASSESSED'),'Source':'Graph diagnostics'},
        {'Section':'Scope','Metric':'Migration executed','Count':'NO','Source':'Pre-analysis only'},
        {'Section':'Scope','Metric':'Power BI runtime validation','Count':'NOT PERFORMED','Source':'Pre-analysis only'},
        {'Section':'Scope','Metric':'Numerical parity','Count':'NOT PERFORMED','Source':'Pre-analysis only'},
    ])
    count_rows.append({'Section':'Parser cross-check', 'Metric':'Relationships parsed from data sources',
                       'Count':parsed_relationship_count, 'Source':'Metadata parser'})
    sheets['Count Summary']=count_rows
    # Human-readable orientation at the front of every workbook report. No
    # assumption is made that a count indicates a successful migration.
    def _names(key):
        names = []
        for workbook in wb_meta:
            for item in workbook.get(key, []) or []:
                if isinstance(item, dict):
                    name = item.get('name') or item.get('caption') or item.get('id')
                else:
                    name = item
                if name:
                    names.append(str(name))
        return list(dict.fromkeys(names))

    def _label(names, maximum=12):
        if not names:
            return 'None identified by source parser'
        value = ', '.join(names[:maximum])
        return value + (f' (and {len(names)-maximum} more)' if len(names)>maximum else '')

    sheets['Workbook Overview'] = [
        {'Area':'Source workbook', 'Description':path.name,
         'Meaning':'The Tableau file selected for pre-migration assessment'},
        {'Area':'Workbook definitions', 'Description':str(len(wb_meta)),
         'Meaning':'An archive can contain more than one Tableau workbook definition'},
        {'Area':'Worksheets', 'Description':f"{counts['worksheets']} worksheet(s): {_label(_names('worksheets'))}",
         'Meaning':'Individual Tableau sheets or views used to build reports'},
        {'Area':'Dashboards', 'Description':f"{counts['dashboards']} dashboard(s): {_label(_names('dashboards'))}",
         'Meaning':'Tableau dashboard containers and their composition'},
        {'Area':'Data sources', 'Description':f"{counts['data_sources']} source(s): {_label(_names('data_sources'))}",
         'Meaning':'Connections or logical data sources identified in the workbook'},
        {'Area':'Calculated fields', 'Description':f"{counts['calculations']} calculated field(s)",
         'Meaning':'Expressions that must be assessed for possible DAX translation'},
        {'Area':'Parameters', 'Description':f"{counts['parameters']} parameter(s): {_label(_names('parameters'))}",
         'Meaning':'Interactive or configuration values used in Tableau'},
        {'Area':'Relationships', 'Description':str(counts['relationships']),
         'Meaning':'Tableau logical relationships identified in the source workbook'},
        {'Area':'Validation', 'Description':str(validation.get('overall_status','NOT ASSESSED')),
         'Meaning':'Static Tableau metadata/canonical validation, not Power BI validation'},
        {'Area':'Assessment scope', 'Description':'Read-only pre-migration analysis',
         'Meaning':'No DAX, Power BI file or runtime parity has been produced'},
    ]
    sheets['Worksheet Details'] = []
    sheets['Dashboard Details'] = []
    for w in wb_meta:
        definition = str(w.get('definition_file') or path.name)
        for typ, target in [('worksheets','Worksheet Details'),('dashboards','Dashboard Details')]:
            for item in w.get(typ, []) or []:
                if isinstance(item,dict):
                    row = {'Workbook definition':definition, 'Name':_value(item.get('name',item.get('caption','')))}
                    row.update({k:_value(v) for k,v in item.items() if k not in {'name','caption'}})
                else:
                    row = {'Workbook definition':definition, 'Name':_value(item)}
                sheets[target].append(row)

    sheets['Executive Summary']=[{'Metric':'Source file','Value':path.name},{'Metric':'Workbook definitions','Value':len(wb_meta)},
      *[{'Metric':k.replace('_',' ').title(),'Value':v} for k,v in counts.items()],
      {'Metric':'Graph nodes','Value':graph.get('statistics',{}).get('node_count',0)},
      {'Metric':'Graph edges','Value':graph.get('statistics',{}).get('edge_count',0)},
      {'Metric':'Canonical validation','Value':validation.get('overall_status','NOT ASSESSED')},
      {'Metric':'Graph quality','Value':graph.get('diagnostics',{}).get('quality_status','NOT ASSESSED')},
      {'Metric':'Power BI runtime validation','Value':'NOT PERFORMED'},
      {'Metric':'Numerical parity','Value':'NOT PERFORMED'},
      {'Metric':'Migration executed','Value':'NO'}]
    sheets['Parser Inventory']=[{'Category':'Packaged file','Name':v} for v in discovery.get('packaged_files',[])] + [{'Category':'Hyper extract','Name':v} for v in discovery.get('hyper_files',[])]
    for w in wb_meta:
        name=w.get('definition_file',path.name)
        for key in ('worksheets','dashboards','data_sources','parameters','fields','calculations'):
            for item in w.get(key,[]) or []:
                sheets['Parser Inventory'].append({'Category':key,'Name':_value(item.get('name',item.get('caption',''))) if isinstance(item,dict) else _value(item),'Workbook':name})
        for ds in w.get('data_sources', []) or []:
            for rel in ds.get('relationships', []) or []:
                sheets['Parser Inventory'].append({'Category':'relationships',
                    'Name':_value(rel.get('relationship_id', '')),
                    'Workbook':name, 'Data Source':_value(ds.get('name', ''))})
    sheets['Metadata Analysis']=[];sheets['Data Sources']=[];sheets['Relationship Analysis']=[];sheets['Calculation Analysis']=[];sheets['Dashboard Visuals']=[];sheets['Parameters Filters']=[]
    for w in wb_meta:
        name=w.get('definition_file',path.name)
        for ds in w.get('data_sources',[]) or []:
            sheets['Data Sources']+=_rows([ds],name)
            if isinstance(ds,dict):
                for field in ds.get('fields',[]) or ds.get('columns',[]) or []:
                    sheets['Metadata Analysis']+=_rows([field],name,ds.get('name',''))
                    if isinstance(field,dict) and (field.get('calculation') or field.get('formula')):
                        sheets['Calculation Analysis']+=_rows([field],name,ds.get('name',''))
        for key in ('fields','columns'):
            sheets['Metadata Analysis']+=_rows(w.get(key,[]),name)
        sheets['Calculation Analysis']+=_rows(w.get('calculations',[]),name)
        # Structured topology is data-source scoped. Use normalized canonical
        # records so the report also shows field-resolution diagnostics.
        for ds in next((cw.get('data_sources', []) for cw in wb_canon
                        if cw.get('definition_file') == w.get('definition_file')), []):
            for relationship in ds.get('relationships', []) or []:
                sheets['Relationship Analysis'] += _rows(
                    [relationship], name, ds.get('name') or ds.get('id') or ''
                )
        for key in ('worksheets','dashboards'):
            sheets['Dashboard Visuals'] += [dict({'Type':key},**row) for row in _rows(w.get(key,[]),name)]
        sheets['Parameters Filters'] += [dict({'Type':'parameter'}, **row)
                                       for row in _rows(w.get('parameters', []), name)]
        for ws in w.get('worksheets', []) or []:
            ws_name = ws.get('name') or ''
            sheets['Parameters Filters'] += [dict({'Type':'worksheet_filter'}, **row)
                for row in _rows(ws.get('filters', []), name, ws_name)]
        for ds in w.get('data_sources', []) or []:
            sheets['Parameters Filters'] += [dict({'Type':'source_filter'}, **row)
                for row in _rows(ds.get('source_filters', []), name, ds.get('name') or '')]
            sheets['Parameters Filters'] += [dict({'Type':'source_group'}, **row)
                for row in _rows(ds.get('groups', []), name, ds.get('name') or '')]
        if isinstance(w.get('actions'), dict):
            sheets['Parameters Filters'] += [dict({'Type':'actions_xml'}, **row)
                for row in _rows([w['actions']], name)]
    sheets['Dependency Graph']=[dict({'Record Type':'Node'},**row) for row in _records(graph.get('nodes',[]))] + [dict({'Record Type':'Edge'},**row) for row in _records(graph.get('edges',[]))]
    sheets['Validation Results']=_rows(validation.get('workbooks',[])) + [{'status':validation.get('overall_status'),'summary':_value(validation.get('summary',{}))}]
    sheets['Complexity Risks']=_rows(complexity.get('workbooks',[]))
    sheets['Important Notes']=[{'Topic':'Scope','Finding':'Read-only static Tableau workbook analysis. No migration has been started.'},
      {'Topic':'Relationships','Finding':'The count refers to logical relationships identified in the Tableau source; physical joins and unions are separate.'},
      {'Topic':'Validation','Finding':'Canonical and graph checks are pre-migration checks, not Power BI artifact validation.'},
      {'Topic':'Runtime parity','Finding':'NOT PERFORMED; requires generated Power BI artifacts and runtime checks.'},
      {'Topic':'Complexity','Finding':complexity.get('scoring_note','Rule-based heuristic, not a guarantee of migration effort.')},
      {'Topic':'Graph diagnostics','Finding':_value(graph.get('diagnostics',{}))},
      {'Topic':'Inventory','Finding':'Missing categories mean no corresponding records were returned by the source parser; they are not inferred.'}]
    return sheets


def to_excel(sheets):
    """Create a portable Excel report using the app's existing openpyxl dependency."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.utils import get_column_letter
    book = Workbook()
    book.remove(book.active)
    preferred = ['Workbook Overview', 'Count Summary', 'Worksheet Details', 'Dashboard Details', 'Executive Summary']
    ordered = sorted(sheets, key=lambda name: (preferred.index(name) if name in preferred else len(preferred), name))
    for name in ordered:
        records = sheets[name]
        sheet = book.create_sheet(name[:31])
        keys = list(dict.fromkeys(k for row in records for k in row)) if records else ['Information']
        sheet.append(keys)
        if records:
            for record in records:
                sheet.append([_value(record.get(key, '')) for key in keys])
        else:
            sheet.append(['No records identified'])
        sheet.freeze_panes = 'A2'
        sheet.sheet_view.showGridLines = False
        sheet.auto_filter.ref = sheet.dimensions
        sheet.row_dimensions[1].height = 28
        for cell in sheet[1]:
            cell.fill = PatternFill('solid', fgColor='176B83')
            cell.font = Font(bold=True, color='FFFFFF')
            cell.alignment = Alignment(vertical='center', wrap_text=True)
        for index, key in enumerate(keys, 1):
            sample = [str(row.get(key, '')) for row in records[:100]]
            width = min(65, max(16, len(str(key)) + 3, *(min(len(x), 65) + 2 for x in sample)))
            sheet.column_dimensions[get_column_letter(index)].width = width
        for row in sheet.iter_rows(min_row=2):
            for cell in row:
                cell.alignment = Alignment(vertical='top', wrap_text=(name == 'Workbook Overview'))
                if cell.row % 2 == 0:
                    cell.fill = PatternFill('solid', fgColor='F0F5F8')
            if name == 'Workbook Overview':
                sheet.row_dimensions[row[0].row].height = 46
        if name == 'Workbook Overview':
            sheet.column_dimensions['A'].width = 24
            sheet.column_dimensions['B'].width = 95
            sheet.column_dimensions['C'].width = 76
    output = BytesIO()
    book.save(output)
    return output.getvalue()
