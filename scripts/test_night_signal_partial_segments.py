"""Restart a truncated review without new inference on accepted fact groups."""
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from night_signal_independent_editor import (
    expand_compact_review, load_segment_progress, save_segment_progress,
    segment_identity, staged_review, ResourceDeferred,
)


class SegmentRestartTest(unittest.TestCase):
    def setUp(self):
        self.ids = [f"e001:f{i:02d}" for i in range(1, 8)]
        self.event = {
            "id": "g008", "evidence": [{"id": "e001", "title": "事業の発表",
            "body": " ".join(f"[{ref}] 事業を開始した。" for ref in self.ids),
            "required_fact_ids": self.ids}],
        }
        self.message = json.dumps({"payload": {"events": [self.event]}}, ensure_ascii=False)
        self.context = "Recover a prior output limit."
        self.binding = {"checkpoint_id": "pinned", "request_id": "r001", "event_id": "g008",
                        "message_sha256": segment_identity(self.message, self.event)}
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "checkpoint.json"
        self.requests = []

    def infer(self, rule, payload):
        self.requests.append((rule, payload))
        if "editorial policy" in rule:
            return {"decision": "publish", "items": [{
                "title": "事業を開始", "topic": "decision_or_policy", "priority": "standard",
                "change": "new_event", "groups": [[x] for x in self.ids[:-1]],
            }]}
        return {"sentences": {k: "事業を開始した。" for k in json.loads(payload)}}

    def stage(self, *, cache=None, infer=None):
        return staged_review(infer or self.infer, self.message, self.event, lambda: True,
                             self.context, segment_cache=cache,
                             save_progress=lambda c: save_segment_progress(self.path, self.binding, self.context, c))

    def test_split_interruption_keeps_only_supported_children(self):
        from night_signal_independent_editor import OutputLimitError
        def interrupt(rule, payload):
            if "editorial policy" not in rule:
                ids = list(json.loads(payload))
                if len(ids) > 1:
                    raise OutputLimitError("truncated")
                if ids == ["g0:2"]:
                    raise ResourceDeferred("interrupted")
            return self.infer(rule, payload)
        with self.assertRaises(ResourceDeferred):
            self.stage(infer=interrupt)
        _, cache = load_segment_progress(self.path, self.binding)
        self.requests.clear()
        restarted = self.stage(cache=cache)
        sent = [key for _, payload in self.requests for key in json.loads(payload)]
        self.assertEqual(sent, ["g0:"+str(i) for i in range(2,7)])
        self.assertEqual(restarted, self.stage())

    def test_single_source_repair(self):
        from night_signal_independent_editor import SegmentShapeError
        def missing(rule, payload):
            if "editorial policy" in rule:
                return {"decision":"publish","items":[{"groups":[self.ids]}]}
            return {"sentences":{}}
        self.ids = self.ids[:1]
        row = self.event["evidence"][0]
        row["required_fact_ids"] = self.ids
        fact = "同社は新工場で製品の量産を開始した。"
        row["body"] = "[e001:f01] " + fact
        self.assertEqual(self.stage(infer=missing)["items"][0]["points"], [[fact, *self.ids]])
        row["body"] = "[e001:f01] 本文が未確認…"
        with self.assertRaises(SegmentShapeError):
            self.stage(infer=missing)
        row["body"] = "[e001:f01] " + fact
        with patch("night_signal_core.summary_claims_supported_by_source_facts", return_value=False):
            with self.assertRaises(SegmentShapeError):
                self.stage(infer=missing)

    def setup_interrupted(self):
        def stop(rule, payload):
            if len(self.requests) == 2:
                raise ResourceDeferred("local free-resource reserve exhausted")
            return self.infer(rule, payload)
        with self.assertRaises(ResourceDeferred):
            self.stage(infer=stop)
        self.assertEqual(len(self.requests), 2)

    def test_exact_restart_matches_cold_draft_while_sending_fewer_input_bytes(self):
        self.setup_interrupted()
        feedback, cached = load_segment_progress(self.path, self.binding)
        self.assertEqual(feedback, self.context)
        self.requests.clear()
        restarted = self.stage(cache=cached)
        resumed = list(self.requests)
        self.requests.clear()
        cold = self.stage()
        self.assertEqual(len(resumed), 2)
        self.assertEqual(len(self.requests), 4)
        self.assertLess(sum(len((a + b).encode()) for a, b in resumed),
                        sum(len((a + b).encode()) for a, b in self.requests))
        self.assertEqual(expand_compact_review(restarted, self.event),
                         expand_compact_review(cold, self.event))
        self.assertEqual([pt[1] for pt in restarted["items"][0]["points"]], self.ids)

    def test_changed_input_and_model_cannot_resume(self):
        self.setup_interrupted()
        changed = deepcopy(self.event)
        changed["evidence"][0]["body"] += " 提供は4地域。"
        for field, value in (("request_id", "r002"), ("event_id", "g009"),
                             ("checkpoint_id", "different-policy-or-model"),
                             ("message_sha256", segment_identity(self.message, changed))):
            self.assertIsNone(load_segment_progress(self.path, dict(self.binding, **{field: value})))

    def test_damaged_checkpoint_is_ignored(self):
        self.setup_interrupted()
        data = json.loads(self.path.read_text())
        data["entries"][1][1] = "Untracked edit"
        self.path.write_text(json.dumps(data))
        self.assertIsNone(load_segment_progress(self.path, self.binding))
        self.path.write_text("{")
        self.assertIsNone(load_segment_progress(self.path, self.binding))

    def test_even_a_well_formed_cache_has_to_pass_point_support(self):
        self.setup_interrupted()
        _, cached = load_segment_progress(self.path, self.binding)
        wrong = next(k for k in cached if len(k) == 3)
        cached[wrong] = "提供地域は9000か所だった。"
        save_segment_progress(self.path, self.binding, self.context, cached)
        _, cached = load_segment_progress(self.path, self.binding)
        self.requests.clear()
        # Exercise the unchanged point-support gate with a deterministic reject.
        original = __import__("night_signal_independent_editor").editor.core.summary_claims_supported_by_source_facts
        def supported(value, facts):
            return "9000" not in value and original(value, facts)
        with patch("night_signal_independent_editor.editor.core.summary_claims_supported_by_source_facts", side_effect=supported):
            restarted = self.stage(cache=cached)
        first_retry = json.loads(self.requests[0][1])
        self.assertEqual(set(first_retry), {wrong[1]})
        self.assertNotIn("9000", json.dumps(restarted, ensure_ascii=False))


if __name__ == "__main__":
    unittest.main()
