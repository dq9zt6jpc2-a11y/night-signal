import copy
import json
import unittest

from night_signal_first_release_recovery import CONTRACT, digest, replay


class TestFirstReleaseRecovery(unittest.TestCase):
    def setUp(self):
        self.issue = "2026-12-11"
        def event(key):
            return {"event_id": key, "decision": "publish", "items": [{"title": key}]}
        self.original = {"contract": "codex-plus-editor-v2", "issue_date": self.issue, "evidence_sha256": "a" * 64,
                         "evaluation": {"provider": "cloudflare-workers-ai"}, "responses": [
                             {"request_id": "r", "response": {"events": [event("one"), event("two"), event("keep")]}}
                         ]}
        self.raw = self.encode(self.original)
        self.expected = copy.deepcopy(self.original)
        self.expected["responses"][0]["response"]["events"][:2] = [
            {"event_id": "one", "decision": "no_material_update", "items": []},
            {"event_id": "two", "decision": "pending_validation", "items": [], "reason": "unsafe summary"},
        ]
        self.request = {"contract": CONTRACT, "issue_date": self.issue, "failed_run_id": "123", "source_run_id": "456",
                        "evidence_sha256": "a" * 64, "original_review_sha256": digest(self.raw),
                        "corrected_review_sha256": digest(self.encode(self.expected)), "changes": [
                            {"request_id": "r", "event_id": "one", "decision": "no_material_update"},
                            {"request_id": "r", "event_id": "two", "decision": "pending_validation",
                             "reason": "unsafe summary"}]}
        self.feedback = {"status": "failed", "failed_stage": "gates", "issue_date": self.issue,
                         "workflow_run_id": "123", "independent_run_id": "456",
                         "submitted_evidence_sha256": "a" * 64, "submitted_review_sha256": digest(self.raw),
                         "validator_log_tail": "detail page appears copied from previous day: fixture"}

    def encode(self, value):
        return json.dumps(value, ensure_ascii=False).encode("utf-8")

    def test_two_events_preserve_sibling_and_original(self):
        self.assertEqual(replay(self.request, self.feedback, self.raw, self.issue), self.encode(self.expected))
        self.assertEqual(self.raw, self.encode(self.original))

    def test_altered_or_mismatched_original_fails(self):
        with self.assertRaisesRegex(ValueError, "original artifact binding"):
            replay(self.request, self.feedback, self.raw + b"\n", self.issue)

    def test_other_issue_or_stale_failure_fails(self):
        with self.assertRaisesRegex(ValueError, "different issue"):
            replay(self.request, self.feedback, self.raw, "2026-12-12")
        for key, value in (("status", "published"), ("workflow_run_id", "998"),
                           ("validator_log_tail", "not the scoped failure")):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "trusted failure"):
                replay(self.request, {**self.feedback, key: value}, self.raw, self.issue)

    def test_added_claim_and_positive_edit_fail(self):
        for change in ({**self.request["changes"][0], "items": [{"title": "new claim"}]},
                       {**self.request["changes"][0], "decision": "publish"}):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "bounded"):
                replay({**self.request, "changes": [change]}, self.feedback, self.raw, self.issue)

    def test_changed_result_or_duplicate_targets_fail(self):
        with self.assertRaisesRegex(ValueError, "independently checked digest"):
            replay({**self.request, "corrected_review_sha256": "b" * 64}, self.feedback, self.raw, self.issue)
        with self.assertRaisesRegex(ValueError, "duplicate"):
            replay({**self.request, "changes": self.request["changes"][:1] * 2}, self.feedback, self.raw, self.issue)


if __name__ == "__main__":
    unittest.main()
