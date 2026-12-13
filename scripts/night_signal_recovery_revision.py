#!/usr/bin/env python3
"""Stage append-only late primary Evidence; never replace the sealed input.

Only the explicit trusted request, live official source body and exact base hashes
authorize a revision. A revision is not publishable until the full editor and
publisher gates accept it, without dropping already published cards.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import re
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import night_signal_core as core
import night_signal_evidence as evidence
import night_signal_plus_editor as editor

JST = ZoneInfo("Asia/Tokyo")
CONTRACT = "night-signal-late-evidence-v1"
NAMES = ("evidence.json", "editor_packet.json", "editor_review.json", "issue.json")


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write(path, value):
    editor.write_json_atomic(Path(path), value)


def host(url):
    p = urlsplit(url)
    if p.scheme != "https" or not p.hostname or p.username or p.password or p.port not in {None, 443}:
        raise ValueError("late source must be a direct HTTPS official URL")
    return p.hostname.lower().removeprefix("www.")


SHARED_HOSTS = {"x.com", "twitter.com", "github.com", "youtube.com", "youtu.be",
                "medium.com", "linkedin.com", "facebook.com", "instagram.com",
                "t.co", "sites.google.com", "prtimes.jp"}


def source_for(category, url, registry):
    h = host(url)
    path = urlsplit(url).path.rstrip("/")
    matches = []
    for source in registry.get("categories", {}).get(category, []):
        seed = str(source.get("url", ""))
        if source.get("source_class") not in {"official", "official_dataset"} or not seed.startswith("https://"):
            continue
        seed_host = host(seed)
        if h != seed_host and not h.endswith("." + seed_host):
            continue
        # Shared publishing hosts do not identify the publisher by domain.
        if seed_host in SHARED_HOSTS:
            prefix = urlsplit(seed).path.rstrip("/")
            if not prefix or (path != prefix and not path.startswith(prefix + "/")):
                continue
        matches.append(source)
    if not matches:
        raise ValueError("late source is not on a registered official publisher")
    return matches[0]


class SamePublisherRedirect(urllib.request.HTTPRedirectHandler):
    def __init__(self, category, registry, original):
        self.category, self.registry, self.original = category, registry, original

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if host(newurl) != host(self.original):
            raise ValueError("cross-publisher redirect is forbidden")
        source_for(self.category, newurl, self.registry)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def direct_source_bytes(category, url, registry, limit=2_000_000):
    opener = urllib.request.build_opener(SamePublisherRedirect(category, registry, url))
    req = urllib.request.Request(url, headers={"User-Agent": core.USER_AGENT,
         "Accept": "text/html,application/xhtml+xml,text/plain,application/xml,application/pdf"})
    with core.NETWORK_SEMAPHORE:
        with opener.open(req, timeout=12) as response:
            resolved = response.geturl()
            raw = response.read(limit+1)
            declared = response.headers.get("Content-Length", "")
            if len(raw) > limit or (declared.isdigit() and int(declared) != len(raw)):
                raise ValueError("source transport is incomplete or exceeds the bound")
            source_for(category, resolved, registry)
            return raw, response.headers.get("Content-Type",""), resolved


LISTING_DATE_CONTRACT = "night-signal-publisher-listing-date-v1"


def publisher_listing_date(category, row, resolved, document_digest, now):
    """Use a declared issuer's current listing only if URL, title, time, and bytes agree."""
    # Import on use: the independent reader also reuses direct_source_bytes.
    from night_signal_prepublication_recovery import CATEGORY, INDEX, ReleaseRows
    from night_signal_independent_coverage import canonical, fetch, instant

    proof = row.get("publisher_listing_date_proof")
    if (not isinstance(proof,dict) or proof.get("contract")!=LISTING_DATE_CONTRACT
            or category!=CATEGORY or proof.get("index_url")!=INDEX
            or proof.get("document_sha256")!=document_digest
            or set(proof)!={"contract","index_url","document_sha256","published_at"}):
        raise ValueError("invalid publisher listing date proof")
    key=canonical(row["url"])
    if not key or canonical(resolved)!=key:
        raise ValueError("publisher listing url and captured document do not match")
    try:
        at=instant(proof["published_at"])
    except (ValueError,OverflowError) as exc:
        raise ValueError("publisher listing requires an exact dated timestamp") from exc
    if (now.tzinfo is None or at>now or at.date().isoformat()!=row["published_date"]):
        raise ValueError("publisher listing timestamp is future or does not match the requested date")
    index=fetch(INDEX)
    parser=ReleaseRows()
    parser.feed(index.decode("utf-8"))
    parser.close()
    observed={(title, stamp) for url, title, stamp in parser.rows if canonical(url)==key}
    if observed!={(row["title"],proof["published_at"])}:
        raise ValueError("publisher listing does not independently bind title and publication time")
    return at.date(), {"contract":LISTING_DATE_CONTRACT,"index_url":INDEX,
                       "index_sha256":hashlib.sha256(index).hexdigest(),
                       "document_sha256":document_digest,"published_at":proof["published_at"],
                       "revalidated_at_jst":now.astimezone(JST).isoformat()}


