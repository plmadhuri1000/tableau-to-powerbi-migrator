import unittest
from src import visual_review_resolver as vr
from src import powerbi_artifact_generator as gen


class GenericRankingAndSortTests(unittest.TestCase):
    def test_indirect_index_in_calculation_dependency(self):
        visual = {'target_context': {'calculations': [{'source_calculation_id': 'parent'}]}}
        lookup = {
            'parent': {'source_calculation_id': 'parent', 'source_formula': 'IF [rank] <= 5 THEN [Sales] END', 'dependencies': [{'source_calculation_id': 'index'}]},
            'index': {'source_calculation_id': 'index', 'source_formula': 'INDEX()'},
        }
        self.assertTrue(vr.check_index_ranking_context(visual, lookup))

    def test_index_dependency_cycle_terminates(self):
        visual = {'target_context': {'calculations': [{'source_calculation_id': 'a'}]}}
        lookup = {
            'a': {'source_calculation_id': 'a', 'dependencies': [{'source_calculation_id': 'b'}]},
            'b': {'source_calculation_id': 'b', 'dependencies': [{'source_calculation_id': 'a'}]},
        }
        self.assertEqual(vr.check_index_ranking_context(visual, lookup), [])

    def test_index_in_axis_binding(self):
        visual = {'source_visual_evidence': {'row_axis': {'binding_kind': 'CALCULATION', 'source_calculation_id': 'index'}}}
        self.assertTrue(vr.check_index_ranking_context(visual, {'index': {'source_formula': 'INDEX()'}}))

    def test_unrelated_index_not_a_dependency(self):
        visual = {'target_context': {'calculations': [{'source_calculation_id': 'sales'}]}}
        lookup = {'sales': {'source_formula': 'SUM([Sales])'}, 'unused': {'source_formula': 'INDEX()'}}
        self.assertEqual(vr.check_index_ranking_context(visual, lookup), [])

    @staticmethod
    def _sort(direction, column='Sales'):
        return {'direction': direction, 'using_binding': {'binding_kind': 'FIELD', 'source_role': 'measure', 'source_field_id': '[Sales]', 'target_table': 'T', 'target_column': column, 'aggregation_token': 'sum'}}

    def test_conflicting_sorts_are_not_guessed(self):
        visual = {'source_visual_evidence': {'computed_sorts': [self._sort('ASC'), self._sort('DESC')]}}
        self.assertIsNone(gen.visual_sort_definition(visual, {'tables': {'T': {}}, 'date_part_map': {}, 'calc_map': {}}))

    def test_unresolvable_second_sort_is_not_ignored(self):
        visual = {'source_visual_evidence': {'computed_sorts': [self._sort('ASC'), {'direction': 'DESC', 'using_binding': {}}]}}
        self.assertIsNone(gen.visual_sort_definition(visual, {'tables': {'T': {}}, 'date_part_map': {}, 'calc_map': {}}))

    def test_duplicate_identical_sort_is_safe(self):
        visual = {'source_visual_evidence': {'computed_sorts': [self._sort('DESC'), self._sort('DESC')]}}
        result = gen.visual_sort_definition(visual, {'tables': {'T': {}}, 'date_part_map': {}, 'calc_map': {}})
        self.assertEqual(result['sort'][0]['direction'], 'Descending')


if __name__ == '__main__':
    unittest.main()
