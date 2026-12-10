#!/usr/bin/env python3
"""Read-only coverage triage from one sealed NIGHT SIGNAL edition."""
from collections import Counter
import argparse
import hashlib
import json
import re
import unicodedata
from pathlib import Path
from urllib.parse import urlsplit


def fail(note):
    raise ValueError(note)


def read(path):
    return json.loads(path.read_bytes())


def stage_of(reason):
    if reason.startswith(("reader_duplicate_conflict:", "duplicate_conflict:")):
        return "reader_duplicate"
    if reason.startswith("source_recovery_required:"):
        return "source_recovery"
    if reason in {"local free-resource reserve exhausted", "inference time reserve exhausted",
                  "UTC quota reset during run"} or reason.startswith("Provider rate-limited this run;"):
        return "resource_or_time"
    if (reason in {"output exceeded the completion limit",
                   "each point needs Japanese text and exact source fact IDs"}
            or reason.startswith(('{"event_response":', "segmented review: "))):
        return "editorial_or_validation"
    return "undetermined"


def get_cards(issue, categories):
    cards = {}
    for card in issue["cards"]:
        slug = card["detail"]["slug"]
        if not slug or slug in cards or card["category"] not in categories:
            fail("ambiguous/unknown published card")
        cards[slug] = card
    return cards


def list_checks(categories, cards, independently_reviewed):
    if independently_reviewed is None:
        return []
    seen = set()
    owner_by_slug = {}
    results = []
    for e in independently_reviewed["events"]:
        id_, cat = e["event_key"], e["category"]
        urls = e["primary_urls"]
        if id_ in seen or cat not in categories or not urls:
            fail("bad independent sample event")
        seen.add(id_)
        if any(urlsplit(url).scheme != "https" or not urlsplit(url).hostname for url in urls):
            fail("bad primary URL")
        state = e["state"]
        if state not in {"matched", "not_seen_in_candidate_set", "source_unavailable", "held", "excluded", "ambiguous"}:
            fail("unrecognized independent event disposition")
        slugs = e.get("reader_cards", [])
        if (state == "matched") != bool(slugs):
            fail("matched sample must name reader cards, pending/excluded sample must not")
        if any(slug in owner_by_slug or slug not in cards or cards[slug]["category"] != cat for slug in slugs) or len(set(slugs)) != len(slugs):
            fail("reader card ownership ambiguous or not in checked issue")
        for slug in slugs:
            owner_by_slug[slug] = id_
        results.append({"event_key":id_, "category":cat, "status":state,
                        "primary_urls":urls, "reader_cards":slugs,
                        "duplicate_confirmed_by_reviewer":state == "matched" and len(slugs) > 1})
    return results


# A link to investigate, never an association approved for publication. This
# uses the collector's explicit alternate-source attempt, not semantic reuse.
_SYNDICATION_SUFFIX = re.compile(
    r"(?:\s*\([^()]{1,35}\))?\s*[-–｜|]\s*(?:Yahoo!ニュース|au Webポータル)$", re.I
)
def title_key(title, publisher):
    title = _SYNDICATION_SUFFIX.sub("", unicodedata.normalize("NFKC", title or ""))
    if publisher in {"Yahoo!ニュース", "au Webポータル"}:
        title = re.sub(r"\s*\([^()]{1,35}\)\s*$", "", title)
    return " ".join(title.split()).casefold()

def unbound_body_candidates(event, records):
    out = set()
    for entry in event["evidence"]:
        if entry.get("evidence_depth") != "headline":
            continue
        title = title_key(entry.get("title"),entry.get("source"))
        day = entry.get("date")
        if not title or not day:
            continue
        def exact_record(record):
            return (record.get("observed") is True and record.get("published_date") == day
                    and title_key(record.get("title"),record.get("label")) == title)
        alternate_ids = {
            key for record in records
            if exact_record(record) and record.get("label") == entry.get("source")
            for key in record.get("discovery_query_ids", []) if key.startswith("alternate-source:")
        }
        for record in records:
            url = record.get("url") or ""
            if (alternate_ids.intersection(record.get("discovery_query_ids", []))
                    and exact_record(record) and record.get("label") != entry.get("source")
                    and record.get("article_body_policy") == "clean-body-v2"
                    and not record.get("body_transport_limit_reached")
                    and (record.get("excerpt") or "").strip() and urlsplit(url).scheme == "https"):
                out.add(url)
    return sorted(out)