def acquire(category, row, registry, issue, now):
    url = row["url"]
    publisher = source_for(category, url, registry)
    raw, content_type, resolved = direct_source_bytes(category, url, registry)
    if host(resolved) != host(url) or len(raw) >= 2_000_000:
        raise ValueError("late source redirected or was truncated")
    title, body = core.page_text(raw, content_type, full=True)
    body = core.clean_extracted_body_v2(body)
    published = core.embedded_document_date(raw.decode("utf-8", errors="ignore"))
    document_digest = hashlib.sha256(raw).hexdigest()
    listing = None
    if "publisher_listing_date_proof" in row:
        document_title = re.sub(r"\s*[|｜]\s*OpenAI\s*$", "", title or "", flags=re.I).strip()
        if (core.normalized_ocr_digits(document_title).casefold()
                != core.normalized_ocr_digits(row["title"]).casefold()):
            raise ValueError("official document title differs from the independently listed title")
        listing_day, listing = publisher_listing_date(category, row, resolved, document_digest, now)
        if published and published != listing_day:
            raise ValueError("document and publisher listing publication dates disagree")
        published = listing_day
    if not published or published.isoformat() != row["published_date"]:
        raise ValueError("official publication date must be extractable and match the request")
    issue_day = date.fromisoformat(issue)
    if not issue_day - timedelta(days=1) <= published <= issue_day:
        raise ValueError("source date is outside the edition's recovery window")
    if not title or not core.article_result_matches(row["title"], title):
        raise ValueError("source title does not match the requested document")
    record = {
        **publisher, "category": category, "url": resolved,
        "publisher_url": "https://" + host(resolved), "label": host(resolved),
        "source_class": "official", "observed": True,
        "title": title, "published_date": published.isoformat(),
        "excerpt": body, "evidence": body[:700], "verification_method": "direct_fetch",
        "article_body_policy": core.ARTICLE_BODY_POLICY_V2,
        "body_transport_limit_reached": False, "watch_topic_ids": row["watch_topic_ids"],
        "late_acquired_at_jst": now.isoformat(),
        "late_document_sha256": document_digest,
    }
    if listing is not None:
        record["late_publisher_listing_date_proof"] = listing
    if (not core.actual_article_body(record) or
            not core.category_identity_ok(category, title, body)):
        raise ValueError("unusable or irrelevant official source body")
    return record


