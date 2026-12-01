#!/usr/bin/env python3
"""Collect NIGHT SIGNAL Evidence without performing editorial work."""

from __future__ import annotations

import argparse
import json
from datetime import datetime

import night_signal_core as core


def self_test() -> None:
    category = {
        "label": "CoverageTest",
        "axes": [],
        "watch_topics": [
            {"id": f"topic-{index}", "terms": [f"term-{index}"], "event_classes": []}
            for index in range(20)
        ],
    }
    if "term-19" not in " ".join(core.news_queries(category, "2099-01-01")):
        core.fail("collector dropped later watch topics")
    records = [
        {
            "url": f"https://example.com/{index}",
            "observed": True,
            "source_class": "discovered_media",
            "published_date": "2099-01-01",
            "title": f"Material update {index}",
            "excerpt": f"A distinct material change {index} was announced.",
        }
        for index in range(20)
    ]
    if len(core.select_clustered_evidence(category, records)) != len(records):
        core.fail("collector truncated distinct Evidence records")
    if len(core.enrichment_target_urls(category, "2099-01-01", records)) != len(records):
        core.fail("collector capped distinct headline-only enrichment targets")
    from unittest.mock import patch
    date="2026-12-02"
    snippet={**records[0],"article_body_policy":"search-snippet-v1"}
    assert core.record_evidence_depth(core.record_public_title(snippet),snippet)!="body"
    first={**records[0],"url":"https://example.com/body","original_discovery_url":"https://example.com/relay","article_body_policy":core.ARTICLE_BODY_POLICY_V2}
    limited={**records[1],"body_transport_limit_reached":True}
    checks=[{"slot_state":"searched_resolved","relevant_result_count":3,"material_candidate_count":3,"material_urls":[first["original_discovery_url"],snippet["url"],limited["url"]],"evidence_summary":"test"}]
    with patch.object(core,"record_evidence_depth",side_effect=lambda title,rec:"headline" if rec.get("article_body_policy")=="search-snippet-v1" else "body"),patch.object(core,"editor_source_fact_inventory",return_value=[{"id":"e:f01","text":"fact"}]):
        final=core.finalize_discovery_checks(checks,[first,snippet,limited],issue_date=date)[0]
    assert final["body_resolved_candidate_count"]==1
    assert final["unresolved_body_candidate_count"]==2
    assert set(final["unresolved_body_urls"])=={snippet["url"],limited["url"]}
    by_url={first["original_discovery_url"]:snippet}
    core.refresh_enriched_records(by_url,[first])
    core.merge_discovery_results(by_url,[(0,[{**snippet,"url":first["original_discovery_url"],"excerpt":"x"*10000}],{})])
    assert by_url[first["original_discovery_url"]]["article_body_policy"]==core.ARTICLE_BODY_POLICY_V2
    print("NIGHT SIGNAL COLLECT SELF-TEST PASSED")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "issue_date",
        nargs="?",
        default=datetime.now(core.JST).date().isoformat(),
    )
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        self_test()
        return 0
    print(json.dumps(core.collect_evidence(args.issue_date), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
