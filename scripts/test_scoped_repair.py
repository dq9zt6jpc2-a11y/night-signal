"""Failures must never authorize a broader or stale review replacement."""
import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import night_signal_scoped_repair as repair


class ScopedRepairTest(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        root = Path(workspace.name)
        self.original, self.packet, self.repaired = [root / name for name in ("old", "packet", "new")]
        self.issue = "2026-12-03"
        self.identity = {"issue_date": self.issue, "evidence_sha256": "a" * 64, "contract": "sealed"}
        self.events = [
            {"event_id": "g001", "decision": "publish", "items": [{"title": "なぜ重要か", "summary_points": ["元の事実"]}]},
            {"event_id": "g002", "decision": "pending_validation", "items": [], "reason": "no body"},
        ]
        self.review = {**self.identity, "evaluation": {"model": "test"},
                       "responses": [{"request_id": "r001", "response": {"events": self.events}}]}
        self.write(self.original, self.review)
        self.write(self.packet, {**self.identity, "requests": [
            {"request_id": "r001", "payload": {"events": [{"id": "g001"}, {"id": "g002"}]}}]})
        self.feedback = {**self.identity, "status": "failed", "workflow_run_id": "10",
                         "independent_run_id": "8", "submitted_evidence_sha256": "a" * 64,
                         "submitted_review_sha256": repair.sha(self.original), "failed_stage": "gates",
                         "validator_log_tail": "card headings are not reader-facing: なぜ重要か"}

    def write(self, path, payload):
        path.write_text(json.dumps(payload, ensure_ascii=False))

    def scope(self):
        return repair.scope(self.feedback, self.original, self.packet, "10", "8")

    def test_only_original_rejected_title_can_change(self):
        manifest = self.scope()
        self.assertEqual(manifest["targets"], [["r001", "g001"]])
        self.write(self.repaired, self.review)
        with self.assertRaises(ValueError):
            repair.verify_delta(manifest, self.original, self.repaired)
        self.events[0]["items"][0]["title"] = "電力契約を締結"
        self.write(self.repaired, self.review)
        repair.verify_delta(manifest, self.original, self.repaired)
        for index, field, value in ((0, "items", [{"title": "電力契約を締結", "summary_points": ["新しい事実"]}]),
                                    (1, "reason", "changed without permission")):
            changed = copy.deepcopy(self.review)
            changed["responses"][0]["response"]["events"][index][field] = value
            self.write(self.repaired, changed)
            with self.assertRaises(ValueError):
                repair.verify_delta(manifest, self.original, self.repaired)

    def test_stale_failure_and_unidentified_apply_failure_fail_closed(self):
        for key, value in (("workflow_run_id", "11"), ("submitted_review_sha256", "c" * 64),
                           ("submitted_evidence_sha256", "b" * 64)):
            with patch.dict(self.feedback, {key: value}), self.assertRaises(ValueError):
                self.scope()
        self.feedback.update(failed_stage="apply", rejected_requests=[
            {"request_id": "r001", "rejected_items": [{"event_id": "g001"}]}])
        self.assertEqual(self.scope()["targets"], [["r001", "g001"]])
        self.feedback["rejected_requests"][0]["missing_event_ids"] = ["g002"]
        with self.assertRaises(ValueError):
            self.scope()


if __name__ == "__main__":
    unittest.main()