def append_revision(base, additions, issue, acquired_at, base_sha):
    checked = datetime.fromisoformat(base["checked_at_jst"])
    if (base["issue_date"] != issue or acquired_at.tzinfo is None
            or acquired_at.astimezone(JST).date().isoformat() != issue
            or acquired_at <= checked):
        raise ValueError("late acquisition must follow the sealed collection on this JST date")
    if not additions:
        raise ValueError("no acquired source documents")
    revised = copy.deepcopy(base)
    seen = set()
    for category, record in additions:
        if category not in revised["categories"] or record["category"] != category:
            raise ValueError("wrong category")
        key = (category, record["url"])
        if key in seen:
            raise ValueError("duplicate requested URL")
        seen.add(key)
        if any(r.get("url") == record["url"] and core.actual_article_body(r)
               for r in base["categories"][category]["records"]):
            raise ValueError("usable document already exists in sealed input")
        revised["categories"][category]["records"].append(copy.deepcopy(record))
    # The original collection time, checks, coverage counters and registry are
    # never rewritten to pretend this document had been observed at sealing.
    revised["late_evidence_revision"] = {
        "contract": CONTRACT, "base_evidence_sha256": base_sha,
        "acquired_at_jst": acquired_at.isoformat(),
        "documents": [{"category": c, "url": r["url"],
                       "published_date": r["published_date"],
                       "document_sha256": r["late_document_sha256"]}
                      for c, r in additions],
    }
    return revised


def verify_delta(base, revised, issue, base_sha):
    metadata = revised["late_evidence_revision"]
    if metadata["contract"] != CONTRACT or metadata["base_evidence_sha256"] != base_sha:
        raise ValueError("late revision does not bind the exact base")
    additions = []
    for category, old in base["categories"].items():
        records = revised["categories"][category]["records"]
        n = len(old["records"])
        if records[:n] != old["records"]:
            raise ValueError("late revision modified sealed source records")
        additions.extend((category, r) for r in records[n:])
    expected = append_revision(base, additions, issue,
                               datetime.fromisoformat(metadata["acquired_at_jst"]), base_sha)
    if expected != revised:
        raise ValueError("late revision changed sealed facts or collection proof")
    for category, record in additions:
        digest = record.get("late_document_sha256", "")
        if (record.get("source_class") != "official" or
            record.get("verification_method") != "direct_fetch" or
            record.get("late_acquired_at_jst") != metadata["acquired_at_jst"] or
            not re.fullmatch(r"[0-9a-f]{64}", digest) or
            not core.actual_article_body(record)):
            raise ValueError("late primary document is not a complete body with provenance")
        source_for(category, record["url"], core.load_object(core.SOURCE_CONFIG))
        listing = record.get("late_publisher_listing_date_proof")
        if listing is not None:
            from night_signal_prepublication_recovery import CATEGORY, INDEX
            from night_signal_independent_coverage import instant
            if (not isinstance(listing,dict) or category!=CATEGORY or listing.get("index_url")!=INDEX
                    or listing.get("contract")!=LISTING_DATE_CONTRACT
                    or listing.get("document_sha256")!=digest
                    or not re.fullmatch(r"[0-9a-f]{64}", str(listing.get("index_sha256")))
                    or instant(listing["published_at"]).date().isoformat()!=record["published_date"]
                    or listing.get("revalidated_at_jst")!=metadata["acquired_at_jst"]
                    or instant(listing["published_at"])>instant(listing["revalidated_at_jst"])):
                raise ValueError("publisher listing proof does not bind the captured document version")
        published = date.fromisoformat(record["published_date"])
        issue_day = date.fromisoformat(issue)
        if not issue_day - timedelta(days=1) <= published <= issue_day:
            raise ValueError("late primary document date is out of range")
    return additions


def verify_base(base_dir, manifest, issue):
    if manifest.get("contract") != CONTRACT or manifest.get("issue_date") != issue:
        raise ValueError("wrong revision contract/date")
    if set(manifest.get("base_sha256", {})) != set(NAMES):
        raise ValueError("missing base artifact hashes")
    for name in NAMES:
        if sha(base_dir / name) != manifest["base_sha256"][name]:
            raise ValueError("base moved: " + name)


