#!/usr/bin/env python3
"""Apply explicitly reviewed exclusions to an exact committed review, never to Evidence."""
import hashlib
import json
import sys
from pathlib import Path

ALLOWED = {"duplicate_previous_event", "duplicate_current_issue_event",
           "background_or_navigation", "wrong_entity_or_category", "no_material_update",
           "pending_validation", "publish"}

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
        if old["decision"] == "publish" and [i.get("title") for i in old["items"]] != [row.get("previous_title")]:
            raise ValueError("published title does not match the reviewed target")
        seen.add(key)
        if row["decision"] == "publish":
            if old["decision"] == "pending_validation":
                # Newly resolved pending items must still pass apply_review's
                # original immutable evidence, citation and fact coverage gates.
                items=row.get("replacement_items")
                if not isinstance(items,list) or not items or any(not isinstance(item,dict) or not item.get("summary_points") for item in items):
                    raise ValueError("pending correction requires explicit grounded items")
                old.clear()
                old.update(event_id=key[1],decision="publish",items=items)
            else:
                # A headline-only correction may not alter accepted facts or IDs.
                title = row.get("replacement_title")
                if old["decision"] != "publish" or not isinstance(title,str) or not title.strip() or title==row["previous_title"]:
                    raise ValueError("invalid headline-only correction")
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
