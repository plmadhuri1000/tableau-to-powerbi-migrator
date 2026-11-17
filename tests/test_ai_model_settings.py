"""Generic cloud provider selection and failure-handling regression tests."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import ai_client


class ModelSelectionTests(unittest.IsolatedAsyncioTestCase):
    async def test_gemini_model_environment_is_used(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {
            'TABLEAU_MIGRATION_AI_PROVIDER': 'gemini',
            'GEMINI_MODEL': 'gemini-test-model',
            'TABLEAU_MIGRATION_AI_CACHE': 'false',
            'TABLEAU_MIGRATION_AI_CACHE_DIR': tmp,
            'TABLEAU_MIGRATION_AI_RETRIES': '0',
        }):
            with patch.dict(os.environ, {}, clear=False):
                os.environ.pop('TABLEAU_MIGRATION_AI_MODEL', None)
                with patch.object(ai_client, '_call_gemini_once', AsyncMock(return_value='ok')) as call:
                    self.assertEqual(await ai_client._call_copilot_async('system','user'), 'ok')
                    self.assertEqual(call.await_args.kwargs['model'], 'gemini-test-model')

    async def test_permanent_error_does_not_retry(self):
        class PermanentError(Exception):
            code = 404
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {
            'TABLEAU_MIGRATION_AI_PROVIDER': 'gemini',
            'TABLEAU_MIGRATION_AI_CACHE': 'false',
            'TABLEAU_MIGRATION_AI_CACHE_DIR': tmp,
            'TABLEAU_MIGRATION_AI_RETRIES': '3',
            'TABLEAU_MIGRATION_AI_RETRY_BACKOFF_SECONDS': '0',
        }):
            with patch.object(ai_client, '_call_gemini_once', AsyncMock(side_effect=PermanentError('unavailable'))) as call:
                with self.assertRaises(PermanentError):
                    await ai_client._call_copilot_async('system','user')
                self.assertEqual(call.await_count, 1)

    def test_transient_errors_remain_retryable(self):
        for code in (429, 500, 503):
            with self.subTest(code=code):
                err = type('TransientError', (Exception,), {'code': code})()
                self.assertFalse(ai_client._non_retryable_provider_error(err))
