#!/usr/bin/env python3
"""Offline root-cause regressions for editorial, discovery, and reader receipt."""
from copy import deepcopy
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import night_signal_core as core
import night_signal_independent_editor as editor
from publication_audit import reconciled_pending

DAY = "2026-12-03"
ROOT = Path(__file__).resolve().parents[1]


class RootCauseTest(unittest.TestCase):
    def test_topic_repair_rejects_unknown_and_extra_keys_and_preserves_copy(self):
        point = {"text": "事業を開始した。", "source_fact_ids": ["e001:f01"]}
        response = {"events": [{"event_id": "g008", "decision": "publish", "items": [
            {"title": "事業を開始", "topic_value_class": "enterprise_infrastructure",
             "summary_points": [point]}]}]}
        initial = deepcopy(response)
        rejected = [{"event_id": "g008", "reasons": ["unknown_topic_value"]}]
        for reply in ({"topic": "enterprise_infrastructure"},
                      {"topic": "decision_or_policy", "title": "mutation"}):
            self.assertFalse(editor.repair_topic_value(response, rejected, lambda *_: reply, lambda: True))
            self.assertEqual(response, initial)
        def fix(_, msg):
            self.assertIn("decision_or_policy", json.loads(msg)["allowed"])
            self.assertNotIn("unrelated context", msg)
            return {"topic": "decision_or_policy"}
        self.assertTrue(editor.repair_topic_value(response, rejected, fix, lambda: True))
        initial["events"][0]["items"][0]["topic_value_class"] = "decision_or_policy"
        self.assertEqual(response, initial)

    def test_point_repair_uses_original_index_after_normalization(self):
        event = {"id": "g001", "evidence": [
            {"id": "e001", "title": "資料", "body": "[e001:f01] 事業を開始した。 [e001:f02] 提供は3地域。"}]}
        items = [{"text": "事業を開始した。 提供は4地域。", "source_fact_ids": ["e001:f02"],
                  "evidence_ids": ["e001"]},
                 {"text": "事業を開始した。", "source_fact_ids": ["e001:f01"], "evidence_ids": ["e001"]}]
        response = {"events": [{"items": [{"summary_points": items}]}]}
        old = deepcopy(items)
        bad = [{"event_id": "g001", "reasons": ["unsupported_summary_point"],
                "unsupported_facts": ["提供は4地域。"], "unsupported_point_indexes": [0]}]
        def fix(_, payload):
            self.assertEqual(json.loads(payload)[0]["facts"][0]["id"], "e001:f02")
            return {"repairs": [{"index": 0, "text": "提供は3地域。"}]}
        self.assertTrue(editor.repair_rejected_points(event, response, bad, fix, lambda: True))
        self.assertEqual(items[0], {**old[0], "text": "提供は3地域。"})
        self.assertEqual(items[1], old[1])
        bad[0]["invalid_source_fact_ids"] = ["e002:f01"]
        self.assertFalse(editor.repair_rejected_points(event, response, bad,
                         lambda *_: self.fail("foreign ID reached model"), lambda: True))

    def test_transport_does_not_change_editorial_feedback(self):
        contexts = []
        def call(extra):
            contexts.append(extra)
            if len(contexts) == 1:
                raise editor.RecoverableReviewError("bad citations")
            if len(contexts) == 2:
                raise editor.ProviderTransportError("provider returned HTTP 503")
            return 42
        self.assertEqual(editor.bounded_editor_attempt(call, lambda: True), 42)
        self.assertIn("bad citations", contexts[1])
        self.assertEqual(contexts[1], contexts[2])

    def test_segment_resume_uses_same_id_and_supplements_required_fact(self):
        ids = [f"e001:f{i:02d}" for i in range(1, 5)]
        event = {"id": "g008", "evidence": [{"id": "e001", "title": "発表",
                 "body": " ".join(f"[{x}] 施策を開始した。" for x in ids),
                 "required_fact_ids": ids}]}
        calls = []
        def infer(_, payload):
            calls.append(json.loads(payload))
            if len(calls) == 1:
                return {"decision": "publish", "items": [{"groups": [[x] for x in ids[:3]]}]}
            if len(calls) == 3:
                raise editor.ProviderTransportError("temporary")
            return {"sentences": {key: "施策を開始した。" for key in reversed(calls[-1])}}
        cache = {}
        with self.assertRaises(editor.ProviderTransportError):
            editor.staged_review(infer, "{}", event, lambda: True, segment_cache=cache)
        result = editor.staged_review(infer, "{}", event, lambda: True, segment_cache=cache)
        self.assertEqual(len(calls), 4)
        self.assertEqual(set(calls[-1]), {"g0:3"})
        self.assertEqual([p[1] for p in result["items"][0]["points"]], ids)

    def test_discovery_recovers_qualifying_orphan_but_not_previously_tried(self):
        cat = {"label": "日本経済"}
        url = "https://example.com/bl"
        row = {"url": url, "title": "円相場が4カ月ぶり安値", "observed": True,
               "watch_topic_ids": ["yen"]}
        profiles = {"日本経済": {"yen": [{"url": "https://www.boj.or.jp/"}]}}
        with patch.object(core, "configured_official_depth_sources", return_value=profiles), \
             patch.object(core, "record_evidence_depth", return_value="headline"), \
             patch.object(core, "publication_evidence_record", side_effect=lambda *x: x[-1]["url"] == url), \
             patch.object(core, "discovery_record_is_relevant", return_value=True), \
             patch.object(core, "actual_article_body", return_value=False):
            fake = {**row, "url": "https://example.com/other"}
            specs = core.candidate_source_recovery_specs(cat, DAY, [row, fake], [])
            self.assertEqual(len(specs), 1)
            self.assertEqual(specs[0]["source_recovery_original_urls"], [url])
            self.assertEqual(core.candidate_source_recovery_specs(cat, DAY, [row], specs), [])

    def test_discovery_headline_does_not_equal_body_recovery(self):
        row = {"url": "https://example.com/x", "title": "新しい決定"}
        raw = {"slot_state": "searched", "relevant_result_count": 1,
               "material_candidate_count": 1, "material_urls": [row["url"]], "evidence_summary": ""}
        with patch.object(core, "record_evidence_depth", return_value="headline"), \
             patch.object(core, "body_resolution_index", return_value={}):
            result = core.finalize_discovery_checks([raw], [row], issue_date=DAY)[0]
        self.assertEqual(result["resolved_candidate_count"], 1)
        self.assertEqual(result["body_resolution_state"], "unresolved")
        self.assertEqual(result["unresolved_body_candidate_count"], 1)

    def test_reader_completeness_requires_reconciliation_for_real_issues(self):
        for day, pending in (("2026-11-30", 0), ("2026-12-02", 56)):
            p = ROOT / "state" / day
            issue, review, receipt, packet = [json.loads((p / name).read_text()) for name in
                                     ("issue.json", "editor_review.json", "plus_review_receipt.json", "editor_packet.json")]
            self.assertEqual(reconciled_pending(day, issue, review, receipt, packet), pending)
            self.assertIsNone(reconciled_pending(day, issue, review, None, packet))
            self.assertIsNone(reconciled_pending(day, issue, review, {**receipt, "pending_events": False}, packet))
            self.assertIsNone(reconciled_pending(day, issue, review, {**receipt, "evidence_sha256": "1"*64}, packet))
            wrong_packet = deepcopy(packet)
            wrong_packet["requests"][0]["payload"]["events"][0]["id"] = "missing-in-review"
            self.assertIsNone(reconciled_pending(day, issue, review, receipt, wrong_packet))
            if pending:
                issue.pop("pending_editorial_events")
                self.assertIsNone(reconciled_pending(day, issue, review, receipt, packet))


if __name__ == "__main__":
    unittest.main()
