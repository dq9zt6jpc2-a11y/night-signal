"""Observation-only, compact source diagnostics. Never input to a quality gate/model."""
import hashlib
import http.client
import json
import socket
import urllib.error
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path


def source_key(url):
    return hashlib.sha256(url.encode()).hexdigest()


def transport_reason(exc):
    if isinstance(exc, urllib.error.HTTPError):
        code = exc.code
        return f"http_{code}" if 100 <= code < 600 else "http_unknown"
    if isinstance(exc, urllib.error.URLError):
        exc = exc.reason
    if isinstance(exc, (TimeoutError, socket.timeout)):
        return "timeout"
    if isinstance(exc, socket.gaierror):
        return "dns_error"
    if isinstance(exc, http.client.IncompleteRead):
        return "incomplete_body"
    if isinstance(exc, ET.ParseError):
        return "invalid_feed"
    if isinstance(exc, ValueError):
        return "parse_or_invalid_response"
    return "transport_error"


def write(path: Path, value):
    """A sidecar write failure must not turn a valid edition into a failed one."""
    tmp = path.with_name(path.name + ".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n")
        tmp.replace(path)
    except OSError:
        print(f"WARNING: could not save diagnostic sidecar {path.name}", flush=True)


def collection_report(issue_date, checked_at, evidence_sha, categories):
    reason_counts = Counter()
    for sources in categories.values():
        for entry in sources.values():
            if entry["body_state"] == "usable":
                continue
            for reason in entry["observations"]:
                reason_counts[reason] += 1
    return {
        "schema": "night-signal-source-diagnostic-v1",
        "issue_date": issue_date, "checked_at_jst": checked_at,
        "evidence_sha256": evidence_sha, "unresolved_sources_by_observation": dict(sorted(reason_counts.items())),
        "categories": categories,
    }


DEFERRAL_REASONS = {
    "source_recovery_required: no usable body in sealed Evidence; do not repeat inference": "source_body_missing",
    "UTC quota reset during run": "quota_day_changed",
    "inference time reserve exhausted": "inference_time_reserve",
    "local free-resource reserve exhausted": "local_free_resource_reserve",
    "Provider rate-limited this run; saved checkpoints retained": "provider_rate_limited",
    "The read operation timed out": "timeout",
}


def editor_failure_row(task, exc):
    return {
        "request_id": task[0], "event_id": task[1]["id"], "reason": str(exc),
        "error_class": type(exc).__name__, "reason_code": getattr(exc, "reason_code", ""),
    }


def editor_failure(row):
    """Retain codes, not excerpts, provider messages, or model output."""
    text = row["reason"]
    group = {
        "ResourceDeferred": "resource_or_provider_deferred",
        "TimeoutError": "timeout",
        "JSONDecodeError": "invalid_model_json",
        "RecoverableReviewError": "review_error_unclassified",
    }.get(row.get("error_class"), "unclassified")
    if group == "resource_or_provider_deferred":
        # Only allow stable codes. The exact legacy-message mapping is usable
        # for existing immutable artifacts, never free-form provider text.
        code = row.get("reason_code")
        group = code if code in DEFERRAL_REASONS.values() else DEFERRAL_REASONS.get(text, group)
    codes = set()
    if group == "review_error_unclassified":
        if text.startswith("segmented review: "):
            text = text.removeprefix("segmented review: ")
        try:
            details = json.loads(text)
        except ValueError:
            details = None
        if isinstance(details, dict):
            details = details.get("rejected_items")
        if isinstance(details, list):
            codes = {code for item in details if isinstance(item, dict)
                     for code in (item.get("reasons") or []) if isinstance(code, str)
                     and code in VALIDATION_CODES}
        if codes:
            group = "review_validation"
        elif text in {"Workers AI did not finish the response ('length')",
                       "output exceeded the completion limit"}:
            group = "output_limit"
    result = {"request_id": row["request_id"], "event_id": row["event_id"],
              "class": group, "validation_codes": sorted(codes)}
    if group == "review_validation":
        safe_codes = {"reported_directive_roles", "reported_directive_scope",
                      "reported_directive_attribution"}
        points = []
        for item in details:
            if not isinstance(item, dict):
                continue
            for point in item.get("directive_point_diagnostics", []):
                if isinstance(point, dict) and type(point.get("point_index")) is int:
                    observed = sorted({code for code in point.get("codes", [])
                                       if isinstance(code, str) and code in safe_codes})
                    if observed:
                        points.append({"point_index": point["point_index"], "codes": observed})
        if points:
            result["directive_points"] = points
    return result


VALIDATION_CODES = frozenset({
    "invalid_summary_point", "subject_collision_v2", "subject_collision_v3",
    "subject_collision_v4", "softbank_hawks_sports", "softbank_hawks_unrelated_point", "softbank_parent_operator_mismatch", "reader_fact_contamination_v3", "pmi_headline_mismatch_v3",
    "historical_ipo_as_new", "macro_subject_relevance", "f1_subject_or_importance",
    "expired_plan_claim", "historical_announcement_as_new", "unsupported_summary_point",
    "invalid_source_fact_id", "missing_evidence_id", "unknown_evidence_id",
    "insufficient_body_evidence", "unknown_topic", "unknown_topic_value",
    "missing_event_id", "unknown_event_id", "missing_required_facts",
    "cited_subject_out_of_scope", "reported_directive_claim_mismatch",
})


def join(source, editor):
    """Exact-byte/date join. No match is explicitly unknown, never success."""
    if (source.get("schema") != "night-signal-source-diagnostic-v1"
            or editor.get("schema") != "night-signal-event-source-diagnostic-v1"
            or not source.get("evidence_sha256") or not source.get("issue_date")
            or any(source[k] != editor.get(k) for k in ("issue_date", "evidence_sha256"))):
        raise ValueError("Source and editor diagnostics must refer to the same sealed Evidence and issue")
    by_key = {}
    for category, entries in source["categories"].items():
        for key, row in entries.items():
            by_key.setdefault(key, {})[category] = row
    return {
        "issue_date": editor["issue_date"], "evidence_sha256": editor["evidence_sha256"],
        "packet_sha256": editor["packet_sha256"], "sample": editor["sample"],
        "events": {
            request_id: {
                event_id: [{**item, "observations_by_source_key": {
                    k: by_key[k] for k in item["source_keys"] if k in by_key
                }} for item in items]
                for event_id, items in events.items()
            }
            for request_id, events in editor["events"].items()
        },
    }


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Join exact collection and editor incident artifacts (no network).")
    parser.add_argument("source", type=Path)
    parser.add_argument("editor", type=Path)
    args = parser.parse_args()
    print(json.dumps(join(json.loads(args.source.read_text()), json.loads(args.editor.read_text())),
                     ensure_ascii=False, indent=2))
