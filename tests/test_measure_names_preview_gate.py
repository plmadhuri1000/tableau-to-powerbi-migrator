"""Regression coverage: source-backed Measure Names previews must reach PBIR."""
import unittest
from unittest.mock import patch
import powerbi_artifact_generator as generator


class MeasureNamesPreviewGateTests(unittest.TestCase):
    def setUp(self):
        self.visual = {"status": "REVIEW_REQUIRED", "target_visual_type": "LINE_CHART", "source_visual_evidence": {"rows": "real", "columns": "real"}}
        self.binding = ({"field_name": "CY Sales"}, "SUM")
        self.projection = {"field": {"Measure": {"Expression": {"SourceRef": {"Entity": "MigrationMeasures"}}, "Property": "CY Sales"}}}

    def test_explicit_measure_names_allow_review_preview_without_chart_y(self):
        with patch.object(generator, 'lacks_renderable_tableau_marks', return_value=False), \
             patch.object(generator, 'query_state', return_value={'Category': {'projections': [self.projection]}}), \
             patch.object(generator, 'measure_names_bindings', return_value=[self.binding]), \
             patch.object(generator, 'projection', return_value=self.projection):
            self.assertTrue(generator.safe_review_preview(self.visual, {}))

    def test_missing_measure_projection_still_blocks_preview(self):
        with patch.object(generator, 'lacks_renderable_tableau_marks', return_value=False), \
             patch.object(generator, 'query_state', return_value={}), \
             patch.object(generator, 'measure_names_bindings', return_value=[self.binding]), \
             patch.object(generator, 'projection', return_value=None):
            self.assertFalse(generator.safe_review_preview(self.visual, {}))

    def test_index_suppression_does_not_bypass_review_gate(self):
        v = dict(self.visual, artifact_generation_status="SUPPRESSED_WITH_DEVELOPER_REVIEW")
        self.assertFalse(generator.safe_review_preview(v, {}))


if __name__ == '__main__':
    unittest.main()
