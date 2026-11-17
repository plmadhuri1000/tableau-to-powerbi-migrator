import json
import unittest
from unittest.mock import patch
from src import visual_agent

class VisualAgentHardeningTests(unittest.TestCase):
    def test_invalid_batch_size(self):
        for size in (0, -1, True):
            with self.assertRaises(ValueError):
                list(visual_agent.chunks([1], size))

    def test_duplicate_keys_rejected(self):
        answer = {'visual_decisions': []}
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            visual_agent.parse_visual_batch_response(json.dumps(answer), [{'visual_key': 'x'}, {'visual_key': 'x'}])

    def test_transient_provider_error_not_split(self):
        with patch.object(visual_agent, 'build_visual_batch_prompt', return_value='prompt'), patch.object(visual_agent, 'build_visual_system_prompt', return_value='system'):
            called = []
            def fail(system, prompt):
                called.append(1)
                raise RuntimeError('temporary connection reset')
            with self.assertRaises(RuntimeError):
                visual_agent.run_visual_batch_resilient('W', [{'visual_key':'x'},{'visual_key':'y'}], fail)
            self.assertEqual(len(called), 2)

    def test_quota_error_not_retried(self):
        calls = []
        with patch.object(visual_agent, 'build_visual_batch_prompt', return_value='prompt'), patch.object(visual_agent, 'build_visual_system_prompt', return_value='system'):
            def fail(*_):
                calls.append(1)
                raise RuntimeError('429 quota exhausted')
            with self.assertRaises(RuntimeError):
                visual_agent.run_visual_batch('W',[{'visual_key':'x'}],fail)
        self.assertEqual(len(calls),1)
