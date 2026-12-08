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
    with patch.object(core,"record_has_material_body",return_value=True),patch.object(core,"editor_source_fact_inventory",return_value=[{"id":"e:f01","text":"fact"}]):
        final=core.finalize_discovery_checks(checks,[first,snippet,limited],issue_date=date)[0]
    assert final["body_resolved_candidate_count"]==1
    assert final["unresolved_body_candidate_count"]==2
    assert set(final["unresolved_body_urls"])=={snippet["url"],limited["url"]}
    by_url={first["original_discovery_url"]:snippet}
    core.refresh_enriched_records(by_url,[first])
    core.merge_discovery_results(by_url,[(0,[{**snippet,"url":first["original_discovery_url"],"excerpt":"x"*10000}],{})])
    assert by_url[first["original_discovery_url"]]["article_body_policy"]==core.ARTICLE_BODY_POLICY_V2
    assert core.sentence_parts("Kalshi prices a deal before Feb. 1 at 76%. Shares rose.",protect_month_dates=True)[0]=="Kalshi prices a deal before Feb. 1 at 76%."
    assert core.sentence_parts("Kalshi prices a deal before Feb. 1 at 76%. Shares rose.")[0].endswith("Feb.")
    with patch.object(core,"record_has_material_body",return_value=True),patch.object(core,"editor_source_fact_inventory",return_value=[]):
        assert not core.actual_article_body(first)
    # A publisher paywall is not an article even when it contains plan prices.
    shell = "「全国のニュース」などの他社提供記事はご覧いただけません 月額3,700円のプランなら すべての記事が読み放題 ブランの内容や料金を詳しく見る。"
    gated = {**first, "title": "中国１１月輸出３０・２％増", "excerpt": shell}
    assert core.clean_extracted_body_v2(shell) == ""
    assert not core.actual_article_body(gated)
    assert core.editor_source_fact_inventory("e", gated, "2026-12-08")
    assert not core.editor_source_fact_inventory("e", gated, "2026-12-09")
    material = "中国11月輸出30.2％増を受け、中国11月輸出の金額は4297億米ドルに達したと海関総署が発表した。"
    assert core.clean_extracted_body_v2(material + shell) == material
    assert core.actual_article_body({**gated, "excerpt": material + shell})
    quoted = "The company said its subscription price would rise to $25 a month."
    assert core.clean_extracted_body_v2(quoted) == quoted
    reporting = "新聞社は「他社提供記事はご覧いただけません」と表示し、料金は据え置いた。"
    assert core.clean_extracted_body_v2(reporting) == reporting
    assert core.clean_extracted_body_v2("Subscribe to continue reading. A plan costs $25.") == ""
    # All remaining distinct events are eligible, but successful bodies are not
    # re-searched. Cross-publisher search preserves distinct source URLs.
    cat={"label":"CoverageTest","watch_topics":[{"id":"topic-0"}]}
    items=[{**r,"watch_topic_ids":["topic-0"],"article_body_policy":"search-snippet-v1"} for r in records]
    query_checks=[{"material_urls":[r["url"] for r in items]}]
    with patch.object(core,"configured_official_depth_sources",return_value={"CoverageTest":{"topic-0":[{"url":"https://official.example/"}]}}),patch.object(core,"body_resolution_index",return_value={items[0]["url"]:items[0]}),patch.object(core,"event_probe_query",side_effect=lambda title:title):
        queries=core.candidate_source_recovery_specs(cat,date,items,query_checks)
    assert len(queries)==len(items)-1
    assert all(q["allowed_hosts"]==["official.example"] and q["source_recovery_original_urls"] for q in queries)
    assert items[0]["url"] not in {url for q in queries for url in q["source_recovery_original_urls"]}
    # A source that has already failed the direct and indexed alternatives
    # must not consume the same fetch budget again in the next pass.
    attempted={**snippet,"body_recovery_attempted":True}
    assert attempted["url"] not in core.enrichment_target_urls(category,"2099-01-01",[attempted])
    with patch.object(core,"fetch_discovery_spec",side_effect=AssertionError("expired search was started")):
        expired=core.execute_discovery_specs(cat,date,queries,start_deadline=0)
    assert len(expired)==len(queries) and all(check["slot_state"]=="search_unavailable" for _,_,check in expired)
    seed={**items[1],"publisher_url":"https://example.com"}
    check=[{"material_urls":[seed["url"]]}]
    with patch.object(core,"configured_official_depth_sources",return_value={}),patch.object(core,"body_resolution_index",return_value={}):
        alt=core.candidate_source_recovery_specs(cat,date,[seed],check,alternate=True)
    assert len(alt)==1 and alt[0]["provider"]=="google_news_rss"
    assert alt[0]["source_recovery_excluded_hosts"]==["example.com"]
    assert alt[0]["source_recovery_target_title"]==seed["title"]
    equivalent={**seed,"url":"https://official.example/event","article_body_policy":core.ARTICLE_BODY_POLICY_V2}
    with patch.object(core,"configured_official_depth_sources",return_value={}),patch.object(core,"body_resolution_index",return_value={equivalent["url"]:equivalent}):
        assert core.candidate_source_recovery_specs(cat,date,[seed,equivalent],check,alternate=True)==[]
    by_url={seed["url"]:{**seed,"body_recovery_attempted":True}}
    core.merge_discovery_results(by_url,[(0,[{**seed,"excerpt":"long "*100}],{})])
    assert by_url[seed["url"]]["body_recovery_attempted"] is True
    assert core.record_evidence_depth("OpenAI announces new product for enterprise customers",{**seed,"body_transport_limit_reached":True})!="body"
    with patch.object(core,"request_bytes",side_effect=AssertionError("expired source was fetched")):
        assert core.article_record_from_candidate("CoverageTest",seed,seed["title"],seed["url"],seed["title"],"",start_deadline=0) is None
    import http.client
    with patch.object(core,"request_bytes",side_effect=http.client.IncompleteRead(b"partial",100)):
        assert core.article_record_from_candidate("CoverageTest",seed,seed["title"],seed["url"],seed["title"],"")==None
    # Registered-source checks and index/result extraction must share an
    # exact raw snapshot without sharing category-specific interpretation.
    from concurrent.futures import ThreadPoolExecutor
    from unittest.mock import MagicMock
    source_url = "https://official.example/index?edition=1"
    other_url = "https://official.example/index?edition=2"
    body = b"official snapshot " * 12

    def response(url, raw, declared):
        value = MagicMock()
        value.__enter__.return_value = value
        value.headers = {"Content-Type": "text/html", "Content-Length": str(declared)}
        value.geturl.return_value = url
        value.read.return_value = raw
        return value

    snapshots = core.RegisteredSourceSnapshots()
    with patch.object(core.urllib.request, "urlopen",
                      side_effect=lambda req, **kw: response(req.full_url, body, len(body))) as opened:
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(snapshots.request, [source_url] * 8))
        assert opened.call_count == 1
        assert all(r == (body, "text/html", source_url) for r in results)
        assert snapshots.request(other_url)[2] == other_url
        assert opened.call_count == 2
        # New collection instance must not reuse yesterday's bytes.
        assert core.RegisteredSourceSnapshots().request(source_url)[0] == body
        assert opened.call_count == 3
        assert snapshots.metrics() == {
            "consumer_requests": 9, "snapshot_hits": 7,
            "acquisition_calls": 2, "urlopen_attempts": 2,
            "reusable_acquisitions": 2, "nonreusable_acquisitions": 0,
            "failed_acquisitions": 0, "distinct_requested_urls": 2,
        }

    # Exercise the actual three independent consumers of a registered URL.
    snapshots = core.RegisteredSourceSnapshots()
    registered = {"url": source_url, "label": "Test Official", "category": "Test",
                  "article_path_prefix": "/news/", "source_class": "official"}
    with patch.object(core.urllib.request, "urlopen",
                      side_effect=lambda req, **kw: response(req.full_url, body, len(body))) as opened, \
         patch.object(core, "page_text", return_value=("Official index", body.decode())), \
         patch.object(core, "dated_index_links", return_value=iter(())), \
         patch.object(core, "parse_completed_score_cards", return_value=[]):
        assert core.fetch_source(registered, snapshots=snapshots)["observed"]
        assert core.fetch_index_articles(registered, date, snapshots=snapshots) == []
        assert core.fetch_completed_results(registered, date, snapshots=snapshots) == []
        assert opened.call_count == 1
        assert snapshots.metrics()["snapshot_hits"] == 2
        assert snapshots.metrics()["urlopen_attempts"] == 1

    snapshots = core.RegisteredSourceSnapshots()
    partial = b"incomplete"
    with patch.object(core.urllib.request, "urlopen", side_effect=[
        response(source_url, partial, 100),
        response(source_url, body, len(body)),
    ]) as opened:
        assert snapshots.request(source_url)[0] == partial
        assert snapshots.request(source_url)[0] == body
        assert snapshots.request(source_url)[0] == body
        assert opened.call_count == 2
        assert snapshots.metrics() == {
            "consumer_requests": 3, "snapshot_hits": 1,
            "acquisition_calls": 2, "urlopen_attempts": 2,
            "reusable_acquisitions": 1, "nonreusable_acquisitions": 1,
            "failed_acquisitions": 0, "distinct_requested_urls": 1,
        }

    snapshots = core.RegisteredSourceSnapshots()
    with patch.object(core.urllib.request, "urlopen", side_effect=[
        TimeoutError("transport failure"),
        response(source_url, body, len(body)),
    ]) as opened:
        try:
            snapshots.request(source_url)
        except TimeoutError:
            pass
        else:
            raise AssertionError("transport failure was incorrectly cached or swallowed")
        assert snapshots.request(source_url)[0] == body
        assert snapshots.request(source_url)[0] == body
        assert opened.call_count == 2
        assert snapshots.metrics() == {
            "consumer_requests": 3, "snapshot_hits": 1,
            "acquisition_calls": 2, "urlopen_attempts": 2,
            "reusable_acquisitions": 1, "nonreusable_acquisitions": 0,
            "failed_acquisitions": 1, "distinct_requested_urls": 1,
        }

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
