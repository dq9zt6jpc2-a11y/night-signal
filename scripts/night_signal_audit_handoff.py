"""Authorize a bounded draft for the existing late-source intake, without dispatch.

The caller must obtain run and artifact metadata directly from GitHub (not
from the artifact itself), confirm the checkout is trusted main, and serialize
any future dispatch. This module makes no network request or model call.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
import hashlib
import json
import io
import re
import zipfile

import night_signal_core as core
from night_signal_independent_coverage import canonical, instant
from night_signal_prepublication_recovery import CATEGORY, INDEX, JST, MAX_CAPTURE, SCHEMA
from night_signal_recovery_revision import CONTRACT, LISTING_DATE_CONTRACT, NAMES, bind_request_hashes

DIGEST=re.compile(r"[a-f0-9]{64}")
COMMIT=re.compile(r"[a-f0-9]{40}")
ARTIFACT_BOUND=100_000
RECEIPT_BOUND=200_000
RECEIPT_NAME="prepublication-recovery.json"
WORKFLOW=".github/workflows/unattended-collection.yml"


def hash_ok(value, expr=DIGEST):
    return isinstance(value,str) and bool(expr.fullmatch(value))


def trusted_artifact(repo, issue, run, artifact, ancestors, archive_sha256):
    if not isinstance(run,dict) or not isinstance(artifact,dict):
        return False
    number, attempt=run.get("id"),run.get("run_attempt")
    expected_repo=(run.get("head_repository") or {}).get("full_name")
    origin_repo=(run.get("repository") or {}).get("full_name")
    origin_artifact=artifact.get("workflow_run") or {}
    return (
        type(number) is int and number>0 and type(attempt) is int and attempt>0
        and run.get("path")==WORKFLOW and run.get("head_branch")=="main"
        and expected_repo==repo and origin_repo==repo
        and run.get("status")=="completed" and run.get("conclusion")=="success"
        and run.get("event") in {"schedule","push","workflow_dispatch"}
        and hash_ok(run.get("head_sha"),COMMIT) and run["head_sha"] in ancestors
        and type(artifact.get("id")) is int and artifact["id"]>0
        and origin_artifact.get("id")==number
        and origin_artifact.get("head_sha")==run["head_sha"]
        and artifact.get("name")==f"night-signal-prepublication-recovery-{issue}-{number}-{attempt}"
        and type(artifact.get("size_in_bytes")) is int and 0<artifact["size_in_bytes"]<=ARTIFACT_BOUND
        and artifact.get("expired") is False
        and hash_ok(archive_sha256) and artifact.get("digest")=="sha256:"+archive_sha256
    )


def canonical_bytes(body):
    return json.dumps(body,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()


def archive_receipt(archive):
    """Decode exactly the GitHub artifact whose bytes were authenticated."""
    if not isinstance(archive,bytes) or not 0<len(archive)<=ARTIFACT_BOUND:
        raise ValueError("invalid archive size")
    def unique_pairs(pairs):
        data={}
        for key,value in pairs:
            if key in data:
                raise ValueError("duplicate receipt key")
            data[key]=value
        return data
    with zipfile.ZipFile(io.BytesIO(archive)) as stream:
        entries=stream.infolist()
        if (len(entries)!=1 or entries[0].filename!=RECEIPT_NAME
                or not 0<entries[0].file_size<=RECEIPT_BOUND):
            raise ValueError("unexpected archive members")
        with stream.open(entries[0]) as member:
            raw=member.read(RECEIPT_BOUND+1)
        if len(raw)>RECEIPT_BOUND:
            raise ValueError("receipt too large")
    return json.loads(raw, object_pairs_hook=unique_pairs)


def existing_material(section,url):
    key=canonical(url)
    return any(r.get("observed") is True and key and
               any(canonical(r.get(field))==key for field in ("url","resolved_url","publisher_url"))
               and core.record_evidence_depth(core.record_public_title(r),r)=="body"
               for r in section.get("records",[]))


def make_draft(*, repo, issue, now, run, artifact, main_ancestors, archive, reader,
               evidence_bytes, base_hashes, previously_reserved):
    """Return a version-bound proposal or an explicit no-dispatch blocker."""
    def refuse(reason):
        return {"eligible":False,"reason":reason,"issue_date":issue,
                "dispatch_authorized":False}
    if not isinstance(now,datetime) or now.tzinfo is None:
        return refuse("unverified_clock")
    now=now.astimezone(JST)
    if now.date().isoformat()!=issue or now.time()>=time(18,30):
        return refuse("outside_existing_revision_window")
    if (not isinstance(archive,bytes) or not 0<len(archive)<=ARTIFACT_BOUND
            or not trusted_artifact(repo,issue,run,artifact,main_ancestors,hashlib.sha256(archive).hexdigest())
            or len(archive)!=artifact.get("size_in_bytes")):
        return refuse("untrusted_or_mismatched_audit_artifact")
    try:
        receipt=archive_receipt(archive)
    except (ValueError, OSError, RuntimeError, NotImplementedError, zipfile.BadZipFile):
        return refuse("invalid_verified_artifact_receipt")
    if (not isinstance(receipt,dict) or receipt.get("schema")!=SCHEMA
            or receipt.get("status")!="read_only_recovery_receipt"
            or receipt.get("issue_date")!=issue or receipt.get("index_url")!=INDEX
            or receipt.get("publication_or_inference_started") is not False
            or receipt.get("recovery_applied") is not False
            or not hash_ok(receipt.get("index_sha256"))):
        return refuse("audit_does_not_bind_current_issue")
    if (not isinstance(base_hashes,dict) or set(base_hashes)!=set(NAMES)
            or any(not hash_ok(digest) for digest in base_hashes.values())):
        return refuse("current_edition_missing_exact_hashes")
    sealed=receipt.get("bindings")
    if (not isinstance(sealed,dict) or sealed.get("evidence_sha256")!=base_hashes["evidence.json"]
            or sealed.get("packet_sha256")!=base_hashes["editor_packet.json"]):
        return refuse("seal_has_changed")
    chain=reader.get("edition_chain") if isinstance(reader,dict) else None
    binding=chain.get("artifact_binding") if isinstance(chain,dict) else None
    files=reader.get("verified_files_sha256") if isinstance(reader,dict) else None
    if (not isinstance(binding,dict) or binding.get("issue_date")!=issue
            or binding.get("sha256")!=base_hashes or chain.get("artifact_state")!="bound"
            or reader.get("issue_date")!=issue or not isinstance(files,dict)
            or not hash_ok(files.get("index.html")) or not hash_ok(files.get(f"{issue}/index.html"))
            or reader.get("root_sha256")!=files["index.html"]):
        return refuse("reader_base_is_not_the_bound_edition")
    if not isinstance(evidence_bytes,bytes) or hashlib.sha256(evidence_bytes).hexdigest()!=base_hashes["evidence.json"]:
        return refuse("evidence_bytes_do_not_bind_the_current_edition")
    try:
        existing_evidence=json.loads(evidence_bytes)
    except (UnicodeError,ValueError):
        return refuse("invalid_current_evidence")
    if (not isinstance(existing_evidence,dict) or existing_evidence.get("issue_date")!=issue
            or not isinstance(existing_evidence.get("categories",{}).get(CATEGORY),dict)):
        return refuse("bound_category_missing")
    try:
        checked=instant(receipt["observed_at"])
        initial=instant(receipt["initial_seal"])
        first_reader=instant(reader["confirmed_at"])
        starts=instant(receipt["start_exclusive"])
    except (KeyError,ValueError,TypeError,OverflowError):
        return refuse("invalid_observation_times")
    if (not starts<initial<=checked<=now or initial>first_reader or first_reader>now
            or any(moment.astimezone(JST).date().isoformat()!=issue for moment in (initial,checked,first_reader))):
        return refuse("observation_order_or_day_mismatch")
    rows=receipt.get("rows")
    if (not isinstance(rows,list) or not isinstance(previously_reserved,(list,set,tuple))
            or any(not hash_ok(r) for r in previously_reserved)):
        return refuse("audit_or_reservation_inventory_missing")
    docs={}
    next_due=[]
    accepted={"body_verified_ready_for_existing_intake","body_verified_existing_intake_date_unproven"}
    for row in rows:
        if not isinstance(row,dict) or row.get("state") not in accepted:
            continue
        url,title=row.get("url"),row.get("title")
        key=canonical(url)
        if (not key or key[0]!="openai.com" or not re.fullmatch(r"/index/[A-Za-z0-9_-]+",key[1])
                or not isinstance(title,str) or not title.strip() or len(title)>240
                or not hash_ok(row.get("document_sha256")) or not hash_ok(row.get("body_sha256"))
                or row.get("original_acquisition") not in {"release_url_absent","record_without_material_body"}):
            return refuse("malformed_qualified_source")
        try:
            raw_time=row["official_source_published_at"]
            when=instant(raw_time)
            if when!=instant(row["official_published_at"]):
                return refuse("publisher_time_does_not_match_audit_time")
        except (KeyError,ValueError,TypeError,OverflowError):
            return refuse("official_publication_time_unverified")
        if not starts<when<=checked:
            return refuse("publication_outside_independent_audit_window")
        if when.date() not in {date.fromisoformat(issue),date.fromisoformat(issue)-timedelta(days=1)}:
            return refuse("publication_outside_existing_intake_window")
        if key in docs:
            return refuse("duplicate_or_conflicting_qualified_source")
        if existing_material(existing_evidence["categories"][CATEGORY],url):
            next_due.append({"url":url,"reason":"already_has_material_body"})
            continue
        canonical_url="https://"+key[0]+key[1]+"/"
        docs[key]={"category":CATEGORY,"url":canonical_url,"title":title,"published_date":when.date().isoformat(),
                   "watch_topic_ids":["product_release"],"publisher_listing_date_proof":{
                       "contract":LISTING_DATE_CONTRACT,"index_url":INDEX,"document_sha256":row["document_sha256"],
                       "published_at":raw_time}}
    if not docs or len(docs)>MAX_CAPTURE:
        return refuse("no_new_qualified_source_or_bound_exceeded")
    request={"contract":CONTRACT,"issue_date":issue,"defer_until_first_reader_verification":False,
             "base_evidence_sha256":base_hashes["evidence.json"],"base_sha256":dict(base_hashes),
             "documents":[docs[k] for k in sorted(docs)]}
    bind_request_hashes(request,base_hashes)
    request_id=hashlib.sha256(canonical_bytes(request)).hexdigest()
    if request_id in previously_reserved:
        return refuse("exact_request_already_reserved")
    return {"eligible":True,"reason":"guarded_draft_ready","issue_date":issue,
            "request_id":request_id,"verified_collector_run_id":run["id"],
            "request":request,"already_covered":next_due,
            "candidate_and_reader_event_identity":"not_validated","dispatch_authorized":False}
