"""Regression checks for read-only per-workbook analysis and its Excel contract."""
from pathlib import Path
import sys
import zipfile
from io import BytesIO

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from pre_analysis_report import analyze, to_excel
from openpyxl import load_workbook

SAMPLE = b'''<?xml version="1.0"?>
<workbook version="2024.1"><datasources><datasource name="Orders">
<column name="[Sales]" datatype="real" role="measure" type="quantitative"/>
<column name="[Profit]" datatype="real" role="measure" type="quantitative">
<calculation class="tableau" formula="[Sales]*0.2"/></column>
</datasource></datasources>
<worksheets><worksheet name="Revenue"/></worksheets>
<dashboards><dashboard name="Business Overview"/></dashboards></workbook>'''


def test_pre_analysis_excel_per_workbook(tmp_path):
    one = tmp_path / 'first.twb'
    two = tmp_path / 'second.twbx'
    one.write_bytes(SAMPLE)
    with zipfile.ZipFile(two, 'w') as archive:
        archive.writestr('second.twb', SAMPLE.replace(b'Revenue', b'Profitability'))
    for source, expected in [(one, 'Revenue'), (two, 'Profitability')]:
        result = analyze(source)
        counts = {r['Metric']:r['Count'] for r in result['Count Summary']}
        assert counts['Worksheets'] == 1
        assert counts['Dashboards'] == 1
        assert counts['Calculations'] == 1
        assert expected in str(result['Worksheet Details'])
        assert result['Workbook Overview'][0]['Description'] == source.name
        assert result['Executive Summary'][-1] == {'Metric':'Migration executed','Value':'NO'}
        book = load_workbook(BytesIO(to_excel(result)), read_only=True)
        assert book.sheetnames[0] == 'Workbook Overview'
        assert 'Worksheet Details' in book.sheetnames
        assert 'Dashboard Details' in book.sheetnames
        assert book['Workbook Overview']['B2'].value == source.name


def test_dashboard_has_local_browser_excel_viewer():
    source = (ROOT / 'app' / 'results_app.py').read_text(encoding='utf-8')
    assert '### Full Excel report' in source
    assert 'st.tabs(list(_report_sheets))' in source
    assert 'show_table(pd.DataFrame(_rows, columns=_headers))' in source
    assert 'Open Excel Report in Browser' in source
    assert 'pre_report=' in source
    assert 'Download this workbook\'s Excel report (.xlsx)' in source


def test_relationships_are_counted_at_datasource_level(tmp_path):
    # Reproduce a Tableau logical relationship object graph (not a flat
    # workbook-level relationship property). This checks the parser, canonical
    # model and Excel report together.
    source = tmp_path / 'relationship_fixture.twb'
    source.write_text("""<?xml version="1.0"?>
<workbook version="2024.1"><datasources><datasource name="Sales">
<object-graph><objects>
<object id="a" caption="Orders"><properties><relation name="Orders" type="table" table="[Orders]"/></properties></object>
<object id="b" caption="Customers"><properties><relation name="Customers" type="table" table="[Customers]"/></properties></object>
</objects><relationships><relationship>
<expression op="="><expression op="[Customer ID]"/><expression op="[Customer ID (Customers)]"/></expression>
<first-end-point object-id="a"/><second-end-point object-id="b"/>
</relationship></relationships></object-graph>
</datasource></datasources><worksheets><worksheet name="Revenue"/></worksheets></workbook>""", encoding='utf-8')
    from metadata_extractor import extract
    from canonical_model_builder import build_canonical_model
    parsed = extract(source)
    canonical = build_canonical_model(parsed)
    source_rels = sum(len(ds.get('relationships', []))
                      for w in parsed['workbooks'] for ds in w['data_sources'])
    canonical_rels = sum(len(ds.get('relationships', []))
                         for w in canonical['workbooks'] for ds in w['data_sources'])
    assert source_rels == canonical_rels == 1
    result = analyze(source)
    counts = {row['Metric']: row['Count'] for row in result['Count Summary']}
    assert counts['Relationships'] == counts['Relationships parsed from data sources'] == 1
    assert len(result['Relationship Analysis']) == 1
    assert result['Relationship Analysis'][0]['Parent'] == 'Sales'
    book = load_workbook(BytesIO(to_excel(result)), read_only=True)
    assert book['Count Summary']['C9'].value is not None


def test_numeric_relationships_without_explanatory_callouts(tmp_path):
    source = tmp_path / 'simple_table.twb'
    source.write_text('''<workbook version="2024.1"><datasources><datasource name="Orders">
<object-graph><objects><object id="a" caption="Orders"><properties><relation name="Orders"
 type="table" table="[Orders]"/></properties></object></objects></object-graph>
</datasource></datasources></workbook>''', encoding='utf-8')
    report = analyze(source)
    overview = next(row for row in report['Workbook Overview'] if row['Area']=='Relationships')
    assert overview['Description'] == '0'
    assert not any(row['Metric']=='Relationship model status' for row in report['Count Summary'])
    assert not any(row['Metric']=='Relationship model status' for row in report['Executive Summary'])
    book = load_workbook(BytesIO(to_excel(report)), read_only=True)
    assert any(cell.value == '0' for row in book['Workbook Overview'] for cell in row)
    ui = (ROOT / 'app' / 'results_app.py').read_text(encoding='utf-8')
    assert '**Relationship model:**' not in ui
    assert 'st.info(f"**Relationship model:' not in ui
    assert 'Open Excel Report in Browser' in ui
