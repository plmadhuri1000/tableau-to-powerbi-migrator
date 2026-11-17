import io
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import browser_excel_viewer as be
from openpyxl import Workbook


class BrowserExcelViewerTests(unittest.TestCase):
    def make_bytes(self):
        book = Workbook()
        book.active.title = 'Count Summary'
        book.active.append(['Metric', 'Count'])
        book.active.append(['Worksheets', 20])
        book.create_sheet('Worksheet Details').append(['Name', 'Status'])
        payload = io.BytesIO()
        book.save(payload)
        return payload.getvalue()

    def test_publish_load_exact_workbook(self):
        with tempfile.TemporaryDirectory() as tmp:
            payload = self.make_bytes()
            token = be.publish_report(Path(tmp), 'Sample.twbx', payload)
            name, received, sheets = be.load_report(Path(tmp), token)
            self.assertEqual(name, 'Sample.twbx')
            self.assertEqual(received, payload)
            self.assertEqual(sheets['Count Summary'][0], ['Metric', 'Count'])
            self.assertEqual(sheets['Count Summary'][1], [('Worksheets', 20)])
            self.assertIn('Worksheet Details', sheets)

    def test_reject_path_traversal(self):
        with tempfile.TemporaryDirectory() as tmp:
            for bad in ('../../secret', 'invalid', '', 'a'*33):
                with self.assertRaises(ValueError):
                    be.load_report(Path(tmp), bad)

    def test_missing_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(FileNotFoundError):
                be.load_report(Path(tmp), '0'*32)


if __name__ == '__main__':
    unittest.main()
