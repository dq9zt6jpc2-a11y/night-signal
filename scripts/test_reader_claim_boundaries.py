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


class PlaceCollisionTest(unittest.TestCase):
    def test_local_place_without_launch_or_service(self):
        def reject(title, points, cited):
            return boundary.unrelated_place_report(title, points, cited, core._FALCON_SPACE_EVENT)
        self.assertTrue(reject("メサ市議会、空港の着陸料を承認", [], ["Mesa City Council Approves Revised Landing Fees for Falcon Field"]))
        self.assertTrue(reject("住民を逮捕", [], ["Police investigating shooting on Falcon Drive"]))
        self.assertFalse(reject("市議会がStarlinkを導入", [], ["City council installs Starlink at Falcon Field"]))
        self.assertFalse(reject("市議会がFalcon 9の運用に合意", [], ["City council meeting at Falcon Field"]))
        self.assertFalse(reject("市議会が可決", [], ["Falcon Field", "Unrelated city council"]))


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



class ActualReaderScopeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sha = "2a838ecebd3df5367766cc0c9a0cbc8e0c2debf6"
        def read(name):
            return json.loads(subprocess.check_output(
                ["git", "show", f"{sha}:state/2026-12-10/{name}.json"]))
        packet, review, evidence, issue = (read(n) for n in ("editor_packet", "editor_review", "evidence", "issue"))
        assert packet["evidence_sha256"] == review["evidence_sha256"]
        cls.packet = {(request["request_id"], event["id"]): event
                      for request in packet["requests"] for event in request["payload"]["events"]}
        cls.review = {(request["request_id"], event["event_id"]): event
                      for request in review["responses"] for event in request["response"]["events"]}
        cls.records = evidence["categories"]["OpenAI"]["records"]
        cls.cards = issue["cards"]

    def test_published_incidents_through_real_normalizer_and_scope_only_repair(self):
        targets = [
            (("openai-02-b4c29db602585951", "g007"), "india_trial_audience", None),
            (("openai-04-44b5b8f2bfd351f8", "g010"), "onsite_water_measurement", 2),
        ]
        contract = core.configured_category_contracts()["OpenAI"]
        for key, code, point in targets:
            with self.subTest(key=key):
                event = deepcopy(self.review[key])
                item = event["items"][0]
                item["event_id"] = key[1]
                refs = {ref for point in item["summary_points"] for ref in point["evidence_ids"]}
                entries = [(e["id"], {**next(record for record in self.records
                            if core.record_public_title(record) == e["title"]), "_editor_event_id": key[1]})
                           for e in self.packet[key]["evidence"] if e["id"] in refs]
                def normalized(one):
                    return core.normalize_result({"items": [one]}, contract, "2026-12-10",
                        [record for _, record in entries], require_source_fact_coverage=True, evidence_entries=entries)
                original = normalized(item)
                self.assertFalse(original["rejected_items"])
                with patch.object(boundary, "AUDIENCE_MEASUREMENT_SCOPE_FROM", "2026-12-10"):
                    checked = normalized(item)
                    rejection, = checked["rejected_items"]
                    self.assertEqual(rejection["required_scope_diagnostics"],
                                     [{"code": code, "point_index": point}])
                    fixed = boundary.repair_required_reader_scope({"events": [event]}, [rejection])
                    self.assertIsNotNone(fixed)
                    revised = fixed["events"][0]["items"][0]
                    self.assertEqual(len(item["summary_points"]), len(revised["summary_points"]))
                    for old_point, new_point in zip(item["summary_points"], revised["summary_points"]):
                        self.assertEqual(old_point["source_fact_ids"], new_point["source_fact_ids"])
                        self.assertEqual(old_point["evidence_ids"], new_point["evidence_ids"])
                    self.assertFalse(normalized(revised)["rejected_items"], normalized(revised).get("rejected_items"))
                candidate = deepcopy(rejection)
                candidate["reasons"].append("unsupported_title")
                self.assertIsNone(boundary.repair_required_reader_scope({"events": [event]}, [candidate]))

    def test_only_two_of_thirty_seven_reader_cards_are_flagged(self):
        known = {"auto-20977bc39714-2026-12-10.html", "auto-4e6941e53e8e-2026-12-10.html"}
        seen = set()
        self.assertEqual(len(self.cards), 37)
        for card in self.cards:
            sources = {str(i): rec for i, rec in enumerate(card["detail"]["sources"])}
            if boundary.required_reader_scope(card["category"], "2026-12-11", card["title"],
                                      [(0, card["summary"], list(sources))], sources):
                seen.add(card["detail"]["slug"])
        self.assertEqual(seen, known)

    def test_unrelated_source_and_qualifier_controls(self):
        known = {"a": {"url": "https://openai.com/index/how-much-water-and-electricity-does-ai-use/"},
                 "unknown": {"url": "https://example.org/how-much-water-and-electricity-does-ai-use/"},
                 "regional": {"url": "https://help.openai.com/ja-jp/articles/20001631-chatgpt-go-india-trial-renewals-and-continuation-offers"}}
        def rule(title, point, ids):
            return boundary.required_reader_scope("OpenAI", "2026-12-11", title, [(0, point, ids)], known)
        self.assertFalse(rule("ChatGPT Goの有料更新", "無料期間後は有料", ["unknown"]))
        self.assertFalse(rule("インドのChatGPT Goの有料更新", "無料期間後は有料", ["regional"]))
        self.assertFalse(rule("水の調査", "データセンター内で直接消費した水は0.002ミリリットル", ["a"]))
        self.assertFalse(rule("水の調査", "水は0.002ミリリットル", ["unknown"]))
        self.assertFalse(rule("水の調査", "水は10.002ミリリットル", ["a"]))

if __name__ == "__main__":
    unittest.main()
