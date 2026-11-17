"""Contract regression: DAX review and PBIR writer agree on aggregate binding."""
import unittest
from src.semantic_binding_contract import aggregate_identity, aggregate_index, aggregate_shelf_coverage
from src.visual_review_resolver import aggregate_measure_covers_row_calculation

class SharedContractTests(unittest.TestCase):
    def setUp(self):
        self.record = {'source_formula': '{COUNTD([Row ID])}', 'translation_status': 'GENERATED',
                       'dax_expression': 'DISTINCTCOUNT(Orders[Customer])', 'validation_status': 'PASS',
                       'table': 'Measures', 'name': 'Unique customers', 'object_type':'MEASURE'}
        self.evidence = {'rows': '[ds].[ctd:Row ID:qk]', 'columns': '', 'mark_encodings':[], 'filters':[]}

    def test_valid_mapping_and_coverage(self):
        index = aggregate_index([self.record], require_target=True)
        self.assertEqual(index[('[Row ID]', 'countd')]['name'], 'Unique customers')
        self.assertTrue(aggregate_shelf_coverage(self.evidence, '[Row ID]', index))

    def test_invalid_validation_is_never_approved(self):
        self.record['validation_status'] = 'FAIL'
        self.assertFalse(aggregate_index([self.record]))
        self.assertFalse(aggregate_measure_covers_row_calculation(
            {'source_visual_evidence': self.evidence}, {'source_calculation_id': '[Row ID]'}, {'a':self.record}))

    def test_ambiguity_is_never_silently_resolved(self):
        second = {**self.record, 'name': 'Another unique customers'}
        self.assertFalse(aggregate_index([self.record, second], require_target=True))

    def test_unaggregated_occurrence_prevents_coverage(self):
        self.evidence['mark_encodings'] = [{'source_column':'[ds].[usr:Row ID:qk]'}]
        self.assertFalse(aggregate_shelf_coverage(self.evidence, '[Row ID]', aggregate_index([self.record])))

    def test_similarly_named_calculations_do_not_overlap(self):
        self.evidence['rows']='[ds].[ctd:Row ID2:qk]'
        self.assertFalse(aggregate_shelf_coverage(self.evidence, '[Row ID]', aggregate_index([self.record])))

    def test_unsupported_formula_is_not_identity(self):
        self.assertIsNone(aggregate_identity('{FIXED [Customer]: COUNTD([Order ID])}'))

if __name__ == '__main__': unittest.main()
