import asyncio
import unittest
from unittest import mock

import ai_client


class _Quota(Exception):
    def __init__(self, message, code=429):
        super().__init__(message)
        self.code = code


PER_MINUTE = (
    "429 RESOURCE_EXHAUSTED. You exceeded your current quota, please check your "
    "plan and billing details. limit: 15, Generate content requests per minute "
    "limit exceeded. Please retry in 38.5s."
)
PER_DAY = "429 RESOURCE_EXHAUSTED. Quota exceeded for metric PerDay limit: 1500"


class RateLimitClassificationTests(unittest.TestCase):
    def test_per_minute_429_is_rate_limited_not_daily(self):
        error = _Quota(PER_MINUTE)
        self.assertTrue(ai_client._is_rate_limited(error))
        self.assertFalse(ai_client._is_daily_quota(error))

    def test_daily_quota_is_flagged(self):
        self.assertTrue(ai_client._is_daily_quota(_Quota(PER_DAY)))

    def test_server_retry_delay_is_read(self):
        self.assertEqual(ai_client._server_retry_delay(_Quota(PER_MINUTE)), 38.5)


class RetryLoopTests(unittest.TestCase):
    def _run_with_responses(self, responses):
        calls = []
        sleeps = []

        async def fake_once(prompt, *, model, timeout_seconds):
            calls.append(1)
            item = responses.pop(0)
            if isinstance(item, Exception):
                raise item
            return item

        async def fake_sleep(delay):
            sleeps.append(delay)

        env = {
            "TABLEAU_MIGRATION_AI_RETRIES": "0",
            "TABLEAU_MIGRATION_AI_RATE_LIMIT_WAIT_SECONDS": "1",
            "TABLEAU_MIGRATION_AI_RATE_LIMIT_RETRIES": "8",
            "TABLEAU_MIGRATION_AI_CACHE": "0",
        }
        with mock.patch.dict("os.environ", env), \
             mock.patch.object(ai_client, "_call_gemini_once", fake_once), \
             mock.patch.object(ai_client, "_ai_provider", return_value="gemini"), \
             mock.patch.object(ai_client, "_read_cache", return_value=None), \
             mock.patch.object(ai_client, "_write_cache", lambda *a, **k: None), \
             mock.patch.object(ai_client, "_record_ai_event", lambda *a, **k: None), \
             mock.patch.object(ai_client.asyncio, "sleep", fake_sleep):
            result = asyncio.run(ai_client._call_copilot_async("sys", "user"))
        return result, len(calls), sleeps

    def test_recovers_after_per_minute_limits(self):
        result, n, sleeps = self._run_with_responses(
            [_Quota(PER_MINUTE), _Quota(PER_MINUTE), "ok"]
        )
        self.assertEqual(result, "ok")
        self.assertEqual(n, 3)
        self.assertGreaterEqual(min(sleeps), 39.0)

    def test_daily_quota_fails_fast(self):
        with self.assertRaises(_Quota):
            self._run_with_responses([_Quota(PER_DAY)])


if __name__ == "__main__":
    unittest.main()


class OverloadTests(unittest.TestCase):
    def test_503_unavailable_is_overload_not_daily_quota(self):
        error = _Quota("503 UNAVAILABLE. This model is currently experiencing high demand.", code=503)
        self.assertTrue(ai_client._is_overloaded(error))
        self.assertFalse(ai_client._is_daily_quota(error))

    def test_recovers_after_overload(self):
        responses = [_Quota("503 UNAVAILABLE high demand", code=503), "ok"]
        self.assertEqual(RetryLoopTests()._run_with_responses(responses)[0], "ok")
