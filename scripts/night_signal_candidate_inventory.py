"""Deterministic identity for the set of editorial candidates in a sealed packet.

This is a transport identity, never a semantic identity or a coverage verdict.
"""
from __future__ import annotations

from collections import Counter
import hashlib
import json


def inventory(packet):
    by_category = Counter()
    requests = set()
    rows = set()
    for request in packet["requests"]:
        request_id, category = request["request_id"], request["category"]
        if (not isinstance(request_id, str) or not request_id
                or request_id in requests or not isinstance(category, str) or not category):
            raise ValueError("invalid candidate request identity")
        requests.add(request_id)
        for event in request["payload"]["events"]:
            event_id = event["id"]
            if not isinstance(event_id, str) or not event_id:
                raise ValueError("invalid candidate event identity")
            key = (category, request_id, event_id)
            if key in rows:
                raise ValueError("duplicate candidate event identity")
            rows.add(key)
            by_category[category] += 1
    payload = json.dumps(sorted(rows), ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return {
        "schema": "night-signal-candidate-inventory-v1",
        "sha256": hashlib.sha256(payload).hexdigest(),
        "requests": len(requests),
        "candidates": len(rows),
        "by_category": dict(sorted(by_category.items())),
    }
