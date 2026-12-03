"""Measurement receipts must never turn unlike runs into an efficiency claim."""
import unittest

from night_signal_vision_measurement import comparison


class ComparisonTest(unittest.TestCase):
    def test_matches_only_measured_complete_and_identical_validated_work(self):
        baseline = {"issue_date": "2026-12-04", "packet_sha256": "p", "evidence_sha256": "e",
                    "validated_decisions_sha256": "d", "run_id": "1", "mode": "full",
                    "validated_review": True, "pending_events": 0, "measured": True, "prompt_tokens": 100,
                    "completion_tokens": 20, "calls_started": 4, "review_elapsed_seconds": 10}
        updated = {**baseline, "run_id": "2", "prompt_tokens": 90}
        self.assertEqual(comparison(baseline, updated)["delta"]["prompt_tokens"], -10)
        for field, value in (("measured", False), ("pending_events", 1), ("mode", "continuation"),
                             ("packet_sha256", "other"), ("validated_decisions_sha256", "other"),
                             ("run_id", "1"), ("prompt_tokens", None)):
            with self.subTest(field=field):
                self.assertEqual(comparison(baseline, {**updated, field: value})["status"], "unproven")


if __name__ == "__main__":
    unittest.main()
