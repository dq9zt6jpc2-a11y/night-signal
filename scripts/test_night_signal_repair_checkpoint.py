"""A stopped narrow repair resumes the exact saved editorial draft."""
from copy import deepcopy
import hashlib
import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import night_signal_independent_editor as editor

ROOT = Path(__file__).resolve().parents[1]
ISSUE = "2026-12-10"
HISTORY = "c60f0f198ac5f268cd6f4e9d86a1c30e7cf75510"
KEY = ("openai-01-6937b84832888446", "g004")
REQUEST, EVENT = KEY


def frozen_bytes(name):
    return subprocess.check_output(
        ["git", "show", f"{HISTORY}:state/{ISSUE}/{name}"], cwd=ROOT,
    )


class RepairCheckpointTest(unittest.TestCase):
    def test_real_event_restart_does_not_repeat_full_draft(self):
        saved = json.loads(frozen_bytes("editor_review.json"))
        good = next(event for part in saved["responses"] if part["request_id"] == REQUEST
                    for event in part["response"]["events"] if event["event_id"] == EVENT)
        draft = {"decision": good["decision"], "items": [{
            "title": item["title"], "topic": "not-a-topic", "priority": item["priority_class"],
            "change": item["change_class"], "points": [
                [p["text"], *p["source_fact_ids"]] for p in item["summary_points"]]
        } for item in good["items"]]}
        state_calls = []
        resume_calls = []

        def only_event(tasks, review, _trial, **_):
            task, = [x for x in tasks if (x[0], x[1]["id"]) == KEY]
            return [review(task)]

        def stopped(rule, payload):
            state_calls.append((rule, payload))
            if len(state_calls) == 1:
                return deepcopy(draft)
            self.assertTrue(rule.startswith('Return exactly {"topic"'))
            # The first narrow provider call is denied by the unchanged daily reserve.
            raise editor.ResourceDeferred("local free-resource reserve exhausted",
                                          reason_code="local_free_resource_reserve")

        def repaired(rule, payload):
            resume_calls.append((rule, payload))
            if not rule.startswith('Return exactly {"topic"'):
                self.fail("a full draft was sent again")
            return {"topic": good["items"][0]["topic_value_class"]}

        # Bind the actual original news history too: later archive corrections
        # (e.g. the 12/5 edition) may change the novelty/event boundaries.
        # Narrow only the categories, not the saved request or source facts.
        contracts = [c for c in editor.editor.core.category_contracts() if c["label"] == "OpenAI"]
        packet = json.loads(frozen_bytes("editor_packet.json"))
        packet["requests"] = [r for r in packet["requests"] if r["category"] == "OpenAI"]
        self.assertEqual(packet["requests"][0]["request_id"], REQUEST)
        with (TemporaryDirectory() as tmp,
              patch.object(editor.editor.core, "category_contracts", return_value=contracts),
              patch.object(editor, "review_all_candidates", only_event)):
            root = Path(tmp)
            packet_path = root / "packet.json"
            packet_path.write_text(json.dumps(packet, ensure_ascii=False))
            evidence_path = root / "evidence.json"
            evidence_path.write_bytes(frozen_bytes("evidence.json"))
            paths = (packet_path, evidence_path)
            with self.assertRaises(editor.ResourceDeferred):
                editor.run_review(*paths, root / "interrupted", stopped, sample=True, history_commit=HISTORY)
            name = hashlib.sha256(f"{REQUEST}/{EVENT}".encode()).hexdigest() + ".json"
            saved_draft_path = root / "interrupted" / "repair_drafts" / name
            self.assertTrue(saved_draft_path.is_file(), "narrow repair dropped the usable whole-event draft")
            self.assertFalse((root / "interrupted" / "responses" / name).exists())
            result = editor.run_review(*paths, root / "resumed", repaired,
                                       sample=True, resume=root / "interrupted", history_commit=HISTORY)
            accepted = json.loads((root / "resumed" / "responses" / name).read_bytes())
            self.assertEqual(accepted["response"]["events"], [good])
            self.assertEqual(result["sample_events"], [EVENT])
            self.assertFalse(result["full_issue_validated"])
            self.assertEqual(len(state_calls), 2)
            self.assertEqual(len(resume_calls), 1)
            self.assertEqual(state_calls[-1], resume_calls[0])
            self.assertLess(len(resume_calls[0][1].encode()), len(state_calls[0][1].encode()))
            # A mismatched draft must never be reused or written as accepted.
            damaged = json.loads(saved_draft_path.read_bytes())
            damaged["checkpoint_id"] = "different-evidence-or-policy"
            saved_draft_path.write_text(json.dumps(damaged))
            with self.assertRaisesRegex(AssertionError, "full draft"):
                editor.run_review(*paths, root / "wrong", repaired,
                                  sample=True, resume=root / "interrupted", history_commit=HISTORY)
            self.assertFalse((root / "wrong" / "responses" / name).exists())


if __name__ == "__main__":
    unittest.main()
