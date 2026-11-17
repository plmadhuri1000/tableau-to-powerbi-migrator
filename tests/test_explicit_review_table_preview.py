import unittest
from unittest.mock import patch
import powerbi_artifact_generator as generator


class ExplicitReviewTablePreviewTest(unittest.TestCase):
    def test_uses_only_authored_shelves(self):
        visual = {"status": "REVIEW_REQUIRED", "target_visual_type": "TABLE",
                  "source_visual_evidence": {"rows": "source"}}
        bound = {"field_name": "Customer", "binding_kind": "FIELD"}
        projection = {"queryRef": "Customers.Customer"}
        with patch.object(generator, "shelf_bindings", side_effect=lambda v, shelf: [(bound, None)] if shelf == 'rows' else []), \
             patch.object(generator, "mark_bindings", return_value=[]), \
             patch.object(generator, "measure_names_bindings", return_value=[]), \
             patch.object(generator, "is_axis_scaffold_calculation", return_value=False), \
             patch.object(generator, "projection", return_value=projection):
            self.assertEqual(generator.explicit_review_table_state(visual, {}), {"Values": {"projections": [projection]}})

    def test_no_contextual_fallback(self):
        visual = {"status": "REVIEW_REQUIRED", "source_visual_evidence": {"rows": ""}}
        with patch.object(generator, "shelf_bindings", return_value=[]), \
             patch.object(generator, "mark_bindings", return_value=[]), \
             patch.object(generator, "measure_names_bindings", return_value=[]):
            self.assertIsNone(generator.explicit_review_table_state(visual, {}))

    def test_index_ranking_still_blocked(self):
        visual = {"status": "REVIEW_REQUIRED", "target_visual_type": "TABLE",
                  "source_visual_evidence": {"rows": "Customer"},
                  "review_reasons": ["TABLEAU_INDEX_PARTITION_ADDRESS_SORT_NOT_PROVEN"]}
        with patch.object(generator, "lacks_renderable_tableau_marks", return_value=False), \
             patch.object(generator, "explicit_review_table_state", return_value={"Values": {"projections": [{}]}}):
            self.assertFalse(generator.safe_review_preview(visual, {}))


if __name__ == "__main__":
    unittest.main()
