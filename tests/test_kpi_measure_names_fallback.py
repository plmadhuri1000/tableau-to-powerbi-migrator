"""Regression: explicit Tableau Measure Names survive an unrenderable axis."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import powerbi_artifact_generator as generator


class KpiMeasureNamesFallbackTests(unittest.TestCase):
    def test_review_line_without_axis_uses_explicit_measure_members(self):
        visual = {
            'target_visual_type': 'LINE_CHART',
            'source_worksheet_name': 'Customer KPI',
            'developer_review_required': True,
            'source_visual_evidence': {},
        }
        position = {'x': 0, 'y': 0, 'z': 1, 'height': 120, 'width': 240, 'tabOrder': 0}
        binding = {'source_calculation_id': '[Customers]', 'target_reference': '[Customers]'}
        projected = {'queryRef': 'Measures.Customers'}
        with (
            patch.object(generator, 'query_state', return_value=None),
            patch.object(generator, 'measure_names_bindings', return_value=[(binding, None)]),
            patch.object(generator, 'projection', return_value=projected),
            patch.object(generator, 'review_mark_chart_fallback', return_value=None),
            patch.object(generator, 'visual_filter_config', return_value={}),
        ):
            document = generator.visual_json(visual, position, 'test-schema', {})
        self.assertIsNotNone(document)
        self.assertEqual(document['visual']['visualType'], 'multiRowCard')
        self.assertEqual(document['visual']['query']['queryState']['Values']['projections'], [projected])

    def test_unresolved_members_do_not_create_fake_kpi(self):
        visual = {
            'target_visual_type': 'LINE_CHART',
            'source_worksheet_name': 'Customer KPI',
            'developer_review_required': True,
            'source_visual_evidence': {},
        }
        position = {'x': 0, 'y': 0, 'z': 1, 'height': 120, 'width': 240, 'tabOrder': 0}
        with (
            patch.object(generator, 'query_state', return_value=None),
            patch.object(generator, 'measure_names_bindings', return_value=[({'source_calculation_id': '[Missing]'}, None)]),
            patch.object(generator, 'projection', return_value=None),
            patch.object(generator, 'review_mark_chart_fallback', return_value=None),
            patch.object(generator, 'review_table_fallback_state', return_value=None),
            patch.object(generator, 'visual_filter_config', return_value={}),
        ):
            document = generator.visual_json(visual, position, 'test-schema', {})
        self.assertIsNone(document)

class LayoutBoundsTests(unittest.TestCase):
    def test_minimum_visual_size_does_not_overflow_page(self):
        position = generator.placement_position(
            {'x': 990, 'y': 780, 'width': 1, 'height': 1},
            width=1000, height=800, z=1,
            source_width=1000, source_height=800,
        )
        self.assertGreaterEqual(position['width'], 80)
        self.assertGreaterEqual(position['height'], 44)
        self.assertLessEqual(position['x'] + position['width'], 1000)
        self.assertLessEqual(position['y'] + position['height'], 800)
