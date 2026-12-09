#!/usr/bin/env python3
"""Apply explicitly reviewed exclusions to an exact committed review, never to Evidence."""
import hashlib
import json
import sys
from pathlib import Path

ALLOWED = {"duplicate_previous_event", "duplicate_current_issue_event",
           "background_or_navigation", "wrong_entity_or_category", "no_material_update",
           "pending_validation", "publish"}

def bound_summary_refs(points):
    if not isinstance(points, list) or not points:
        raise ValueError("invalid replacement summary points")
    refs = set()
    for point in points:
        if (not isinstance(point, dict) or set(point) != {"text", "source_fact_ids", "evidence_ids"}
                or not isinstance(point["text"], str) or not point["text"].strip()
                or not isinstance(point["source_fact_ids"], list) or not point["source_fact_ids"]
                or not isinstance(point["evidence_ids"], list) or not point["evidence_ids"]
                or any(not isinstance(ref, str) or not ref for ref in point["source_fact_ids"] + point["evidence_ids"])):
            raise ValueError("invalid replacement summary point")
        if ({ref.split(":", 1)[0] for ref in point["source_fact_ids"]} != set(point["evidence_ids"])
                or any(":" not in ref for ref in point["source_fact_ids"])):
            raise ValueError("replacement facts do not bind to their sources")
        refs.update(point["source_fact_ids"])
    return refs


def corrected_review(raw, patch, issue):
    if patch.get("contract") != "night-signal-operator-correction-v1" or patch.get("issue_date") != issue or patch.get("provenance") != "interactive-editorial-audit":
        raise ValueError("wrong correction contract, provenance or date")
    blob = hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()
    if blob != patch.get("base_review_blob"):
        raise ValueError("base review changed")
    review = json.loads(raw)
    if review.get("issue_date") != issue:
        raise ValueError("wrong base issue")
    entries = {(r["request_id"], e["event_id"]): e for r in review["responses"] for e in r["response"]["events"]}
    changes = patch.get("changes")
    automated = patch.get("automated_pending_recovery", False)
    if not isinstance(automated, bool):
        raise ValueError("invalid automated recovery flag")
    if automated and (not isinstance(patch.get("source_commit"), str) or not patch["source_commit"]):
        raise ValueError("automated recovery requires a pinned source commit")
    if not isinstance(changes, list) or not changes:
        raise ValueError("empty correction")
    seen = set()
    for row in changes:
        key = row["request_id"], row["event_id"]
        old = entries.get(key)
        if (key in seen or old is None or row.get("decision") not in ALLOWED
            or not isinstance(row.get("reason"), str) or not row["reason"].strip()
            or row.get("previous_decision") not in {"pending_validation", "publish"}
            or old.get("decision") != row["previous_decision"]):
            raise ValueError("invalid, stale or duplicate correction: " + repr(key))
        if "replacement_summary_points" in row and (
            automated or row["previous_decision"] != "publish" or row["decision"] != "publish"
            or not isinstance(patch.get("source_commit"), str) or len(patch["source_commit"]) != 40
        ):
            raise ValueError("summary substitutions require a manual, pinned published correction")
        if old["decision"] == "publish" and [i.get("title") for i in old["items"]] != [row.get("previous_title")]:
            raise ValueError("published title does not match the reviewed target")
        if automated and (row["previous_decision"] != "pending_validation" or row["decision"] == "pending_validation"):
            raise ValueError("automated recovery is pending-only")
        seen.add(key)
        if row["decision"] == "publish":
            if old["decision"] == "pending_validation":
                items = row.get("replacement_items")
                if not isinstance(items, list) or not items or any(not isinstance(item, dict) for item in items):
                    raise ValueError("pending publication requires explicit reviewed replacement items")
                # This is only a proposed review. The ordinary apply-review
                # validator must still accept every fact ID and exact source.
                old.clear()
                old.update(event_id=key[1], decision="publish", items=items)
            else:
                # A scoped correction can rephrase but must preserve the original fact IDs.
                title = row.get("replacement_title")
                if not isinstance(title,str) or not title.strip() or title==row["previous_title"]:
                    raise ValueError("invalid headline-only correction")
                if "replacement_summary_points" in row:
                    item = old["items"][0]
                    points = row["replacement_summary_points"]
                    if bound_summary_refs(points) != bound_summary_refs(item["summary_points"]):
                        raise ValueError("replacement changed accepted fact IDs")
                    item["summary_points"] = points
                old["items"][0]["title"] = title
        elif row["decision"] == "pending_validation":
            # A published defect with real new evidence must stay visible in the
            # pending ledger, not be falsely declared resolved.
            if old["decision"] != "publish":
                raise ValueError("only published defects can be returned to pending")
            old.clear()
            old.update(event_id=key[1],decision="pending_validation",items=[],reason=row["reason"])
        else:
            old.clear()
            old.update(event_id=key[1], decision=row["decision"], items=[])
    review["operator_correction"] = patch
    return review

if __name__ == "__main__":
    source, patch, output, issue = sys.argv[1:]
    result = corrected_review(Path(source).read_bytes(), json.loads(Path(patch).read_text()), issue)
    Path(output).write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
