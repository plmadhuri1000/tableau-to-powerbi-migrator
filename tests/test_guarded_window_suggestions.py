import copy
import unittest
from src.dax_review_resolver import (
    WINDOW_ADDRESSING_REVIEW_REASON,
    add_guarded_window_comparison_candidates,
    safe_validated_candidate,
)


class GuardedWindowSuggestionTests(unittest.TestCase):
    def make_input(self, formula, source_id='[Calculation_1]', month=False, token='wk'):
        if month:
            token = 'mn'
        calc = {
            'source_calculation_id': '[Calculation_2]', 'source_calculation_name': 'Example',
            'source_formula': formula, 'translation_status': 'REVIEW_REQUIRED',
            'dependencies': [{'source_calculation_id': source_id, 'target_reference': '[Sales]'}]
        }
        visual = {
            'source_worksheet_name': 'Example',
            'source_visual_evidence': {
                'rows': 'source.[usr:Calculation_2:qk]',
                'column_axis': {
                    'binding_kind': 'FIELD', 'binding_status': 'PLANNED',
                    'source_role': 'dimension', 'aggregation_token': token,
                    'target_table': 'Orders', 'target_column': 'Order Date',
                    'target_reference': "'Orders'[Order Date]"
                }
            },
            'target_context': {'calculations': [{'source_calculation_id': '[Calculation_2]'}]}
        }
        return ({'workbooks': [{'workbook_name': 'W', 'calculations': [calc]}]},
                {'workbooks': [{'workbook_name': 'W', 'visuals': [visual]}]})

    def test_window_extrema_is_flagged_candidate_never_proven(self):
        formula = 'IF SUM([Calculation_1]) = WINDOW_MAX(SUM([Calculation_1])) THEN SUM([Calculation_1]) ELSEIF SUM([Calculation_1]) = WINDOW_MIN(SUM([Calculation_1])) THEN SUM([Calculation_1]) END'
        dax, visual = self.make_input(formula, month=True)
        found = add_guarded_window_comparison_candidates(dax, visual)
        self.assertEqual(len(found), 1)
        calc = dax['workbooks'][0]['calculations'][0]
        self.assertIn('MAXX', calc['review_suggestion_dax_expression'])
        self.assertIn('TableauMonthOfYear', calc['review_suggestion_context']['axis_reference'])
        self.assertIs(calc['review_suggestion_context']['semantic_equivalence_proven'], False)
        # A review suggestion must not be represented as validated executable DAX.
        self.assertNotIn('candidate_dax_expression', calc)
        self.assertNotIn('validation_status', calc)
        self.assertIn(WINDOW_ADDRESSING_REVIEW_REASON, calc['semantic_review_reasons'])
        # The generic safe-promotion path must not treat it as proven.
        self.assertFalse(safe_validated_candidate(calc, set())[0])

    def test_window_average_over_month_helper_not_raw_date(self):
        formula = "IF SUM([Calculation_1]) > WINDOW_AVG(SUM([Calculation_1])) THEN 'Above' ELSE 'Below' END"
        dax, visual = self.make_input(formula, month=True)
        found = add_guarded_window_comparison_candidates(dax, visual)
        self.assertEqual(len(found), 1)
        suggestion = dax['workbooks'][0]['calculations'][0]['review_suggestion_dax_expression']
        self.assertIn('AVERAGEX', suggestion)
        self.assertIn('TableauMonthOfYear', suggestion)

    def test_month_start_axis_uses_tmn_helper(self):
        formula = "IF SUM([Calculation_1]) > WINDOW_AVG(SUM([Calculation_1])) THEN 'Above' ELSE 'Below' END"
        dax, visual = self.make_input(formula, token='tmn')
        self.assertEqual(len(add_guarded_window_comparison_candidates(dax, visual)), 1)
        self.assertIn('TableauMonth]', dax['workbooks'][0]['calculations'][0]['review_suggestion_dax_expression'])

    def test_dependency_identity_must_match(self):
        formula = "IF SUM([Calculation_wrong]) > WINDOW_AVG(SUM([Calculation_wrong])) THEN 'Above' ELSE 'Below' END"
        dax, visual = self.make_input(formula, month=True)
        self.assertEqual(add_guarded_window_comparison_candidates(dax, visual), [])

    def test_missing_axis_blocks_suggestion(self):
        formula = "IF SUM([Calculation_1]) > WINDOW_AVG(SUM([Calculation_1])) THEN 'Above' ELSE 'Below' END"
        dax, visual = self.make_input(formula, month=True)
        visual['workbooks'][0]['visuals'][0]['source_visual_evidence']['column_axis'] = {}
        self.assertEqual(add_guarded_window_comparison_candidates(dax, visual), [])

    def test_week_grain_is_blocked_no_helper_is_guessed(self):
        # No WEEK helper is used for windows: a week axis would silently fall
        # back to the raw date, changing the window granularity.
        formula = "IF SUM([Calculation_1]) > WINDOW_AVG(SUM([Calculation_1])) THEN 'Above' ELSE 'Below' END"
        dax, visual = self.make_input(formula, token='wk')
        self.assertEqual(add_guarded_window_comparison_candidates(dax, visual), [])
        self.assertNotIn('review_suggestion_dax_expression', dax['workbooks'][0]['calculations'][0])