def bind_request_hashes(request, hashes):
    """Deferred intent pins sealed inputs; bind the other two artifacts only
    once the runtime independently verifies the first reader-visible issue."""
    deferred = request.get("defer_until_first_reader_verification", False)
    if not isinstance(deferred, bool):
        raise ValueError("invalid deferred-recovery flag")
    expected = ({name: hashes[name] for name in NAMES[:2]} if deferred else hashes)
    if (request.get("base_evidence_sha256") != hashes["evidence.json"] or
            request.get("base_sha256") != expected):
        raise ValueError("request is stale or does not pin the required accepted base artifacts")
    if set(hashes) != set(NAMES):
        raise ValueError("four accepted base hashes are required at stage")
    return dict(hashes)


def stage(issue, request, base_dir, output, now=None):
    now = now or datetime.now(JST)
    base_dir, output = Path(base_dir), Path(output)
    if request.get("contract") != CONTRACT or request.get("issue_date") != issue:
        raise ValueError("wrong late source request contract/date")
    hashes = bind_request_hashes(request, {name: sha(base_dir / name) for name in NAMES})
    base = read(base_dir / "evidence.json")
    packet = read(base_dir / "editor_packet.json")
    review = read(base_dir / "editor_review.json")
    old_issue = read(base_dir / "issue.json")
    if any(x.get("issue_date") != issue for x in (base, packet, review, old_issue)):
        raise ValueError("base files have inconsistent issue dates")
    if (packet["evidence_sha256"] != hashes["evidence.json"]
            or review["evidence_sha256"] != hashes["evidence.json"]
            or old_issue["coverage_manifest"]["evidence_sha256"] != hashes["evidence.json"]):
        raise ValueError("base evidence digest mismatch")
    if now.astimezone(JST).date().isoformat() != issue or now.astimezone(JST).hour >= 19:
        raise ValueError("late source stage is limited to before the same-day 19:00 deadline")
    registry = core.load_object(core.SOURCE_CONFIG)
    topic_map = evidence.category_topics()
    docs = request.get("documents")
    if not isinstance(docs,list) or not docs:
        raise ValueError("empty late source request")
    additions = []
    seen = set()
    for row in docs:
        if datetime.now(JST).date().isoformat() != issue or datetime.now(JST).hour >= 19:
            raise ValueError("same-day deadline reached during source acquisition")
        category = row["category"]
        topics = row["watch_topic_ids"]
        key = (category, row["url"])
        if (key in seen or category not in topic_map or not isinstance(topics,list)
                or any(t not in topic_map[category] for t in topics)):
            raise ValueError("invalid or duplicate late source request")
        seen.add(key)
        additions.append((category, acquire(category, row, registry, issue, now)))
    revised = append_revision(base, additions, issue, now, hashes["evidence.json"])
    verify_delta(base, revised, issue, hashes["evidence.json"])
    evidence.validate_bundle(revised, issue)
    if output.exists():
        raise ValueError("revision directory already exists")
    output.mkdir(parents=True)
    state_root = output / "state"
    import shutil
    for prior in base_dir.parent.glob("*/issue.json"):
        if prior.parent.name < issue:
            dest = state_root / prior.parent.name / "issue.json"
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(prior, dest)
    target = state_root / issue
    target.mkdir(parents=True, exist_ok=True)
    evidence.write_bundle(target / "evidence.json", revised)
    editor.prepare_packet(issue, evidence_path=target / "evidence.json",
                          state_root=state_root, output_path=target / "editor_packet.json")
    manifest = {"contract": CONTRACT, "issue_date": issue,
                "base_sha256": hashes,
                "revision_sha256": {name: sha(target / name)
                                    for name in ("evidence.json", "editor_packet.json")},
                "acquired_documents": len(additions)}
    write(output / "revision.json", manifest)
    # Pin old packet and review for exact-event carry-forward, with no inference.
    for name in ("editor_packet.json", "editor_review.json"):
        shutil.copy2(base_dir / name, output / ("base_" + name))
    return manifest


