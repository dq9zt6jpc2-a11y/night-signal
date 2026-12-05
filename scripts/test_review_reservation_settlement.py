"""Prove transient reserves wait for settlement without retrying the provider."""
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import json
from pathlib import Path
import tempfile
from threading import Event
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

import night_signal_independent_editor as editor
from night_signal_model_budget import Budget, LOCAL_DAILY, ResourceDeferred


class ReviewReservationSettlementTest(unittest.TestCase):
    def scenario(self, outcome):
        entered = Event()
        reserve_blocked = Event()
        release = Event()
        calls = []
        day = "2026-12-05"
        payload = "x" * 5000

        class ObservableBudget(Budget):
            def reserve(self, *args):
                try:
                    return super().reserve(*args)
                except ResourceDeferred as exc:
                    if exc.reason_code == "local_free_resource_reserve":
                        reserve_blocked.set()
                    raise

        def provider(request, timeout):
            calls.append((json.loads(request.data), timeout))
            if len(calls) == 1:
                entered.set()
                self.assertTrue(release.wait(3))
                if outcome in {"provider", "transport"}:
                    status = 429 if outcome == "provider" else 503
                    raise HTTPError(request.full_url, status, "test-only response", None, BytesIO(b""))
            completion = 920 if outcome == "budget" else 100
            data = {"result": {"usage": {"prompt_tokens": 4000 if outcome == "budget" else 600, "completion_tokens": completion},
                "choices": [{"finish_reason": "stop", "message": {"content": '{"decision":"test"}'}}]}}
            return BytesIO(json.dumps(data).encode())

        with tempfile.TemporaryDirectory() as directory:
            budget = ObservableBudget(Path(directory) / "usage.json", LOCAL_DAILY - 100_000_000,
                                      day=day, day_clock=lambda: day,
                                      seconds=100.25 if outcome == "deadline" else 780)
            with patch.object(editor, "urlopen", provider), ThreadPoolExecutor(max_workers=2) as pool:
                infer = editor.cloudflare_inference("0" * 32, "test-only", budget=budget)
                first = pool.submit(infer, "Test", payload)
                try:
                    self.assertTrue(entered.wait(3))
                    second = pool.submit(infer, "Test", payload)
                    self.assertTrue(reserve_blocked.wait(3))
                    self.assertFalse(second.done())
                    self.assertEqual(len(calls), 1)
                    if outcome == "deadline":
                        with self.assertRaises(ResourceDeferred) as ctx:
                            second.result(timeout=3)
                        self.assertEqual(ctx.exception.reason_code, "inference_time_reserve")
                finally:
                    release.set()
                if outcome == "provider":
                    with self.assertRaises(ResourceDeferred) as ctx:
                        first.result(timeout=3)
                    self.assertEqual(ctx.exception.reason_code, "provider_rate_limited")
                elif outcome == "transport":
                    with self.assertRaises(editor.ProviderTransportError):
                        first.result(timeout=3)
                    self.assertEqual(budget.estimated, 1)
                else:
                    self.assertEqual(first.result(timeout=3), {"decision": "test"})
                if outcome == "success":
                    self.assertEqual(second.result(timeout=3), {"decision": "test"})
                    self.assertEqual(len(calls), 2)
                    self.assertEqual(budget.reported, 2)
                else:
                    with self.assertRaises(ResourceDeferred) as ctx:
                        second.result(timeout=3)
                    expected = {"provider": "provider_rate_limited", "deadline": "inference_time_reserve"}.get(
                        outcome, "local_free_resource_reserve"
                    )
                    self.assertEqual(ctx.exception.reason_code, expected)
                    self.assertEqual(len(calls), 1)
                self.assertFalse(budget.reserved)
                self.assertLessEqual(budget.prior + budget.used, LOCAL_DAILY)

    def test_uses_available_capacity_only_after_actual_usage_settles(self):
        self.scenario("success")

    def test_keeps_hard_budget_for_genuinely_unaffordable_request(self):
        self.scenario("budget")

    def test_does_not_retry_provider_on_a_shared_rate_limit(self):
        self.scenario("provider")


    def test_unknown_transport_usage_remains_charged_and_wakes_waiter(self):
        self.scenario("transport")

    def test_waiter_obeys_the_same_wall_clock_reserve_without_active_settlement(self):
        self.scenario("deadline")


if __name__ == "__main__":
    unittest.main()
