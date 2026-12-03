#!/usr/bin/env python3
"""Replay the Dec 2 body-backed omission and protect adjacent boundaries."""
import copy
import night_signal_core as core
import night_signal_editor as editor

record = {
    "title": "OpenAI Discusses 300-MW Jalapeño Chip Plan at SB Energy Site",
    "url": "https://example.com/sb-energy",
    "label": "example.com", "source_class": "discovered_media",
    "source_role": "independent_media_or_data", "channel": "web",
    "observed": True, "published_date": "2026-12-02",
    "article_body_policy": "clean-body-v2", "watch_topic_ids": ["enterprise_infrastructure"],
    "excerpt": ("OpenAI is discussing a plan to deploy about 300 megawatts of custom Jalapeño AI chips at a data center SB Energy plans to build and lease to OpenAI. "
                "SB Energy is discussing borrowing billions of dollars from lenders to finance construction. SoftBank holds most of SB Energy equity and is also an investor in OpenAI.")
}
for label in ('OpenAI', 'SoftBank'):
    category = core.configured_category_contracts()[label]
    assert core.publication_evidence_record(category, '2026-12-02', record), label
    assert editor.publication_candidate_groups(category, '2026-12-02', [record]), label
    snippet = copy.deepcopy(record)
    snippet['article_body_policy'] = 'search-snippet-v1'
    snippet['excerpt'] = snippet['title']
    assert not core.material_infrastructure_negotiation(category, snippet['title'], snippet)
    unrelated = copy.deepcopy(record)
    unrelated['title'] = 'OpenAI considers a future chip plan'
    assert not core.material_infrastructure_negotiation(category, unrelated['title'], unrelated)
assert core.known_subject_mismatch_v3('SoftBank', 'ソフトバンク・牧原大成が年俸2億8000万円で2年契約を結ぶ')
assert core.known_subject_mismatch_v3('Honda', 'ホンダ、木更津総合出身の強打者・野尻幸輝を勇退へ')
assert core.known_subject_mismatch_v3('Honda', '本田勝之助氏、女性健康推進都市コンソーシアムのボードメンバーに就任')
assert not core.known_subject_mismatch_v3('SoftBank', 'ソフトバンクグループ、AI半導体投資を発表')
assert not core.known_subject_mismatch_v3('Honda', 'ホンダ、新型EVを発表')
softbank = core.configured_category_contracts()["SoftBank"]
queries = core.discovery_queries(softbank, "2026-12-04")
energy_queries = [q for q in queries if 'SB エナジー' in q["query"] and "ASIC" in q["query"]]
assert {q["locale"]["id"] for q in energy_queries} == {"ja-JP", "en-US"}
assert any(core.normalized_source_host(row["url"]) == "sbenergy.com"
           for row in core.configured_official_depth_sources()["SoftBank"]["ai_infrastructure"])
original = {"url": "https://www.bloomberg.com/jp/news/articles/example"}
licensed = {"url": "https://newsdig.tbs.co.jp/articles/withbloomberg/3128199"}
assert core.analysis_publisher_host(original) == core.analysis_publisher_host(licensed)
assert core.analysis_publisher_host({"url": "https://newsdig.tbs.co.jp/articles/other"}) == "newsdig.tbs.co.jp"
dated_title = "OpenAI and SoftBank Group Partner with SB Energy"
dated_body = "March 19, 2026. Redwood City, CA, Jan. 9, 2026 – SB Energy announced a strategic partnership."
dated_url = "https://sbenergy.com/openai-and-softbank-group-partner-with-sb-energy/"
dated_record = {"title": dated_title, "excerpt": dated_body, "url": dated_url, "published_date": "2026-03-19"}
assert core.sb_energy_release_dateline(dated_url, dated_body).isoformat() == "2026-01-09"
assert not core.document_matches_discovery(dated_record, dated_url, dated_title, dated_body)
assert not core.record_document_is_current(dated_record, "2026-03-19")
assert core.document_matches_discovery({**dated_record, "published_date": "2026-01-09"},
                                       dated_url, dated_title, dated_body)
print('SB Energy and subject collision regressions passed')
