"""Evidence-bound edition lifecycle report. Never starts a recovery or modifies an issue."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from night_signal_candidate_inventory import inventory

BINDING_SCHEMA = "night-signal-edition-binding-v1"
ARTIFACT_NAMES = ("evidence.json", "editor_packet.json", "editor_review.json", "issue.json")
COVERAGE_FIELDS = ("watch_topics_unverified", "coverage_limit_reasons",
                   "unreported_official_result_urls")
_DIGEST = re.compile(r"^[0-9a-f]{64}$")


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def binding(issue_date, *, evidence, packet, review, issue):
    return {
        "schema": BINDING_SCHEMA,
        "issue_date": issue_date,
        "sha256": dict(zip(ARTIFACT_NAMES, map(file_sha256, (evidence, packet, review, issue)))),
    }


def _unique_json(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON member")
        result[key] = value
    return result


def _object(raw):
    content = json.loads(raw, object_pairs_hook=_unique_json)
    if not isinstance(content, dict):
        raise ValueError("expected JSON object")
    return content


def _hash(text):
    return isinstance(text, str) and _DIGEST.fullmatch(text) is not None


def _edition_receipt(base, issue_date):
    named = {name: base / name for name in (*ARTIFACT_NAMES, "plus_review_receipt.json")}
    missing = [name for name, path in named.items() if not path.is_file()]
    if missing:
        return ("missing", missing, None, None, None, None, None)
    try:
        # Hash exactly the bytes we parsed. Never reopen an input after checking
        # it: replacement during verification must not bind parsed A to hash B.
        raw = {name: path.read_bytes() for name, path in named.items()}
        evidence, packet, review, issue, receipt = [_object(value) for value in raw.values()]
        current = {"schema": BINDING_SCHEMA, "issue_date": issue_date,
                   "sha256": {name: hashlib.sha256(raw[name]).hexdigest() for name in ARTIFACT_NAMES}}
    except (OSError, ValueError):
        return ("invalid", ["malformed_artifact"], None, None, None, None, None)
    if any(value.get("issue_date") != issue_date for value in (evidence, packet, review, issue, receipt)):
        return ("invalid", ["date_mismatch"], current, None, None, None, None)
    actual_evidence = current["sha256"]["evidence.json"]
    manifest = issue.get("coverage_manifest")
    if (not isinstance(manifest, dict) or manifest.get("evidence_sha256") != actual_evidence
            or any(row.get("evidence_sha256") != actual_evidence for row in (packet, review, receipt))):
        return ("invalid", ["evidence_hash_mismatch"], current, None, None, None, None)

    # Reuse, rather than reimplement, the authoritative exact request/event ledger.
    from publication_audit import reconciled_pending
    pending = reconciled_pending(issue_date, issue, review, receipt, packet)
    if pending is None:
        return ("invalid", ["candidate_ledger_mismatch"], current, None, None, None, None)

    try:
        candidate_inventory = inventory(packet)
    except (KeyError, TypeError, ValueError):
        candidate_inventory = None  # A diagnostic must not change the existing release verdict.

    stored = receipt.get("artifact_binding")
    if stored is None:
        return ("legacy_unbound", ["receipt_has_no_exact_artifact_binding"], current, pending, receipt, evidence, candidate_inventory)
    if stored != current:
        return ("invalid", ["artifact_binding_mismatch"], current, None, None, None, None)
    return ("bound", [], current, pending, receipt, evidence, candidate_inventory)


def _coverage(receipt, evidence):
    if not receipt or not evidence:
        return {"state": "unknown", "categories": {}}
    results = receipt.get("category_audit")
    expected = evidence.get("categories")
    if not isinstance(results, list) or not isinstance(expected, dict) or not expected:
        return {"state": "unknown", "categories": {}}
    by_category = {}
    for item in results:
        if not isinstance(item, dict) or not isinstance(item.get("category"), str):
            return {"state": "unknown", "categories": {}}
        category = item["category"]
        if category in by_category or category not in expected:
            return {"state": "unknown", "categories": {}}
        if (any(not isinstance(item.get(field), list) for field in COVERAGE_FIELDS)
                or any(type(item.get(field)) is not bool for field in ("recall_risk", "strategic_follow_up"))):
            return {"state": "unknown", "categories": {}}
        by_category[category] = {
            "unchecked_topics": len(item["watch_topics_unverified"]),
            "source_limit_reasons": len(item["coverage_limit_reasons"]),
            "missing_official_results": len(item["unreported_official_result_urls"]),
            "recall_risk": item["recall_risk"],
            "strategic_follow_up": item["strategic_follow_up"],
        }
    if by_category.keys() != expected.keys():
        return {"state": "unknown", "categories": {}}
    return {"state": "known_gaps" if any(
        any(stats.values()) for stats in by_category.values()
    ) else "no_internal_gaps_reported", "categories": by_category}


def report(base: Path, issue_date: str, *, verified_files=None):
    """Use existing artifacts; an explicit transport or reader failure is not invented."""
    status, reasons, current, pending, receipt, evidence, candidate_inventory = _edition_receipt(base, issue_date)
    coverage = _coverage(receipt, evidence)
    files = verified_files if isinstance(verified_files, dict) else {}
    reader = all(_hash(files.get(name)) for name in ("index.html", f"{issue_date}/index.html"))
    reader_state = "verified" if reader else "not_verified"
    # Keep orthogonal axes. Reader visibility does not prove editorial completeness,
    # and an internal search with no gaps does not replace the independent audit.
    return {
        "schema": "night-signal-edition-chain-v1", "issue_date": issue_date,
        "artifact_state": status, "artifact_reasons": reasons,
        "artifact_binding": current,
        "candidate_inventory": candidate_inventory, "pending_editorial_events": pending,
        "editorial_state": ("unknown" if pending is None else "complete" if pending == 0 else "pending"),
        "coverage": coverage,
        "reader_state": reader_state,
        "independent_coverage_state": "not_attested",
        "vision_complete": None,
    }
