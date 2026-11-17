import unittest
from src.visual_review_resolver import calculation_explicitly_referenced


class BoundEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.calc = {'source_calculation_id': '[Calculation_42]', 'source_calculation_name': 'Sales Index'}

    def test_title_is_not_binding(self):
        visual = {'source_visual_evidence': {'title': 'Sales Index', 'description': 'Calculation_42', 'rows': '[d].[none:Category:nk]'}}
        self.assertFalse(calculation_explicitly_referenced(visual, self.calc))

    def test_explicit_mark_is_binding(self):
        visual = {'source_visual_evidence': {'mark_encodings': [{'channel':'TEXT', 'source_column':'[d].[sum:Calculation_42:qk]'}]}}
        self.assertTrue(calculation_explicitly_referenced(visual, self.calc))

    def test_similar_id_is_not_binding(self):
        visual = {'source_visual_evidence': {'rows': '[d].[sum:Calculation_420:qk]'}}
        self.assertFalse(calculation_explicitly_referenced(visual, self.calc))

if __name__ == '__main__':
    unittest.main()
