import json
import tempfile
import unittest
from pathlib import Path

import migration_summary as ms


class ReviewSuggestionTests(unittest.TestCase):
    def test_reads_only_calculations_with_a_suggestion(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "generation").mkdir()
            plan = {"workbooks": [{"calculations": [
                {"source_calculation_name": "Min/Max Sales",
                 "review_suggestion_dax_expression": "RETURN 1",
                 "review_suggestion_context": {"method": "REVIEW_ONLY_WINDOW_EXTREMA",
                                               "axis_reference": "'T'[A]", "review_notes": "check"}},
                {"source_calculation_name": "Plain", "review_suggestion_dax_expression": None},
            ]}]}
            (root / "generation" / "dax_plan.json").write_text(json.dumps(plan), encoding="utf-8")
            found = ms._review_suggestions(root)
            self.assertEqual([f["calculation"] for f in found], ["Min/Max Sales"])
            self.assertEqual(found[0]["axis"], "'T'[A]")

    def test_missing_plan_returns_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(ms._review_suggestions(Path(tmp)), [])


if __name__ == "__main__":
    unittest.main()