def install(base_dir, artifact, issue):
    """Used only on trusted main after verified producer and before existing gates."""
    base_dir, artifact = Path(base_dir), Path(artifact)
    if datetime.now(JST).date().isoformat() != issue or datetime.now(JST).hour >= 19:
        raise ValueError("late revision is outside same-day release window")
    m = read(artifact / "revision.json")
    verify_base(base_dir, m, issue)
    for name in ("evidence.json", "editor_packet.json"):
        if sha(artifact / name) != m["revision_sha256"][name]:
            raise ValueError("revision artifact changed")
    orig, revised = read(base_dir / "evidence.json"), read(artifact / "evidence.json")
    additions = verify_delta(orig, revised, issue, m["base_sha256"]["evidence.json"])
    if len(additions) != m["acquired_documents"]:
        raise ValueError("revision document count mismatch")
    evidence.validate_bundle(revised, issue)
    packet, review = read(artifact / "editor_packet.json"), read(artifact / "candidate_review.json")
    actual = m["revision_sha256"]["evidence.json"]
    if any(x["issue_date"] != issue or x["evidence_sha256"] != actual
           for x in (packet, review)):
        raise ValueError("revised packet/review digest mismatch")
    import shutil
    for name in ("evidence.json", "editor_packet.json", "revision.json"):
        shutil.copy2(artifact / name, base_dir / name)


def advances(old, new):
    """Fail closed: a late revision must resolve every pending event and retain
    every verified article; never replace today's publication with a partial revision."""
    cards = lambda obj: {json.dumps(c, ensure_ascii=False, sort_keys=True) for c in obj["cards"]}
    return (old["issue_date"] == new["issue_date"]
            and old["coverage_manifest"]["evidence_sha256"] != new["coverage_manifest"]["evidence_sha256"]
            and not new.get("pending_editorial_events")
            and cards(old) <= cards(new)
            and (cards(old) < cards(new) or bool(old.get("pending_editorial_events"))))


