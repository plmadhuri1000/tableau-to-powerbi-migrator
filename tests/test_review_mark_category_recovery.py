from unittest.mock import patch
import powerbi_artifact_generator as generator


def test_shape_fallback_skips_unprojectable_authored_category():
    missing = {'field_name': 'Unsupported Tableau Bin'}
    valid = {'field_name': 'Sub-Category'}
    measure = {'field_name': 'Sales'}
    visual = {'source_visual_evidence': {'mark_classes': ['Shape']}}

    def shelves(_visual, shelf):
        return [(missing, None), (valid, None)] if shelf == 'columns' else []

    def marks(_visual, channels):
        return [(measure, None)] if 'SIZE' in channels else []

    def projection(binding, _agg, _semantic):
        if binding is missing:
            return None
        return {'queryRef': 'Orders.' + binding['field_name']}

    with patch.object(generator, 'shelf_bindings', side_effect=shelves), \
         patch.object(generator, 'mark_bindings', side_effect=marks), \
         patch.object(generator, 'is_measure', side_effect=lambda b,a: b is measure), \
         patch.object(generator, 'is_axis_scaffold_calculation', return_value=False), \
         patch.object(generator, 'projection', side_effect=projection):
        result = generator.review_mark_chart_fallback(visual, {})
    assert result is not None
    assert result[1]['Category']['projections'] == [{'queryRef':'Orders.Sub-Category'}]
    assert result[1]['Y']['projections'] == [{'queryRef':'Orders.Sales'}]


def test_shape_fallback_never_invents_missing_category():
    visual = {'source_visual_evidence': {'mark_classes': ['Shape']}}
    with patch.object(generator, 'shelf_bindings', return_value=[]), \
         patch.object(generator, 'mark_bindings', return_value=[]):
        assert generator.review_mark_chart_fallback(visual, {}) is None
