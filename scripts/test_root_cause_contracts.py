#!/usr/bin/env python3
"""Offline root-cause regressions for editorial, discovery, and reader receipt."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

import night_signal_core as core
import night_signal_editor as edition_editor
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
        # Current production contract: a headline is discovered evidence,
        # not a resolved article body. Preserve both counts independently.
        self.assertEqual(result["headline_or_body_candidate_count"], 1)
        self.assertEqual(result["resolved_candidate_count"], 0)
        self.assertEqual(result["body_resolved_candidate_count"], 0)
        self.assertEqual(result["body_resolution_state"], "unresolved")
        self.assertEqual(result["slot_state"], "searched_unresolved")
        self.assertEqual(result["unresolved_body_candidate_count"], 1)

        resolved_raw = {"slot_state": "searched", "relevant_result_count": 1,
                        "material_candidate_count": 1, "material_urls": [row["url"]],
                        "evidence_summary": ""}
        with patch.object(core, "record_evidence_depth", return_value="body"), \
             patch.object(core, "body_resolution_index", return_value={row["url"]: row}):
            recovered = core.finalize_discovery_checks([resolved_raw], [row], issue_date=DAY)[0]
        self.assertEqual(recovered["headline_or_body_candidate_count"], 1)
        self.assertEqual(recovered["body_resolved_candidate_count"], 1)
        self.assertEqual(recovered["resolved_candidate_count"], 1)
        self.assertEqual(recovered["body_resolution_state"], "resolved")
        self.assertEqual(recovered["slot_state"], "searched_resolved")
        self.assertEqual(recovered["unresolved_body_candidate_count"], 0)

    def test_reader_completeness_requires_reconciliation_for_real_issues(self):
        # Read the four independently reconciled files at the editions' pinned
        # publication commits. The live state tree intentionally prunes old dates.
        snapshots = (
            ("2026-11-30", "f8af3b860f1a7dcab79e2a1a5d4fe5c05a7101da", 0),
            ("2026-12-02", "ee84fb6b069f5c3b14b6749558975970f15e3f0c", 56),
        )
        for day, commit, pending in snapshots:
            issue, review, receipt, packet = [
                json.loads(subprocess.check_output(["git", "show", f"{commit}:state/{day}/{name}"], cwd=ROOT))
                for name in ("issue.json", "editor_review.json", "plus_review_receipt.json", "editor_packet.json")
            ]
            self.assertEqual("pending_editorial_events" in issue, bool(pending))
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


class OfficialInfrastructureFeedTest(unittest.TestCase):
    day = "2026-12-05"
    source = next(source for source in core.load_object(core.SOURCE_CONFIG)["categories"]["北米経済"]
                  if source.get("official_rss_article_prefix"))
    title = "We’re announcing new energy, infrastructure, and community investments in Columbia County, Georgia."
    body = ("Today, we’re announcing a $17 billion investment to develop a new data center campus in Columbia County, Georgia. "
            "The investment will deliver thousands of construction jobs and 450 long-term operational roles.")
    other_title = "Investing in Wyoming’s infrastructure, energy and workforce"
    other_body = ("Today, Google announced a $17 billion investment to develop a new data center campus in Wyoming. "
                  "Construction of the Wyoming project includes clean power capacity that will supply the site.")

    def fixture(self, *, wyoming_date="Thu, 05 Nov 2026 17:00:00 +0000"):
        index = self.source["url"]
        self.columbia = index.removesuffix("rss/") + "columbia-county-georgia/"
        self.wyoming = index.removesuffix("rss/") + "wyoming-data-center/"
        feed = f"""<rss><channel>
            <item><link>{self.columbia}</link><pubDate>Wed, 02 Dec 2026 16:00:00 +0000</pubDate></item>
            <item><link>{self.columbia}?tracking=1</link><pubDate>Wed, 02 Dec 2026 16:00:00 +0000</pubDate></item>
            <item><link>{self.wyoming}</link><pubDate>{wyoming_date}</pubDate></item>
            <item><link>https://www.example.com{self.source['official_rss_article_prefix']}different/</link>
                <pubDate>Wed, 02 Dec 2026 17:00:00 +0000</pubDate></item>
            <item><link>https://blog.google/innovation-and-ai/technology/ai/recap/</link>
                <pubDate>Thu, 03 Dec 2026 17:00:00 +0000</pubDate></item>
            </channel></rss>""".encode()
        def html(title, body, tail=""):
            return (f"<html><head><title>{title}</title></head><body><article><h1>{title}</h1>"
                    f"<p>{body}</p>{tail}</article></body></html>").encode()
        pages = {index: feed, self.columbia: html(self.title, self.body,
                  "<aside><h2>You may like</h2><p>Wyoming invested a further $99 billion in related stories.</p></aside>"),
                 self.wyoming: html(self.other_title, self.other_body)}
        category = next(row for row in core.category_contracts() if row["label"] == "北米経済")
        return category, pages

    def test_incident_enters_candidate_packet_with_original_jst_day_and_no_sidebar(self):
        category, pages = self.fixture()
        with patch.object(core, "request_bytes", side_effect=lambda u, **kw: (pages[u], "text/html", u)) as request:
            check, project = core.fetch_official_rss_articles(self.source, self.day)
        self.assertEqual([call.args[0] for call in request.call_args_list], [self.source["url"], self.columbia])
        self.assertTrue(check["observed"])
        self.assertEqual(project["published_date"], "2026-12-03")
        self.assertEqual(project["publisher_published_at"], "Wed, 02 Dec 2026 16:00:00 +0000")
        self.assertIn("$17 billion", project["excerpt"])
        self.assertNotIn("Wyoming", project["excerpt"])
        self.assertNotIn("$99 billion", project["excerpt"])
        self.assertTrue(core.publication_evidence_record(category, self.day, project))
        groups = edition_editor.publication_candidate_groups(category, self.day, [check, project])
        self.assertEqual(len(groups), 1)
        self.assertFalse(core.publication_evidence_record(category, "2026-12-06", project))
        self.assertFalse(core.publication_evidence_record(category, "2026-12-02", project))

    def test_same_dollar_amount_is_not_a_source_key(self):
        category, pages = self.fixture(wyoming_date="Thu, 03 Dec 2026 17:00:00 +0000")
        with patch.object(core, "request_bytes", side_effect=lambda u, **kw: (pages[u], "text/html", u)):
            check, *rows = core.fetch_official_rss_articles(self.source, self.day)
        self.assertEqual({r["url"] for r in rows}, {self.columbia, self.wyoming})
        canonical = core.editor_evidence_records(category, self.day, rows)
        self.assertEqual(len(canonical), 2)
        self.assertEqual(len({core.record_cluster_key(row) for _, row in canonical}), 2)

    def test_readable_feed_does_not_imply_article_body_was_verified(self):
        _, pages = self.fixture()
        pages[self.columbia] = f"<html><title>{self.title}</title><p>{self.body}</p></html>".encode()
        with patch.object(core, "request_bytes", side_effect=lambda u, **kw: (pages[u], "text/html", u)):
            rows = core.fetch_official_rss_articles(self.source, self.day)
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]["observed"])
        self.assertIn("Window/path matched: 1; article bodies verified: 0", rows[0]["evidence"])

    def test_official_feed_is_bounded_even_when_a_large_number_of_items_are_current(self):
        prefix = self.source["url"].removesuffix("rss/")
        candidates = "".join(f"<item><link>{prefix}real-{i}/</link>"
                             "<pubDate>Wed, 02 Dec 2026 16:00:00 +0000</pubDate></item>"
                             for i in range(20))
        feed = f"<rss><channel>{candidates}</channel></rss>".encode()
        with patch.object(core, "request_bytes", side_effect=lambda u, **kw: (feed, "text/xml", u)) as request:
            rows = core.fetch_official_rss_articles(self.source, self.day)
        self.assertEqual(request.call_count, 5)
        self.assertIn("Window/path matched: 20; article bodies verified: 0", rows[0]["evidence"])


class F1CrossSubjectTest(unittest.TestCase):
    def test_dec11_same_gp_is_not_same_event_and_no_other_group_changes(self):
        commit = "5b6350693f9859f25a478ba12648cbdaa2fc2f0a"
        day = "2026-12-11"
        raw = subprocess.check_output(["git", "show", f"{commit}:state/{day}/evidence.json"], cwd=ROOT)
        records = json.loads(raw)["categories"]["F1"]["records"]
        category = next(c for c in core.category_contracts() if c["label"] == "F1")
        people = frozenset(r["url"] for r in records if "f1-presenter-abu-dhabi" in r["url"])
        hearing = frozenset(r["url"] for r in records if any(x in r["url"] for x in ("1093988", "1094041")))
        self.assertEqual((len(people), len(hearing)), (1, 2))

        def groups():
            return {frozenset(record["url"] for record in group)
                    for group in edition_editor.publication_candidate_groups(category, day, records)}

        before = groups()
        self.assertIn(people | hearing, before)
        with patch.object(edition_editor, "_F1_ADJUDICATION_BOUNDARY_FROM", day):
            after = groups()
        self.assertEqual(before - after, {people | hearing})
        self.assertEqual(after - before, {people, hearing})


if __name__ == "__main__":
    unittest.main()
