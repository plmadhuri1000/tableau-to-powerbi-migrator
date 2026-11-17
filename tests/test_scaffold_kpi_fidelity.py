"""Prevent Tableau layout coordinates becoming fabricated Power BI trend axes."""
from src import powerbi_artifact_generator as gen

POSITION = {'x': 0, 'y': 0, 'z': 0, 'width': 300, 'height': 180, 'tabOrder': 0}


def _fixture(monkeypatch, measures):
    scaffold = {'_kind': 'calculation', 'source_formula': 'MIN(1)', 'source_role': 'measure'}
    business = [({'_kind': 'calculation', 'source_formula': 'SUM([Sales])', 'source_role': 'measure', 'target_name': n}, None) for n in measures]
    monkeypatch.setattr(gen, 'query_state', lambda *args: {'Category': {'projections': [{'queryRef': 'fake.axis'}]}, 'Y': {'projections': [{'queryRef': 'fake.y'}]}})
    monkeypatch.setattr(gen, 'visual_filter_config', lambda *args: {})
    monkeypatch.setattr(gen, 'review_mark_chart_fallback', lambda *args: None)
    monkeypatch.setattr(gen, 'shelf_bindings', lambda v, shelf: [(scaffold, None)] if shelf == 'columns' else [])
    monkeypatch.setattr(gen, 'mark_bindings', lambda v, channels: business if 'TEXT' in channels else [])
    monkeypatch.setattr(gen, 'projection', lambda b, a, semantic: {'queryRef': b.get('target_name')} if b is not scaffold else {'queryRef':'axis'})
    monkeypatch.setattr(gen, 'review_table_fallback_state', lambda *args: {'Values': {'projections': [{'queryRef':'fallback.column'}]}})
    monkeypatch.setattr(gen, 'measure_names_bindings', lambda *args: [])
    monkeypatch.setattr(gen, 'visual_title', lambda *args: 'Test KPI')
    visual={'target_visual_type':'LINE_CHART', 'developer_review_required':True, 'source_worksheet_name':'Test KPI'}
    return gen.visual_json(visual, POSITION, 'visual.json', {'tables':{},'calc_map':{}})


def test_single_explicit_kpi_measure_becomes_card(monkeypatch):
    doc = _fixture(monkeypatch, ['Sales'])
    assert doc['visual']['visualType'] == 'multiRowCard'
    assert doc['visual']['query']['queryState']['Values']['projections'][0]['queryRef'] == 'Sales'


def test_ambiguous_multiple_marks_do_not_become_false_line(monkeypatch):
    doc = _fixture(monkeypatch, ['Sales', 'Profit'])
    assert doc['visual']['visualType'] == 'tableEx'


def test_relationship_profile_reports_duplicates_and_blanks(tmp_path):
    f = tmp_path/'dimension.csv'
    f.write_text('id,name\n1,one\n1,duplicate\n2,two\n,blank\n', encoding='utf8')
    profile = gen._relationship_key_profile(f, 'id')
    assert profile['duplicate_nonblank_keys']==1
    assert profile['duplicate_nonblank_rows']==1
    assert profile['blank_rows']==1
    assert profile['distinct_nonblank']==2
