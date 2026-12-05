import copy
import unittest

from night_signal_archive_preflight import published_only_change, unchanged_articles


class ArchivePublishedOnlyPreflightTest(unittest.TestCase):
    def setUp(self):
        self.before = {
            "issue_date": "2026-12-05",
            "coverage_manifest": {"evidence_sha256": "frozen"},
            "cards": [{"title": "off-topic"}, {"title": "accepted", "detail": "original"}],
            "pending_editorial_events": [{"request_id": "r", "event_id": "pending"}],
        }
        self.after = copy.deepcopy(self.before)
        self.after["cards"].pop(0)
        self.patch = {
            "manual_published_defect_replay": True,
            "changes": [{
                "request_id": "r", "event_id": "defect", "previous_decision": "publish",
                "decision": "wrong_entity_or_category", "previous_title": "off-topic",
            }],
        }

    def test_published_only_exact_removal_with_equal_pending(self):
        self.assertEqual(published_only_change(self.before, self.after, self.patch), {
            "previous_pending": 1, "remaining_pending": 1, "previous_cards": 2,
            "corrected_cards": 1, "explicit_published_defects": 1,
        })

    def test_normal_gate_still_requires_strict_subset_of_pending(self):
        with self.assertRaisesRegex(ValueError, "did not reduce pending"):
            unchanged_articles(self.before, self.before)
        resolved = dict(self.before, pending_editorial_events=[])
        self.assertEqual(unchanged_articles(self.before, resolved)["remaining_pending"], 0)

    def test_rejects_ghost_noop_and_ambiguity(self):
        with self.assertRaisesRegex(ValueError, "still present"):
            published_only_change(self.before, self.before, self.patch)
        self.patch["changes"][0]["previous_title"] = "ghost"
        with self.assertRaisesRegex(ValueError, "ambiguous or absent"):
            published_only_change(self.before, self.after, self.patch)
        self.patch["changes"][0]["previous_title"] = "off-topic"
        self.before["cards"].append({"title": "off-topic"})
        with self.assertRaisesRegex(ValueError, "ambiguous or absent"):
            published_only_change(self.before, self.after, self.patch)

    def test_rejects_tampering_extra_cards_and_pending(self):
        altered = copy.deepcopy(self.after)
        altered["cards"][0]["detail"] = "altered"
        with self.assertRaisesRegex(ValueError, "changed an accepted card"):
            published_only_change(self.before, altered, self.patch)
        extra = copy.deepcopy(self.after)
        extra["cards"].append({"title": "unrelated addition"})
        with self.assertRaisesRegex(ValueError, "remove exactly"):
            published_only_change(self.before, extra, self.patch)
        extra = copy.deepcopy(self.after)
        extra["pending_editorial_events"].append({"request_id": "r", "event_id": "extra"})
        with self.assertRaisesRegex(ValueError, "pending ledger changed"):
            published_only_change(self.before, extra, self.patch)
        extra["pending_editorial_events"][-1]["event_id"] = "pending"
        with self.assertRaisesRegex(ValueError, "changed pending work"):
            published_only_change(self.before, extra, self.patch)

    def test_rejects_non_whitelisted_unmarked_and_mixed_changes(self):
        self.patch["manual_published_defect_replay"] = False
        with self.assertRaisesRegex(ValueError, "may not replace"):
            published_only_change(self.before, self.after, self.patch)
        self.patch["manual_published_defect_replay"] = True
        self.patch["changes"][0]["decision"] = "publish"
        with self.assertRaisesRegex(ValueError, "may not replace"):
            published_only_change(self.before, self.after, self.patch)
        self.patch["changes"].append({"previous_decision": "pending_validation"})
        with self.assertRaisesRegex(ValueError, "published-only"):
            published_only_change(self.before, self.after, self.patch)


if __name__ == "__main__":
    unittest.main()
