import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1] / 'src'))
from dax_review_resolver import rewrite_conditional_aggregate_candidate, normalize_conditional_aggregate_candidates

class ConditionalCountReview(unittest.TestCase):
    def test_count_with_single_source_table(self):
        self.assertEqual(rewrite_conditional_aggregate_candidate("COUNT(IF('Orders'[Year] = 2025, 'Orders'[Order ID], BLANK()))"), "COUNTX(FILTER('Orders', 'Orders'[Year] = 2025), 'Orders'[Order ID])")

    def test_distinct_customer_count_ignores_blanks(self):
        self.assertEqual(rewrite_conditional_aggregate_candidate("COUNTD(IF('Orders'[Year] = 2025, 'Orders'[Customer ID]))"), "CALCULATE(DISTINCTCOUNTNOBLANK('Orders'[Customer ID]), FILTER('Orders', 'Orders'[Year] = 2025))")

    def test_cross_table_predicate_not_rewritten(self):
        self.assertIsNone(rewrite_conditional_aggregate_candidate("COUNTD(IF('Calendar'[Year] = 2025, 'Orders'[Customer ID]))"))

    def test_formula_needs_revalidation(self):
        calc={'source_calculation_name':'Customers','candidate_dax_expression':"COUNTD(IF('Orders'[Year] = 2025, 'Orders'[Customer ID]))",'validation_status':'PASS','validation_issues':[]}
        plan={'workbooks':[{'calculations':[calc]}]}
        self.assertEqual(len(normalize_conditional_aggregate_candidates(plan)),1)
        self.assertEqual(calc['validation_status'],'REVIEW_REQUIRED')
        self.assertIn('REWRITTEN_DAX_REQUIRES_REVALIDATION',calc['validation_issues'])
if __name__=='__main__':unittest.main()
