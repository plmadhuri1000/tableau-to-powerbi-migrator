import unittest
from src.visual_review_resolver import infer_supported_visual_type, apply_inferred_visual_type

class CardNormalizationTests(unittest.TestCase):
    def test_explicit_single_measure_card(self):
        v = {'target_visual_type': 'CARD', 'target_context': {'fields': [], 'calculations': [
            {'source_role': 'measure', 'source_datatype': 'real'}]}}
        self.assertEqual(apply_inferred_visual_type(v), 'MULTI_ROW_CARD')
        self.assertEqual(v['target_visual_type'], 'MULTI_ROW_CARD')

    def test_text_legend_is_not_converted_into_empty_card(self):
        v = {'target_visual_type': 'CARD', 'target_context': {'fields': [], 'calculations': []}}
        self.assertIsNone(infer_supported_visual_type(v))

    def test_dimension_and_measure_not_forced_into_card(self):
        v = {'target_visual_type': 'CARD', 'target_context': {
            'fields': [{'source_role': 'dimension', 'source_datatype': 'string'}],
            'calculations': [{'source_role': 'measure', 'source_datatype': 'real'}]}}
        self.assertIsNone(infer_supported_visual_type(v))

if __name__ == '__main__':
    unittest.main()
