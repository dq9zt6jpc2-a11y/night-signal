#!/usr/bin/env python3
"""Apply a protected, negative-only first-release correction to a trusted artifact."""
import hashlib
import json
import re
import sys
from pathlib import Path

from night_signal_scoped_repair import events, live_feedback

CONTRACT = "night-signal-first-release-recovery-v1"
HASH = re.compile(r"[0-9a-f]{64}")
ID = re.compile(r"[1-9][0-9]*")
REVIEW = "codex-plus-editor-v2"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(value):
    return hashlib.sha256(value).hexdigest()


def remove_repeat(target, reverse=False):
    removed = 0
    for item in target["items"]:
        prior = set()
        points = item["summary_points"]
        for point in (reversed(points) if reverse else points):
            # Keep every point and source binding. Only drop a
            # complete repeat ignoring Japanese commas, retaining nonempty points.
            kept = []
            for sentence in re.split(r"(?<=[。！？])", point["text"]):
                if sentence.replace('、', '') in prior and sentence.endswith(("。", "！", "？")):
                    removed += 1
                    continue
                kept.append(sentence)
                prior.add(sentence.replace('、', ''))
            point["text"] = "".join(kept)
            require(point["text"].strip(), "would remove an entire point")
    require(removed == 1, "expected one exact repeat per event")


def replay(request, feedback, original_bytes, expected_issue):
    fields = {"contract", "issue_date", "failed_run_id", "source_run_id",
              "evidence_sha256", "original_review_sha256", "corrected_review_sha256", "changes"}
    require(set(request) == fields and request["contract"] == CONTRACT, "invalid recovery request contract")
    require(request["issue_date"] == expected_issue, "recovery request names a different issue")
    for key in ("failed_run_id", "source_run_id"):
        require(isinstance(request[key], str) and ID.fullmatch(request[key]), "invalid recovery run ID")
    for key in ("evidence_sha256", "original_review_sha256", "corrected_review_sha256"):
        require(isinstance(request[key], str) and HASH.fullmatch(request[key]), "invalid recovery digest")
    source = json.loads(original_bytes)
    require(source.get("contract") == REVIEW and source.get("issue_date") == expected_issue
            and source.get("evidence_sha256") == request["evidence_sha256"]
            and (source.get("evaluation") or {}).get("provider") == "cloudflare-workers-ai"
            and digest(original_bytes) == request["original_review_sha256"], "original artifact binding changed")
    log = feedback.get("validator_log_tail", "")
    repeated = "QUALITY GATE FAILED: root page card summary repeats the same sentence" in log.splitlines()
    retry = (feedback.get("failed_stage") == "apply" and feedback.get("recovery_attempt") == 1
             and "no_material_fact_after_normalization" in log and "invalid_summary_point" in log)
    submitted = request["original_review_sha256"]
    cluster = any(line.startswith("QUALITY GATE FAILED: root page duplicate displayed news clusters: ")
                  for line in log.splitlines())
    if cluster and feedback.get("recovery_attempt") == 1:
        # Reconstruct the already accepted sentence correction; the live
        # feedback digest must match before any additional quarantine.
        for target in events(source).values():
            if target.get("decision") != "publish":
                continue
            candidate = json.loads(json.dumps(target))
            try:
                remove_repeat(candidate, reverse=True)
            except ValueError:
                continue
            target.update(candidate)
        submitted = digest(json.dumps(source, ensure_ascii=False).encode("utf-8"))
    if retry:
        # Bind to the precise previous replay, not an arbitrary failed edit.
        prior = json.loads(original_bytes)
        prior_events = events(prior)
        for change in request["changes"]:
            key = (change["request_id"], change["event_id"])
            require(key in prior_events and all(json.dumps(k) in log for k in key), "unrelated replay")
            remove_repeat(prior_events[key])
        submitted = digest(json.dumps(prior, ensure_ascii=False).encode("utf-8"))
        repeated = True
    require(feedback.get("status") == "failed"
            and (feedback.get("failed_stage") == "gates" or retry)
            and feedback.get("issue_date") == expected_issue
            and feedback.get("workflow_run_id") == request["failed_run_id"]
            and feedback.get("independent_run_id") == request["source_run_id"]
            and feedback.get("submitted_evidence_sha256") == request["evidence_sha256"]
            and feedback.get("submitted_review_sha256") == submitted
            and (cluster or repeated or "detail page appears copied from previous day:" in log),
            "latest trusted failure does not match the known release-gate incident")
    changes = request["changes"]
    require(isinstance(changes, list) and 1 <= len(changes) <= 4, "invalid number of event changes")
    current = events(source)
    seen = set()
    matched_cluster = False
    for change in changes:
        kind = change.get("decision")
        fields = {"request_id", "event_id", "decision"}
        if repeated:
            require(set(change) == fields and kind == "remove_exact_repeat", "only exact repeat removal permitted")
            key = (change["request_id"], change["event_id"])
            require(key in current and key not in seen, "missing or duplicate event target")
            target = current[key]
            require(target.get("decision") == "publish", "not published")
            remove_repeat(target, reverse=retry)
            seen.add(key)
            continue
        if kind == "pending_validation":
            fields.add("reason")
        require(set(change) == fields and kind in {"pending_validation", "no_material_update"},
                "only bounded removal or quarantine of published events is permitted")
        key = (change["request_id"], change["event_id"])
        require(key not in seen and key in current, "missing or duplicate event target")
        target = current[key]
        require(target.get("decision") == "publish" and target.get("items"), "event was not publishable in the original")
        if cluster:
            require(kind == "pending_validation", "duplicate reviews require quarantine")
            matched_cluster |= any(item["title"] in log for item in target["items"])
        if kind == "pending_validation":
            require(isinstance(change["reason"], str) and 1 <= len(change["reason"].strip()) <= 400,
                    "a concise pending reason is required")
        replacement = {"event_id": key[1], "decision": kind, "items": []}
        if kind == "pending_validation":
            replacement["reason"] = change["reason"]
        target.clear()
        target.update(replacement)
        seen.add(key)
    require(not cluster or matched_cluster, "unrelated cluster")
    out = json.dumps(source, ensure_ascii=False).encode("utf-8")
    require(digest(out) == request["corrected_review_sha256"], "corrected review does not match the independently checked digest")
    return out


def main():
    issue, request_file, original, output = sys.argv[1:]
    request = json.loads(Path(request_file).read_bytes())
    result = replay(request, live_feedback(issue, request["failed_run_id"], request["source_run_id"]),
                    Path(original).read_bytes(), issue)
    Path(output).write_bytes(result)


if __name__ == "__main__":
    main()
