"""Generic native visual recovery must be grounded in Tableau evidence."""
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from visual_review_resolver import infer_supported_visual_type, resolve_visual


class GenericTextCardTests(unittest.TestCase):
    def make_visual(self, marks=('Text',), encodings=None, fields=None, target=None):
        return {
            'source_worksheet_name': 'Any KPI',
            'status': 'REVIEW_REQUIRED',
            'target_visual_type': target,
            'review_reasons': [],
            'target_context': {'fields': fields if fields is not None else
                               [{'source_role': 'measure', 'source_datatype': 'real'}],
                               'calculations': [], 'parameters': []},
            'source_visual_evidence': {'mark_classes': list(marks),
                'mark_encodings': encodings if encodings is not None else
                                  [{'channel': 'TEXT'}],
                'rows': '', 'columns': '', 'filters': []},
        }

    def test_text_measure_recovered_as_native_card(self):
        self.assertEqual(infer_supported_visual_type(self.make_visual()), 'MULTI_ROW_CARD')

    def test_no_text_encoding_is_not_a_card(self):
        self.assertIsNone(infer_supported_visual_type(self.make_visual(encodings=[])))

    def test_category_plus_measure_not_a_single_card(self):
        v = self.make_visual(fields=[{'source_role':'dimension'}, {'source_role':'measure'}])
        self.assertIsNone(infer_supported_visual_type(v))

    def test_multiple_measure_values_not_a_single_card(self):
        v = self.make_visual(fields=[{'source_role':'measure'}, {'source_role':'measure'}])
        self.assertIsNone(infer_supported_visual_type(v))

    def test_mixed_marks_not_silently_flattened(self):
        self.assertIsNone(infer_supported_visual_type(self.make_visual(marks=('Text','Line'))))

    def test_pbir_wire_name_is_normalized_before_review(self):
        v = self.make_visual(target='multiRowCard')
        result = resolve_visual(v, {}, {})
        self.assertEqual(v['target_visual_type'], 'MULTI_ROW_CARD')
        self.assertNotIn('TARGET_VISUAL_TYPE_NOT_SUPPORTED:multiRowCard', result['blockers'])

    def test_unknown_wire_name_remains_blocked(self):
        v = self.make_visual(target='unknownNewVisual', marks=('Shape',))
        result = resolve_visual(v, {}, {})
        self.assertIn('TARGET_VISUAL_TYPE_NOT_SUPPORTED:unknownNewVisual', result['blockers'])


if __name__ == '__main__':
    unittest.main()
