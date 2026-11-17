import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import review_gate as rg


NOT_ASSESSED = {"status": "NOT_ASSESSED", "evidence_count": 0, "high_confidence_count": 0}
REVIEW_REQUIRED = {"status": "REVIEW_REQUIRED", "evidence_count": 3, "high_confidence_count": 1}
WEAK_EVIDENCE = {"status": "NOT_ASSESSED", "evidence_count": 2, "high_confidence_count": 0}


def item(issue_id, raw_blocker=False, **extra):
    return {"issue_id": issue_id, "deployment_blocker": raw_blocker, **extra}


class TierClassificationTests(unittest.TestCase):
    def test_parity_mismatch_is_always_a_blocker(self):
        self.assertEqual(rg.classify_tier(item("NUMERICAL_PARITY_MISMATCH"), security=None), rg.TIER_BLOCKER)

    def test_security_with_no_evidence_is_checklist_even_if_ai_flags_blocker(self):
        flagged = item("SECURITY_REVIEW_REQUIRED", raw_blocker=True)
        self.assertEqual(rg.classify_tier(flagged, security=NOT_ASSESSED), rg.TIER_CHECKLIST)

    def test_security_with_high_confidence_evidence_is_blocker(self):
        self.assertEqual(
            rg.classify_tier(item("SECURITY_REVIEW_REQUIRED"), security=REVIEW_REQUIRED),
            rg.TIER_BLOCKER,
        )

    def test_weak_security_evidence_must_be_reviewed_not_ignored(self):
        self.assertEqual(
            rg.classify_tier(item("SECURITY_REVIEW_REQUIRED"), security=WEAK_EVIDENCE),
            rg.TIER_MUST_REVIEW,
        )

    def test_unproven_semantics_are_must_review_and_hygiene_is_checklist(self):
        self.assertEqual(rg.classify_tier(item("DAX_SEMANTIC_REVIEW", True), security=None), rg.TIER_MUST_REVIEW)
        self.assertEqual(rg.classify_tier(item("DASHBOARD_LAYOUT_REVIEW"), security=None), rg.TIER_CHECKLIST)


class GateTests(unittest.TestCase):
    def items(self):
        return [
            item("DAX_SEMANTIC_REVIEW", True),
            item("SECURITY_REVIEW_REQUIRED", True),
            item("DASHBOARD_LAYOUT_REVIEW"),
        ]

    def test_finalize_is_idempotent_and_keeps_raw_flag(self):
        items = rg.finalize_items(self.items(), security=NOT_ASSESSED)
        again = rg.finalize_items(items, security=NOT_ASSESSED)
        self.assertEqual([i["tier"] for i in again], [rg.TIER_MUST_REVIEW, rg.TIER_CHECKLIST, rg.TIER_CHECKLIST])
        self.assertTrue(again[1]["raw_deployment_blocker"])

    def test_status_progression(self):
        items = rg.finalize_items(self.items() + [item("NUMERICAL_PARITY_MISMATCH", True)], security=NOT_ASSESSED)
        self.assertEqual(rg.compute_gate(items)["status"], rg.GATE_BLOCKED)

        items = rg.finalize_items(
            items, security=NOT_ASSESSED,
            signoffs={"NUMERICAL_PARITY_MISMATCH": {"signed_off_by": "A", "note": "n"}},
        )
        gate = rg.compute_gate(items)
        self.assertEqual(gate["status"], rg.GATE_REVIEW_PENDING)
        self.assertEqual(gate["must_review_issue_ids"], ["DAX_SEMANTIC_REVIEW"])

        items = rg.finalize_items(
            items, security=NOT_ASSESSED,
            signoffs={
                "NUMERICAL_PARITY_MISMATCH": {"signed_off_by": "A", "note": "n"},
                "DAX_SEMANTIC_REVIEW": {"signed_off_by": "A", "note": "n"},
            },
        )
        gate = rg.compute_gate(items)
        self.assertEqual(gate["status"], rg.GATE_CLEAR)
        self.assertEqual(gate["checklist_count"], 2)
        self.assertEqual(gate["signed_off_count"], 2)

    def test_legacy_blocker_flag_means_open_hard_blocker(self):
        items = rg.finalize_items(self.items(), security=NOT_ASSESSED)
        self.assertFalse(any(i["deployment_blocker"] for i in items))


class SignoffTests(unittest.TestCase):
    def test_signoff_requires_name_and_note(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                rg.add_signoff(tmp, issue_id="X", signed_off_by="", note="n")
            with self.assertRaises(ValueError):
                rg.add_signoff(tmp, issue_id="X", signed_off_by="A", note=" ")

    def test_incomplete_records_on_disk_are_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = rg.signoff_path(tmp)
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps({"signoffs": [{"issue_id": "X", "signed_off_by": "A"}]}))
            self.assertEqual(rg.load_signoffs(tmp), {})

    def test_refresh_manifest_applies_signoff_and_resigning_replaces(self):
        with tempfile.TemporaryDirectory() as tmp:
            rg.add_signoff(tmp, issue_id="DAX_SEMANTIC_REVIEW", signed_off_by="A", note="first")
            rg.add_signoff(tmp, issue_id="DAX_SEMANTIC_REVIEW", signed_off_by="B", note="second")
            self.assertEqual(len(rg.load_signoffs(tmp)), 1)
            manifest = {"review_items": [item("DAX_SEMANTIC_REVIEW", True)], "facts": {"security": {"status": "NOT_ASSESSED", "evidence_count": 0}}}
            gate = rg.refresh_manifest_gate(manifest, workbook_root=tmp)
            self.assertEqual(gate["status"], rg.GATE_CLEAR)
            self.assertEqual(manifest["review_items"][0]["signoff"]["signed_off_by"], "B")
            self.assertEqual(manifest["deployment_blocker_count"], 0)


if __name__ == "__main__":
    unittest.main()


class AlwaysMustReviewTests(unittest.TestCase):
    def test_semantic_review_issues_gate_even_without_upstream_flag(self):
        for issue in ("DAX_SEMANTIC_REVIEW", "VISUAL_SEMANTIC_REVIEW"):
            self.assertEqual(rg.classify_tier(item(issue, False), security=None), rg.TIER_MUST_REVIEW)
        gate = rg.compute_gate(
            rg.finalize_items([item("DAX_SEMANTIC_REVIEW", False), item("DASHBOARD_LAYOUT_REVIEW")], security=None)
        )
        self.assertEqual(gate["status"], rg.GATE_REVIEW_PENDING)