def triage(root, config_path, independent_path=None):
    cfg = read(config_path)
    categories = [c["label"] for c in cfg["categories"]]
    if not categories or len(set(categories)) != len(categories):
        fail("category configuration is ambiguous")
    docs = {n: (root/n).read_bytes() for n in (
        "editor_packet.json", "editor_review.json", "issue.json", "plus_review_receipt.json", "eval_report.json")}
    data = {n:json.loads(b) for n,b in docs.items()}
    pkt, review, issue, receipt, ev = data.values()
    day = issue["issue_date"]
    if any(x["issue_date"] != day for x in data.values()):
        fail("mismatched issue date")
    binding = receipt["artifact_binding"]
    if binding["issue_date"] != day:
        fail("wrong binding day")
    hashes = binding["sha256"]
    for n in ("evidence.json", "editor_packet.json", "editor_review.json", "issue.json"):
        if hashlib.sha256((root/n).read_bytes() if n == "evidence.json" else docs[n]).hexdigest() != hashes[n]:
            fail("wrong edition or altered " + n)
    if pkt["evidence_sha256"] != review["evidence_sha256"] or pkt["evidence_sha256"] != hashes["evidence.json"]:
        fail("wrong Evidence binding")
    evidence = read(root/"evidence.json")
    if evidence["issue_date"] != day or set(evidence["categories"]) != set(categories):
        fail("wrong sealed source roster")
    keys = {}
    packet_events = {}
    for req in pkt["requests"]:
        if req["category"] not in categories:
            fail("unknown packet category")
        for e in req["payload"]["events"]:
            k = (req["request_id"], e["id"])
            if k in keys:
                fail("duplicate packet event")
            keys[k] = req["category"]
            packet_events[k] = e
    response = {}
    for req in review["responses"]:
        for e in req["response"]["events"]:
            k = (req["request_id"], e["event_id"])
            if k in response or k not in keys:
                fail("review event identity disputed")
            response[k] = e["decision"]
    if set(response) != set(keys):
        fail("review coverage incomplete (not zero)")
    pending = {}
    for e in issue["pending_editorial_events"]:
        k = (e["request_id"], e["event_id"])
        if k in pending or k not in keys or e["category"] != keys[k] or not e.get("reason"):
            fail("invalid pending identity/category/reason")
        pending[k] = e["reason"]
    if {k for k,v in response.items() if v=="pending_validation"} != set(pending):
        fail("pending sets differ")
    if receipt["pending_events"] != len(pending) or receipt["candidate_events"] != len(keys):
        fail("edition counters do not reconcile")
    cards = get_cards(issue, categories)
    if receipt["published_cards"] != len(cards):
        fail("published details do not reconcile")
    if ev["metrics"]["review_events"] != len(keys) or ev["metrics"]["published_updates"] != len(cards):
        fail("evaluation counters do not match the bound issue")
    audits = {x["category"]:x for x in receipt["category_audit"]}
    if set(audits) != set(categories) or len(receipt["category_audit"]) != len(categories):
        fail("category audit incomplete")
    query_buckets = {c:[] for c in categories}
    for q in ev["metrics"]["unresolved_queries"]:
        prefix, sep, _ = q.partition(":")
        if not sep or prefix not in query_buckets:
            fail("unknown query category")
        query_buckets[prefix].append(q)
    sample = read(independent_path) if independent_path else None
    if sample and (sample["issue_date"] != day or sample["issue_sha256"] != hashes["issue.json"]):
        fail("independent checks refer to another issue")
    checks = list_checks(categories,cards,sample)
    rows = {}
    lane_action = {
        "source_recovery": "retrieve_original_before_review",
        "resource_or_time": "wait_for_verified_capacity_then_resume_only_this_event",
        "editorial_or_validation": "repair_this_event_only_after_validation_diagnosis",
        "reader_duplicate": "compare_original_events_before_merge_or_exclusion",
        "undetermined": "diagnose_stage_before_any_new_request",
    }
    for c in categories:
        event_count = sum(v==c for v in keys.values())
        detail_count = sum(v["category"]==c for v in cards.values())
        stages = Counter(stage_of(reason) for k,reason in pending.items() if keys[k]==c)
        a = audits[c]
        if a["candidate_events"] != event_count or a.get("pending_validation") != sum(stages.values()) or a["final_cards"] != detail_count:
            fail("category counts do not reconcile: "+c)
        followup = []
        if query_buckets[c]: followup.append("retry_named_discovery_queries_only")
        if a.get("unresolved_body_urls") or stages.get("source_recovery"):
            followup.append("retrieve_missing_body_not_reedit")
        if stages.get("resource_or_time"): followup.append("reconcile_resources_before_resuming_pending_ids")
        if stages.get("editorial_or_validation"): followup.append("repair_targeted_validation_failure")
        if stages.get("reader_duplicate"): followup.append("compare_duplicate_events_using_primary_evidence")
        if stages.get("undetermined"): followup.append("classify_unknown_editorial_stop")
        if ev["source_diagnostics"][c].get("weak_material_topics"):
            followup.append("compare_weak_topics_with_independent_primary_feeds")
        if any(x["category"] == c and x["duplicate_confirmed_by_reviewer"] for x in checks):
            followup.append("retain_distinct_facts_and_choose_one_card_per_confirmed_event")
        pending_work = []
        for (request, event), reason in sorted(pending.items()):
            if keys[(request, event)] != c:
                continue
            stage = stage_of(reason)
            sealed_candidates = (unbound_body_candidates(packet_events[(request,event)],
                                  evidence["categories"][c]["records"])
                                  if stage == "source_recovery" else [])
            work = {"request_id": request, "event_id": event, "stage": stage,
                    "next_action": lane_action[stage], "reason": reason}
            if sealed_candidates:
                work.update(next_action="inspect_sealed_body_binding_before_any_fetch",
                            unbound_sealed_body_urls=sealed_candidates)
            pending_work.append(work)
        rows[c] = {"candidate_events":event_count, "editorial_pending":dict(stages),
                   "pending_work":pending_work,"follow_up":followup,
                   "published_details":detail_count, "unresolved_query_observations":query_buckets[c],
                   "receipt_unresolved_search_observations":a.get("unresolved_searches"),
                   "unresolved_collected_body_urls":a.get("unresolved_body_urls"),
                   "unreported_collected_official_sports_urls":a.get("unreported_official_result_urls"),
                   "weak_material_topics":ev["source_diagnostics"][c].get("weak_material_topics"),
                   "independent_recall":"unmeasured",
                   "independent_reviewed_events":[x for x in checks if x["category"]==c]}
    return {"issue_date":day,"issue_sha256":hashes["issue.json"],
            "candidate_events":len(keys),"pending_events":len(pending),"evidence_sha256":hashes["evidence.json"],
            "published_details":len(cards),"rows":rows,
            "independent_reviewed_case_count":len(checks),
            "scope_notes":["Query attempts, article bodies, candidate events and reader cards are different denominators.",
                           "Explicit independent cases are a limited sample, not a claim of category-wide recall.",
                           "No model requests, discovery reruns, or publishing performed."]}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("state_directory",type=Path)
    p.add_argument("coverage_config",type=Path)
    p.add_argument("--independent",type=Path)
    args=p.parse_args()
    print(json.dumps(triage(args.state_directory,args.coverage_config,args.independent),ensure_ascii=False,indent=2))


if __name__ == "__main__":
    main()
