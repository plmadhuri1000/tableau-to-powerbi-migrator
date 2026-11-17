"""Explicit Tableau measure selections must survive as complete review projections."""
import unittest
from unittest.mock import patch
from src import powerbi_artifact_generator as g


class CompleteMeasureSelectionTests(unittest.TestCase):
    def setUp(self):
        self.a = {'source_role': 'measure', '_kind': 'field', 'binding_status': 'PLANNED'}
        self.b = {'source_role': 'measure', '_kind': 'field', 'binding_status': 'PLANNED'}
        self.members = [(self.a, 'sum'), (self.b, 'sum')]

    def test_both_explicit_measures_are_preserved(self):
        with patch.object(g, 'projection', side_effect=[{'queryRef': 'Table.A'}, {'queryRef': 'Table.B'}]):
            result = g.complete_explicit_measure_projections(self.members, {})
        self.assertEqual([p['queryRef'] for p in result], ['Table.A', 'Table.B'])

    def test_missing_second_measure_rejects_entire_selection(self):
        with patch.object(g, 'projection', side_effect=[{'queryRef': 'Table.A'}, None]):
            self.assertIsNone(g.complete_explicit_measure_projections(self.members, {}))

    def test_duplicate_target_rejects_entire_selection(self):
        with patch.object(g, 'projection', return_value={'queryRef': 'Table.A'}):
            self.assertIsNone(g.complete_explicit_measure_projections(self.members, {}))

    def test_unresolved_binding_is_not_ignored(self):
        self.b['binding_status'] = 'REVIEW_REQUIRED'
        with patch.object(g, 'projection', return_value={'queryRef': 'Table.A'}):
            self.assertIsNone(g.complete_explicit_measure_projections(self.members, {}))

    def test_non_measure_binding_is_not_substituted(self):
        self.b['source_role'] = 'dimension'
        with patch.object(g, 'projection', return_value={'queryRef': 'Table.A'}):
            self.assertIsNone(g.complete_explicit_measure_projections(self.members, {}))

    def test_query_state_rejects_partially_resolved_measure_names(self):
        visual = {'target_visual_type': 'MULTI_ROW_CARD'}
        with (patch.object(g, 'measure_names_bindings', return_value=self.members),
              patch.object(g, 'projection', side_effect=[{'queryRef': 'Table.A'}, None])):
            self.assertIsNone(g.query_state(visual, 'multiRowCard', {}))

    def test_review_preview_rejects_partial_measure_names(self):
        visual = {'status': 'REVIEW_REQUIRED', 'target_visual_type': 'MULTI_ROW_CARD'}
        with (patch.object(g, 'measure_names_bindings', return_value=self.members),
              patch.object(g, 'projection', side_effect=[{'queryRef': 'Table.A'}, None])):
            self.assertFalse(g.safe_review_preview(visual, {}))

    def test_explicit_table_preview_rejects_partial_measure_names(self):
        visual = {'source_visual_evidence': {}}
        with (patch.object(g, 'measure_names_bindings', return_value=self.members),
              patch.object(g, 'projection', side_effect=[{'queryRef': 'Table.A'}, None])):
            self.assertIsNone(g.explicit_review_table_state(visual, {}))


if __name__ == '__main__':
    unittest.main()

class LayeredKpiRenderingTests(unittest.TestCase):
    def test_preclassified_kpi_preview_renders_as_card_not_table(self):
        visual = {
            'target_visual_type': 'MULTI_ROW_CARD',
            'status': 'PLANNED',
            'developer_review_required': True,
            '_partial_review_preview': True,
            '_kpi_review_preview': True,
            'source_visual_evidence': {'rows': 'Multiple Values', 'mark_classes': ['Line', 'Circle']},
        }
        pos = {'x': 0, 'y': 0, 'z': 0, 'height': 120, 'width': 240, 'tabOrder': 0}
        state = {'Values': {'projections': [{'queryRef': 'Measures.A'}]}}
        with (patch.object(g, 'query_state', return_value=state),
              patch.object(g, 'visual_filter_config', return_value={}),
              patch.object(g, 'review_mark_chart_fallback', return_value=None)):
            result = g.visual_json(visual, pos, 'test-schema', {})
        self.assertIsNotNone(result)
        self.assertEqual(result['visual']['visualType'], 'multiRowCard')
