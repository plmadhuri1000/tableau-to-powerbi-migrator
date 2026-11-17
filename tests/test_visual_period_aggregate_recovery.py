import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from visual_aggregate_recovery import materialize_visual_period_aggregates


def child(source_id='[Period_Row]', formula='IF YEAR([Date]) = [Parameters].[Year]-1 THEN [Amount] END'):
    return dict(source_calculation_id=source_id, source_formula=formula,
                translation_status='REVIEW_REQUIRED', referenced_fields=[
                    dict(source_field_id='[Date]', source_field_name='Date', target_table='Facts',
                         target_column='Date', target_reference="'Facts'[Date]", mapping_status='PLANNED'),
                    dict(source_field_id='[Amount]', source_field_name='Amount', target_table='Facts',
                         target_column='Amount', target_reference="'Facts'[Amount]", mapping_status='PLANNED')],
                referenced_parameters=[dict(source_parameter_id='[Year]',target_binding_status='PLANNED',
                                            target_strategy='POWER_BI_NUMERIC_PARAMETER',
                                            target_reference="'Years'[Value]", default_value=2023)])


def visual(source_id='[Period_Row]', agg='sum'):
    return {'source_visual_evidence': {'filters': [dict(binding={'special_field':'Measure Names'},
                    member_bindings=[dict(binding_kind='CALCULATION', source_field_id=source_id,
                                          aggregation_token=agg)])]}}


class VisualPeriodAggregateRecoveryTests(unittest.TestCase):
    def test_selected_period_sum_materialized(self):
        result = materialize_visual_period_aggregates([child()], [visual()], [])
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]['source_formula'], '{SUM([Period_Row])}')
        self.assertIn("SUM('Facts'[Amount])", result[0]['dax_expression'])
        self.assertEqual(result[0]['planned_target_object_type'], 'MEASURE')

    def test_retained_measure_names_after_runtime_filter_stripping(self):
        item = {'source_visual_evidence': {'measure_names_member_bindings': [
            dict(binding_kind='CALCULATION', source_field_id='[Period_Row]',
                 aggregation_token='sum')]}}
        result = materialize_visual_period_aggregates([child()], [item], [])
        self.assertEqual(len(result), 1)

    def test_retained_selection_deduplicated_with_filter(self):
        item = visual()
        item['source_visual_evidence']['measure_names_member_bindings'] = [
            dict(binding_kind='CALCULATION', source_field_id='[Period_Row]',
                 aggregation_token='sum')]
        result = materialize_visual_period_aggregates([child()], [item], [])
        self.assertEqual(len(result), 1)

    def test_explicit_text_mark_period_sum(self):
        item = {'source_visual_evidence': {'mark_encodings': [
            {'channel': 'TEXT', 'source_column': '[orders].[sum:Period_Row:qk]'}]}}
        source = child()
        source['source_data_source_id'] = 'orders'
        self.assertEqual(len(materialize_visual_period_aggregates([source], [item], [])), 1)

    def test_explicit_angle_mark_period_countd(self):
        item = {'source_visual_evidence': {'mark_encodings': [
            {'channel': 'ANGLE', 'source_column': '[orders].[ctd:Period_Row:qk]'}]}}
        source = child()
        source['source_data_source_id'] = 'orders'
        result = materialize_visual_period_aggregates([source], [item], [])
        self.assertEqual(len(result), 1)
        self.assertTrue(any(token in result[0]['dax_expression'] for token in ('COUNTROWS', 'DISTINCTCOUNT')))

    def test_tooltip_and_lod_do_not_trigger_aggregate(self):
        source = child()
        source['source_data_source_id'] = 'orders'
        item = {'source_visual_evidence': {'mark_encodings': [
            {'channel': channel, 'source_column': '[orders].[sum:Period_Row:qk]'}
            for channel in ('TOOLTIP', 'LOD')]}}
        self.assertEqual(materialize_visual_period_aggregates([source], [item], []), [])

    def test_mark_aggregate_rejects_other_datasource_and_unsupported_usage(self):
        source = child()
        source['source_data_source_id'] = 'sales'
        item = {'source_visual_evidence': {'mark_encodings': [
            {'channel': 'TEXT', 'source_column': '[orders].[sum:Period_Row:qk]'},
            {'channel': 'LABEL', 'source_column': '[sales].[median:Period_Row:qk]'}]}}
        self.assertEqual(materialize_visual_period_aggregates([source], [item], []), [])

    def test_quantitative_color_mark_period_sum(self):
        source = child()
        source['source_data_source_id'] = 'orders'
        item = {'source_visual_evidence': {'mark_encodings': [
            {'channel': 'COLOR', 'source_column': '[orders].[sum:Period_Row:qk]'}]}}
        result = materialize_visual_period_aggregates([source], [item], [])
        self.assertEqual(len(result), 1)
        self.assertIn("SUM('Facts'[Amount])", result[0]['dax_expression'])

    def test_discrete_color_not_promoted_to_aggregate(self):
        source = child()
        source['source_data_source_id'] = 'orders'
        item = {'source_visual_evidence': {'mark_encodings': [
            {'channel': 'COLOR', 'source_column': '[orders].[sum:Period_Row:nk]'}]}}
        self.assertEqual(materialize_visual_period_aggregates([source], [item], []), [])

    def test_colliding_ids_across_datasources_not_guessed(self):
        first = child(); first['source_data_source_id'] = 'orders'
        second = child(); second['source_data_source_id'] = 'returns'
        item = {'source_visual_evidence': {'mark_encodings': [
            {'channel': 'COLOR', 'source_column': '[orders].[sum:Period_Row:qk]'}]}}
        self.assertEqual(materialize_visual_period_aggregates([first, second], [item], []), [])

    def test_shelf_binding_source_mismatch_not_promoted(self):
        source = child(); source['source_data_source_id'] = 'orders'
        item = {'source_visual_evidence': {'row_axis_components': [
            {'binding_kind': 'CALCULATION', 'source_field_id': '[Period_Row]',
             'aggregation_token': 'sum', 'source_id': 'returns'}]}}
        self.assertEqual(materialize_visual_period_aggregates([source], [item], []), [])

    def test_not_selected_not_materialized(self):
        self.assertEqual(materialize_visual_period_aggregates([child()], [], []), [])

    def test_existing_aggregate_is_not_duplicated(self):
        existing = [dict(source_formula='{SUM([Period_Row])}', target_name='Existing')]
        self.assertEqual(materialize_visual_period_aggregates([child()], [visual()], existing), [])

    def test_bad_formula_not_guessed(self):
        self.assertEqual(materialize_visual_period_aggregates([child(formula='RUNNING_SUM([Amount])')], [visual()], []), [])

    def test_incomplete_bindings_not_guessed(self):
        bad = child(); bad['referenced_fields'] = bad['referenced_fields'][:1]
        self.assertEqual(materialize_visual_period_aggregates([bad], [visual()], []), [])

    def test_duplicate_usage_only_one_measure(self):
        self.assertEqual(len(materialize_visual_period_aggregates([child()], [visual(), visual()], [])), 1)

    def test_unsupported_aggregate_not_materialized(self):
        self.assertEqual(materialize_visual_period_aggregates([child()], [visual(agg='median')], []), [])

    def test_field_binding_not_treated_as_calculation(self):
        v=visual();v['source_visual_evidence']['filters'][0]['member_bindings'][0]['binding_kind']='FIELD'
        self.assertEqual(materialize_visual_period_aggregates([child()], [v], []), [])

if __name__=='__main__':unittest.main()
