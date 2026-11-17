"""Do not lose authored bar/line layers or infer missing series."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from src.visual_review_resolver import apply_inferred_visual_type, explicit_combo_binding_evidence


def binding(name, role, *, status='PLANNED', kind='FIELD'):
    return {'source_field_id': f'[{name}]', 'binding_kind': kind,
            'source_role': role, 'binding_status': status}


def visual(values=None, category=True, mark_classes=None, with_placeholder=False):
    values = values if values is not None else [binding('Sales', 'measure'), binding('Profit', 'measure')]
    ev = {
        'mark_classes': mark_classes if mark_classes is not None else ['Bar', 'Line'],
        'row_axis_components': values if not with_placeholder else [],
        'column_axis_components': [binding('Region', 'dimension')] if category else [],
        'rows': 'Measure Values' if with_placeholder else 'Sales, Profit',
        'columns': 'Region' if category else '',
    }
    if with_placeholder:
        ev['measure_names_member_bindings'] = values
    return {'target_visual_type': 'LINE_CHART', 'source_visual_evidence': ev,
            'target_context': {'fields': [binding('Region', 'dimension')] + values}}


def test_two_distinct_measure_layers_promote_to_native_combo():
    v = visual()
    assert explicit_combo_binding_evidence(v)
    assert apply_inferred_visual_type(v) == 'LINE_AND_CLUSTERED_COLUMN_CHART'
    assert v['target_visual_type'] == 'LINE_AND_CLUSTERED_COLUMN_CHART'


def test_measure_values_requires_explicit_member_bindings():
    v = visual(with_placeholder=True)
    assert apply_inferred_visual_type(v) == 'LINE_AND_CLUSTERED_COLUMN_CHART'
    v['source_visual_evidence'].pop('measure_names_member_bindings')
    assert not explicit_combo_binding_evidence(v)


def test_one_or_repeated_measure_does_not_fake_second_layer():
    for vals in ([binding('Sales', 'measure')],
                 [binding('Sales', 'measure'), binding('Sales', 'measure')]):
        v = visual(values=vals)
        assert not explicit_combo_binding_evidence(v)
        assert apply_inferred_visual_type(v) == 'LINE_CHART'


def test_missing_category_or_unresolved_measure_remains_review_gated():
    assert not explicit_combo_binding_evidence(visual(category=False))
    assert not explicit_combo_binding_evidence(visual(values=[binding('Sales', 'measure'),
                                               binding('Profit', 'measure', status='REVIEW_REQUIRED')]))


def test_unrelated_mark_layers_do_not_become_combo():
    v = visual(mark_classes=['Area', 'Line'])
    assert not explicit_combo_binding_evidence(v)
    assert apply_inferred_visual_type(v) == 'LINE_CHART'
