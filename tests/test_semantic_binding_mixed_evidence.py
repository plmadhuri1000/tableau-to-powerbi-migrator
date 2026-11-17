"""Guard against false promotion on mixed Tableau shelf usages."""
import unittest
from src.semantic_binding_contract import aggregate_index, aggregate_shelf_coverage


class MixedEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.rec = dict(source_formula='{COUNTD([Calculation_1])}', translation_status='GENERATED',
                        dax_expression='DISTINCTCOUNT(Orders[Customer ID])', validation_status='PASS',
                        object_type='MEASURE', table='Measures', name='Customers')
        self.idx = aggregate_index([self.rec], require_target=True)
        self.base = dict(rows='[ds].[ctd:Calculation_1:qk]', columns='', mark_encodings=[], filters=[])

    def test_only_matching_aggregate_promotes(self):
        self.assertTrue(aggregate_shelf_coverage(self.base, '[Calculation_1]', self.idx))
        changed = dict(self.base, columns='[ds].[sum:Calculation_1:qk]')
        self.assertFalse(aggregate_shelf_coverage(changed, '[Calculation_1]', self.idx))

    def test_raw_reference_is_not_safe(self):
        changed = dict(self.base, columns='[Calculation_1]')
        self.assertFalse(aggregate_shelf_coverage(changed, '[Calculation_1]', self.idx))

    def test_unsupported_aggregate_does_not_promote(self):
        changed = dict(self.base, rows='[ds].[win:Calculation_1:qk]')
        self.assertFalse(aggregate_shelf_coverage(changed, '[Calculation_1]', self.idx))

    def test_blank_dax_does_not_become_a_binding(self):
        record = dict(self.rec, dax_expression='   ')
        self.assertFalse(aggregate_index([record], require_target=True))

if __name__ == '__main__':
    unittest.main()
