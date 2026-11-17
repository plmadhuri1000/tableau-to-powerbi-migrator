import unittest
from visual_blocker_audit import build_visual_blocker_audit

class VisualBlockerAuditTests(unittest.TestCase):
    def test_group_shared_dependencies_without_promoting_visuals(self):
        report={"workbooks":[{"workbook_name":"W", "visuals":[
            {"source_worksheet_name":"KPI", "resolution_status":"REVIEW_REQUIRED", "blockers":["CALCULATION_NOT_MATERIALIZABLE:CY Customers", "TARGET_VISUAL_TYPE_NOT_SUPPORTED:CARD"]},
            {"source_worksheet_name":"Top", "resolution_status":"REVIEW_REQUIRED", "blockers":["CALCULATION_NOT_MATERIALIZABLE:CY Customers"]},
            {"source_worksheet_name":"Ready", "resolution_status":"PROMOTED_TO_PLANNED", "blockers":[]},
        ]}]}
        before=repr(report)
        audit=build_visual_blocker_audit(report)
        self.assertEqual(audit['blocked_worksheets_by_workbook']['W'],2)
        self.assertEqual(audit['issues'][0]['source_reference'],'CY Customers')
        self.assertEqual(audit['issues'][0]['affected_worksheets'],['KPI','Top'])
        self.assertEqual(before,repr(report))

    def test_empty_inputs(self):
        self.assertEqual(build_visual_blocker_audit({})['issues'], [])

if __name__=='__main__': unittest.main()
