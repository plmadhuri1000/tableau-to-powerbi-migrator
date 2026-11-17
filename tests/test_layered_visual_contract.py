"""Generic safeguards for multi-layer Tableau visuals."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

from visual_review_resolver import check_layered_marks
from powerbi_artifact_generator import layered_marks_issue, visual_role_issues, query_state, visual_json, column_projection


def test_regular_line_cannot_claim_mixed_bar_line_marks():
    visual = {'source_visual_evidence': {'mark_classes': ['Bar', 'Line']},
              'target_visual_type': 'LINE_CHART'}
    assert check_layered_marks(visual) == ['MIXED_MARK_LAYERS_REQUIRE_EXPLICIT_RECONSTRUCTION']
    assert layered_marks_issue(visual, 'lineChart')
    assert visual_json(visual, {'x': 0, 'y': 0, 'width': 200, 'height': 200, 'z': 0,
                                'tabOrder': 0}, 'https://example.org/schema.json', {}) is None


def test_combo_can_represent_explicit_bar_line_layers_with_two_measures():
    visual = {'source_visual_evidence': {'mark_classes': ['Bar', 'Line']},
              'target_visual_type': 'LINE_AND_CLUSTERED_COLUMN_CHART',
              'target_context': {'fields': [
                  {'source_role': 'measure'}, {'source_role': 'measure'}]}}
    assert check_layered_marks(visual) == []
    assert layered_marks_issue(visual, 'lineClusteredColumnComboChart') is None


def test_combo_without_second_role_is_invalid():
    state = {'Category': {'projections': [column_projection('Sales', 'Year', None)]},
             'Y': {'projections': [column_projection('Sales', 'Amount', 'sum')]}}
    assert any('Y2' in issue for issue in visual_role_issues('lineClusteredColumnComboChart', state))


def test_combo_duplicate_axis_field_is_invalid():
    p = column_projection('Sales', 'Amount', 'sum')
    state = {'Category': {'projections': [column_projection('Sales', 'Year', None)]},
             'Y': {'projections': [p]}, 'Y2': {'projections': [p]}}
    assert any('duplicates' in issue for issue in visual_role_issues('lineClusteredColumnComboChart', state))


def test_other_mixed_marks_not_falsely_converted_to_combo():
    visual = {'source_visual_evidence': {'mark_classes': ['Area', 'Line']},
              'target_visual_type': 'LINE_AND_CLUSTERED_COLUMN_CHART',
              'target_context': {'fields': [
                  {'source_role': 'measure'}, {'source_role': 'measure'}]}}
    assert check_layered_marks(visual)
    assert layered_marks_issue(visual, 'lineClusteredColumnComboChart')


def test_explicit_single_mark_keeps_native_path():
    visual = {'source_visual_evidence': {'mark_classes': ['Line']},
              'target_visual_type': 'LINE_CHART'}
    assert check_layered_marks(visual) == []
    assert layered_marks_issue(visual, 'lineChart') is None


def test_combo_measure_values_uses_only_selected_measures():
    def binding(name):
        return {
            'binding_kind': 'FIELD', 'source_field_id': f'[{name}]',
            'source_role': 'measure', 'target_table': 'Data', 'target_column': name,
            'raw_expression': f'[ds].[sum:{name}:qk]',
        }
    visual = {
        'source_visual_evidence': {
            'columns': '[ds].[none:Region:nk]',
            'rows': '[ds].[none:Measure Values:qk]',
            'measure_names_member_bindings': [binding('Revenue'), binding('Profit')],
        },
        'target_context': {
            'fields': [
                {'source_field_id': '[Region]', 'source_role': 'dimension',
                 'target_table': 'Data', 'target_column': 'Region', 'mapping_status': 'PLANNED'},
                {'source_field_id': '[Unselected]', 'source_role': 'measure',
                 'target_table': 'Data', 'target_column': 'Unselected', 'mapping_status': 'PLANNED'},
            ], 'calculations': [], 'parameters': [],
        },
    }
    state = query_state(visual, 'lineClusteredColumnComboChart',
                        {'tables': {'Data': {}}, 'calc_map': {}, 'parameters': {}})
    assert state is not None
    assert [item['queryRef'] for item in state['Y']['projections']] == ['Sum(Data.Revenue)']
    assert [item['queryRef'] for item in state['Y2']['projections']] == ['Sum(Data.Profit)']
    assert visual_role_issues('lineClusteredColumnComboChart', state) == []
