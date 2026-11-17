import unittest

import pandas as pd

import verification_reference as vr


class VerificationReferenceTests(unittest.TestCase):
    def setUp(self):
        self.df = pd.DataFrame({
            "Order ID": ["A", "A", "B", "C"],
            "Order Date": ["2019-01-05", "2019-02-01", "2020-03-02", "2020-04-09"],
            "Sales": [10.0, 20.0, 30.0, 40.0],
            "Postal Code": [92024, 92024, 10001, 60601],
        })

    def test_sums_measures_and_skips_codes(self):
        rows = vr.reference_rows(self.df, "orders")
        sales_all = [r for r in rows if r["check"] == "orders: sum of Sales" and r["period"] == "all"]
        self.assertEqual(sales_all[0]["expected"], 100.0)
        self.assertFalse(any("Postal Code" in r["check"] for r in rows))

    def test_distinct_ids_per_year(self):
        rows = vr.reference_rows(self.df, "orders")
        all_ids = [r for r in rows if r["check"] == "orders: distinct Order ID" and r["period"] == "all"]
        self.assertEqual(all_ids[0]["expected"], 3)
        y2019 = [r for r in rows if r["check"] == "orders: distinct Order ID" and r["period"] == 2019]
        self.assertEqual(y2019[0]["expected"], 1)

    def test_writes_a_checklist_with_blank_power_bi_column(self):
        import csv
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "materialized_source" / "tables").mkdir(parents=True)
            self.df.to_csv(root / "materialized_source" / "tables" / "orders.csv", index=False)
            path = vr.write_reference(root)
            with path.open(encoding="utf-8-sig") as handle:
                rows = list(csv.DictReader(handle))
        self.assertEqual(list(rows[0].keys()), vr.HEADERS)
        self.assertEqual(rows[0]["power_bi_card_value"], "")


if __name__ == "__main__":
    unittest.main()
