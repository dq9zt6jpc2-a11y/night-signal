#!/usr/bin/env python3
"""Suggest review of previously used source facts without comparing translations.

Read an issue's sealed evidence, editor packet and review, plus the actual
rendered issue. Never change an editorial decision or the pending inventory.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import hashlib
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

import night_signal_core as core

FACT = re.compile(r"\[(e[0-9]+:f[0-9]+)\]\s*(.*?)(?=\[e[0-9]+:f[0-9]+\]|$)", re.S)


def normalized(value):
    return " ".join(str(value).split())


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def token_bank(event, records_by_id):
    by_id = {}
    for source in event["evidence"]:
        if source.get("evidence_depth") != "body" or source.get("source_fact_overflow_count") != 0:
            continue
        key = source.get("source"), source.get("title"), source.get("date")
        urls = records_by_id.get(key, set())
        if len(urls) != 1 or not re.fullmatch(r"20[0-9]{2}-[0-9]{2}-[0-9]{2}", str(key[2])):
            continue
        url = next(iter(urls))
        try:
            parsed = urlsplit(url)
        except ValueError:
            continue
        if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.path in {"", "/"}:
            continue
        facts = [(i, normalized(t)) for i, t in FACT.findall(source["body"])]
        if not facts or len(facts) != source.get("article_fact_count") or len(dict(facts)) != len(facts):
            continue
        # Exact article and complete captured fact list, not only the reused portion.
        # A change in any source passage requires a fresh editorial review.
        revision = digest(json.dumps([t for _, t in facts], ensure_ascii=False))
        for i, t in facts:
            if t and i.startswith(source["id"] + ":") and i not in by_id:
                by_id[i] = (url, key[2], revision, digest(t))
    return by_id


def scan(directory):
    raw = (directory / "evidence.json").read_bytes()
    ev = json.loads(raw)
    packet, review, issue = (json.loads((directory / (n + ".json")).read_bytes())
                             for n in ("editor_packet", "editor_review", "issue"))
    issue_date = packet["issue_date"]
    if any(x["issue_date"] != issue_date for x in (ev, review, issue)):
        raise ValueError("issue date mismatch")
    seal = hashlib.sha256(raw).hexdigest()
    if any(x != seal for x in (packet["evidence_sha256"], review["evidence_sha256"],
                               issue["coverage_manifest"]["evidence_sha256"])):
        raise ValueError("Evidence digest mismatch")
    requests = {r["request_id"]: r for r in packet["requests"]}
    if len(requests) != len(packet["requests"]):
        raise ValueError("duplicate request")
    lookup = defaultdict(lambda: defaultdict(set))
    for category, entry in ev["categories"].items():
        for r in entry["records"]:
            url = r.get("url")
            if url:
                lookup[category][(r.get("label"), core.record_public_title(r), r.get("published_date"))].add(url)
    visible = Counter((c.get("category"), c.get("title")) for c in issue["cards"])
    cards = {(c.get("category"), c.get("title")): c for c in issue["cards"]}
    result = []
    seen = set()
    for reply in review["responses"]:
        req = requests[reply["request_id"]]
        events = {r["id"]: r for r in req["payload"]["events"]}
        for decision in reply["response"]["events"]:
            event_id = decision["event_id"]
            key = req["request_id"], event_id
            if key in seen:
                raise ValueError("duplicate response event")
            seen.add(key)
            if decision["decision"] != "publish" or len(decision["items"]) != 1:
                continue
            item = decision["items"][0]
            if item.get("change_class") == "new_analysis_of_existing_fact" or item.get("analysis"):
                continue
            category, title = req["category"], item["title"]
            if visible[(category, title)] != 1:
                continue
            bank = token_bank(events[event_id], lookup[category])
            points = item.get("summary_points", [])
            if not points or any(not p.get("source_fact_ids") for p in points):
                continue
            ids = {i for p in points for i in p["source_fact_ids"]}
            if not ids <= bank.keys():
                continue
            tokens = {bank[i] for i in ids}
            direct_urls = {s.get("url") for s in cards[(category, title)]["detail"]["sources"]}
            # Retain multi-source historical cards too. The comparison below
            # still requires a single current article and exact source revision.
            if direct_urls != {t[0] for t in tokens} or not direct_urls:
                continue
            result.append((key, category, title, tokens))
    return issue_date, result


def repeated_prior_facts(current, previous):
    day, candidates = current
    prior_day, historical = previous
    if prior_day >= day:
        raise ValueError("comparison issue must be earlier")
    index = defaultdict(list)
    for k, category, title, tokens in historical:
        for source_revision in {t[:3] for t in tokens}:
            source_tokens = {t for t in tokens if t[:3] == source_revision}
            index[(category, source_revision)].append((k, title, source_tokens))
    result = []
    for key, category, title, tokens in candidates:
        revisions = {t[:3] for t in tokens}
        if len(revisions) != 1:
            continue
        match = index.get((category, next(iter(revisions))), [])
        # Only suggest review of a unique prior card. All current assertions
        # must already have been cited from the exact unchanged article,
        # even if the prior card also cited other articles or additional facts.
        # This is advisory: it never suppresses a new event automatically.
        if len(match) == 1 and tokens <= match[0][2]:
            result.append({"request_id": key[0], "event_id": key[1],
                           "category": category, "title": title,
                           "previous_date": prior_day, "previous_request_id": match[0][0][0],
                           "previous_event_id": match[0][0][1],
                           "source_facts_reused": len(tokens), "status": "verify_no_material_update"})
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("current", type=Path)
    parser.add_argument("previous", type=Path)
    parser.add_argument("--ids-only", action="store_true", help="Omit editorial copy from workflow diagnostics")
    args = parser.parse_args()
    now, before = scan(args.current), scan(args.previous)
    records = repeated_prior_facts(now, before)
    if args.ids_only:
        records = [{k: v for k, v in rec.items() if k != "title"} for rec in records]
    print(json.dumps({"issue_date": now[0], "bound_candidates": len(now[1]),
                      "bound_previous": len(before[1]), "review_candidates": records},
                     ensure_ascii=False, indent=2))
