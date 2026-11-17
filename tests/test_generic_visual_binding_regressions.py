"""Workbook-independent regressions for emitted visual field semantics."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

from powerbi_artifact_generator import (
    _connected_visual_tables,
    _query_projection_tables,
    query_state,
)


def aggregated(table, column):
    return {
        'field': {'Aggregation': {'Expression': {'Column': {
            'Expression': {'SourceRef': {'Entity': table}},
            'Property': column,
        }}, 'Function': 0}},
        'queryRef': f'Sum({table}.{column})',
        'nativeQueryRef': f'Sum of {column}',
    }


def test_aggregated_column_tables_are_included_in_relationship_audit():
    state = {'Y': {'projections': [aggregated('Orders', 'Amount')]},
             'Category': {'projections': [aggregated('Locations', 'Metric')]}}
    assert _query_projection_tables(state) == {'Orders', 'Locations'}
    assert not _connected_visual_tables(state, {
        'emitted_relationship_edges': [], 'parameters': {},
    })


def test_aggregate_through_emitted_relationship_is_allowed():
    state = {'Y': {'projections': [aggregated('Orders', 'Amount')]},
             'X': {'projections': [aggregated('Locations', 'Metric')]}}
    assert _connected_visual_tables(state, {
        'emitted_relationship_edges': [('Orders', 'Locations')], 'parameters': {},
    })


def test_explicit_measure_values_selection_keeps_multiple_measures():
    def member(field):
        return {
            'binding_kind': 'FIELD', 'source_field_id': f'[{field}]',
            'target_table': 'Facts', 'target_column': field,
            'source_role': 'measure', 'raw_expression': f'[ds].[sum:{field}:qk]',
        }
    visual = {
        'source_visual_evidence': {
            'columns': '[ds].[none:Region:nk]',
            'rows': '[ds].[none:Measure Values:qk]',
            'measure_names_member_bindings': [member('Revenue'), member('Margin')],
        },
        'target_context': {'fields': [
            {'source_field_id': '[Region]', 'mapping_status': 'PLANNED',
             'target_table': 'Facts', 'target_column': 'Region', 'source_role': 'dimension'},
            {'source_field_id': '[Revenue]', 'mapping_status': 'PLANNED',
             'target_table': 'Facts', 'target_column': 'Revenue', 'source_role': 'measure'},
        ], 'calculations': [], 'parameters': []},
    }
    state = query_state(visual, 'clusteredColumnChart', {'tables': {'Facts': {}}, 'calc_map': {}, 'parameters': {}})
    assert [p['queryRef'] for p in state['Y']['projections']] == [
        'Sum(Facts.Revenue)', 'Sum(Facts.Margin)',
    ]


def test_unselected_context_measures_are_not_added_to_measure_values_chart():
    visual = {
        'source_visual_evidence': {
            'columns': '[ds].[none:Region:nk]', 'rows': '[ds].[none:Measure Values:qk]',
            'measure_names_member_bindings': [{
                'binding_kind': 'FIELD', 'source_field_id': '[Revenue]',
                'target_table': 'Facts', 'target_column': 'Revenue',
                'source_role': 'measure', 'raw_expression': '[ds].[sum:Revenue:qk]',
            }],
        },
        'target_context': {'fields': [
            {'source_field_id': '[Region]', 'mapping_status': 'PLANNED',
             'target_table': 'Facts', 'target_column': 'Region', 'source_role': 'dimension'},
            {'source_field_id': '[Unselected]', 'mapping_status': 'PLANNED',
             'target_table': 'Facts', 'target_column': 'Unselected', 'source_role': 'measure'},
        ], 'calculations': [], 'parameters': []},
    }
    state = query_state(visual, 'clusteredBarChart', {'tables': {'Facts': {}}, 'calc_map': {}, 'parameters': {}})
    assert [p['queryRef'] for p in state['Y']['projections']] == ['Sum(Facts.Revenue)']


def test_marks_explicit_binding_recovers_without_ai_context():
    visual = {'source_visual_evidence': {
        'columns': '[ds].[none:Region:nk]', 'rows': None,
        'column_axis': {'binding_kind': 'FIELD', 'source_field_id': '[Region]',
                        'target_table': 'Facts', 'target_column': 'Region', 'source_role': 'dimension'},
        'mark_encodings': [{'channel': 'SIZE', 'source_column': '[ds].[avg:Revenue:qk]',
                            'binding': {'binding_kind': 'FIELD', 'source_field_id': '[Revenue]',
                                        'target_table': 'Facts', 'target_column': 'Revenue',
                                        'source_role': 'measure'}}],
    }, 'target_context': {'fields': [], 'calculations': [], 'parameters': []}}
    state = query_state(visual, 'clusteredBarChart', {'tables': {'Facts': {}}, 'calc_map': {}, 'parameters': {}})
    assert [p['queryRef'] for p in state['Y']['projections']] == ['Average(Facts.Revenue)']
