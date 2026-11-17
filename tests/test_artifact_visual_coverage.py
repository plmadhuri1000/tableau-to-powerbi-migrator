import json
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from artifact_validator import validate_plan_coverage


class ArtifactVisualCoverageTests(unittest.TestCase):
    def test_parameter_controls_and_intentional_suppression_do_not_distort_worksheet_coverage(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "planning").mkdir(parents=True)
            (root / "powerbi_artifact").mkdir(parents=True)

            (root / "planning" / "model_plan.json").write_text(
                json.dumps({"workbooks": [{"tables": []}]}),
                encoding="utf-8",
            )
            (root / "planning" / "visual_plan.json").write_text(
                json.dumps(
                    {
                        "workbooks": [
                            {
                                "visuals": [
                                    {"visual_key": f"V{i:03d}", "status": "PLANNED"}
                                    for i in range(12)
                                ]
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            (root / "powerbi_artifact" / "artifact_manifest.json").write_text(
                json.dumps(
                    {
                        "summary": {
                            "worksheet_visuals_generated": 10,
                            "worksheet_visuals_suppressed": 2,
                            "parameter_controls_generated": 2,
                            "visuals_generated": 12,
                        }
                    }
                ),
                encoding="utf-8",
            )

            issues = []
            coverage = validate_plan_coverage(
                root,
                {"visuals": [{} for _ in range(12)]},
                {"tables": {}},
                issues,
            )

            self.assertFalse(
                any(issue.get("code") == "VISUAL_COVERAGE_MISMATCH" for issue in issues)
            )
            self.assertEqual(coverage["expected_renderable_visual_count"], 10)
            self.assertEqual(coverage["generated_visual_count"], 10)
            self.assertEqual(coverage["parameter_control_count"], 2)

    def test_missing_renderable_worksheet_is_still_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "planning").mkdir(parents=True)
            (root / "powerbi_artifact").mkdir(parents=True)
            (root / "planning" / "model_plan.json").write_text(
                json.dumps({"workbooks": [{"tables": []}]}), encoding="utf-8"
            )
            (root / "planning" / "visual_plan.json").write_text(
                json.dumps(
                    {"workbooks": [{"visuals": [{"status": "PLANNED"} for _ in range(12)]}]}
                ),
                encoding="utf-8",
            )
            (root / "powerbi_artifact" / "artifact_manifest.json").write_text(
                json.dumps(
                    {
                        "summary": {
                            "worksheet_visuals_generated": 9,
                            "worksheet_visuals_suppressed": 2,
                            "parameter_controls_generated": 2,
                        }
                    }
                ),
                encoding="utf-8",
            )
            issues = []
            validate_plan_coverage(
                root,
                {"visuals": [{} for _ in range(11)]},
                {"tables": {}},
                issues,
            )
            self.assertTrue(
                any(issue.get("code") == "VISUAL_COVERAGE_MISMATCH" for issue in issues)
            )


if __name__ == "__main__":
    unittest.main()
