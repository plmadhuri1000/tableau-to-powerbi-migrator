import sys
import tempfile
import unittest
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS_DIR.parent / "src"))
sys.path.insert(0, str(TESTS_DIR))

import dax_risk_review as drr
import migration_summary as ms
import review_gate as rg
import test_migration_summary as tms


def write_measures(root: Path, body: str):
    tables = root / "powerbi_artifact" / "wb.SemanticModel" / "definition" / "tables"
    tables.mkdir(parents=True, exist_ok=True)
    (tables / "MigrationMeasures.tmdl").write_text("table MigrationMeasures\n" + body, encoding="utf-8")


MEASURES = (
    "\tmeasure 'Current Count' =\n"
    "\t\t\tIF(YEAR(SELECTEDVALUE('Orders'[Order Date])) = SELECTEDVALUE('Parameter_Year'[Value], 2023),\n"
    "\t\t\t   SELECTEDVALUE('Orders'[Customer ID]))\n"
    "\t\tlineageTag: a\n\n"
    "\tmeasure 'Chosen Year' = SELECTEDVALUE('Parameter_Year'[Value], 2023)\n"
    "\t\tlineageTag: b\n\n"
    "\tmeasure 'Total Sales' = SUM('Orders'[Sales])\n"
    "\t\tlineageTag: c\n"
)


class DaxRiskTests(unittest.TestCase):
    def test_only_data_column_selectedvalue_is_flagged_not_parameter_reads(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_measures(Path(tmp), MEASURES)
            found = drr.find_selectedvalue_on_data_columns(tmp)
        self.assertEqual(list(found), ["Current Count"])
        self.assertEqual(found["Current Count"], ["Orders[Customer ID]", "Orders[Order Date]"])

    def test_item_is_must_review_and_lists_the_measures(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_measures(Path(tmp), MEASURES)
            items = drr.build_dax_risk_items(tmp)
        self.assertEqual([i["issue_id"] for i in items], ["DAX_SELECTEDVALUE_REVIEW"])
        self.assertEqual(items[0]["affected_objects"], ["Current Count"])
        self.assertEqual(rg.finalize_items(items, security=None)[0]["tier"], rg.TIER_MUST_REVIEW)

    def test_clean_model_and_missing_model_give_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(drr.build_dax_risk_items(tmp), [])
            write_measures(Path(tmp), "\tmeasure 'Total Sales' = SUM('Orders'[Sales])\n\t\tlineageTag: c\n")
            self.assertEqual(drr.build_dax_risk_items(tmp), [])

    def test_summary_does_not_count_a_flagged_measure_as_trusted(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "run1" / "wb"
            tms.make_workbook(root)
            baseline = ms.build_summary_data(root)["migrated"]["rates"]["calc_trusted"][0]
            # 'Trusted' is GENERATED with no review flag in the fixture; make its DAX read a data column.
            write_measures(root, "\tmeasure 'Trusted' = SELECTEDVALUE('Orders'[Order Date])\n\t\tlineageTag: z\n")
            data = ms.build_summary_data(root)
        calcs = {c["name"]: c for c in data["migrated"]["calculations"]}
        self.assertEqual(calcs["Trusted"]["status"], "Converted - needs review")
        self.assertIn("SELECTEDVALUE", calcs["Trusted"]["note"])
        self.assertEqual(data["migrated"]["rates"]["calc_trusted"][0], baseline - 1)


if __name__ == "__main__":
    unittest.main()
