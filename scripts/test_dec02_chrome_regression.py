#!/usr/bin/env python3
"""Exact sealed Dec 2 document regression, with no collection or inference."""
import json
import subprocess
from pathlib import Path
import night_signal_core as core

root = Path(__file__).resolve().parents[1]
base = "59f60c59dded18559666d566c8a274ca53b5d353"
raw = subprocess.check_output(["git", "show", base + ":state/2026-12-02/evidence.json"], cwd=root)
bundle = json.loads(raw)
before_count = after_count = documents = 0
markers = ("Author OpenAI Keep reading View all", "You may like MWM", "記事ミッション中")
for category in bundle["categories"].values():
    for record in category["records"]:
        if not any(marker in record.get("excerpt", "") for marker in markers):
            continue
        old = core.editor_source_fact_inventory("e", record, "2026-12-02")
        new = core.editor_source_fact_inventory("e", record, "2026-12-03")
        cleaned = core.publisher_chrome_v4_record(record)
        assert cleaned["excerpt"] in record["excerpt"] and cleaned["excerpt"]
        assert new and len(new) < len(old), record["url"]
        assert not any(marker in fact["text"] for fact in new for marker in markers)
        # All facts preceding the footer must survive, with the exception of
        # sentence punctuation at the exact terminal boundary.
        new_texts = {f["text"].rstrip("。.! ") for f in new}
        for fact in old:
            text = fact["text"].rstrip("。.! ")
            if text in cleaned["excerpt"]:
                assert text in new_texts, (record["url"], text)
        before_count += len(old)
        after_count += len(new)
        documents += 1
assert documents == 9 and after_count < before_count
assert core.known_subject_mismatch_v4("Honda", "ホンダ、木更津総合出身の強打者・野尻幸輝を勇退へ")
assert core.known_subject_mismatch_v4("日本経済", "韓国の国税収入、10カ月で年間目標を42兆ウォン上回る")
assert not core.known_subject_mismatch_v4("日本経済", "韓国の税収低迷で日本企業の投資に影響")
assert core.known_subject_mismatch_v4("F1", "On This Day: Rosberg retires from F1")
assert not core.known_subject_mismatch_v4("F1", "On This Day: newly disclosed evidence about Rosberg")
print(f"Actual frozen Dec 2: {documents} documents; {before_count} -> {after_count} inventory facts, exact source footer removal; not a candidate or token count.")
