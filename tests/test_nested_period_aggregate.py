import unittest
from period_comparison import add_period_comparison_candidates, translate_wrapped_period_aggregate


class WrappedPeriodAggregateTests(unittest.TestCase):
    def setUp(self):
        self.child = {
            'source_calculation_id': '[Calculation_42]',
            'source_formula': 'IF YEAR([Order Date]) = [Parameters].[Parameter 1] THEN [Customer ID] END',
            'referenced_fields': [
                {'target_column': 'Order Date', 'target_table': 'Orders', 'target_reference': "'Orders'[Order Date]"},
                {'target_column': 'Customer ID', 'target_table': 'Orders', 'target_reference': "'Orders'[Customer ID]"},
            ],
            'referenced_parameters': [
                {'source_parameter_id': '[Parameter 1]', 'target_binding_status': 'PLANNED',
                 'target_strategy': 'POWER_BI_NUMERIC_PARAMETER', 'target_reference': "'Parameter_Select_Year'[Value]"},
            ],
        }

    def test_distinct_count_inlines_source_conditional(self):
        consumer = {'source_formula': 'COUNTD([Calculation_42])'}
        dax = translate_wrapped_period_aggregate(consumer, {'[Calculation_42]': self.child})
        self.assertEqual(dax, "CALCULATE(DISTINCTCOUNTNOBLANK('Orders'[Customer ID]), FILTER('Orders', YEAR('Orders'[Order Date]) = SELECTEDVALUE('Parameter_Select_Year'[Value])))")

    def test_count_text_identifier_uses_counta_not_numeric_count(self):
        dax = translate_wrapped_period_aggregate({'source_formula': 'COUNT([Calculation_42])'}, {'[Calculation_42]': self.child})
        self.assertIn("COUNTA('Orders'[Customer ID])", dax)

    def test_avg_period_row_aggregate_supported(self):
        row = {**self.child, 'source_formula': 'IF YEAR([Order Date]) = [Parameters].[Parameter 1] THEN [Sales] END'}
        row['referenced_fields'] = [self.child['referenced_fields'][0], {**self.child['referenced_fields'][1], 'target_column': 'Sales', 'target_reference': "'Orders'[Sales]"}]
        dax = translate_wrapped_period_aggregate({'source_formula': 'AVG([Calculation_42])'}, {'[Calculation_42]': row})
        self.assertIn("AVERAGE('Orders'[Sales])", dax)

    def test_extra_expression_after_aggregate_is_not_accepted(self):
        from period_comparison import translate_period_aggregate
        formula = 'COUNTD(IF YEAR([Order Date]) = [Parameters].[Parameter 1] THEN [Customer ID] END) + 100'
        self.assertIsNone(translate_period_aggregate(formula, self.child['referenced_fields'], self.child['referenced_parameters']))

    def test_parameter_default_year_preserved_for_empty_slicer(self):
        child = {**self.child}
        child['referenced_parameters'] = [{**self.child['referenced_parameters'][0],
            'default_value': 2023, 'allowed_values': [2020, 2021, 2022, 2023]}]
        dax = translate_wrapped_period_aggregate({'source_formula': 'COUNTD([Calculation_42])'}, {'[Calculation_42]': child})
        self.assertIn("IF(HASONEVALUE('Parameter_Select_Year'[Value])", dax)
        self.assertIn("IF(ISFILTERED('Parameter_Select_Year'[Value]), BLANK(), 2023)", dax)

    def test_invalid_default_not_used(self):
        child = {**self.child}
        child['referenced_parameters'] = [{**self.child['referenced_parameters'][0],
            'default_value': 2027, 'allowed_values': [2020, 2021, 2022, 2023]}]
        dax = translate_wrapped_period_aggregate({'source_formula': 'COUNTD([Calculation_42])'}, {'[Calculation_42]': child})
        self.assertIn("SELECTEDVALUE('Parameter_Select_Year'[Value])", dax)
        self.assertNotIn('2027', dax)

    def test_no_conversion_without_aggregation(self):
        self.assertIsNone(translate_wrapped_period_aggregate({'source_formula': '[Calculation_42]'}, {'[Calculation_42]': self.child}))

    def test_mismatched_tables_stays_review(self):
        child = dict(self.child)
        child['referenced_fields'] = [dict(self.child['referenced_fields'][0]), {**self.child['referenced_fields'][1], 'target_table': 'Customers'}]
        self.assertIsNone(translate_wrapped_period_aggregate({'source_formula': 'COUNTD([Calculation_42])'}, {'[Calculation_42]': child}))

    def test_candidate_not_dependent_on_scalar_measure(self):
        consumer = {'source_calculation_id': '[Aggregate]', 'source_formula': 'COUNTD([Calculation_42])', 'translation_status': 'REVIEW_REQUIRED', 'dependencies': [{'source_calculation_id': '[Calculation_42]'}]}
        plan = {'workbooks': [{'calculations': [self.child, consumer]}]}
        result = add_period_comparison_candidates(plan)
        self.assertEqual(len(result), 1)
        self.assertTrue(consumer['contextual_candidate']['source_aggregation_inlined'])

