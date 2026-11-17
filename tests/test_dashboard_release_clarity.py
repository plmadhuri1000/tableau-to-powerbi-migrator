"""Generic deployment status regressions for dashboard and artifact coverage."""
import json
import tempfile
import unittest
from pathlib import Path
from src.artifact_validator import validate_plan_coverage
from src.dashboard_support import deployment_evidence
from src.review_gate import classify_tier, TIER_MUST_REVIEW


class ReleaseClarityTests(unittest.TestCase):
    def test_missing_validation_is_unknown(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertFalse(deployment_evidence(Path(tmp))["available"])

    def test_separate_errors_and_coverage(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "validation" / "artifact_validation.json"
            path.parent.mkdir()
            path.write_text(json.dumps({"validation_status": "PASS_WITH_REVIEW",
                "summary": {"error_count": 0, "warning_count": 1},
                "issues": [{"code": "SOURCE_WORKSHEETS_SUPPRESSED", "severity": "WARNING",
                            "message": "4 of 10 suppressed"}]}))
            result = deployment_evidence(Path(tmp))
            self.assertTrue(result["available"])
            self.assertFalse(result["critical_issues"])
            self.assertEqual(len(result["coverage_issues"]), 1)

    def test_partial_preview_cannot_trigger_hard_blocker(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "planning").mkdir()
            (root / "powerbi_artifact").mkdir()
            (root / "planning" / "visual_plan.json").write_text(json.dumps({
                "workbooks": [{"visuals": [{"name": f"w{i}"} for i in range(10)]}]}))
            (root / "powerbi_artifact" / "artifact_manifest.json").write_text(json.dumps({
                "summary": {"worksheet_visuals_generated": 0,
                            "worksheet_visual_previews_generated": 3,
                            "worksheet_visuals_suppressed": 7}}))
            issues = []
            validate_plan_coverage(root, {"visuals": [], "pages": []}, {"tables": {}}, issues)
            issue = next(x for x in issues if x["code"] == "SOURCE_WORKSHEETS_SUPPRESSED")
            self.assertEqual(issue["severity"], "WARNING")
            self.assertFalse(issue["deployment_blocker"])

    def test_incomplete_coverage_requires_review(self):
        self.assertEqual(classify_tier({"issue_id": "SOURCE_WORKSHEET_COVERAGE_REVIEW"},
                                       security=None), TIER_MUST_REVIEW)


if __name__ == "__main__":
    unittest.main()
