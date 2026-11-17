from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from powerbi_artifact_generator import _emitted_relationship_edges, _connected_visual_tables, _query_projection_tables

def state(*tables):
    return {'Values': {'projections': [{'field': {'Column': {'Expression': {'SourceRef': {'Entity': t}}, 'Property': 'Value'}}} for t in tables]}}

def test_actual_written_edges_used(tmp_path):
    p = tmp_path / 'relationships.tmdl'
    p.write_text("relationship ABC\n\tfromColumn: Orders.'Customer ID'\n\ttoColumn: Customers.'Customer ID'\n", encoding='utf8')
    assert _emitted_relationship_edges(p) == [('Orders','Customers')]

def test_disconnected_visual_detected():
    semantic={'emitted_relationship_edges':[('Orders','Customers')], 'parameters':{}}
    assert _connected_visual_tables(state('Orders','Customers'), semantic)
    assert not _connected_visual_tables(state('Orders','Location'), semantic)
    assert _query_projection_tables(state('Orders', 'Location')) == {'Orders','Location'}

def test_path_through_third_table_accepted():
    semantic={'emitted_relationship_edges':[('Orders','Customers'),('Customers','Location')], 'parameters':{}}
    assert _connected_visual_tables(state('Orders','Location'), semantic)

def test_disconnected_measure_table_does_not_need_relationship():
    mixed = {'Values': {'projections': [
        {'field': {'Measure': {'Expression': {'SourceRef': {'Entity': 'MigrationMeasures'}}, 'Property': 'Sales'}}},
        {'field': {'Column': {'Expression': {'SourceRef': {'Entity': 'Orders'}}, 'Property': 'State'}}},
    ]}}
    assert _connected_visual_tables(mixed, {'emitted_relationship_edges': [], 'parameters': {}})
