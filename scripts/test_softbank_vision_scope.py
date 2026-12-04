"""Replay the observed SoftBank false positives and guard genuine business news."""
import json
from copy import deepcopy
import subprocess
import unittest
from unittest.mock import patch

import night_signal_business_scope as scope
import night_signal_core as core
import night_signal_state as state

BASE = "7f1719704ae3c794484cd04d9a2a471f1b3e803f"
DAY = "2026-12-04"
SPORTS = {"g003", "g005", "g006", "g008", "g009", "g011", "g012", "g013",
          "g015", "g016", "g017", "g019"}


def saved(name):
    return json.loads(subprocess.check_output(
        ["git", "show", f"{BASE}:state/{DAY}/{name}.json"], cwd=core.ROOT))


class SoftBankVisionScope(unittest.TestCase):
    def test_actual_sealed_packet_and_article_points(self):
        packet = saved("editor_packet")
        rows = {event["id"]: event for request in packet["requests"] if request["category"] == "SoftBank"
                for event in request["payload"]["events"]}
        self.assertEqual(len(rows), 19)
        excluded = {k for k, event in rows.items() if all(
            scope.source_reason(item["title"], item.get("body", "")) == scope.SPORT
            for item in event["evidence"])}
        self.assertEqual(excluded, SPORTS)
        self.assertEqual([bool(scope.source_reason(item["title"], item.get("body", "")))
                          for item in rows["g004"]["evidence"]], [False, True, True, True])
        issue = saved("issue")
        softbank = [card for card in issue["cards"] if card["category"] == "SoftBank"]
        self.assertEqual(len(softbank), 11)
        self.assertEqual(sum(bool(scope.source_reason(c["title"], c["summary"])) for c in softbank), 6)
        mixed = next(card for card in softbank if "株価上昇幅縮小" in card["title"])
        self.assertEqual(sum(scope.unrelated_point(mixed["title"], point)
                             for point in mixed["detail"]["summary_basis"]["confirmed_facts"]), 2)
        active = scope.ACTIVATION_DATE
        with self.assertRaises(SystemExit):
            state.validate_public_card_copy(mixed, mixed["detail"], issue_date=active, card_index=1)
        valid = next(card for card in softbank if "ハラペーニョ" in card["title"])
        state.validate_public_card_copy(valid, valid["detail"], issue_date=active, card_index=2)
        self.assertEqual(scope.preferred_topic(valid["title"]), "ai_infrastructure")
        self.assertEqual(scope.preferred_topic(mixed["title"]), "market_price_nav")

    def test_mixed_stock_incident_reports_only_original_sports_point_positions(self):
        request_id, event_id = "softbank-02-e554fed0ec544ab1", "g004"
        req = next(x for x in saved("editor_packet")["requests"] if x["request_id"] == request_id)
        event = next(x for x in req["payload"]["events"] if x["id"] == event_id)
        raw_review = next(x for x in saved("editor_review")["responses"] if x["request_id"] == request_id)
        original = next(x for x in raw_review["response"]["events"] if x["event_id"] == event_id)
        item = deepcopy(original["items"][0])
        item["event_id"] = event_id
        frozen_records = saved("evidence")["categories"]["SoftBank"]["records"]
        entries = [(source["id"], {**next(record for record in frozen_records
                    if core.record_public_title(record) == source["title"]), "_editor_event_id": event_id})
                   for source in event["evidence"]]
        config = core.configured_category_contracts()["SoftBank"]
        with patch.object(scope, "ACTIVATION_DATE", DAY):
            result = core.normalize_result({"items": [item]}, config, DAY,
                                           [record for _, record in entries],
                                           evidence_entries=entries, require_source_fact_coverage=True)
        rejection = result["rejected_items"][0]
        self.assertIn(scope.POINT, rejection["reasons"])
        self.assertEqual(rejection["unsupported_point_indexes"], [4, 5])

    def test_discovery_positive_and_query_budget(self):
        cfg = next(category for category in core.category_contracts() if category["label"] == "SoftBank")
        before, after = (core.discovery_queries(cfg, day) for day in (DAY, scope.ACTIVATION_DATE))
        self.assertEqual([x["query_id"] for x in before], [x["query_id"] for x in after])
        group_market = next(x["query"] for x in after if x["query_id"].startswith(
            "topic:market_price_nav:1:identity-1:"))
        self.assertIn('"9984"', group_market)
        self.assertIn('"SoftBank Group"', group_market)
        self.assertNotIn('OR ソフトバンク OR', group_market)
        for title, excerpt in [
            ("ソフトバンクグループ、球団ホークスの株式を取得", "親会社が球団の議決権を取得した。"),
            ("ソフトバンクの株価上昇幅縮小", "ソフトバンクグループの株価が上げ幅を縮めた。"),
            ("ソフトバンク株式会社、データセンターの新拠点に着工", "ソフトバンク株式会社のAI投資。"),
            ("OpenAIとSBエナジー、AIチップの設置で協議", "SBエナジーがデータセンターで協議した。"),
        ]:
            self.assertEqual(scope.source_reason(title, excerpt), "")
        record = {"title": "ソフトバンク、巨人FAの右腕投手を獲得へ", "excerpt": "巨人を自由契約となった投手を獲得へ",
                  "published_date": scope.ACTIVATION_DATE}
        self.assertFalse(core.discovery_record_is_relevant(cfg, scope.ACTIVATION_DATE, record))
        with patch.object(core, "select_clustered_evidence", side_effect=lambda _, records, __: records) as cluster:
            self.assertEqual(core.publication_evidence_records(cfg, scope.ACTIVATION_DATE, [record]), [])
            self.assertEqual(cluster.call_args.args[1], [])
        self.assertTrue(scope.corporate_entity_mismatch(
            "ソフトバンクグループ、新たな基地局を開設", ["ソフトバンク株式会社が基地局を開設"]))
        self.assertFalse(scope.corporate_entity_mismatch(
            "ソフトバンクグループ、通信子会社と設備投資", ["ソフトバンクグループとソフトバンク株式会社が発表"]))


if __name__ == "__main__":
    unittest.main()
