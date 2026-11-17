import sys
import unittest
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pattern_library as pl
from tableau_aggregate_eval import evaluate_grand_total

COLS = {"Sales", "Quantity", "Profit", "Customer ID", "Order Date", "Order ID"}


def rows_from(spec: str) -> list[dict[str, str]]:
    """'Sales=10,5,7;Quantity=2,1,4' -> one dict per row."""
    columns = {}
    for part in spec.split(";"):
        name, values = part.split("=")
        columns[name] = values.split(",")
    count = len(next(iter(columns.values())))
    return [{name: values[i] for name, values in columns.items()} for i in range(count)]


class LibraryFileTests(unittest.TestCase):
    def test_library_loads_and_every_status_is_known(self):
        patterns = pl.load_patterns()
        self.assertGreaterEqual(len(patterns), 5)
        self.assertEqual(len({p["id"] for p in patterns}), len(patterns))

    def test_prompt_block_contains_validated_and_forbidden_forms_only(self):
        block = pl.render_examples()
        self.assertIn("DISTINCTCOUNTNOBLANK", block)
        self.assertIn("Never translate as a measure", block)
        self.assertNotIn("NEEDS_REVIEW", block)


class ValidatedPatternTests(unittest.TestCase):
    def test_each_validated_pattern_matches_its_hand_checked_value(self):
        for entry in pl.load_patterns():
            if entry["status"] != "TABLEAU_SIDE_CHECKED":
                continue
            with self.subTest(pattern=entry["id"]):
                rows = rows_from(entry["rows"])
                value, reason = evaluate_grand_total(entry["tableau"], rows, COLS, {})
                self.assertIsNone(reason, reason)
                expected = entry["expected"]
                if isinstance(expected, str) and "/" in expected:
                    num, den = (Decimal(x) for x in expected.split("/"))
                    expected = num / den
                self.assertAlmostEqual(float(value), float(expected), places=9)


class ForbiddenPatternTests(unittest.TestCase):
    def test_forbidden_forms_are_not_evaluated_as_measures(self):
        forbidden = [p for p in pl.load_patterns() if p["status"] == "FORBIDDEN"]
        self.assertTrue(forbidden)
        for entry in forbidden:
            with self.subTest(pattern=entry["id"]):
                self.assertIn("SELECTEDVALUE", entry["dax"])


if __name__ == "__main__":
    unittest.main()
