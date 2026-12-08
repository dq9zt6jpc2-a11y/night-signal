"""Stage a reviewed, sparse overlay of a retained but unpublished edition.

Outputs go only to a new staging directory. A bound replay is not proof of
trusted Web receipt, release approval, or publication.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil

import night_signal_edition_chain as edition
import night_signal_plus_editor as editor

CONTRACT = "night-signal-retained-intake-v1"
MAX_CHANGED_EVENTS = 24
_ALLOWED = {"publish", "pending_validation", "duplicate_previous_event", "duplicate_current_issue_event",
            "background_or_navigation", "wrong_entity_or_category", "no_material_update", "source_wait"}


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def digest_event(event):
    return sha(json.dumps(event, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode())


def strict(raw):
    def unique(pairs):
        value = dict(pairs)
        if len(value) != len(pairs):
            raise ValueError("duplicate JSON key")
        return value
    value = json.loads(raw, object_pairs_hook=unique)
    if not isinstance(value, dict):
        raise ValueError("expected a JSON object")
    return value


def review_slots(review):
    index = {}
    requests = set()
    for request in review["responses"]:
        rid = request["request_id"]
        if not rid or rid in requests:
            raise ValueError("missing or duplicate review request")
        requests.add(rid)
        events = request["response"]["events"]
        for i, event in enumerate(events):
            eid = event["event_id"]
            if not eid or (rid, eid) in index:
                raise ValueError("missing or duplicate review event")
            index[rid, eid] = (events, i)
    return index


def intended_keys(packet):
    keys = set()
    requests = set()
    for request in packet["requests"]:
        rid = request["request_id"]
        if not rid or rid in requests:
            raise ValueError("missing or duplicate packet request")
        requests.add(rid)
        for event in request["payload"]["events"]:
            key = rid, event["id"]
            if not key[1] or key in keys:
                raise ValueError("missing or duplicate packet event")
            keys.add(key)
    return keys


def overlay(review, packet, changes):
    slots = review_slots(review)
    if slots.keys() != intended_keys(packet):
        raise ValueError("retained review does not cover the exact packet")
    if not isinstance(changes, list) or not (0 < len(changes) <= MAX_CHANGED_EVENTS):
        raise ValueError("retained overlay must be bounded and nonempty")
    seen = set()
    for row in changes:
        key = row["request_id"], row["event_id"]
        if key in seen or key not in slots:
            raise ValueError("duplicate or unknown changed event")
        seen.add(key)
        events, idx = slots[key]
        if digest_event(events[idx]) != row["previous_event_sha256"]:
            raise ValueError("retained event bytes changed")
        new = row["replacement"]
        if (new["event_id"] != key[1] or new["decision"] not in _ALLOWED or
                not isinstance(new["items"], list) or
                (bool(new["items"]) != (new["decision"] == "publish")) or
                new == events[idx] or not row.get("reason", "").strip()):
            raise ValueError("invalid complete replacement for named event")
        if new["decision"] == "pending_validation" and not new.get("reason"):
            raise ValueError("a held event requires explanation")
        events[idx] = new
    return seen


def stage(edition_date, sealed, retained, patch, out):
    if not re.fullmatch(r"20\d\d-\d\d-\d\d", edition_date):
        raise ValueError("invalid date")
    sealed, out = sealed.resolve(), out.resolve()
    if out.exists() or sealed in out.parents or out in sealed.parents:
        raise ValueError("staging requires a new, separate output directory")
    packet_path = sealed / "state" / edition_date / "editor_packet.json"
    prior_paths = {p.parent.name: p for p in sorted((sealed / "state").glob("20??-??-??/issue.json"))
                   if p.parent.name < edition_date}
    prior_bytes = {day: p.read_bytes() for day, p in prior_paths.items()}
    prior_hashes = {day: sha(data) for day, data in prior_bytes.items()}
    inputs = {"evidence.json": sealed / "evidence.json", "editor_packet.json": packet_path,
              "candidate_review.unvalidated.json": retained}
    raw = {name: f.read_bytes() for name, f in inputs.items()}
    hashes = {name: sha(buf) for name, buf in raw.items()}
    patch_raw = patch.read_bytes()
    plan = strict(patch_raw)
    if (plan.get("contract") != CONTRACT or plan.get("issue_date") != edition_date
            or plan.get("inputs_sha256") != hashes or plan.get("prior_issue_sha256") != prior_hashes):
        raise ValueError("retained inputs do not match the reviewed intake plan")
    packet = strict(raw["editor_packet.json"])
    review = strict(raw["candidate_review.unvalidated.json"])
    if (packet.get("issue_date") != edition_date or review.get("issue_date") != edition_date or
            any(x.get("evidence_sha256") != hashes["evidence.json"] for x in (packet, review))):
        raise ValueError("retained original, review and packet do not bind the same evidence")
    if "cloud_handoff" in review:
        raise ValueError("a Web-owner handoff belongs in the existing review route")
    changed = overlay(review, packet, plan["changes"])
    out.mkdir(parents=True)
    try:
        state = out / "state"
        for day, buf in prior_bytes.items():
            prior = state / day / "issue.json"
            prior.parent.mkdir(parents=True)
            prior.write_bytes(buf)
        target = state / edition_date
        target.mkdir(parents=True)
        staged_evidence = target / "evidence.json"
        staged_evidence.write_bytes(raw["evidence.json"])
        (target / "editor_packet.json").write_bytes(raw["editor_packet.json"])
        staged_review = target / "editor_review.json"
        editor.write_json_atomic(staged_review, review)
        if sha(staged_review.read_bytes()) != plan.get("output_review_sha256"):
            raise ValueError("replayed decision bytes differ from approved plan")
        receipt = editor.apply_review(edition_date, evidence_path=staged_evidence,
                                     review_path=staged_review, state_root=state)
        if (any(sha(f.read_bytes()) != hashes[name] for name, f in inputs.items())
                or any(sha(p.read_bytes()) != prior_hashes[day] for day, p in prior_paths.items())):
            raise ValueError("input changed during intake")
        status = edition.report(target, edition_date)
        if status["artifact_state"] != "bound":
            raise ValueError("restored candidate has no coherent edition receipt")
        result = {
            "contract": CONTRACT, "issue_date": edition_date, "input_sha256": hashes,
            "prior_issue_sha256": prior_hashes,
            "plan_sha256": sha(patch_raw), "changed_events": len(changed),
            "pending": receipt["pending_events"], "detail_articles": receipt["published_cards"],
            "listing_articles": receipt["reader_update_cards"], "artifact_binding": status["artifact_binding"],
            "reader_verified": False, "web_handoff_verified": False, "publish_authorized": False,
            "next_gate": "resolve_remaining_editorial_events" if receipt["pending_events"] else "trusted_release_acceptance",
            "model_calls": 0,
        }
        editor.write_json_atomic(out / "intake_receipt.json", result)
        return result
    except BaseException:
        shutil.rmtree(out)
        raise


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("issue_date")
    p.add_argument("sealed", type=Path)
    p.add_argument("retained", type=Path)
    p.add_argument("patch", type=Path)
    p.add_argument("out", type=Path)
    a = p.parse_args()
    print(json.dumps(stage(a.issue_date, a.sealed, a.retained, a.patch, a.out), ensure_ascii=False, indent=2))
