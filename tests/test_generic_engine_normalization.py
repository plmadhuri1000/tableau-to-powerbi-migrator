"""Generic AI response contracts and credit-safe retries."""
import json
import unittest
from unittest.mock import patch
from src import visual_agent, dax_agent
from src.visual_type_contract import canonical_visual_type


class NativeVisualNormalizationTests(unittest.TestCase):
    def _decision(self, kind):
        return {"visual_key": "worksheet-1", "status": "PLANNED",
                "target_visual_type": kind, "title": "Proposed",
                "rationale": "native visual", "review_notes": []}

    def test_native_pbir_types_are_recognized(self):
        for value, expected in (("lineChart", "LINE_CHART"),
                                ("clusteredBarChart", "CLUSTERED_BAR_CHART"),
                                ("tableEx", "TABLE"), ("pivotTable", "MATRIX"),
                                ("line-clustered-column-combo-chart", "LINE_AND_CLUSTERED_COLUMN_CHART")):
            with self.subTest(value=value):
                result = visual_agent.parse_visual_batch_response(
                    json.dumps({"visual_decisions": [self._decision(value)]}),
                    [{"visual_key": "worksheet-1", "source_worksheet_name": "Original"}],
                )
                self.assertEqual(result[0]["target_visual_type"], expected)
                self.assertEqual(result[0]["title"], "Original")

    def test_unknown_chart_is_not_guessed(self):
        self.assertIsNone(canonical_visual_type("customNetworkGraph"))
        with self.assertRaisesRegex(ValueError, "Invalid target visual type"):
            visual_agent.parse_visual_batch_response(
                json.dumps({"visual_decisions": [self._decision("customNetworkGraph")]}),
                [{"visual_key": "worksheet-1"}],
            )

    def test_malformed_single_worksheet_is_review_only(self):
        with patch.object(visual_agent, "run_visual_batch", side_effect=ValueError("coverage mismatch")):
            decisions = visual_agent.run_visual_batch_resilient(
                "Any", [{"visual_key": "one", "source_worksheet_name": "Source"}], None)
        self.assertEqual(len(decisions), 1)
        self.assertIsNone(decisions[0]["target_visual_type"])
        self.assertEqual(decisions[0]["status"], "REVIEW_REQUIRED")
        plan = visual_agent.assemble_visual_plan(
            {"visual_key": "one", "source_worksheet_name": "Source", "review_reasons": []},
            decisions[0])
        self.assertEqual(plan["status"], "REVIEW_REQUIRED")
        self.assertIn("AI_VISUAL_RESPONSE_INVALID", plan["review_reasons"])

    def test_provider_value_error_does_not_trigger_split(self):
        with patch.object(visual_agent, "run_visual_batch", side_effect=ValueError("400 provider invalid request")) as call:
            with self.assertRaisesRegex(ValueError, "400 provider"):
                visual_agent.run_visual_batch_resilient("Any", [{"visual_key": "a"}, {"visual_key": "b"}], None)
        self.assertEqual(call.call_count, 1)


class DaxProviderRetriesTests(unittest.TestCase):
    def test_auth_and_quota_errors_do_not_retry(self):
        for message in ("429 RESOURCE_EXHAUSTED", "401 unauthorized"):
            with self.subTest(message=message):
                def model_call(*args):
                    raise ValueError(message)
                with patch.object(dax_agent, "build_dax_batch_prompt", return_value="prompt"):
                    with patch.object(dax_agent, "build_dax_system_prompt", return_value="system"):
                        with self.assertRaisesRegex(ValueError, message):
                            dax_agent.run_dax_batch({}, [{"calculation_key": "key"}], model_call)

    def test_provider_runtime_exception_preserves_type(self):
        calls = []
        def model_call(*args):
            calls.append(1)
            raise RuntimeError("503 unavailable")
        with patch.object(dax_agent, "build_dax_batch_prompt", return_value="prompt"):
            with patch.object(dax_agent, "build_dax_system_prompt", return_value="system"):
                with self.assertRaises(RuntimeError):
                    dax_agent.run_dax_batch({}, [{"calculation_key": "key"}], model_call)
        self.assertEqual(len(calls), 1)


if __name__ == "__main__":
    unittest.main()
