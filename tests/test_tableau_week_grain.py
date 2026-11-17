from src.visual_review_resolver import check_temporal_axis_grain, resolve_visual


def axis(token='wk', source='Order Date', target='Order Date'):
    return {'aggregation_token': token, 'source_datatype': 'date',
            'binding_kind': 'FIELD', 'field_name': source,
            'target_column': target, 'binding_status': 'PLANNED'}


def test_raw_date_cannot_satisfy_week_grouping():
    v = {'source_visual_evidence': {'column_axis': axis()}, 'target_visual_type': 'TABLE',
         'target_context': {'fields': [{'source_role':'dimension', 'source_datatype':'date'}]}}
    assert check_temporal_axis_grain(v) == ['TABLEAU_WEEK_GRAIN_NOT_MATERIALIZED:Order Date']
    assert 'TABLEAU_WEEK_GRAIN_NOT_MATERIALIZED:Order Date' in resolve_visual(v, {}, {})['blockers']


def test_explicit_generated_week_helper_is_not_falsely_rejected():
    assert check_temporal_axis_grain({'source_visual_evidence': {
        'row_axis': axis(target='Order Date__TableauWeek')}}) == []


def test_plain_date_pill_is_unchanged():
    assert check_temporal_axis_grain({'source_visual_evidence': {
        'row_axis': axis(token='none')}}) == []


def test_malformed_axis_is_handled():
    assert check_temporal_axis_grain({'source_visual_evidence': {
        'row_axis': 'oops', 'row_axis_components': ['bad', None]}}) == []


def test_renamed_date_is_not_week_proof():
    # A renamed physical column has not demonstrated Date.StartOfWeek semantics.
    assert check_temporal_axis_grain({'source_visual_evidence': {
        'row_axis': axis(target='Order Week Start')}}) == ['TABLEAU_WEEK_GRAIN_NOT_MATERIALIZED:Order Date']




def test_week_spelling_alias_is_blocked_for_raw_date():
    assert check_temporal_axis_grain({'source_visual_evidence': {
        'row_axis': axis(token='week')}}) == ['TABLEAU_WEEK_GRAIN_NOT_MATERIALIZED:Order Date']
