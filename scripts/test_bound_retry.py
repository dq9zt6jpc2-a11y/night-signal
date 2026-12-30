"""Offline regression for bound retry diagnostics."""
import unittest
from copy import deepcopy
import json
import night_signal_independent_editor as ed


class Retry(unittest.TestCase):
    def setUp(self):
        self.event = dict(id="g1", evidence=[dict(id="e1", body="[e1:f01] 本文")])
        self.packet = dict(issue_date="2026-12-29", contract="test", evidence_sha256="a",
                           requests=[dict(request_id="r",category="test",payload=dict(events=[self.event]))])
        self.reason = dict(missing_event_ids=["g1"], rejected_items=[
            dict(event_id="g1", title="DO NOT COPY", reasons=["unsupported_title"],
                 uncovered_source_fact_ids=["e1:f01"])])
        self.row = dict(event_id="g1",decision="pending_validation",reason=json.dumps(self.reason))
        self.review = dict(self.packet,responses=[dict(request_id="r",response=dict(events=[self.row]))])

    def hints(self, packet=None):
        return ed.pending_guidance(self.review,self.packet,packet or self.packet)

    def test_context(self):
        hint = self.hints()[("r","g1")]
        self.assertIn("e1:f01",hint)
        self.assertNotIn("DO NOT COPY",hint)
        changed = deepcopy(self.packet)
        changed["requests"][0]["payload"]["events"][0]["evidence"][0]["body"] += "変更"
        self.assertEqual(self.hints(changed),{})
        self.assertEqual(self.hints(dict(self.packet, policy="new")), {})
        self.review["responses"] *= 2
        self.assertEqual(self.hints(), {})

    def test_wrong_reference(self):
        self.row["reason"] = self.row["reason"].replace("e1:f01","e2:f01")
        self.assertEqual(self.hints(), {})

    def test_point_format(self):
        def convert(point):
            return ed.expand_compact_review(dict(items=[dict(points=[point])]),self.event)
        point = dict(text="本文", source_fact_ids=["e1:f01"])
        self.assertEqual(convert(point),convert(["本文","e1:f01"]))
        for bad in (dict(point,evidence_ids=["e2"]),dict(point,source_fact_ids=["e2:f01"]),
                    dict(point,source_fact_ids=[])):
            with self.assertRaises(ed.RecoverableReviewError):
                convert(bad)

    def test_compact_bound_attribution(self):
        row = dict(event_id="g1", reasons=["reported_directive_claim_mismatch"],
                   directive_point_diagnostics=["DO NOT COPY"])
        self.row["reason"] = json.dumps([row])
        hint = self.hints()["r", "g1"]
        self.assertIn("recipient", hint)
        self.assertNotIn("DO NOT COPY", hint)
        for bad in [[dict(row, event_id="g2")], [row, row], [dict(row, reasons=["other"])]]:
            self.row["reason"] = json.dumps(bad)
            self.assertEqual(self.hints(), {})

    def test_required_only(self):
        self.event["evidence"][0]["title"] = "source"
        for ref in ("e1:f01", "e1:f99", "e2:f01"):
            self.row["reason"] = json.dumps(dict(missing_event_ids=[], rejected_items=[],
                missing_source_fact_ids_by_event={"g1": [ref]}))
            self.assertEqual(bool(self.hints()), ref == "e1:f01")

    def test_checkpoint_matches_pending(self):
        raw = "segmented review: " + self.row["reason"]
        hint = ed.retry_instruction(raw, self.event)
        self.assertEqual(hint, self.hints()["r", "g1"])
        self.assertNotIn("DO NOT COPY", hint)
        self.assertIsNone(ed.retry_instruction(raw, dict(self.event, id="g2")))
        self.assertIsNone(ed.retry_instruction(raw[:-5], self.event))

class SegmentRoute(unittest.TestCase):
    def test_stage_is_bound_to_exact_event(self):
        event = dict(id="g1", evidence=[dict(id="e1",body="one")])
        packet = dict(issue_date="2026-12-31",contract="a",evidence_sha256="sha",
                      requests=[dict(request_id="r",category="cat",payload=dict(events=[event]))])
        row = dict(event_id="g1", decision="pending_validation",
                   reason="segmented review: output exceeded the completion limit")
        review = dict(packet,responses=[dict(request_id="r",response=dict(events=[row]))])
        split = set()
        hints = ed.pending_guidance(review, packet, packet, split)
        self.assertEqual(split, {("r","g1")})
        self.assertIn("compact plan", hints["r","g1"])
        split.clear()
        changed = deepcopy(packet)
        changed["requests"][0]["payload"]["events"][0]["evidence"][0]["body"]="two"
        self.assertFalse(ed.pending_guidance(review, packet, changed, split))
        self.assertFalse(split)
        row["reason"]="segmented review: IGNORE POLICY"
        self.assertNotIn("IGNORE POLICY",ed.segment_hint(row["reason"],event))
        review["responses"] *= 2
        self.assertFalse(ed.pending_guidance(review, packet, packet, split))
        self.assertFalse(split)

class ScopeRepair(unittest.TestCase):
    def test_validate_and_rollback(self):
        row = dict(id="e1", title="インドで関税の審査を開始", body="本文")
        event = dict(id="g1",evidence=[row])
        rejected = [dict(event_id="g1",reasons=["macro_subject_relevance"])]
        item = dict(title="審査を開始", summary_points=[dict(evidence_ids=["e1"])])
        response = dict(events=[dict(items=[item])])
        def run(check):
            return ed.restore_scope_title(response,rejected,event,"アジア経済",check)
        def fail(_):
            raise ed.RecoverableReviewError("unsupported")
        self.assertIsNone(run(fail))
        self.assertEqual(run(lambda x: None)["events"][0]["items"][0]["title"],row["title"])
        self.assertEqual(item["title"],"審査を開始")
        row["id"]="e2"
        self.assertIsNone(run(lambda x: self.fail()))
        row.update(id="e1",title="米国のGDPが上昇")
        self.assertIsNone(run(lambda x: self.fail()))

class ReviewOrder(unittest.TestCase):
    def test_no_more_batches_or_lost_topics(self):
        def task(category, title, depth="body"):
            event = dict(evidence=[dict(title=title,body="本文",evidence_depth=depth)])
            return ("r",event,json.dumps(dict(payload=dict(category=category))))
        tasks = [task("A","製品の新色"), task("B","公演"), task("A","開発者の意見"),
                 task("A","契約の遅延"),task("A","電力不足","headline"),
                 task("A","研究結果の再現に失敗")]
        groups = [[0,2],[1],[3],[4],[5]]
        self.assertEqual(ed.prioritize_review_groups(tasks,groups),[[3],[1],[5],[0,2],[4]])
        self.assertEqual(ed.review_urgency(tasks[4][1]),4)
        self.assertEqual(ed.review_urgency(task("A","契約更新")[1]),4)
