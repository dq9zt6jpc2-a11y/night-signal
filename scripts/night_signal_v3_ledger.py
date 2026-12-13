#!/usr/bin/env python3
"""Read-only v3 migration ledger for sealed Evidence and editor checkpoints.

An event signature is a conservative work key, not a judgment of material
identity. Uncertain candidates and every local binding remain in the ledger.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import date
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

from night_signal_candidate_inventory import inventory


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def sha(value):
    return hashlib.sha256(json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode()).hexdigest()


def load(path):
    raw = path.read_bytes()
    value = json.loads(raw, object_pairs_hook=unique_object)
    if not isinstance(value, dict):
        raise ValueError(f"{path.name}: expected an object")
    return value, hashlib.sha256(raw).hexdigest()


def check_counts(rows):
    return dict(Counter(x.get("slot_state", "unknown") for x in rows))


def check_date(payload, expected, label):
    if payload.get("issue_date") != expected:
        raise ValueError(f"{label}: wrong issue date")


def public_url(value):
    parts = urlsplit(value or "")
    return value if parts.scheme in {"https", "http"} and parts.hostname and not parts.username and not parts.password else None


def body_manifest(evidence):
    """Version URLs by exact transport content; do not conflate updated URLs."""
    by_version = defaultdict(set)
    diagnostics = {}
    for category, section in evidence["categories"].items():
        for record in section["records"]:
            url = public_url(record.get("publisher_url") or record.get("resolved_url") or record.get("url"))
            if not url:
                continue
            content = {k: record.get(k) for k in (
                "title", "published_date", "publisher_published_at", "excerpt", "evidence",
                "article_body_policy", "body_transport_limit_reached")}
            by_version[(url, sha(content), bool(record.get("observed")))].add(category)
        diagnostics[category] = {
            "registered_source_checks": check_counts(section.get("source_checks", [])),
            "discovery_checks": check_counts(section.get("discovery_checks", [])),
            "transport_records": len(section["records"]),
            "body_policy_counts": dict(Counter(
                row.get("article_body_policy") or "not_recorded" for row in section["records"]
            )),
        }
    versions = [{"url": url, "content_sha256": digest, "observed": observed,
                 "categories": sorted(labels)}
                for (url, digest, observed), labels in sorted(by_version.items())]
    return versions, diagnostics


FACT = re.compile(r"\[(e\d+:f\d+)\]")


def facts_of(event):
    sources = {}
    facts = {}
    for evidence in event["evidence"]:
        key = evidence["id"]
        if key in sources:
            raise ValueError(f"duplicate local Evidence id: {key}")
        sources[key] = evidence
        body = evidence.get("body", "")
        marks = list(FACT.finditer(body))
        for i, mark in enumerate(marks):
            fact = mark[1]
            if not fact.startswith(key + ":") or fact in facts:
                raise ValueError(f"ambiguous local fact id: {fact}")
            facts[fact] = body[mark.end():marks[i+1].start() if i+1 < len(marks) else len(body)].strip()
    return sources, facts


def point_errors(response, sources, facts):
    if response.get("decision") != "publish":
        return []
    items = response.get("items", [])
    errors = [] if items else ["missing_publish_items"]
    for item in items:
        points = item.get("summary_points", [])
        if item.get("information_complete") is not True or not points:
            errors.append("missing_information_or_points")
        for point in points:
            ids = point.get("source_fact_ids") or []
            evidence_ids = point.get("evidence_ids") or []
            if (not ids or not evidence_ids or not point.get("text")
                    or any(ref not in facts or not facts[ref] for ref in ids)
                    or any(ref not in sources for ref in evidence_ids)
                    or set(evidence_ids) != {ref.split(":", 1)[0] for ref in ids}):
                errors.append("unbound_fact_reference")
    return sorted(set(errors))


def review_by_id(review):
    result = {}
    for row in (review or {}).get("responses", []):
        for item in row["response"]["events"]:
            ref = (row["request_id"], item["event_id"])
            if ref in result:
                raise ValueError("duplicated editor decision")
            result[ref] = item
    return result


def compare_primary_expectations(evidence, expectations, issue_date):
    """Cross-check an independently assembled release list against acquisition.

    This checks correspondence only, not who gathered the list, whether it is
    exhaustive, or whether the acquired body supports the editorial claims.
    """
    if expectations is None:
        return {"status": "unmeasured"}
    check_date(expectations, issue_date, "independent audit input")
    rows = expectations.get("releases")
    if not isinstance(rows, list) or not rows:
        raise ValueError("independent audit requires explicit release records")
    observed = defaultdict(list)
    for category, section in evidence["categories"].items():
        for r in section["records"]:
            for value in {r.get("publisher_url"), r.get("resolved_url"), r.get("url")}:
                if public_url(value):
                    observed[(category, value)].append(r)
    results = []
    checked = set()
    for row in rows:
        category, url = row["category"], row["url"]
        key = (category, url)
        if category not in evidence["categories"] or not public_url(url) or key in checked:
            raise ValueError("invalid or duplicate independent release record")
        checked.add(key)
        records = observed.get(key, [])
        status = "url_absent_from_category"
        if records:
            status = "url_present_body_unverified"
            if all(r.get("observed") is not True for r in records):
                status = "attempted_not_observed"
        results.append({"category": category, "url": url, "acquisition": status})
    return {"status": "cross_checked_not_exhaustive", "releases": results}


def scan(folder, include_editor=True, expectations=None):
    issue_date = date.fromisoformat(folder.name).isoformat()
    evidence, evidence_hash = load(folder / "evidence.json")
    packet, packet_hash = load(folder / "editor_packet.json")
    check_date(evidence, issue_date, "evidence")
    check_date(packet, issue_date, "packet")
    if packet.get("evidence_sha256") != evidence_hash:
        raise ValueError("packet does not bind the sealed Evidence")
    review_path = folder / "editor_review.json"
    if include_editor and review_path.exists():
        review, review_hash = load(review_path)
        check_date(review, issue_date, "review")
        if review.get("evidence_sha256") != evidence_hash:
            raise ValueError("review does not bind the sealed Evidence")
    else:
        review, review_hash = None, None
    reviews = review_by_id(review)
    versions, coverage = body_manifest(evidence)
    work_groups = defaultdict(list)
    candidates = []
    seen = set()
    for req in packet["requests"]:
        category = req["category"]
        per_category = coverage[category]
        for event in req["payload"]["events"]:
            ref = (req["request_id"], event["id"])
            if ref in seen:
                raise ValueError("duplicated candidate id")
            seen.add(ref)
            sources, facts = facts_of(event)
            # Include publisher evidence, prior updates, novelty context, policy,
            # schema and quality route; never reuse after changing any of them.
            context = {k: v for k, v in req["payload"].items() if k != "events"}
            event_context = {k: v for k, v in event.items() if k != "id"}
            identity = sha([category, packet.get("editor_contract_sha256"),
                            packet.get("policy"), req.get("quality_route"), context, event_context])
            response = reviews.get(ref, {})
            decision = response.get("decision") or "not_evaluated"
            work_groups[identity].append(list(ref))
            per_category.setdefault("candidate_decisions", Counter())[decision] += 1
            candidates.append({"ref": list(ref), "category": category,
                               "work_key": identity, "decision": decision,
                               "reason": response.get("reason"),
                               "is_body_supported": any(s.get("evidence_depth") == "body" for s in sources.values()),
                               "local_fact_count": len(facts),
                               "binding_errors": point_errors(response, sources, facts)})
    if set(reviews) - seen:
        raise ValueError("editor review contains an unknown candidate")
    issue = None
    if include_editor and (folder / "issue.json").exists():
        issue, issue_hash = load(folder / "issue.json")
        check_date(issue, issue_date, "render input")
    else:
        issue_hash = None
    return {
        "issue_date": issue_date, "mode": "shadow_only",
        "bind": {"evidence_sha256": evidence_hash, "packet_sha256": packet_hash,
                 "review_sha256": review_hash, "issue_sha256": issue_hash},
        "candidate_inventory": inventory(packet),
        "source_versions": versions,
        "coverage": coverage,
        "candidates": candidates,
        "exact_work_groups": [{"key": key, "refs": refs}
                              for key, refs in sorted(work_groups.items()) if len(refs) > 1],
        "independent_coverage": compare_primary_expectations(evidence, expectations, issue_date),
        "reader_delivery": {"status": "unverified"},
        "openai_token_usage": {"status": "unmeasured"},
        "quality": {"source_fact_binding_errors": sum(bool(row["binding_errors"]) for row in candidates),
                    "semantic_entailment": "unverified"},
        "review_resume_refs": [row["ref"] for row in candidates
                               if row["decision"] in {"not_evaluated", "pending_validation"}],
        "render_input": {"pending": len(issue.get("pending_editorial_events", []))} if issue else None,
        "complete": False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--collection-only", action="store_true")
    parser.add_argument("--compact", action="store_true", help="omit source URLs and item-level diagnostics")
    parser.add_argument("--expected-primary", type=Path, help="independently assembled release URL inventory")
    args = parser.parse_args()
    expectations = load(args.expected_primary)[0] if args.expected_primary else None
    report = scan(args.folder, include_editor=not args.collection_only, expectations=expectations)
    if args.compact:
        for field in ("source_versions", "candidates", "exact_work_groups", "review_resume_refs"):
            report[field + "_count"] = len(report.pop(field))
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
