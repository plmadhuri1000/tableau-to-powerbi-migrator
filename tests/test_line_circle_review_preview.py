"""A heterogeneous line/circle sheet can show an explicitly labelled, narrow review preview."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from powerbi_artifact_generator import review_line_circle_overlay_preview, visual_json


def _binding(name, role):
    return {'source_field_id': f'[{name}]', 'source_role': role,
            'target_table': 'Sales', 'target_column': name,
            'mapping_status': 'PLANNED'}


def _visual(marks=None, rows='[src].[sum:Amount:qk]', cols='[src].[none:Region:nk]'):
    return {'target_visual_type': 'LINE_CHART', 'developer_review_required': True,
            'source_visual_evidence': {
                'mark_classes': marks or ['Line', 'Circle'],
                'rows': rows, 'columns': cols,
            },
            'target_context': {'fields': [_binding('Amount', 'measure'), _binding('Region', 'dimension')],
                               'calculations': [], 'parameters': []}}


def test_simple_line_circle_can_be_previewed_without_guessing_measures():
    visual = _visual()
    result = review_line_circle_overlay_preview(visual, {'tables': {'Sales': {}}})
    assert result is not None
    kind, state = result
    assert kind == 'lineChart'
    assert len(state['Y']['projections']) == 1
    assert len(state['Category']['projections']) == 1


def test_review_preview_must_be_visibly_marked_non_equivalent():
    visual = _visual()
    doc = visual_json(visual, {'x': 0, 'y': 0, 'z': 0, 'width': 300,
                               'height': 240, 'tabOrder': 0}, 'schema', {'tables': {'Sales': {}}})
    assert doc is not None
    assert doc['visual']['visualType'] == 'lineChart'
    assert 'PREVIEW - REVIEW REQUIRED' in str(doc)


def test_multiple_values_and_compound_axis_are_not_collapsed():
    semantic = {'tables': {'Sales': {}}}
    visual = _visual(rows='[src].[Multiple Values]')
    assert review_line_circle_overlay_preview(visual, semantic) is None
    visual = _visual()
    visual['source_visual_evidence']['compound_row_axis'] = True
    assert review_line_circle_overlay_preview(visual, semantic) is None


def test_unrelated_mark_layers_and_extra_measure_remain_unhandled():
    semantic = {'tables': {'Sales': {}}}
    assert review_line_circle_overlay_preview(_visual(['Area', 'Circle']), semantic) is None
    visual = _visual(rows='([src].[sum:Amount:qk] + [src].[sum:Profit:qk])')
    visual['target_context']['fields'].append(_binding('Profit', 'measure'))
    assert review_line_circle_overlay_preview(visual, semantic) is None


def test_not_generated_as_normal_migrated_visual():
    visual = _visual()
    visual['developer_review_required'] = False
    doc = visual_json(visual, {'x': 0, 'y': 0, 'z': 0, 'width': 300,
                               'height': 240, 'tabOrder': 0}, 'schema', {'tables': {'Sales': {}}})
    assert doc is None
