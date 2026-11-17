import json
import tempfile
import unittest
from pathlib import Path
from metadata_extractor import parse
from report_coverage_audit import audit_report
from visual_blocker_audit import build_visual_blocker_audit

class RemainingHardeningTests(unittest.TestCase):
    def test_xml_entity_declaration_rejected(self):
        with self.assertRaisesRegex(ValueError, 'forbidden'):
            parse(b'<!DOCTYPE workbook [<!ENTITY x SYSTEM "file:///etc/passwd">]><workbook/>')

    def test_empty_visual_projection_not_verified(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, 'visual.json').write_text(json.dumps({'visual': {'visualType': 'lineChart', 'query': {'queryState': {'Y': {'projections': [1]}}}}}))
            report = audit_report(d)
            self.assertIn('DATA_VISUALS_WITH_UNVERIFIED_PROJECTIONS', report['issues'])
            self.assertEqual(report['structurally_projected_data_visual_objects'], 0)

    def test_real_projection_not_reported_as_placeholder(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, 'visual.json').write_text(json.dumps({'visual': {'visualType': 'lineChart', 'query': {'queryState': {'Y': {'projections': [{'field': {'Measure': {'Expression': {'SourceRef': {'Source': 't'}}, 'Property': 'Sales'}}}]}}}}}))
            report = audit_report(d)
            self.assertEqual(report['unverified_projection_count'], 0)

    def test_missing_blocker_is_explicit(self):
        report = build_visual_blocker_audit({'workbooks': [{'workbook_name': 'W', 'visuals': [{'source_worksheet_name': 'S', 'resolution_status': 'REVIEW_REQUIRED', 'blockers': []}]}]})
        self.assertEqual(report['worksheet_details'][0]['blockers'][0]['code'], 'UNSPECIFIED_REVIEW_BLOCKER')

if __name__ == '__main__':
    unittest.main()

class PortableArchiveSafetyTests(unittest.TestCase):
    def test_windows_parent_traversal_rejected(self):
        from archive_safety import is_safe_archive_member
        self.assertFalse(is_safe_archive_member(r'..\private.twb'))
        self.assertFalse(is_safe_archive_member(r'folder\..\..\private.twb'))
        self.assertFalse(is_safe_archive_member(r'C:\temp\file.twb'))
        self.assertTrue(is_safe_archive_member(r'data\safe.twb'))
