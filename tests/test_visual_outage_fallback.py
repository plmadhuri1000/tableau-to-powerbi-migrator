import unittest
from unittest.mock import patch
from src import visual_agent as v


class VisualOutageFallbackTests(unittest.TestCase):
    def test_transient_outage_only(self):
        self.assertTrue(v._transient_provider_outage(RuntimeError('503 UNAVAILABLE high demand')))
        self.assertFalse(v._transient_provider_outage(RuntimeError('429 quota exhausted')))
        self.assertFalse(v._transient_provider_outage(ValueError('invalid visual decision')))

    def test_outage_does_not_guess_chart(self):
        source = {'visual_key': 'V01', 'source_worksheet_name': 'Revenue', 'review_reasons': []}
        decision = v._outage_visual_decisions([source])[0]
        plan = v.assemble_visual_plan(source, decision)
        self.assertEqual(plan['status'], 'REVIEW_REQUIRED')
        self.assertIsNone(plan['target_visual_type'])
        self.assertIn('AI_PROVIDER_TEMPORARILY_UNAVAILABLE', plan['review_reasons'])

    def test_plan_continues_503_but_not_credentials(self):
        base = {'workbook_name':'WB', 'worksheets':[{'visual_key':'V01','source_worksheet_name':'One','review_reasons':[]}], 'dashboards':[]}
        with patch.object(v, 'build_visual_agent_input', return_value=base), patch.object(v, 'run_visual_batch_resilient', side_effect=RuntimeError('503 UNAVAILABLE')):
            result = v.plan_workbook_visuals({}, {}, {}, lambda *_: None)
        self.assertEqual(result['visuals'][0]['status'], 'REVIEW_REQUIRED')
        with patch.object(v, 'build_visual_agent_input', return_value=base), patch.object(v, 'run_visual_batch_resilient', side_effect=RuntimeError('401 unauthorized')):
            with self.assertRaises(RuntimeError):
                v.plan_workbook_visuals({}, {}, {}, lambda *_: None)
