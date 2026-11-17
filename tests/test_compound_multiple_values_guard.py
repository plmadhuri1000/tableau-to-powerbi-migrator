from src.powerbi_artifact_generator import unresolved_compound_axis


def axis(raw, compound=True):
    return {'source_visual_evidence': {'rows': raw, 'compound_row_axis': compound,
      'row_axis': {'raw_expression':raw,'binding_status':'UNRESOLVED'},
      'row_axis_components': [{'raw_expression':'a'}, {'raw_expression':'b'}]}}


def test_synthetic_multiple_values_axis_requires_review():
    assert unresolved_compound_axis(axis('([datasource].[Multiple Values] + [datasource].[calc])'))


def test_compound_category_is_not_misclassified_as_kpi_axis():
    assert not unresolved_compound_axis(axis('([datasource].[Sub-Category] / [datasource].[Group])'))


def test_resolved_axis_is_not_review_gated():
    item = axis('([datasource].[Multiple Values] + [datasource].[calc])')
    item['source_visual_evidence']['row_axis']['binding_status'] = 'RESOLVED'
    assert not unresolved_compound_axis(item)
