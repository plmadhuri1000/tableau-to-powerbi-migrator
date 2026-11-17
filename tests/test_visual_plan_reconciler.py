import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import visual_plan_reconciler as vpr

MARKER = "AI_UNSUPPORTED_REQUIRES_DETERMINISTIC_CONFIRMATION"


class ReconcileVisualTests(unittest.TestCase):
    def test_both_unsupported_without_axis_reason_becomes_review_with_marker(self):
        visual = {"status": "UNSUPPORTED", "ai_status": "UNSUPPORTED", "review_reasons": []}
        self.assertTrue(vpr.reconcile_visual(visual))
        self.assertEqual(visual["status"], "REVIEW_REQUIRED")
        self.assertIn(MARKER, visual["review_reasons"])

    def test_deterministic_axis_unsupported_stays_unsupported(self):
        visual = {"status": "UNSUPPORTED", "ai_status": "UNSUPPORTED",
                  "review_reasons": ["AXIS_CALCULATION_UNSUPPORTED"]}
        self.assertFalse(vpr.reconcile_visual(visual))
        self.assertEqual(visual["status"], "UNSUPPORTED")

    def test_only_one_side_unsupported_is_left_alone(self):
        visual = {"status": "UNSUPPORTED", "ai_status": "PLANNED", "review_reasons": []}
        self.assertFalse(vpr.reconcile_visual(visual))
        self.assertEqual(visual["status"], "UNSUPPORTED")

    def test_marker_is_not_added_twice(self):
        visual = {"status": "UNSUPPORTED", "ai_status": "UNSUPPORTED", "review_reasons": [MARKER]}
        vpr.reconcile_visual(visual)
        self.assertEqual(visual["review_reasons"].count(MARKER), 1)

    def test_deterministic_unsupported_reason_cannot_be_downgraded(self):
        visual = {"status": "UNSUPPORTED", "ai_status": "UNSUPPORTED",
                  "review_reasons": ["TARGET_VISUAL_TYPE_NOT_SUPPORTED"]}
        self.assertFalse(vpr.reconcile_visual(visual))
        self.assertEqual(visual["status"], "UNSUPPORTED")

    def test_unknown_blocking_reason_must_remain_unsupported(self):
        visual = {"status": "UNSUPPORTED", "ai_status": "UNSUPPORTED",
                  "review_reasons": ["UNKNOWN_SOURCE_MARK_TYPE"]}
        self.assertFalse(vpr.reconcile_visual(visual))
        self.assertEqual(visual["status"], "UNSUPPORTED")


if __name__ == "__main__":
    unittest.main()
