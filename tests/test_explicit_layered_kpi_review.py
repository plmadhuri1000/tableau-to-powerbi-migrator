"""Generic layered KPI card review-preview safety tests."""
import unittest
from unittest.mock import patch
from src import powerbi_artifact_generator as generator


class LayeredKpiReviewTests(unittest.TestCase):
    def setUp(self):
        self.visual = {"source_visual_evidence": {
            "compound_row_axis": True,
            "mark_classes": ["Line", "Circle"],
            "rows": "([source].[Multiple Values] + [source].[scaffold])",
        }}
        self.a = {"_kind": "field", "source_role": "measure", "binding_status": "PLANNED"}
        self.b = {"_kind": "field", "source_role": "measure", "binding_status": "PLANNED"}
        self.members = [(self.a, "sum"), (self.b, "sum")]

    def preview(self, members=None, projections=None):
        members = self.members if members is None else members
        projections = [{"queryRef": "a"}, {"queryRef": "b"}] if projections is None else projections
        with patch.object(generator, "measure_names_bindings", return_value=members), \
             patch.object(generator, "projection", side_effect=projections):
            return generator.review_explicit_layered_kpi_card(self.visual, {})

    def test_explicit_members_can_make_review_card(self):
        result = self.preview()
        self.assertEqual([p['queryRef'] for p in result['Values']['projections']], ['a', 'b'])

    def test_no_explicit_members_does_not_guess_from_tooltips(self):
        self.assertIsNone(self.preview(members=[]))

    def test_unresolved_member_blocks_entire_card(self):
        self.b['binding_status'] = 'REVIEW_REQUIRED'
        self.assertIsNone(self.preview())

    def test_missing_projection_blocks_entire_card(self):
        self.assertIsNone(self.preview(projections=[{'queryRef': 'a'}, None]))

    def test_duplicate_measure_does_not_masquerade_as_two_kpis(self):
        self.assertIsNone(self.preview(projections=[{'queryRef': 'a'}, {'queryRef': 'a'}]))

    def test_simple_line_circle_is_not_layered_kpi(self):
        self.visual['source_visual_evidence']['compound_row_axis'] = False
        self.assertIsNone(self.preview())

    def test_requires_measure_values_axis(self):
        self.visual['source_visual_evidence']['rows'] = '[source].[Metric]'
        self.assertIsNone(self.preview())

    def test_limit_card_size(self):
        self.assertIsNone(self.preview(members=self.members * 4))


if __name__ == '__main__':
    unittest.main()
