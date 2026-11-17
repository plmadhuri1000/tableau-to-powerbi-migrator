import json
import sys
import unittest
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS_DIR.parent / "src"))
sys.path.insert(0, str(TESTS_DIR))

import runtime_parity as rp
import test_numerical_parity_validator as base


class ParseNumberTests(unittest.TestCase):
    def test_formats(self):
        cases = {
            "1,234.50": 1234.5, "$2,297,200.86": 2297200.86, "(1,000)": -1000.0,
            "12.5%": 0.125, "\u22125": -5.0, 7: 7.0, "0.125": 0.125,
        }
        for raw, expected in cases.items():
            self.assertAlmostEqual(rp.parse_number(raw), expected, msg=str(raw))

    def test_non_numeric_and_blank_are_none(self):
        for raw in ("", "  ", "(Blank)", "N/A", "Up", "1.2M", None, True):
            self.assertIsNone(rp.parse_number(raw), msg=str(raw))


class DaxQueryTests(unittest.TestCase):
    def test_names_are_escaped(self):
        query = rp.build_capture_query(['Sales "net"', "Odd]Name"])
        self.assertIn('"Sales ""net""", IFERROR([Sales "net"], BLANK()),', query)
        self.assertIn('"Odd]Name", IFERROR([Odd]]Name], BLANK())', query)
        self.assertTrue(query.rstrip().endswith(")"))
        self.assertIn("EVALUATE", query)


class ImportTests(unittest.TestCase):
    def setUp(self):
        self.temp, self.root = base.NumericalParityValidatorTests().make_fixture()
        self.addCleanup(self.temp.cleanup)
        validation = self.root / "validation"
        validation.mkdir(exist_ok=True)

    def test_prepare_writes_dax_and_template(self):
        paths = rp.prepare(self.root)
        self.assertIn("[Total Amount]", paths["dax"].read_text())
        self.assertIn("Total Amount", paths["template"].read_text())

    def test_wide_powerbi_result_with_bracketed_headers(self):
        path = self.root / "pbi.tsv"
        path.write_text("[Total Amount]\t[Not A Measure]\n30\t1\n")
        snap = rp.build_snapshot(self.root, path)
        self.assertEqual(snap["measures"], {"Total Amount": 30.0})
        self.assertTrue(any("Not A Measure" in w for w in snap["warnings"]))

    def test_long_format_and_unparsed_tableau_values(self):
        pbi = self.root / "pbi.csv"
        pbi.write_text("measure,value\nTotal Amount,30\n")
        tab = self.root / "tab.csv"
        tab.write_text("measure,tableau_value\nTotal Amount,1.2M\n")
        snap = rp.build_snapshot(self.root, pbi, tab)
        self.assertEqual(snap["tableau_expected"], {})
        self.assertEqual(len(snap["unparsed_tableau_values"]), 1)

    def test_import_match_then_mismatch_updates_gate(self):
        pbi = self.root / "pbi.csv"
        pbi.write_text("measure,value\nTotal Amount,30\n")
        tab = self.root / "tab.csv"
        tab.write_text("measure,tableau_value\nTotal Amount,\"30\"\n")
        payload = rp.import_values(self.root, pbi, tab)
        self.assertEqual(payload["power_bi_runtime_validation"]["summary"]["match_count"], 1)
        manifest = json.loads((self.root / "documentation" / "documentation_manifest.json").read_text())
        self.assertNotEqual(manifest["deployment_gate"]["status"], "BLOCKED")

        tab.write_text("measure,tableau_value\nTotal Amount,31\n")
        payload = rp.import_values(self.root, pbi, tab)
        self.assertEqual(payload["power_bi_runtime_validation"]["summary"]["mismatch_count"], 1)
        manifest = json.loads((self.root / "documentation" / "documentation_manifest.json").read_text())
        self.assertEqual(manifest["deployment_gate"]["status"], "BLOCKED")
        self.assertIn("NUMERICAL_PARITY_MISMATCH", manifest["deployment_gate"]["blocker_issue_ids"])

        # Fixing the value and re-importing removes the stale blocker.
        tab.write_text("measure,tableau_value\nTotal Amount,30\n")
        rp.import_values(self.root, pbi, tab)
        manifest = json.loads((self.root / "documentation" / "documentation_manifest.json").read_text())
        self.assertNotIn("NUMERICAL_PARITY_MISMATCH", manifest["deployment_gate"]["blocker_issue_ids"])

    def test_nothing_numeric_raises_and_writes_nothing(self):
        pbi = self.root / "pbi.csv"
        pbi.write_text("measure,value\nTotal Amount,abc\n")
        with self.assertRaises(RuntimeError):
            rp.import_values(self.root, pbi)
        self.assertFalse((self.root / "validation" / "powerbi_runtime_values.json").exists())


if __name__ == "__main__":
    unittest.main()


class MultiLineTmdlTests(unittest.TestCase):
    def test_multiline_and_single_line_measures_are_both_parsed(self):
        import tempfile
        from numerical_parity_validator import _parse_tmdl_measures

        with tempfile.TemporaryDirectory() as tmp:
            tables = Path(tmp) / "powerbi_artifact" / "M.SemanticModel" / "definition" / "tables"
            tables.mkdir(parents=True)
            (tables / "MigrationMeasures.tmdl").write_text(
                "table MigrationMeasures\n"
                "\tmeasure 'Sales CY' =\n"
                "\t\t\tVAR y = MAX('Orders'[Year])\n"
                "\t\t\tRETURN\n"
                "\t\t\t    CALCULATE(SUM('Orders'[Sales]), 'Orders'[Year] = y)\n"
                "\t\tlineageTag: abc\n"
                "\n"
                "\tmeasure profit = SUM('Orders'[Profit])\n"
                "\t\tlineageTag: def\n"
                "\tmeasure 'Last' =\n"
                "\t\t\t1\n"
                "\t\tformatString: 0\n",
                encoding="utf-8",
            )
            measures = _parse_tmdl_measures(Path(tmp))
        self.assertEqual(set(measures), {"Sales CY", "profit", "Last"})
        self.assertIn("CALCULATE(SUM('Orders'[Sales])", measures["Sales CY"])
        self.assertNotIn("lineageTag", measures["Sales CY"])
        self.assertEqual(measures["profit"], "SUM('Orders'[Profit])")
        self.assertEqual(measures["Last"], "1")
