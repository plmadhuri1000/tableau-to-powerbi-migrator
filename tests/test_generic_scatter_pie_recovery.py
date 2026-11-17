"""Regression tests for evidence-backed native visual recovery."""
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from visual_review_resolver import check_visual_shape, infer_supported_visual_type


def visual(marks, row=None, column=None, fields=None, encodings=None):
    return {
        'target_visual_type': None,
        'target_context': {'fields': fields or [], 'calculations': []},
        'source_visual_evidence': {
            'mark_classes': marks, 'row_axis': row or {}, 'column_axis': column or {},
            'rows': '[row]' if row else '', 'columns': '[col]' if column else '',
            'mark_encodings': encodings or [],
        },
    }

class EvidenceBackedRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.x = {'binding_kind': 'FIELD', 'source_role': 'measure', 'source_datatype': 'real'}
        self.y = {'binding_kind': 'CALCULATION', 'source_role': 'measure', 'source_datatype': 'real'}
        self.measures = [{'source_role': 'measure', 'source_datatype': 'real'},
                         {'source_role': 'measure', 'source_datatype': 'real'}]

    def test_two_measure_circle_becomes_scatter_and_passes_dimension_gate(self):
        v = visual(['Circle'], self.y, self.x, self.measures)
        self.assertEqual(infer_supported_visual_type(v), 'SCATTER_CHART')
        v['target_visual_type'] = 'SCATTER_CHART'
        self.assertEqual(check_visual_shape(v), [])

    def test_scatter_without_two_axes_remains_review_required(self):
        v = visual(['Circle'], self.y, {}, self.measures)
        self.assertIsNone(infer_supported_visual_type(v))
        v['target_visual_type'] = 'SCATTER_CHART'
        self.assertIn('SCATTER_TWO_QUANTITATIVE_AXES_NOT_CONFIRMED', check_visual_shape(v))

    def test_pie_with_explicit_slice_and_angle(self):
        v = visual(['Pie'], fields=[{'source_role':'dimension'}, {'source_role':'measure'}],
                   encodings=[{'channel':'COLOR'}, {'channel':'ANGLE'}])
        self.assertEqual(infer_supported_visual_type(v), 'PIE_CHART')
        v['target_visual_type'] = 'PIE_CHART'
        self.assertEqual(check_visual_shape(v), [])

    def test_pie_without_angle_or_size_is_not_guessed(self):
        v = visual(['Pie'], fields=[{'source_role':'dimension'}, {'source_role':'measure'}],
                   encodings=[{'channel':'COLOR'}])
        self.assertIsNone(infer_supported_visual_type(v))

    def test_area_marks_preserve_native_area_family(self):
        v = visual(['Area'],
                   {'binding_kind':'FIELD', 'source_role':'measure'},
                   {'binding_kind':'FIELD', 'source_role':'dimension'},
                   [{'source_role':'dimension'}, {'source_role':'measure'}])
        self.assertEqual(infer_supported_visual_type(v), 'AREA_CHART')
        v['target_visual_type'] = 'AREA_CHART'
        self.assertEqual(check_visual_shape(v), [])

    def test_circle_with_only_one_measure_is_not_scatter(self):
        v = visual(['Circle'], self.y, self.x, self.measures[:1])
        self.assertIsNone(infer_supported_visual_type(v))

if __name__ == '__main__': unittest.main()
