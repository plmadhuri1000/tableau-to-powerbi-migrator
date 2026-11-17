import unittest
from src import visual_review_resolver as resolver

class IndexRankingContextTests(unittest.TestCase):
    def test_index_in_context_requires_mark_order(self):
        visual = {'target_context': {'calculations': [{'source_calculation_id': 'idx'}]}}
        lookup = {'idx': {'source_formula': 'INDEX()', 'source_calculation_id': 'idx', 'translation_status': 'GENERATED', 'dax_expression': '1'}}
        self.assertIn('TABLEAU_INDEX_PARTITION_ADDRESS_SORT_NOT_PROVEN', resolver.check_index_ranking_context(visual, lookup))

    def test_index_used_as_filter_requires_mark_order(self):
        visual = {'source_visual_evidence': {'filters': [{'filter_key': 'Top Customers', 'binding': {'binding_kind':'CALCULATION','source_calculation_id':'idx'}}]}}
        lookup = {'idx': {'source_formula': 'INDEX()', 'source_calculation_id': 'idx'}}
        self.assertTrue(resolver.check_index_ranking_context(visual, lookup))

    def test_unrelated_visual_not_blocked(self):
        visual = {'target_context': {'calculations': [{'source_calculation_id':'sales'}]}}
        lookup = {'sales': {'source_formula': 'SUM([Sales])', 'source_calculation_id':'sales'}}
        self.assertEqual([], resolver.check_index_ranking_context(visual, lookup))

if __name__ == '__main__':
    unittest.main()
