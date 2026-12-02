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
print('SB Energy and subject collision regressions passed')
