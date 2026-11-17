import unittest
from src.visual_review_resolver import aggregate_measure_covers_row_calculation

class AggregateRowVisualTests(unittest.TestCase):
    def setUp(self):
        self.calc={'source_calculation_id':'[RowCustomers]','source_calculation_name':'Row Customers'}
        self.lookup={'aggregate':{'source_formula':'{ COUNTD([RowCustomers]) }','translation_status':'GENERATED','dax_expression':'DISTINCTCOUNTNOBLANK(\'Orders\'[Customer ID])'}}
        self.visual={'source_visual_evidence':{'rows':'[source].[ctd:RowCustomers:qk]', 'columns':'[source].[mn:Order Date:qk]', 'mark_encodings':[],'filters':[]}}

    def test_generated_countd_covers_row_calculation(self):
        self.assertTrue(aggregate_measure_covers_row_calculation(self.visual,self.calc,self.lookup))

    def test_without_generated_measure_still_blocked(self):
        self.lookup['aggregate']['translation_status']='REVIEW_REQUIRED'
        self.assertFalse(aggregate_measure_covers_row_calculation(self.visual,self.calc,self.lookup))

    def test_unaggregated_use_still_blocked(self):
        self.visual['source_visual_evidence']['mark_encodings']=[{'source_column':'[source].[usr:RowCustomers:qk]'}]
        self.assertFalse(aggregate_measure_covers_row_calculation(self.visual,self.calc,self.lookup))

    def test_other_aggregate_not_interchangeable(self):
        self.visual['source_visual_evidence']['rows']='[source].[sum:RowCustomers:qk]'
        self.assertFalse(aggregate_measure_covers_row_calculation(self.visual,self.calc,self.lookup))

if __name__=='__main__':unittest.main()
