import unittest

import powerbi_artifact_generator as g
import review_reasons as rr


class ReviewItemBlockTests(unittest.TestCase):
    def test_items_grouped_by_plain_reason(self):
        review = [
            {"code": "VISUAL_REVIEW_GATE", "source": "A"},
            {"code": "VISUAL_TYPE_REVIEW_FALLBACK", "source": "B"},
            {"code": "RELATIONSHIP_NO_UNIQUE_SIDE", "source": "R1"},
        ]
        blocks = g.review_item_blocks(review)
        titles = [lines[0] for lines, _ in blocks]
        self.assertEqual(len(blocks), 2)
        self.assertTrue(any("Visuals need checking  (2 items)" in t for t in titles))
        self.assertTrue(all("documentation/summary.md" in " ".join(lines) for lines, _ in blocks))

    def test_no_review_items_no_blocks(self):
        self.assertEqual(g.review_item_blocks([]), [])

    def test_known_generator_codes_have_explanations(self):
        for code in ["PARTIAL_REVIEW_PREVIEW_NOT_EQUIVALENT", "UNFILTERED_DIAGNOSTIC_PREVIEW",
                     "PLANNED_WORKSHEET_NOT_EMITTED", "RELATIONSHIP_NO_UNIQUE_SIDE"]:
            self.assertIsNot(rr.explain(code), rr.GENERIC, code)


if __name__ == "__main__":
    unittest.main()
