import csv
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import dashboard_migration_csv as m

class CsvEvidenceTests(unittest.TestCase):
    def test_missing_csv_is_absent_not_zero(self):
        self.assertEqual(m.read_records('/path/that/does/not/exist.csv'), [])
        self.assertIsNone(m.parse_count(''))
    def test_total_row_does_not_duplicate_workbooks(self):
        rows = [{'record_type':'WORKBOOK','workbook':'One'}, {'record_type':'TOTAL','workbook':'ALL WORKBOOKS'}]
        self.assertEqual(len(m.workbook_records(rows)), 1)
        self.assertEqual(m.total_record(rows)['record_type'], 'TOTAL')
    def test_coverage_from_native_not_previews(self):
        self.assertEqual(m.coverage({'tableau_worksheets':'8', 'powerbi_native_worksheet_visuals':'3',
                                     'powerbi_review_only_previews':'5'}), 37.5)
        self.assertIsNone(m.coverage({'tableau_worksheets':'0','powerbi_native_worksheet_visuals':'0'}))
    def test_authorship_reconciliation(self):
        row = {'dax_converted':'4','dax_ai_authored_confirmed':'1',
               'dax_ai_authored_python_promoted':'1','dax_python_authored_confirmed':'1',
               'dax_authorship_unrecorded':'1'}
        self.assertTrue(m.provenance_consistency(row)[0])
        row['dax_python_authored_confirmed']='2'
        self.assertFalse(m.provenance_consistency(row)[0])
    def test_utf8_csv(self):
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp)/'report.csv'
            with p.open('w', encoding='utf-8-sig', newline='') as f:
                w=csv.DictWriter(f, fieldnames=['record_type','workbook']);w.writeheader()
                w.writerow({'record_type':'WORKBOOK','workbook':'Revenue'})
            self.assertEqual(m.read_records(p)[0]['workbook'], 'Revenue')

if __name__ == '__main__': unittest.main()
