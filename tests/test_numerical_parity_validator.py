import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from numerical_parity_validator import validate_numerical_parity


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def write_csv(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


class NumericalParityValidatorTests(unittest.TestCase):
    def make_fixture(self, target_rows=None, *, semantic_review=False):
        temp = tempfile.TemporaryDirectory()
        root = Path(temp.name)
        source_rows = [
            {"amount": "10", "year_month": "2024-01-01"},
            {"amount": "20", "year_month": "2024-02-01"},
        ]
        target_rows = target_rows or source_rows

        source_csv = root / "materialized_source" / "tables" / "01__Extract__Extract.csv"
        write_csv(source_csv, source_rows)
        target_csv = root / "powerbi_artifact" / "Demo.SemanticModel" / "Data" / "fact.csv__abc.csv"
        write_csv(target_csv, target_rows)
        tmdl = root / "powerbi_artifact" / "Demo.SemanticModel" / "definition" / "tables" / "MigrationMeasures.tmdl"
        tmdl.parent.mkdir(parents=True, exist_ok=True)
        tmdl.write_text("table MigrationMeasures\n\tmeasure 'Total Amount' = SUM('fact.csv'[amount])\n", encoding="utf-8")

        write_json(
            root / "materialized_source" / "source_manifest.json",
            {
                "generation_status": "MATERIALIZED",
                "hyper_files": [
                    {
                        "archive_member": "Data/test.hyper",
                        "tables": [
                            {
                                "csv_file": str(source_csv),
                                "row_count": 2,
                                "columns": [
                                    {"name": "amount"},
                                    {"name": "year_month"},
                                ],
                            }
                        ],
                    }
                ],
            },
        )
        write_json(
            root / "canonical" / "canonical.json",
            {"workbooks": [{"parameters": []}]},
        )
        write_json(
            root / "planning" / "model_plan.json",
            {
                "workbooks": [
                    {
                        "tables": [{"target_table": "fact.csv", "status": "PLANNED"}],
                        "field_mappings": [
                            {
                                "target_table": "fact.csv",
                                "target_field_name": "amount",
                                "source_physical_column": "amount",
                                "status": "PLANNED",
                            },
                            {
                                "target_table": "fact.csv",
                                "target_field_name": "year_month",
                                "source_physical_column": "year_month",
                                "status": "PLANNED",
                            },
                        ],
                    }
                ]
            },
        )
        write_json(
            root / "generation" / "dax_plan.json",
            {
                "workbooks": [
                    {
                        "calculations": [
                            {
                                "source_calculation_id": "[calc1]",
                                "source_calculation_name": "Total Amount",
                                "source_formula": "SUM([amount])",
                                "target_name": "Total Amount",
                                "artifact_dax_expression": "SUM('fact.csv'[amount])",
                                "artifact_semantic_review_required": semantic_review,
                                "referenced_fields": [
                                    {
                                        "source_field_id": "[amount]",
                                        "source_field_name": "Amount",
                                        "target_table": "fact.csv",
                                        "target_column": "amount",
                                    }
                                ],
                            }
                        ]
                    }
                ]
            },
        )
        write_json(
            root / "documentation" / "documentation_manifest.json",
            {
                "review_items": [],
                "review_item_count": 0,
                "deployment_blocker_count": 0,
                "deployment_gate": {"status": "CLEAR_FOR_RUNTIME_VALIDATION"},
                "documents": {},
            },
        )
        return temp, root

    def test_static_table_and_measure_match(self):
        temp, root = self.make_fixture()
        self.addCleanup(temp.cleanup)
        result = validate_numerical_parity(root)
        self.assertEqual(result["summary"]["data_table_mismatches"], 0)
        self.assertEqual(result["summary"]["calculation_matches"], 1)
        self.assertEqual(result["summary"]["calculation_mismatches"], 0)
        self.assertEqual(result["summary"]["status"], "PASS_WITH_REVIEW")

    def test_embedded_data_mismatch_fails_parity(self):
        temp, root = self.make_fixture(
            target_rows=[
                {"amount": "10", "year_month": "2024-01-01"},
                {"amount": "99", "year_month": "2024-02-01"},
            ]
        )
        self.addCleanup(temp.cleanup)
        result = validate_numerical_parity(root)
        self.assertGreater(result["summary"]["data_table_mismatches"], 0)
        self.assertEqual(result["summary"]["status"], "FAIL")
        manifest = json.loads((root / "documentation" / "documentation_manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["deployment_gate"]["status"], "BLOCKED")
        self.assertTrue(any(x.get("code") == "NUMERICAL_PARITY_MISMATCH" for x in manifest["review_items"]))

    def test_semantic_review_is_not_auto_cleared_by_static_match(self):
        temp, root = self.make_fixture(semantic_review=True)
        self.addCleanup(temp.cleanup)
        result = validate_numerical_parity(root)
        calc = result["calculation_checks"][0]
        self.assertEqual(calc["status"], "REVIEW_REQUIRED")
        self.assertTrue(calc["static_default_context_match"])

    def test_runtime_snapshot_can_be_compared(self):
        temp, root = self.make_fixture()
        self.addCleanup(temp.cleanup)
        write_json(root / "validation" / "powerbi_runtime_values.json", {"measures": {"Total Amount": 30}})
        result = validate_numerical_parity(root)
        self.assertTrue(result["summary"]["runtime_checked"])
        self.assertEqual(result["power_bi_runtime_validation"]["status"], "PASS")


if __name__ == "__main__":
    unittest.main()
