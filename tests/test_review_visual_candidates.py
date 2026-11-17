import unittest

import results_viewer_data as rv


def _overview():
    return {
        "suggestions": [{"calculation": "Min/Max Sales "}, {"calculation": "CY Orders"}],
        "calculations": [
            {"name": "Min/Max Sales", "status": "Not converted", "used_on": ["Trend"]},
            {"name": "PY Profit", "status": "Converted - trusted", "used_on": ["Trend"]},
            {"name": "INDEX()", "status": "Not converted", "used_on": ["Top"]},
            {"name": "CY Orders", "status": "Not converted", "used_on": ["KPI"]},
        ],
        "worksheets": [
            {"name": "Trend", "produced": "Suppressed"},
            {"name": "Top", "produced": "Suppressed"},
            {"name": "KPI", "produced": "Suppressed"},
            {"name": "Shown", "produced": "Generated"},
        ],
    }


class ReviewCandidateTests(unittest.TestCase):
    def test_worksheet_ready_only_when_every_blocker_has_a_suggestion(self):
        result = {c["worksheet"]: c for c in rv.review_visual_candidates(_overview())}
        self.assertTrue(result["Trend"]["has_suggestions"])   # name differs only by a trailing space
        self.assertTrue(result["KPI"]["has_suggestions"])
        self.assertFalse(result["Top"]["has_suggestions"])
        self.assertEqual(result["Top"]["missing_suggestions"], ["INDEX()"])

    def test_generated_worksheets_are_not_candidates(self):
        names = {c["worksheet"] for c in rv.review_visual_candidates(_overview())}
        self.assertNotIn("Shown", names)


if __name__ == "__main__":
    unittest.main()
