import unittest
from unittest.mock import patch
from src import dax_agent, visual_agent


class AgentBatchIsolationTests(unittest.TestCase):
    def test_dax_splits_invalid_batch_and_preserves_all(self):
        items = [{"calculation_key": str(i)} for i in range(4)]
        def fake(_context, batch, _call):
            if len(batch) > 1:
                raise ValueError("batch coverage mismatch")
            return [{"calculation_key": batch[0]["calculation_key"]}]
        with patch.object(dax_agent, "run_dax_batch", fake):
            result = dax_agent.run_dax_batch_resilient({}, items, None)
        self.assertEqual([r["calculation_key"] for r in result], [str(i) for i in range(4)])

    def test_dax_does_not_split_provider_failure(self):
        with patch.object(dax_agent, "run_dax_batch", side_effect=RuntimeError("quota")) as call:
            with self.assertRaises(RuntimeError):
                dax_agent.run_dax_batch_resilient({}, [{"calculation_key": "x"}, {"calculation_key": "y"}], None)
        self.assertEqual(call.call_count, 1)

    def test_visual_splits_invalid_batch_and_preserves_all(self):
        items = [{"visual_key": str(i)} for i in range(4)]
        def fake(_name, batch, _call):
            if len(batch) > 1:
                raise ValueError("Visual Agent batch failed after retry: coverage mismatch")
            return [{"visual_key": batch[0]["visual_key"]}]
        with patch.object(visual_agent, "run_visual_batch", fake):
            result = visual_agent.run_visual_batch_resilient("WB", items, None)
        self.assertEqual([r["visual_key"] for r in result], [str(i) for i in range(4)])

    def test_visual_does_not_split_quota_failure(self):
        with patch.object(visual_agent, "run_visual_batch", side_effect=ValueError("429 quota exhausted")) as call:
            with self.assertRaises(ValueError):
                visual_agent.run_visual_batch_resilient("WB", [{"visual_key": "x"}, {"visual_key": "y"}], None)
        self.assertEqual(call.call_count, 1)
