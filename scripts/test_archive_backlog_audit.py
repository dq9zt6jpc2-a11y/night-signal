import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from night_signal_archive_backlog_audit import BASELINE,reconcile


class ReceiptTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.day="2026-11-29"
        self.dest=self.root/"archive-recovery/corrected"/self.day
        self.prefix=f"corrections/{self.day}/"
        self.put(BASELINE, {"contract":"night-signal-archive-recovery-backlog-v1",
                           "pending_count":2,"dates":[{"date":self.day,
                               "original_review_commit":"abc","pending":[{"request":"r","event":"1"},{"request":"r","event":"2"}]}],
                           "older_review_audit":[{"d":"2026-07-15","status":"review_unavailable"}]})
        self.put(self.dest/"issue.json", {"issue_date":self.day,"cards":[{}],"pending_editorial_events":[{"request_id":"r","event_id":"2"}]})
        self.put(self.dest/"preflight.json", {"issue_date":self.day,"source_commit":"abc","previous_pending":2,"remaining_pending":1,"corrected_cards":1,"archive_render_verified":True})
        files=[self.prefix+"index.html",self.prefix+"correction.html"]
        for f in files:
            p=self.root/"site"/f
            p.parent.mkdir(parents=True,exist_ok=True)
            p.write_text("placeholder")
        self.receipt={"issue_date":self.day,"issue_sha256":hashlib.sha256((self.dest/"issue.json").read_bytes()).hexdigest(),
                      "reader_publication_verified":True,"verified_at_jst":"2026-12-02T09:30:00+09:00","latest_issue":"2026-12-01",
                      "verified_pages":2,"verified_files":files,"workflow_run_id":"1","pages_run_id":"2"}
        self.put(self.dest/"reader-verification.json",self.receipt)

    def put(self,path,obj):
        p=self.root/path
        p.parent.mkdir(parents=True,exist_ok=True)
        p.write_text(json.dumps(obj),encoding="utf-8")

    def test_verified_reader_counts_only_one(self):
        r=reconcile(self.root)
        self.assertEqual(r["reader_verified_resolved"],1)
        self.assertFalse(r["all_audited_history_complete"])
        self.assertEqual(r["older_review_unavailable"],["2026-07-15"])

    def test_fully_resolved_without_pending_field(self):
        # The editor intentionally omits the field in a complete issue.
        p=self.dest/"issue.json"
        self.put(p,{"issue_date":self.day,"cards":[{}]})
        self.put(self.dest/"preflight.json",{"issue_date":self.day,"source_commit":"abc",
                 "previous_pending":2,"remaining_pending":0,"corrected_cards":1,"archive_render_verified":True})
        self.receipt["issue_sha256"]=hashlib.sha256(p.read_bytes()).hexdigest()
        self.put(self.dest/"reader-verification.json",self.receipt)
        report=reconcile(self.root)
        self.assertEqual(report["reader_verified_resolved"],2)
        self.assertTrue(report["all_known_backlog_reader_verified"])
        self.assertFalse(report["all_audited_history_complete"])

    def test_missing_receipt(self):
        (self.dest/"reader-verification.json").unlink()
        self.assertEqual(reconcile(self.root)["reader_verified_resolved"],0)

    def test_stale_receipt(self):
        self.receipt["issue_sha256"]="bad"
        self.put(self.dest/"reader-verification.json",self.receipt)
        self.assertEqual(reconcile(self.root)["reader_verified_resolved"],0)

    def test_unverified_page(self):
        self.receipt["verified_files"].pop()
        self.receipt["verified_pages"]=1
        self.put(self.dest/"reader-verification.json",self.receipt)
        self.assertEqual(reconcile(self.root)["reader_verified_resolved"],0)

    def test_pending_added_or_changed(self):
        p=self.dest/"issue.json"
        self.put(p,{"issue_date":self.day,"cards":[{}],"pending_editorial_events":[{"request_id":"other","event_id":"2"}]})
        self.receipt["issue_sha256"]=hashlib.sha256(p.read_bytes()).hexdigest()
        self.put(self.dest/"reader-verification.json",self.receipt)
        self.assertEqual(reconcile(self.root)["reader_verified_resolved"],0)


if __name__=="__main__":
    unittest.main()
