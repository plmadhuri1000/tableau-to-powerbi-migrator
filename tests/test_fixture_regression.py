import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from canonical_model_builder import build_canonical_model
from canonical_validator import validate_canonical_model
from complexity_assessment import assess_complexity
from discovery import discover_file
from knowledge_graph_builder import build_knowledge_graph
from metadata_extractor import extract


class FixtureRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sample = PROJECT_ROOT / "tests" / "fixtures" / "sample_workbook.twbx"
        if not cls.sample.exists():
            raise unittest.SkipTest("sample_workbook.twbx is not present")

        cls.discovery = discover_file(cls.sample)
        cls.metadata = extract(cls.sample)
        cls.canonical = build_canonical_model(cls.metadata)
        cls.validation = validate_canonical_model(cls.metadata, cls.canonical)
        cls.graph = build_knowledge_graph(cls.canonical)
        cls.complexity = assess_complexity(cls.canonical, cls.graph)

    def test_source_inventory_is_stable(self):
        workbook = self.discovery["workbooks"][0]
        self.assertEqual(len(self.discovery["workbooks"]), 1)
        self.assertEqual(len(self.discovery["hyper_files"]), 1)
        self.assertEqual(len(workbook["worksheets"]), 12)
        self.assertEqual(len(workbook["dashboards"]), 1)

    def test_canonical_semantic_inventory_is_stable(self):
        workbook = self.canonical["workbooks"][0]
        self.assertEqual(len(workbook["data_sources"]), 1)
        self.assertEqual(len(workbook["fields"]), 53)
        self.assertEqual(len(workbook["calculations"]), 28)
        self.assertEqual(len(workbook["parameters"]), 2)
        self.assertEqual(len(workbook["worksheets"]), 12)
        self.assertEqual(len(workbook["dashboards"]), 1)

    def test_marks_card_evidence_is_preserved(self):
        workbook = self.canonical["workbooks"][0]
        consumer = next(
            worksheet
            for worksheet in workbook["worksheets"]
            if worksheet["name"] == "Consumer"
        )

        channels = {
            item["channel"]: item["source_column"]
            for item in consumer.get("mark_encodings", [])
        }

        self.assertIn("SIZE", channels)
        self.assertIn("COLOR", channels)
        self.assertIn("TEXT", channels)
        self.assertIn("Calculation_85005489413836800", channels["SIZE"])


    def test_dashboard_parameter_controls_are_preserved(self):
        workbook = self.canonical["workbooks"][0]
        dashboard = workbook["dashboards"][0]
        controls = dashboard.get("parameter_controls", [])

        self.assertEqual(len(controls), 2)
        self.assertEqual(
            {control["source_parameter_id"] for control in controls},
            {"[Parameter 1]", "[Parameter 2]"},
        )
        self.assertEqual(
            {control["mode"] for control in controls},
            {"compact", "slider"},
        )
        slider = next(
            control
            for control in controls
            if control["source_parameter_id"] == "[Parameter 2]"
        )
        self.assertTrue(slider["custom_title"])
        self.assertEqual(slider["title_text"], "High/Low")

    def test_canonical_validation_passes(self):
        summary = self.validation["summary"]
        self.assertEqual(summary["failed_workbook_count"], 0)
        self.assertEqual(summary["topology_issue_count"], 0)
        self.assertEqual(summary["passed_workbook_count"], 1)

    def test_knowledge_graph_resolves_all_formula_references(self):
        stats = self.graph["statistics"]
        diagnostics = self.graph["diagnostics"]
        self.assertEqual(stats["node_count"], 75)
        self.assertEqual(stats["edge_count"], 280)
        self.assertEqual(stats["node_types"]["physical_object"], 3)
        self.assertEqual(stats["node_types"]["source_relationship"], 2)
        self.assertEqual(diagnostics["formula_reference_occurrences"], 67)
        self.assertEqual(diagnostics["resolved_formula_reference_count"], 67)
        self.assertEqual(diagnostics["unresolved_formula_reference_count"], 0)
        self.assertEqual(diagnostics["quality_status"], "PASS")

    def test_complexity_baseline_is_stable(self):
        workbook = self.complexity["workbooks"][0]
        self.assertEqual(workbook["classification"], "AMBER")
        self.assertEqual(workbook["overall_score"], 3.5)
        self.assertEqual(workbook["graph_metrics"]["max_dependency_depth"], 2)
        self.assertFalse(workbook["graph_metrics"]["cycle_detected"])


if __name__ == "__main__":
    unittest.main()
