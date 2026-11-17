import unittest

import review_reasons as rr
import summary_outputs as so


class ReviewReasonTests(unittest.TestCase):
    def test_known_code_has_plain_explanation(self):
        info = rr.explain("RELATIONSHIP_NOT_MIGRATED")
        self.assertIn("link", info["title"].lower())
        self.assertNotIn("_", info["title"])

    def test_unknown_code_falls_back_to_generic(self):
        self.assertEqual(rr.explain("SOMETHING_NEW"), rr.GENERIC)
        self.assertEqual(rr.explain(None), rr.GENERIC)

    def test_every_known_code_is_complete(self):
        for code, info in rr.REASONS.items():
            self.assertTrue(info["title"] and info["why"] and info["check"], code)

    def test_why_section_lists_each_reason_once(self):
        data = {
            "review": {"items": [
                {"issue_id": "DAX_SEMANTIC_REVIEW", "signed_off": False},
                {"issue_id": "DAX_SEMANTIC_REVIEW", "signed_off": False},
                {"issue_id": "LEGEND_HELPER_SHEETS", "signed_off": True},
            ]},
            "review_suggestions": [{"calculation": "x"}],
        }
        lines = so.why_review_section(data)
        self.assertEqual(sum(1 for l in lines if "Some calculations need checking" in l), 1)
        self.assertFalse(any("Helper sheets" in l for l in lines))


if __name__ == "__main__":
    unittest.main()
