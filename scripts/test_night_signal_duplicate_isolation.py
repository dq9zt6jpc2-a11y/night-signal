"""Regression tests for the saved-review recovery boundary."""
import copy
import unittest
from unittest.mock import patch

import night_signal_independent_editor as app


class IsolationTest(unittest.TestCase):
    def setUp(self):
        def card(event_id):
            return {"event_id": event_id, "decision": "publish", "items": [{"title": "same"}]}
        self.review = {"responses": [
            {"request_id": "r", "response": {"events": [card("g004"), card("g002"), card("g003")]}},
            {"request_id": "other", "response": {"events": [card("g002")]}},
        ]}
        self.reject = {"request_id": "r", "event_response": {"missing_event_ids": []},
                       "missing_event_ids": ["g002"], "rejected_items": [
                           {"event_id": "g002", "reasons": ["duplicate_title", "duplicate_cluster"]}]}

    def isolate(self):
        return app.with_isolated_duplicate_conflicts(self.review, [self.reject])

    def test_same_title_is_pending_not_old_and_preserves_siblings(self):
        original = copy.deepcopy(self.review)
        output = self.isolate()
        self.assertEqual(self.review, original)
        for i in (0, 2):
            self.assertEqual(output["responses"][0]["response"]["events"][i],
                             original["responses"][0]["response"]["events"][i])
        self.assertEqual(output["responses"][1], original["responses"][1])
        event = output["responses"][0]["response"]["events"][1]
        self.assertEqual(("g002", "pending_validation", []),
                         (event["event_id"], event["decision"], event["items"]))

    def test_ambiguous_fact_or_coverage_failure_is_not_rewritten(self):
        original = copy.deepcopy(self.reject)
        for key, value in (
            ("missing_event_ids", ["g002", "g009"]),
            ("event_response", {"cross_event_evidence_ids": ["e1"]}),
            ("missing_source_fact_ids_by_event", {"g002": ["e1:f1"]}),
            ("unpublishable_items", ["unsupported"]),
        ):
            with self.subTest(key=key):
                self.reject = {**original, key: value}
                self.assertIsNone(self.isolate())
        self.reject = copy.deepcopy(original)
        self.reject["rejected_items"][0]["reasons"].append("unsupported_title")
        self.assertIsNone(self.isolate())

    def test_not_reclassified_without_a_rejection(self):
        self.assertIsNone(app.with_isolated_duplicate_conflicts(self.review, []))

    def test_accepted_review_uses_original_path_without_rewrite(self):
        with patch.object(app.editor, "apply_review", return_value={"pending_events": 0}) as gate:
            receipt, path = app.apply_retained_review(
                "2026-12-08", evidence_path=None, review_path="original", state_root=None, isolate_duplicates=True)
        self.assertEqual(({"pending_events": 0}, "original"), (receipt, path))
        gate.assert_called_once()

    def test_existing_no_material_update_not_replaced(self):
        event = self.review["responses"][0]["response"]["events"][1]
        event.update(decision="no_material_update", items=[])
        self.assertIsNone(self.isolate())

    def test_reader_conflict_keeps_event_keys_and_excludes_verified_group(self):
        a = {"title": "same", "detail": {"slug": "a"}}
        b = {"title": "same", "detail": {"slug": "b"}}
        origins = {"a": {"r1:g1"}, "b": {"r2:g2"}}
        with patch.object(app.editor, "group_reader_events", return_value=([a, b], [])):
            result = app.editor.cross_request_reader_conflicts("2026-12-08", [a, b], origins)
            self.assertEqual([["r1:g1"], ["r2:g2"]], [c["event_keys"] for c in result[0]["occurrences"]])
        with patch.object(app.editor, "group_reader_events", return_value=([a], [])):
            self.assertEqual([], app.editor.cross_request_reader_conflicts("2026-12-08", [a, b], origins))


if __name__ == "__main__":
    unittest.main()
