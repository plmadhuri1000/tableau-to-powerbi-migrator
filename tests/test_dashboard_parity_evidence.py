"""Regression checks for source-grounded parity and calculated-field dashboard figures."""
import json
import tempfile
import unittest
from pathlib import Path

import dashboard_support as ds


class DashboardParityEvidenceTests(unittest.TestCase):
    def test_missing_is_unknown(self):
        with tempfile.TemporaryDirectory() as folder:
            result = ds.parity_evidence(Path(folder))
            self.assertFalse(result['available'])
            self.assertEqual(result['status'], 'UNKNOWN')
            self.assertFalse(result['runtime_checked'])

    def test_static_checks_do_not_imply_runtime_validation(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'validation').mkdir()
            (root / 'validation' / 'numerical_parity.json').write_text(json.dumps({
                'summary': {'status': 'PASS_WITH_REVIEW', 'calculation_checks': 8,
                            'calculation_review_required': 7, 'calculation_mismatches': 0,
                            'verdicts': {'CONFIRMED': 1, 'NOT_EVALUABLE': 7},
                            'data_table_matches': 2, 'data_tables_checked': 2,
                            'runtime_checked': False, 'runtime_status': 'NOT_RUN'}}))
            result = ds.parity_evidence(root)
            self.assertTrue(result['available'])
            self.assertEqual(result['confirmed'], 1)
            self.assertEqual(result['review_required'], 7)
            self.assertEqual(result['not_evaluable'], 7)
            self.assertFalse(result['runtime_checked'])

    def test_calculation_counts_do_not_claim_parity(self):
        result = ds.calculation_coverage({'calculations': [
            {'status': 'Converted - trusted'}, {'status': 'Converted - review'},
            {'status': 'Not converted'}, {'status': 'unknown'}]})
        self.assertEqual(result['created'], 2)
        self.assertEqual(result['not_created'], 1)
        self.assertEqual(result['unclassified'], 1)


if __name__ == '__main__':
    unittest.main()
