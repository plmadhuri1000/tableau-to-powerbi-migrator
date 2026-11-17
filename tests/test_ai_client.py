import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import ai_client


class AiClientTests(unittest.IsolatedAsyncioTestCase):
    async def test_successful_responses_are_cached_by_prompt(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(
            os.environ,
            {
                "TABLEAU_MIGRATION_AI_CACHE": "true",
                "TABLEAU_MIGRATION_AI_CACHE_DIR": temp,
                "TABLEAU_MIGRATION_AI_RETRIES": "0",
                "TABLEAU_MIGRATION_AI_PROVIDER": "copilot",
            },
            clear=False,
        ):
            mock_call = AsyncMock(return_value='{"ok": true}')
            with patch.object(ai_client, "_call_copilot_once", mock_call):
                first = await ai_client._call_copilot_async("system", "user")
                second = await ai_client._call_copilot_async("system", "user")

            self.assertEqual(first, second)
            self.assertEqual(mock_call.await_count, 1)
            self.assertEqual(len(list(Path(temp).glob("*.txt"))), 1)

    async def test_transient_failure_is_retried(self):
        with patch.dict(
            os.environ,
            {
                "TABLEAU_MIGRATION_AI_CACHE": "false",
                "TABLEAU_MIGRATION_AI_RETRIES": "2",
                "TABLEAU_MIGRATION_AI_PROVIDER": "copilot",
                "TABLEAU_MIGRATION_AI_RETRY_BACKOFF_SECONDS": "0",
            },
            clear=False,
        ):
            mock_call = AsyncMock(
                side_effect=[RuntimeError("temporary 1"), RuntimeError("temporary 2"), "ok"]
            )
            with patch.object(ai_client, "_call_copilot_once", mock_call):
                result = await ai_client._call_copilot_async("system", "user")

            self.assertEqual(result, "ok")
            self.assertEqual(mock_call.await_count, 3)


if __name__ == "__main__":
    unittest.main()

class AiGovernanceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        ai_client.reset_ai_provenance()

    def test_global_policy_preserves_source_names(self):
        prompt = ai_client._combined_prompt("You are a test agent.", "Do work")
        self.assertIn("Preserve every source-facing Tableau dashboard and worksheet name EXACTLY", prompt)
        self.assertIn("deterministic evidence wins", prompt)
        self.assertIn("REVIEW_REQUIRED", prompt)

    async def test_provenance_records_cache_hit_without_prompt_content(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(
            os.environ,
            {
                "TABLEAU_MIGRATION_AI_CACHE": "true",
                "TABLEAU_MIGRATION_AI_CACHE_DIR": temp,
                "TABLEAU_MIGRATION_AI_RETRIES": "0",
                "TABLEAU_MIGRATION_AI_PROVIDER": "copilot",
            },
            clear=False,
        ):
            mock_call = AsyncMock(return_value='{"ok": true}')
            with patch.object(ai_client, "_call_copilot_once", mock_call):
                await ai_client._call_copilot_async("You are Agent X.", "secret payload")
                await ai_client._call_copilot_async("You are Agent X.", "secret payload")

        events = ai_client.get_ai_provenance_events()
        self.assertEqual(len(events), 2)
        self.assertFalse(events[0]["cache_hit"])
        self.assertTrue(events[1]["cache_hit"])
        self.assertEqual(events[0]["policy_version"], ai_client.AI_POLICY_VERSION)
        self.assertNotIn("secret payload", json.dumps(events))
        summary = ai_client.get_ai_provenance_summary()
        self.assertEqual(summary["call_count"], 2)
        self.assertEqual(summary["cache_hits"], 1)
