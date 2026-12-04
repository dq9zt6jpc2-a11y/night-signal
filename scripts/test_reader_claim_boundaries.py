#!/usr/bin/env python3
"""Check the exact published incident patterns in the immutable reader edition."""
import json
from copy import deepcopy
import re
import subprocess
import unittest
from unittest.mock import patch

import night_signal_claim_boundaries as boundary
import night_signal_core as core
import night_signal_diagnostics as diagnostics


BASE = "d531eeb8b17300da7ed3d74582dbd0c7b0920fef"
DIR = "state/2026-12-04"


def frozen(path):
    return json.loads(subprocess.check_output(["git", "show", f"{BASE}:{DIR}/{path}.json"]))


def cited(packet_event, item):
    points = item["summary_points"]
    refs = {ref for point in points for ref in point["source_fact_ids"]}
    facts = {}
    titles = []
    for evidence in packet_event["evidence"]:
        if any(ref.startswith(evidence["id"] + ":") for ref in refs):
            titles.append(evidence["title"])
        for ref, text in re.findall(r"\[(e\d+:f\d+)\]\s*(.*?)(?=\[e\d+:f\d+\]|$)", evidence["body"], re.S):
            if ref in refs:
                facts[ref] = text.strip()
    return titles, facts, points


class BoundaryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        p, r = frozen("editor_packet"), frozen("editor_review")
        assert p["evidence_sha256"] == r["evidence_sha256"]
        cls.events = {(q["request_id"], e["id"]): (q["category"], e)
                      for q in p["requests"] for e in q["payload"]["events"]}
        cls.published = {(q["request_id"], e["event_id"]): e["items"][0]
                         for q in r["responses"] for e in q["response"]["events"]
                         if e["decision"] == "publish" and e["items"]}

    def test_reader_space_and_team_collisions(self):
        targets = {
            "spacex-10-8ca7edb9d4ee9dc1": ("g021", "g025"),
            "softbank-01-8bec869122eb83a0": ("g003",),
            "softbank-02-e554fed0ec544ab1": ("g006", "g008"),
            "softbank-03-da1f80b5e3519522": ("g012", "g013"),
            "softbank-04-afb2f4409865ad12": ("g017",),
        }
        for request, ids in targets.items():
            for eid in ids:
                with self.subTest(request=request, event=eid):
                    item = self.published[request, eid]
                    category, event = self.events[request, eid]
                    titles, facts, points = cited(event, item)
                    self.assertTrue(boundary.scoped_entity_collision(
                        category, item["title"], [p["text"] for p in points], titles + list(facts.values())))

    def test_genuine_cross_domain_and_untagged_updates_remain_eligible(self):
        self.assertFalse(boundary.scoped_entity_collision("SpaceX", "大学ソフトボール部、スターリンクで配信",
                         ["Starlinkを使う"], ["University softball broadcasts now use Starlink"]))
        self.assertFalse(boundary.scoped_entity_collision("SpaceX", "Falcon 9が衛星を打ち上げ",
                         ["衛星を投入した。"], ["Falcon 9 deploys satellite"]))
        self.assertFalse(boundary.scoped_entity_collision("SoftBank", "球団売却を含む親会社の資本政策",
                         ["ソフトバンクグループはホークス株式を売却する。"],
                         ["SoftBank Groupが親会社としてホークス株式を売却する。"]))
        self.assertFalse(boundary.scoped_entity_collision("OpenAI", "資金調達条件を公表",
                         [], ["Financing terms updated"]))

    def test_new_live_normalizer_rejects_real_prior_copy_at_original_point_index(self):
        key = ("openai-02-e31c5bb9fa858348", "g002")
        category_label, event = self.events[key]
        item = deepcopy(self.published[key])
        item["event_id"] = key[1]
        _, facts, _ = cited(event, item)
        used = event["evidence"][0]
        frozen_records = frozen("evidence")["categories"][category_label]["records"]
        record = next(r for r in frozen_records if core.record_public_title(r) == used["title"])
        record = {**record, "_editor_event_id": key[1]}
        config = core.configured_category_contracts()[category_label]
        entries = [(used["id"], record)]
        raw = {"items": [item]}
        actual = core.normalize_result(raw, config, "2026-12-04", [record],
                                      require_source_fact_coverage=True, evidence_entries=entries)
        self.assertFalse(any("reported_directive_claim_mismatch" in r["reasons"]
                             for r in actual["rejected_items"]))
        with patch.object(boundary, "ACTIVATION_DATE", "2026-12-04"):
            changed = core.normalize_result(raw, config, "2026-12-04", [record],
                                           require_source_fact_coverage=True, evidence_entries=entries)
        rejection = next(r for r in changed["rejected_items"] if r["event_id"] == key[1])
        self.assertIn("reported_directive_claim_mismatch", rejection["reasons"])
        self.assertEqual(rejection["unsupported_point_indexes"], [0])
        self.assertEqual(rejection["directive_point_diagnostics"][0]["point_index"], 0)
        self.assertTrue(facts["e001:f07"])

    def test_actor_recipient_scope_report_and_title(self):
        key = ("openai-02-e31c5bb9fa858348", "g002")
        item = self.published[key]
        _, facts, points = cited(self.events[key][1], item)
        fact = facts["e001:f07"]
        failures = boundary.directive_defects(points[0]["text"], [fact])
        self.assertEqual(set(failures), {"reported_directive_attribution", "reported_directive_roles",
                                        "reported_directive_scope"})
        self.assertTrue(boundary.directive_title_overbroad(item["title"], [fact]))
        good = ("The Informationによると、OpenAIの最高研究責任者マーク・チェン氏は、"
                "暗号解読につながり得る一部の数学やアルゴリズムの問題を調べるために、"
                "同社のAIモデルを使わないよう研究者に指示した。")
        self.assertEqual(boundary.directive_defects(good, [fact]), [])
        self.assertFalse(boundary.directive_title_overbroad("OpenAI、一部の暗号研究でAI利用制限と報道", [fact]))
        self.assertIn("reported_directive_scope",
                      boundary.directive_defects(good.replace("使わない", "使う"), [fact]))
        self.assertIn("reported_directive_attribution",
                      boundary.directive_defects(good.replace("The Information", "別の媒体"), [fact]))
        self.assertEqual(boundary.directive_defects("別の企業が採用増を指示した。",
                         ["The board told the company to hire more engineers."]), [])
        err = [{"reasons": ["reported_directive_claim_mismatch"], "directive_point_diagnostics": [
            {"point_index": 0, "codes": failures, "source_text": "must not leak"}]}]
        result = diagnostics.editor_failure({"request_id": key[0], "event_id": key[1],
             "reason": json.dumps(err), "error_class": "RecoverableReviewError"})
        self.assertEqual(result["directive_points"], [{"point_index": 0, "codes": sorted(failures)}])
        self.assertNotIn("must not leak", repr(result))


if __name__ == "__main__":
    unittest.main()