def layout_signature(packet, request, event):
    """Ignore only transport IDs; preserve ordered evidence and all semantics."""
    from night_signal_v3_ledger import facts_of
    try:
        sources, _ = facts_of(event)
        if not sources:
            return None
        canonical = copy.deepcopy(event)
        canonical.pop("id")
        local_to_slot = {}
        for i, row in enumerate(canonical["evidence"]):
            local = row.pop("id")
            if not re.fullmatch(r"e\d+", local):
                return None
            slot = f"e{i+1:04}"
            local_to_slot[local] = slot
            row["body"] = re.sub(r"\[" + local + r":(f\d+)\]",
                                 lambda m: "[" + slot + ":" + m[1] + "]",
                                 row.get("body", ""))
            if "required_fact_ids" in row:
                if any(not re.fullmatch(local + r":f\d+", fid) for fid in row["required_fact_ids"]):
                    return None
                row["required_fact_ids"] = [
                    slot + fid[len(local):] for fid in row["required_fact_ids"]]
        payload = {k: v for k, v in request["payload"].items() if k != "events"}
        key = json.dumps([packet.get("editor_contract_sha256"), packet.get("policy"),
                          request["category"], request.get("quality_route"), payload, canonical],
                         sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        return key, local_to_slot
    except (KeyError, TypeError, ValueError):
        return None


def rebind_positive(response, old_ids, current_ids, event):
    """Rebind only a positive response whose full provenance still validates."""
    from night_signal_v3_ledger import facts_of, point_errors
    if response.get("decision") != "publish" or not response.get("items"):
        return None
    row = copy.deepcopy(response)
    row["event_id"] = event["id"]
    inverse = {v:k for k,v in current_ids.items()}
    try:
        def change(local):
            return inverse[old_ids[local]]

        for item in row["items"]:
            for point in item["summary_points"]:
                point["evidence_ids"] = [change(v) for v in point["evidence_ids"]]
                point["source_fact_ids"] = [
                    change(v.split(":", 1)[0]) + ":" + v.split(":", 1)[1]
                    for v in point["source_fact_ids"]
                ]
            if "analysis" in item:
                item["analysis"]["evidence_ids"] = [
                    change(v) for v in item["analysis"]["evidence_ids"]
                ]
        sources, facts = facts_of(event)
        return None if point_errors(row, sources, facts) else row
    except (KeyError, TypeError, ValueError, IndexError, AttributeError):
        return None


def exact_reusable_events(old_packet, old_review, new_packet):
    """Retain verified revision work; changed facts and ambiguous matches stay live."""
    if (old_packet.get("issue_date") != new_packet.get("issue_date")
            or old_packet.get("contract") != new_packet.get("contract")
            or old_packet.get("evidence_sha256") != old_review.get("evidence_sha256")
            or old_packet.get("issue_date") != old_review.get("issue_date")
            or old_packet.get("contract") != old_review.get("contract")):
        return {}

    def keys(packet):
        exact, layouts = {}, {}
        for req in packet["requests"]:
            for event in req["payload"]["events"]:
                ref = req["request_id"], event["id"]
                # Even exact events must share policy and request context.
                exact_ctx = [packet.get("editor_contract_sha256"), packet.get("policy"), req["category"],
                             req.get("quality_route"), {k:v for k,v in req["payload"].items() if k != "events"}, event]
                key = json.dumps(exact_ctx, ensure_ascii=False, sort_keys=True)
                exact.setdefault(key, []).append(ref)
                signature = layout_signature(packet, req, event)
                if signature is not None:
                    key, slots = signature
                    layouts.setdefault(key, []).append((ref, slots, event))
        return exact, layouts

    old_exact, old_layouts = keys(old_packet)
    new_exact, new_layouts = keys(new_packet)
    responses = {}
    for part in old_review["responses"]:
        for row in part["response"]["events"]:
            key = part["request_id"], row["event_id"]
            if key in responses:
                return {}
            responses[key] = row

    def settled(key):
        row = responses.get(key)
        return row if row and row.get("decision") not in {"pending_validation", "insufficient_evidence", None} else None

    carried = {}
    used = set()
    for k in sorted(new_exact.keys() & old_exact.keys()):
        if len(new_exact[k]) == len(old_exact[k]) == 1:
            previous = old_exact[k][0]
            if row := settled(previous):
                carried[new_exact[k][0]] = row
                used.add(previous)

    # Work reuse is enabled only for a genuinely bound operational packet.
    if not all(old_packet.get(k) for k in ("issue_date", "contract", "editor_contract_sha256", "evidence_sha256")):
        return carried
    for k in sorted(old_layouts.keys() & new_layouts.keys()):
        if len(old_layouts[k]) != 1 or len(new_layouts[k]) != 1:
            continue
        previous, old_ids, _ = old_layouts[k][0]
        current, new_ids, event = new_layouts[k][0]
        if previous in used or current in carried:
            continue
        if row := settled(previous):
            if rebound := rebind_positive(row, old_ids, new_ids, event):
                carried[current] = rebound
                used.add(previous)
    return carried


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="action", required=True)
    p = sub.add_parser("stage")
    p.add_argument("issue"); p.add_argument("request", type=Path)
    p.add_argument("base", type=Path); p.add_argument("output", type=Path)
    p = sub.add_parser("install")
    p.add_argument("issue"); p.add_argument("base", type=Path); p.add_argument("artifact", type=Path)
    p = sub.add_parser("advances")
    p.add_argument("old", type=Path); p.add_argument("new", type=Path)
    a = parser.parse_args()
    if a.action == "stage":
        print(json.dumps(stage(a.issue, read(a.request), a.base, a.output)))
    elif a.action == "install":
        install(a.base, a.artifact, a.issue)
    elif not advances(read(a.old), read(a.new)):
        raise SystemExit("late evidence revision did not safely advance the edition")


if __name__ == "__main__":
    main()
