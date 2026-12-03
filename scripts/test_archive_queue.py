"""An accepted archive request waits for a newer issue and exact prior correction."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from night_signal_archive_queue import ready, resume


class ArchiveQueueTest(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name)
        self.issue = "2026-12-02"
        self.rel = f"archive-corrections/{self.issue}/request.json"
        self.path = self.root / self.rel
        self.dest = self.root / "archive-recovery/corrected" / self.issue
        self.request = {"issue_date": self.issue, "contract": "night-signal-archive-correction-v1",
                        "delivery": "next_archive_window"}
        self.write(self.path, self.request)

    def write(self, path, obj):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(obj))

    def test_reviewed_request_waits_while_latest_and_never_reinstalls(self):
        self.assertEqual(list(ready(self.root, self.issue)), [])
        self.assertEqual(list(ready(self.root, "2026-12-03")), [self.rel])
        self.write(self.dest / "installation.json", {
            "request_sha256": hashlib.sha256(self.path.read_bytes()).hexdigest(),
            "trigger_sha": "a" * 40, "install_run_id": "3"})
        self.assertEqual(list(ready(self.root, "2026-12-03")), [])
        self.assertEqual(resume(self.root, "3"), (self.rel, "a" * 40))
        self.assertEqual(resume(self.root, "4"), ("", ""))
        self.write(self.dest / "reader-verification.json", {})
        self.assertEqual(resume(self.root, "3"), ("", ""))

    def test_followup_needs_exact_previous_issue_and_receipt(self):
        previous = self.dest / "issue.json"
        self.write(previous, {"issue_date": self.issue})
        self.request["expected_previous_issue_sha256"] = hashlib.sha256(previous.read_bytes()).hexdigest()
        self.write(self.path, self.request)
        self.assertEqual(list(ready(self.root, "2026-12-03")), [])
        self.write(self.dest / "reader-verification.json", {
            "issue_date": self.issue, "issue_sha256": "wrong", "reader_publication_verified": True})
        self.assertEqual(list(ready(self.root, "2026-12-03")), [])
        self.write(self.dest / "reader-verification.json", {
            "issue_date": self.issue, "issue_sha256": self.request["expected_previous_issue_sha256"],
            "reader_publication_verified": True})
        self.assertEqual(list(ready(self.root, "2026-12-03")), [self.rel])
        self.write(previous, {"issue_date": self.issue, "changed": True})
        self.assertEqual(list(ready(self.root, "2026-12-03")), [])


if __name__ == "__main__":
    unittest.main()
