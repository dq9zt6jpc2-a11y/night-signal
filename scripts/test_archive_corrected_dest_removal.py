import copy
import json
import tempfile
import unittest
from pathlib import Path

from night_signal_archive_publish import install, preserve_corrected_archive


class CorrectedArchiveRemovalTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.dest, self.staged = self.root/"dest", self.root/"staged"
        self.dest.mkdir()
        self.staged.mkdir()
        self.issue = {
            "issue_date": "2026-12-05", "coverage_manifest": {"evidence_sha256": "fixed"},
            "cards": [{"title": "new defect"}, {"title": "good", "summary": "preserve"}],
            "pending_editorial_events": [{"request_id": "r", "event_id": "pending"}],
        }
        self.newissue = copy.deepcopy(self.issue)
        self.newissue["cards"].pop(0)
        self.old_events = [
            self.event("old", "background_or_navigation"),
            self.event("new", "publish", "new defect"),
            self.event("good", "publish", "good"),
            self.event("pending", "pending_validation"),
        ]
        self.new_events = copy.deepcopy(self.old_events)
        self.new_events[1] = self.event("new", "wrong_entity_or_category")
        self.patch = {"manual_published_defect_replay": True, "changes": [
            self.row("old", "old defect", "background_or_navigation"),
            self.row("new", "new defect", "wrong_entity_or_category"),
        ]}

    @staticmethod
    def event(event_id, decision, title=None):
        return {"event_id": event_id, "decision": decision,
                "items": [{"title": title}] if title else []}

    @staticmethod
    def row(event_id, title, decision):
        return {"request_id": "r", "event_id": event_id, "previous_decision": "publish",
                "previous_title": title, "decision": decision}

    def validate(self, **kwargs):
        for path, issue, events in ((self.dest, self.issue, self.old_events),
                                    (self.staged, self.newissue, self.new_events)):
            (path/"issue.json").write_text(json.dumps(issue))
            (path/"editor_review.json").write_text(json.dumps(
                {"responses": [{"request_id": "r", "response": {"events": events}}]}))
        preserve_corrected_archive(self.dest, self.staged, self.patch, **kwargs)

    def test_cumulative_exact_removal_with_equal_pending(self):
        self.validate()

    def test_rejects_resurrection_on_both_paths(self):
        self.new_events[0] = self.event("old", "publish", "old defect")
        self.newissue["cards"].append({"title": "old defect"})
        with self.assertRaisesRegex(ValueError, "prior archive decision"):
            self.validate()
        self.newissue["cards"].append({"title": "new defect"})
        self.newissue["pending_editorial_events"].clear()
        with self.assertRaisesRegex(ValueError, "prior archive decision"):
            self.validate()

    def test_rejects_ghost_noop_and_unrecorded_removal(self):
        self.new_events[1] = self.old_events[1]
        with self.assertRaisesRegex(ValueError, "explicit published-only"):
            self.validate()
        self.new_events[1] = self.event("new", "wrong_entity_or_category")
        self.patch["changes"].pop()
        with self.assertRaisesRegex(ValueError, "prior archive decision"):
            self.validate()

    def test_rejects_pending_regression_and_unexpected_added_card(self):
        self.newissue["pending_editorial_events"].append({"request_id": "r", "event_id": "unrelated"})
        with self.assertRaisesRegex(ValueError, "pending ledger"):
            self.validate()
        self.newissue["pending_editorial_events"].pop()
        self.newissue["cards"].append({"title": "unexpected"})
        with self.assertRaisesRegex(ValueError, "remove exactly"):
            self.validate()

    def test_rejects_supplement_bypass_and_different_evidence(self):
        with self.assertRaisesRegex(ValueError, "removed or altered"):
            self.validate(supplements=["unproved"])
        self.newissue["coverage_manifest"]["evidence_sha256"] = "moved"
        with self.assertRaisesRegex(ValueError, "changed issue date or evidence"):
            self.validate()

    def test_ordinary_pending_progress_keeps_previous_decisions(self):
        self.newissue = copy.deepcopy(self.issue)
        self.newissue["pending_editorial_events"].clear()
        self.new_events = copy.deepcopy(self.old_events)
        self.new_events[-1] = self.event("pending", "no_material_update")
        self.patch = {"changes": [{"previous_decision": "pending_validation"}]}
        self.validate()

    def test_latest_issue_still_rejected_before_replay(self):
        date = self.issue["issue_date"]
        (self.root/".night-signal-issue-date").write_text(date)
        request = self.root/"archive-corrections"/date/"request.json"
        request.parent.mkdir(parents=True)
        request.write_text(json.dumps({"issue_date": date, "contract": "night-signal-archive-correction-v1"}))
        with self.assertRaisesRegex(ValueError, "never latest"):
            install(self.root, request, self.root/"work")
        self.assertFalse((self.root/"work").exists())


if __name__ == "__main__":
    unittest.main()
