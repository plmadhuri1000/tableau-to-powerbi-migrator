import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from documentation_agent import collect_review_items


class DocumentationReviewItemTests(unittest.TestCase):
    def test_duplicate_cross_stage_findings_are_consolidated(self):
        validation = {
            "issues": [
                {
                    "severity": "WARNING",
                    "deployment_blocker": True,
                    "category": "SECURITY",
                    "code": "SECURITY_REVIEW_REQUIRED",
                    "message": "Security requires developer review before deployment.",
                },
                {
                    "severity": "WARNING",
                    "deployment_blocker": False,
                    "category": "REVIEW",
                    "code": "VISUAL_DEVELOPER_REVIEW_REQUIRED",
                    "message": "9 worksheet visuals remain semantically review-required.",
                },
                {
                    "severity": "WARNING",
                    "deployment_blocker": True,
                    "category": "OPTIMIZATION",
                    "code": "OPTIMIZATION_REVIEW_BLOCKERS",
                    "message": "Optimization has 4 review blockers.",
                },
            ]
        }
        optimization = {
            "recommendations": [
                {
                    "priority": "HIGH",
                    "category": "SECURITY",
                    "title": "Complete Power BI security review",
                    "rationale": "Security cannot be considered complete from workbook metadata alone.",
                    "deployment_blocker": True,
                },
                {
                    "priority": "HIGH",
                    "category": "VISUAL",
                    "title": "Validate review-required visuals",
                    "rationale": "Review visual semantics.",
                    "deployment_blocker": True,
                },
            ]
        }
        security = {"security_status": "NOT_ASSESSED"}
        review = {
            "ai_review": {
                "developer_review_priorities": [
                    {
                        "priority": "HIGH",
                        "category": "SECURITY",
                        "title": "Complete security assessment",
                        "reason": "Security is NOT_ASSESSED.",
                        "deployment_blocker": True,
                    },
                    {
                        "priority": "HIGH",
                        "category": "VISUAL",
                        "title": "Verify review-required visuals",
                        "reason": "Nine worksheet visuals require semantic review.",
                        "deployment_blocker": True,
                    },
                ]
            }
        }

        items = collect_review_items(validation, optimization, security, review)
        ids = {item["issue_id"] for item in items}

        self.assertEqual(ids, {"SECURITY_REVIEW_REQUIRED", "VISUAL_SEMANTIC_REVIEW"})
        self.assertEqual(sum(bool(item["deployment_blocker"]) for item in items), 2)
        security_item = next(item for item in items if item["issue_id"] == "SECURITY_REVIEW_REQUIRED")
        self.assertGreaterEqual(len(security_item["sources"]), 3)


if __name__ == "__main__":
    unittest.main()