if __name__ == '__main__':
    unittest.main()

class PeriodDifferenceTests(WrappedPeriodAggregateTests):
    def test_difference_of_distinct_counts(self):
        from period_comparison import translate_period_distinct_count_difference
        cy = self.child
        py = {**self.child, 'source_calculation_id': '[Previous]', 'source_formula': 'IF YEAR([Order Date]) = [Parameters].[Parameter 1] - 1 THEN [Customer ID] END'}
        form = '(COUNTD([Calculation_42]) - COUNTD([Previous])) / COUNTD([Previous])'
        result = translate_period_distinct_count_difference({'source_formula': form}, {'[Calculation_42]': cy, '[Previous]': py})
        self.assertIn('DIVIDE(', result)
        self.assertIn(' - 1', result)

    def test_mismatched_denominator_is_not_rewritten(self):
        from period_comparison import translate_period_distinct_count_difference
        formula = '(COUNTD([Calculation_42]) - COUNTD([Previous])) / COUNTD([Other])'
        self.assertIsNone(translate_period_distinct_count_difference({'source_formula': formula}, {'[Calculation_42]': self.child}))


class PeriodSumPerCustomerTests(unittest.TestCase):
    def test_matching_year_aggregate_ratio(self):
        from period_comparison import translate_period_sum_per_distinct
        base = WrappedPeriodAggregateTests(); base.setUp()
        sale = dict(base.child, source_calculation_id="[SalesRow]", source_formula="IF YEAR([Order Date]) = [Parameters].[Parameter 1] THEN [Sales] END")
        sale["referenced_fields"] = [base.child["referenced_fields"][0], dict(base.child["referenced_fields"][1], target_column="Sales", target_reference="'Orders'[Sales]")]
        source = {"[SalesRow]": sale, "[Calculation_42]": base.child}
        dax = translate_period_sum_per_distinct({"source_formula":"SUM([SalesRow]) / COUNTD([Calculation_42])"}, source)
        self.assertIn("DIVIDE(", dax)
        self.assertIn("SUM('Orders'[Sales])", dax)
        self.assertIn("DISTINCTCOUNTNOBLANK('Orders'[Customer ID])", dax)

    def test_period_mismatch_refused(self):
        from period_comparison import translate_period_sum_per_distinct
        base = WrappedPeriodAggregateTests(); base.setUp()
        sale = dict(base.child, source_formula="IF YEAR([Order Date]) = [Parameters].[Parameter 1]-1 THEN [Sales] END")
        sale["referenced_fields"] = [base.child["referenced_fields"][0], dict(base.child["referenced_fields"][1], target_column="Sales", target_reference="'Orders'[Sales]")]
        self.assertIsNone(translate_period_sum_per_distinct({"source_formula":"SUM([SalesRow]) / COUNTD([Calculation_42])"}, {"[SalesRow]": sale, "[Calculation_42]":base.child}))

    def test_unbound_period_refused(self):
        from period_comparison import translate_period_sum_per_distinct
        base = WrappedPeriodAggregateTests();base.setUp()
        bad = dict(base.child, referenced_parameters=[])
        self.assertIsNone(translate_period_sum_per_distinct({"source_formula":"SUM([Calculation_42]) / COUNTD([Calculation_42])"}, {"[Calculation_42]":bad}))
