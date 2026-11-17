import unittest
from src.visual_blocker_audit import build_visual_blocker_audit


class VisualBlockerAuditDetailTests(unittest.TestCase):
    def test_unique_reasons_and_cross_worksheet_code_impact(self):
        source = {"workbooks": [{"workbook_name": "WB", "visuals": [
            {"source_worksheet_name": "A", "resolution_status": "REVIEW_REQUIRED", "target_visual_type": "LINE_CHART", "blockers": ["CALCULATION_NOT_MATERIALIZABLE:X", "CALCULATION_NOT_MATERIALIZABLE:X", "FILTER_MEMBERS_MISSING:F"]},
            {"source_worksheet_name": "B", "resolution_status": "REVIEW_REQUIRED", "blockers": ["CALCULATION_NOT_MATERIALIZABLE:Y"]},
            {"source_worksheet_name": "C", "resolution_status": "PROMOTED_TO_PLANNED", "blockers": ["CALCULATION_NOT_MATERIALIZABLE:X"]},
        ]}]}
        audit = build_visual_blocker_audit(source)
        self.assertEqual(audit["blocked_worksheets_by_workbook"]["WB"], 2)
        self.assertEqual(audit["blocker_code_summary"][0]["affected_count"], 2)
        self.assertEqual(audit["blocker_code_summary"][0]["affected_worksheets"], ["A", "B"])
        self.assertEqual(audit["worksheet_details"][0]["blocker_count"], 2)
        self.assertEqual(len(audit["issues"]), 3)

    def test_same_worksheet_name_different_workbooks_not_merged(self):
        source = {"workbooks": [
            {"workbook_name": "W1", "visuals": [{"source_worksheet_name": "Same", "blockers": ["NO_BINDING:X"]}]},
            {"workbook_name": "W2", "visuals": [{"source_worksheet_name": "Same", "blockers": ["NO_BINDING:X"]}]},
        ]}
        audit = build_visual_blocker_audit(source)
        self.assertEqual(len(audit["issues"]), 2)
        self.assertEqual(len(audit["blocker_code_summary"]), 2)

if __name__ == "__main__":
    unittest.main()
