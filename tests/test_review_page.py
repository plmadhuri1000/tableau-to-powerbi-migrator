import json
import tempfile
import unittest
from pathlib import Path

import powerbi_artifact_generator as g

SCHEMAS = {"page": "https://x/page.json", "visual": "https://x/visual.json"}


def _dax(*calcs):
    return {"workbooks": [{"calculations": list(calcs)}]}


class ReviewPageTests(unittest.TestCase):
    def test_suggestions_read_from_dax_plan(self):
        dax = _dax(
            {"source_calculation_name": "Min/Max Sales",
             "review_suggestion_dax_expression": "RETURN 1",
             "review_suggestion_context": {"method": "REVIEW_ONLY_WINDOW_EXTREMA",
                                           "axis_reference": "'T'[A]", "review_notes": "check"}},
            {"source_calculation_name": "Plain", "review_suggestion_dax_expression": None},
        )
        found = g.review_suggestions_from_dax(dax)
        self.assertEqual([f["calculation"] for f in found], ["Min/Max Sales"])

    def test_page_written_with_one_box_per_suggestion(self):
        suggestions = [
            {"calculation": "A", "method": "M", "axis": "'T'[X]", "dax": "VAR a = 1\nRETURN a", "review_notes": ""},
            {"calculation": "B", "method": "M", "axis": "'T'[X]", "dax": "RETURN 2", "review_notes": "check"},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            pages = Path(tmp) / "pages"
            pages.mkdir()
            pid = g.write_review_suggestions_page(pages, SCHEMAS, suggestions)
            page = json.loads((pages / pid / "page.json").read_text(encoding="utf-8"))
            self.assertEqual(page["displayName"], "Review required")
            boxes = list((pages / pid / "visuals").glob("*/visual.json"))
            self.assertEqual(len(boxes), 2)
            texts = " ".join(
                run["value"]
                for box in boxes
                for para in json.loads(box.read_text(encoding="utf-8"))["visual"]["objects"]["general"][0]["properties"]["paragraphs"]
                for run in para["textRuns"]
            )
            self.assertIn("NOT converted into the model", texts)
            self.assertIn("VAR a = 1", texts)

    def test_no_page_without_suggestions(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(g.write_review_suggestions_page(Path(tmp), SCHEMAS, []))


if __name__ == "__main__":
    unittest.main()
