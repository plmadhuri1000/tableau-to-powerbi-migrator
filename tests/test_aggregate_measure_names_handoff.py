"""Generic regression coverage for aggregate DAX to Tableau Measure Names roles."""
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from powerbi_artifact_generator import complete_explicit_measure_projections, visual_filter_config


class AggregateMeasureNamesHandoffTests(unittest.TestCase):
    def setUp(self):
        self.semantic = {
            'tables': {'Fact': {}}, 'calc_map': {},
            'aggregate_calc_map': {('[Calculated Metric]', 'sum'): {'table': 'Fact', 'name': 'Calculated Metric Total'}},
            'parameters': {},
        }
        self.member = {
            '_kind': 'calculation', 'source_calculation_id': '[Calculated Metric]',
            'source_role': 'measure', 'binding_status': 'REVIEW_REQUIRED',
        }

    def test_promotes_materialized_aggregate_not_stale_row_level_status(self):
        result = complete_explicit_measure_projections([(self.member, 'sum')], self.semantic)
        self.assertEqual(result[0]['field']['Measure']['Property'], 'Calculated Metric Total')

    def test_does_not_promote_different_aggregate(self):
        self.assertIsNone(complete_explicit_measure_projections([(self.member, 'avg')], self.semantic))

    def test_does_not_promote_unmapped_source(self):
        member = {**self.member, 'source_calculation_id': '[Different Metric]'}
        self.assertIsNone(complete_explicit_measure_projections([(member, 'sum')], self.semantic))

    def test_does_not_promote_non_calculation(self):
        member = {**self.member, '_kind': 'field'}
        self.assertIsNone(complete_explicit_measure_projections([(member, 'sum')], self.semantic))

    def test_does_not_drop_partial_selected_series(self):
        second = {**self.member, 'source_calculation_id': '[Missing]'}
        self.assertIsNone(complete_explicit_measure_projections([(self.member, 'sum'), (second, 'sum')], self.semantic))

    def test_measure_names_selection_not_a_power_bi_row_filter(self):
        visual = {'source_visual_evidence': {'filters': [{
            'filter_class': 'categorical', 'binding': {'special_field': 'Measure Names'},
            'members': ['[ds].[sum:Calculated Metric:qk]'],
            'member_bindings': [{
                'raw_expression': '[ds].[sum:Calculated Metric:qk]',
                'binding_kind': 'CALCULATION',
                'source_calculation_id': '[Calculated Metric]',
                'binding_status': 'REVIEW_REQUIRED', 'source_role': 'measure',
            }],
        }]}}
        # Exact mapping depends on normalized source identifiers. The filter
        # must never be rewritten as a physical data filter.
        result = visual_filter_config(visual, self.semantic)
        self.assertTrue(result is None or result.get('filters') == [])

if __name__ == '__main__': unittest.main()
