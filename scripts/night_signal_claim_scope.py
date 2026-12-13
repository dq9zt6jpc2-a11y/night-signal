"""Bind a proposed correction to an independently reviewed, exact scope.

A receipt alone is not proof of independent review. Only callers that loaded
the scope decision through a separately authenticated reviewer may use this
validator. This module has no publishing side effects.
"""
from __future__ import annotations

import hashlib
import json

CONTRACT = "night-signal-claim-scope-v1"


def digest(value):
    return hashlib.sha256(json.dumps(
        value, sort_keys=True, ensure_ascii=False, separators=(",", ":"),
        allow_nan=False,
    ).encode()).hexdigest()


def validate(event_identity, source_sha256, corrections, facts, receipt):
    """Check every exact headline/point and every citation in the correction."""
    if (not isinstance(receipt, dict) or receipt.get("contract") != CONTRACT
            or not event_identity
            or receipt.get("event_identity") != event_identity
            or receipt.get("source_sha256") != source_sha256
            or not isinstance(source_sha256, str) or len(source_sha256) != 64
            or any(c not in "0123456789abcdef" for c in source_sha256)
            or receipt.get("fact_inventory_sha256") != digest(facts)):
        raise ValueError("scope receipt is not bound to the event and exact source")
    dispositions = receipt.get("fact_dispositions", {})
    approved = receipt.get("approved_claims", {})
    if not isinstance(dispositions, dict) or not isinstance(approved, dict):
        raise ValueError("invalid independent claim-scope decisions")
    if (not isinstance(corrections, list) or not corrections
            or any(not isinstance(claim, dict) for claim in corrections)):
        raise ValueError("missing correction claims")
    if corrections[0].get("kind") != "headline":
        raise ValueError("missing reviewed headline")
    seen = set()
    for i, claim in enumerate(corrections):
        if claim.get("kind") != ("headline" if i == 0 else "point"):
            raise ValueError("unexpected claim kind")
        ids = claim.get("fact_ids")
        if (not isinstance(ids, list) or not ids
                or any(not isinstance(f, str) for f in ids) or len(set(ids)) != len(ids)
                or not isinstance(claim.get("text"), str) or not claim["text"].strip()):
            raise ValueError("claim missing exact wording or evidence")
        for f in ids:
            if f not in facts or dispositions.get(f) != "in_scope":
                raise ValueError("claim cites a fact outside the independently approved scope: " + f)
        key = digest(claim)
        if key in seen or approved.get(key) != "supported":
            raise ValueError("claim wording or attribution not independently approved")
        seen.add(key)
    required = receipt.get("required_claims")
    if (not isinstance(required, list) or not required
            or any(not isinstance(key, str) for key in required)
            or not set(required).issubset(seen)):
        raise ValueError("independently required claims are missing")
    return {"independently_scoped_claims": len(seen), "dispatch_authorized": False}
