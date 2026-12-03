#!/usr/bin/env python3
"""Bind an independent correction to the failed attempt and its named events."""
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

from quality_gate import (GENERIC_HEADLINE_STARTS, HEADLINE_FORBIDDEN_CHARS,
                          headline_has_abstract_phrase)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def events(review):
    result = {}
    for response in review["responses"]:
        for event in response["response"]["events"]:
            key = (response["request_id"], event["event_id"])
            if key in result:
                raise ValueError("duplicate repair event")
            result[key] = event
    return result


def headline_defect(title):
    return (headline_has_abstract_phrase(title)
            or any(char in title for char in HEADLINE_FORBIDDEN_CHARS)
            or title.startswith(tuple(GENERIC_HEADLINE_STARTS)))


def scope(feedback, original, packet, failure_id, source_id):
    """Derive exact event keys with no inference, using the trusted failure receipt."""
    review = json.loads(original.read_bytes())
    packet_data = json.loads(packet.read_bytes())
    identity = {key: review[key] for key in ("issue_date", "evidence_sha256", "contract")}
    if (feedback.get("status") != "failed"
            or feedback.get("workflow_run_id") != failure_id
            or feedback.get("independent_run_id") != source_id
            or feedback.get("issue_date") != identity["issue_date"]
            or feedback.get("submitted_evidence_sha256") != identity["evidence_sha256"]
            or feedback.get("submitted_review_sha256") != sha(original)
            or any(packet_data.get(key) != value for key, value in identity.items())):
        raise ValueError("repair failure, original review and packet do not match")
    old = events(review)
    expected = {(r["request_id"], ev["id"]) for r in packet_data["requests"]
                for ev in r["payload"]["events"]}
    if old.keys() != expected:
        raise ValueError("failed review does not account for the sealed packet")
    targets = set()
    stage = feedback.get("failed_stage")
    if stage == "apply":
        rows = feedback.get("rejected_requests", [])
        for row in rows:
            req = row["request_id"]
            rejects = {value["event_id"] for value in row.get("rejected_items", [])}
            if not rejects or set(row.get("missing_event_ids", [])) - rejects:
                raise ValueError("failure was not localized to rejected events")
            targets.update((req, event_id) for event_id in rejects)
    elif stage == "gates" and "headings are not reader-facing:" in feedback.get("validator_log_tail", ""):
        targets = {key for key, event in old.items() if any(
            headline_defect(item["title"]) for item in event.get("items", [])
        )}
    if not targets or any(key not in old or old[key]["decision"] != "publish" for key in targets):
        raise ValueError("no exact published-event repair scope")
    return {**identity, "failed_run_id": failure_id, "source_run_id": source_id,
            "original_sha256": sha(original), "packet_sha256": sha(packet),
            "stage": stage, "targets": sorted(map(list, targets))}


def verify_delta(manifest, original, repaired):
    old_review, new_review = [json.loads(path.read_bytes()) for path in (original, repaired)]
    if (sha(original) != manifest["original_sha256"]
            or any(new_review.get(key) != old_review.get(key)
                   for key in ("issue_date", "contract", "evidence_sha256", "evaluation"))):
        raise ValueError("repair changed its original review identity")
    old, new = events(old_review), events(new_review)
    targets = {tuple(key) for key in manifest["targets"]}
    if old.keys() != new.keys() or {key for key in old if old[key] != new[key]} != targets:
        raise ValueError("repair must change every rejected event and only those events")
    if any(new[key].get("decision") == "pending_validation" for key in targets):
        raise ValueError("repair left a targeted event pending")
    if manifest["stage"] == "gates":
        def without_titles(event):
            return {**event, "items": [{k: v for k, v in item.items() if k != "title"}
                                      for item in event["items"]]}
        for key in targets:
            if without_titles(old[key]) != without_titles(new[key]):
                raise ValueError("headline repair changed accepted facts")
            for before, after in zip(old[key]["items"], new[key]["items"]):
                if (headline_defect(after["title"])
                        or (before["title"] != after["title"] and not headline_defect(before["title"]))):
                    raise ValueError("headline repair failed or changed a valid heading")


def live_feedback(issue, failure_id, source_id):
    if not re.fullmatch(r"20\d{2}-\d{2}-\d{2}", issue):
        raise ValueError("invalid repair issue")
    if not all(re.fullmatch(r"[1-9][0-9]*", id_) for id_ in (failure_id, source_id)):
        raise ValueError("invalid recovery run ID")
    import os
    repo = os.environ["GITHUB_REPOSITORY"]
    run = json.loads(subprocess.check_output(["gh", "api", f"repos/{repo}/actions/runs/{failure_id}"]))
    if (run.get("path") != ".github/workflows/cloud-review-publish.yml"
            or run.get("head_branch") != "main" or run.get("conclusion") != "failure"
            or (run.get("head_repository") or {}).get("full_name") != repo):
        raise ValueError("untrusted or unfinished release failure")
    from night_signal_operational_audit import remote_json
    feedback = remote_json(repo, f"night-signal-feedback-{issue}", f"cloud-feedback/{issue}/status.json")
    if not feedback or feedback.get("workflow_run_attempt") != run.get("run_attempt"):
        raise ValueError("the release failure receipt is absent or stale")
    return feedback


if __name__ == "__main__":
    mode, issue, failed, source, original, packet, manifest, *extra = sys.argv[1:]
    value = scope(live_feedback(issue, failed, source), Path(original), Path(packet), failed, source)
    if mode == "prepare" and not extra:
        Path(manifest).write_text(json.dumps(value, ensure_ascii=False))
    elif mode == "verify" and len(extra) == 1:
        if json.loads(Path(manifest).read_bytes()) != value:
            raise ValueError("correction manifest differs from current failed attempt")
        verify_delta(value, Path(original), Path(extra[0]))
    else:
        raise ValueError("invalid scoped repair command")
