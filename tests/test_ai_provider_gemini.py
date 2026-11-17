import asyncio
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import ai_client

class ProviderTests(unittest.IsolatedAsyncioTestCase):
    async def test_gemini_selected_and_cached(self):
        with tempfile.TemporaryDirectory() as td, patch.dict(os.environ, {
            "TABLEAU_MIGRATION_AI_PROVIDER": "gemini",
            "TABLEAU_MIGRATION_AI_MODEL": "gemini-3.1-flash-lite",
            "TABLEAU_MIGRATION_AI_CACHE": "true",
            "TABLEAU_MIGRATION_AI_CACHE_DIR": td,
            "TABLEAU_MIGRATION_AI_RETRIES": "0",
        }):
            with patch.object(ai_client, "_call_gemini_once", AsyncMock(return_value="{}")) as mock:
                self.assertEqual(await ai_client._call_copilot_async("a", "b"), "{}")
                self.assertEqual(await ai_client._call_copilot_async("a", "b"), "{}")
                self.assertEqual(mock.await_count, 1)
                self.assertEqual(ai_client.get_ai_provenance_events()[-1]["provider"], "gemini")

    def test_provider_scoped_cache(self):
        self.assertNotEqual(ai_client._cache_key("x", "m", "gemini"),
                            ai_client._cache_key("x", "m", "copilot"))
