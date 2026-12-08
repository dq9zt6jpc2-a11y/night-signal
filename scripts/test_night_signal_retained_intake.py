import copy
import tempfile
from pathlib import Path
import unittest

from night_signal_retained_intake import digest_event, overlay, strict, stage


class RetainedIntakeTest(unittest.TestCase):
    def setUp(self):
        self.review = {"responses":[{"request_id":"r", "response":{"events":[
            {"event_id":"a", "decision":"pending_validation", "items":[], "reason":"need source"},
            {"event_id":"b", "decision":"publish", "items":[{"title":"unchanged"}]},
        ]}}]}
        self.packet = {"requests":[{"request_id":"r","payload":{"events":[{"id":"a"},{"id":"b"}]}}]}
        self.old = self.review["responses"][0]["response"]["events"][0]
        self.change = {"request_id":"r","event_id":"a","previous_event_sha256":digest_event(self.old),
                       "reason":"same original announcement",
                       "replacement":{"event_id":"a","decision":"duplicate_previous_event","items":[]}}

    def test_only_named_event_can_change(self):
        before = copy.deepcopy(self.review)
        self.assertEqual(overlay(self.review,self.packet,[self.change]),{("r","a")})
        self.assertEqual(self.review["responses"][0]["response"]["events"][1],
                         before["responses"][0]["response"]["events"][1])

    def test_stale_event_rejected_even_when_ids_match(self):
        self.old["reason"] = "different retained draft"
        with self.assertRaisesRegex(ValueError,"retained event bytes"):
            overlay(self.review,self.packet,[self.change])

    def test_duplicate_or_incomplete_ledger_fails_closed(self):
        with self.assertRaisesRegex(ValueError,"duplicate or unknown"):
            overlay(copy.deepcopy(self.review),self.packet,[self.change,self.change])
        self.packet["requests"][0]["payload"]["events"].append({"id":"never-reviewed"})
        with self.assertRaisesRegex(ValueError,"exact packet"):
            overlay(self.review,self.packet,[self.change])

    def test_misleading_draft_or_changed_event_id_rejected(self):
        for replacement in (
            {"event_id":"b","decision":"no_material_update","items":[]},
            {"event_id":"a","decision":"publish","items":[]},
            {"event_id":"a","decision":"pending_validation","items":[]},
        ):
            with self.subTest(replacement=replacement), self.assertRaisesRegex(ValueError,"replacement|explanation"):
                overlay(self.review,self.packet,[{**self.change,"replacement":replacement}])

    def test_ambiguous_json_or_overwrite_rejected(self):
        with self.assertRaisesRegex(ValueError,"duplicate JSON"):
            strict(b'{"issue_date":"a","issue_date":"b"}')
        with tempfile.TemporaryDirectory() as directory:
            base=Path(directory)/"sealed";base.mkdir()
            with self.assertRaisesRegex(ValueError,"new, separate"):
                stage("2026-12-08",base,None,None,base/"overwrite")


if __name__=="__main__":
    unittest.main()
