"""Offline source-evidence regression for weekly axes and generated week helper."""
from src.powerbi_artifact_generator import collect_date_part_requests, DATE_GRAIN_TOKENS
from src.visual_review_resolver import check_temporal_axis_grain


def _week_plan(token):
    field_id = '[Date Value]'
    return {'visuals': [{'source_worksheet_name':'Generic Weekly Chart',
        'source_visual_evidence': {'columns': '[source].[' + token + ':Date Value:qk]',
            'column_axis': {'aggregation_token': token,'source_datatype':'date',
                'field_name':'Date Value', 'binding_kind':'FIELD',
                'target_column':'Date Value','binding_status':'PLANNED'}},
        'target_context': {'fields': [{'source_field_id':field_id,
            'target_table':'Events','target_column':'Date Value',
            'source_datatype':'date'}]}}]}


def test_both_week_tokens_produce_same_helper():
    assert 'week' in DATE_GRAIN_TOKENS
    for token in ('wk','week'):
        req = collect_date_part_requests(_week_plan(token))
        assert len(req) == 1
        assert req[0]['helper_column'] == 'Date Value__TableauWeek'
        assert req[0]['aggregation_token'] == 'wk'


def test_pre_materialized_week_axis_remains_review_blocked():
    for token in ('wk','week'):
        v=_week_plan(token)['visuals'][0]
        assert check_temporal_axis_grain(v) == ['TABLEAU_WEEK_GRAIN_NOT_MATERIALIZED:Date Value']
