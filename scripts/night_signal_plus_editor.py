#!/usr/bin/env python3
"""Prepare and import a zero-additional-charge ChatGPT Plus editorial review.

Collection and candidate filtering stay deterministic.  The resulting compact
packet is reviewed once by the repository's Web Scheduled task, then this module
re-applies the same source, novelty, and public-copy validators used by the
former hosted-model editor.  No API or GitHub Models request is made here.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import re
import tempfile
from pathlib import Path
from typing import Any

import night_signal_core as core
import night_signal_editor as editor
import night_signal_evidence as evidence_store
from night_signal_reader_events import group_reader_events, edition_ledger
from night_signal_edition_chain import binding as edition_binding
import night_signal_source_health as source_health
import night_signal_state as state


ROOT = Path(__file__).resolve().parents[1]
STATE_ROOT = ROOT / "state"
PACKET_CONTRACT = "codex-plus-editor-v2"
COLLECTION_MODE = "web_evidence_plus_review"


class ReviewResponseValidationError(ValueError):
    """One request failed deterministic review validation."""

    def __init__(self, request_id: str, details: dict[str, Any]) -> None:
        super().__init__(request_id)
        self.request_id = request_id
        self.details = details


class ReviewBatchValidationError(ValueError):
    """Structured whole-review rejection for the bounded offline recovery path."""

    def __init__(self, rejected_requests):
        super().__init__("review responses failed deterministic validation")
        self.rejected_requests = rejected_requests


class ReaderProjectionConflict(ValueError):
    """Display conflicts with exact, complete event provenance."""

    def __init__(self, conflicts):
        super().__init__("unresolved duplicate reader headlines")
        self.conflicts = conflicts


def fail(message: str) -> None:
    print(f"NIGHT SIGNAL PLUS REVIEW FAILED: {message}", file=__import__("sys").stderr)
    raise SystemExit(1)


def write_json_atomic(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def write_json_compact_atomic(path: Path, value: dict[str, Any]) -> None:
    """Keep the lossless review packet small without shortening Evidence."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        fail(f"missing file: {path}")
    except json.JSONDecodeError as exc:
        fail(f"invalid JSON in {path}: {exc}")
    if not isinstance(value, dict):
        fail(f"JSON root must be an object: {path}")
    return value


def request_id(category_label: str, chunk_index: int, payload: dict[str, Any]) -> str:
    # Policy guidance may evolve without changing the Evidence/event identity.
    # Excluding it preserves completed reviews across importer-only upgrades and
    # avoids repeating model work.
    identity_payload = {
        key: value
        for key, value in payload.items()
        if key != "allowed_topic_value_classes"
    }
    digest = hashlib.sha256(
        json.dumps(
            identity_payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()[:16]
    section = str(editor.category_config().get(category_label, {}).get("section_id", "review"))
    return f"{section}-{chunk_index:02d}-{digest}"


def review_requests(
    issue_date: str,
    evidence: dict[str, Any],
    state_root: Path,
) -> list[dict[str, Any]]:
    requests: list[dict[str, Any]] = []
    categories = evidence.get("categories")
    if not isinstance(categories, dict):
        fail("Evidence categories must be an object")
    from night_signal_subject_scope import START, routed_records
    contracts = list(core.category_contracts())
    routed = None
    if issue_date >= START and all(isinstance(categories.get(c["label"]), dict)
            and isinstance(categories[c["label"]].get("records"),list) for c in contracts):
        routed = routed_records(categories, contracts, issue_date)
    for category in contracts:
        label = str(category["label"])
        entry = categories.get(label)
        if not isinstance(entry, dict) or not isinstance(entry.get("records"), list):
            fail(f"Evidence records are missing: {label}")
        records = [record for record in entry["records"] if isinstance(record, dict)]
        if routed is not None:
            records = routed[label]
        previous_updates = editor.previous_category_updates(
            state_root,
            issue_date,
            label,
        )
        event_groups = editor.publication_candidate_groups(
            category,
            issue_date,
            records,
            previous_updates=previous_updates,
        )
        chunks = editor.publication_record_chunks(
            category,
            issue_date,
            records,
            event_groups=event_groups,
            previous_updates=previous_updates,
        )
        for chunk_index, chunk_records in enumerate(chunks, start=1):
            payload = editor.fit_model_payload(
                core.category_prompt(category, issue_date, chunk_records), issue_date=issue_date
            )
            requests.append(
                {
                    "request_id": request_id(label, chunk_index, payload),
                    "category": label,
                    "quality_route": editor.quality_model_required(payload),
                    "payload": payload,
                    "_records": chunk_records,
                    "_category_contract": category,
                }
            )
    return requests


def public_request(request: dict[str, Any]) -> dict[str, Any]:
    return {
        key: value
        for key, value in request.items()
        if not key.startswith("_")
    }


def request_boundary_signature(request: dict[str, Any]) -> tuple[Any, ...]:
    payload = request.get("payload")
    if not isinstance(payload, dict):
        fail("review request payload must be an object")
    events = payload.get("events")
    if not isinstance(events, list):
        fail("review request events must be an array")
    event_boundary: list[tuple[str, tuple[str, ...]]] = []
    for event in events:
        if not isinstance(event, dict) or not str(event.get("id", "")):
            fail("review request contains an invalid event boundary")
        evidence = event.get("evidence")
        if not isinstance(evidence, list):
            fail("review request event Evidence must be an array")
        event_boundary.append(
            (
                str(event["id"]),
                tuple(
                    str(item.get("id", ""))
                    for item in evidence
                    if isinstance(item, dict) and str(item.get("id", ""))
                ),
            )
        )
    return (str(request.get("category", "")), tuple(event_boundary))


def bind_immutable_packet_requests(
    packet: dict[str, Any],
    current_requests: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Bind saved request ids to current internal records without re-reviewing."""
    packet_requests = packet.get("requests")
    if not isinstance(packet_requests, list):
        fail("saved editor packet requests must be an array")
    current_by_boundary: dict[tuple[Any, ...], dict[str, Any]] = {}
    event_records: dict[tuple[str, str], list[dict[str, Any]]] = {}
    category_templates: dict[str, dict[str, Any]] = {}
    for request in current_requests:
        boundary = request_boundary_signature(request)
        if boundary in current_by_boundary:
            fail("current review requests contain a duplicate event boundary")
        current_by_boundary[boundary] = request
        category_label = str(request.get("category", ""))
        category_templates.setdefault(category_label, request)
        for record in request.get("_records", []):
            if not isinstance(record, dict):
                continue
            event_id = str(record.get("_editor_event_id", ""))
            if event_id:
                event_records.setdefault((category_label, event_id), []).append(record)
    bound: list[dict[str, Any]] = []
    packet_boundaries: set[tuple[Any, ...]] = set()
    packet_ids: set[str] = set()
    for saved in packet_requests:
        if not isinstance(saved, dict):
            fail("saved editor packet contains a malformed request")
        identifier = str(saved.get("request_id", ""))
        boundary = request_boundary_signature(saved)
        if not identifier or identifier in packet_ids:
            fail("saved editor packet request ids must be unique")
        if boundary in packet_boundaries:
            fail("saved editor packet contains a duplicate event boundary")
        packet_ids.add(identifier)
        packet_boundaries.add(boundary)
        current = current_by_boundary.get(boundary)
        if current is None:
            category_label = str(saved.get("category", ""))
            template = category_templates.get(category_label)
            saved_events = saved.get("payload", {}).get("events", [])
            if template is None or not isinstance(saved_events, list):
                fail(
                    "immutable editor packet event boundary drifted from restored Evidence"
                )
            reconstructed_records: list[dict[str, Any]] = []
            for event in saved_events:
                event_id = str(event.get("id", "")) if isinstance(event, dict) else ""
                records = event_records.get((category_label, event_id), [])
                if not event_id or not records:
                    fail(
                        "immutable editor packet event boundary drifted from restored Evidence"
                    )
                reconstructed_records.extend(records)
            current = {
                **template,
                "_records": reconstructed_records,
                "category": category_label,
            }
            reconstructed = {
                **current,
                "payload": editor.fit_model_payload(
                    core.category_prompt(
                        current["_category_contract"],
                        str(packet.get("issue_date", "")),
                        reconstructed_records,
                    ), issue_date=str(packet.get("issue_date", ""))
                ),
            }
            if request_boundary_signature(reconstructed) != boundary:
                fail(
                    "immutable editor packet event boundary drifted from restored Evidence"
                )
        bound.append(
            {
                **current,
                "request_id": identifier,
                "category": str(saved.get("category", "")),
                "quality_route": bool(saved.get("quality_route")),
                "payload": saved["payload"],
            }
        )
    packet_event_keys = {
        (str(saved.get("category", "")), str(event.get("id", "")))
        for saved in packet_requests
        if isinstance(saved, dict)
        for event in saved.get("payload", {}).get("events", [])
        if isinstance(event, dict) and str(event.get("id", ""))
    }
    if event_records and packet_event_keys != set(event_records):
        fail("restored Evidence contains events outside the immutable editor packet")
    return bound


def prepare_packet(
    issue_date: str,
    *,
    evidence_path: Path,
    state_root: Path,
    output_path: Path,
) -> dict[str, Any]:
    evidence = read_json(evidence_path)
    if evidence.get("collection_mode") not in {
        COLLECTION_MODE,
        "github_models_unattended",
    }:
        fail(f"unsupported Evidence collection mode: {evidence.get('collection_mode')}")
    try:
        report = evidence_store.validate_bundle(evidence, issue_date)
    except evidence_store.EvidenceContractError as exc:
        fail(str(exc))
    gaps = core.remaining_editor_coverage_gaps(evidence, report)
    reported_gaps = [str(value) for value in report.get("editor_coverage_gaps", [])]
    write_json_atomic(
        state_root / issue_date / "source_gap_report.json",
        source_health.pre_editor_report(issue_date, evidence, reported_gaps),
    )
    if gaps:
        print(
            json.dumps(
                {
                    "phase": "unresolved_source_depth_recorded",
                    "gaps": gaps,
                    "publication_continues": True,
                },
                ensure_ascii=False,
            ),
            flush=True,
        )
    requests = review_requests(issue_date, evidence, state_root)
    coverage_by_category = {}
    for label, entry in evidence["categories"].items():
        discovery_checks = entry.get("discovery_checks", [])
        source_checks_by_channel: dict[str, dict[str, int]] = {}
        for check in entry.get("source_checks", []):
            channel = str(check.get("channel") or "unknown")
            status = str(check.get("slot_state") or "unknown")
            states = source_checks_by_channel.setdefault(channel, {})
            states[status] = states.get(status, 0) + 1
        coverage_by_category[label] = {
            "source_checks_by_channel": source_checks_by_channel,
            "collected_records": len(entry.get("records", [])),
            "discovery_checks": len(discovery_checks),
            "candidate_events": sum(
                len(request["payload"].get("events", []))
                for request in requests
                if request["category"] == label
            ),
        }
    evidence_hash = evidence_store.bundle_sha256(evidence_path)
    packet = {
        "contract": PACKET_CONTRACT,
        "issue_date": issue_date,
        "evidence_sha256": evidence_hash,
        "editor_contract_sha256": state.editor_contract_sha256(),
        "policy": {
            "no_publication_quota": True,
            "event_scope": "Separate unrelated events even with a common company or topic. Exclude sidebar and related-story text. For each data transfer cite the underlying fact ID, naming sender, data, recipient and applicable setting together. Distinguish mitigation, deletion in progress and completion.",
            "coverage_before_analysis": True,
            "analysis_must_never_suppress_a_verified_news_item": True,
            "review_every_event": True,
            "previous_updates_are_novelty_only": True,
            "accepted_items_must_be_self_contained_from_current_evidence": True,
            "novelty_filter_must_not_remove_context_needed_for_comprehension": True,
            "source_publication_date_alone_is_not_an_event_delta": True,
            "missing_explicit_event_date_must_not_suppress_a_body_event": True,
            "current_body_evidence_of_a_concrete_delta_can_establish_novelty": True,
            "quarterly_annual_and_final_results_remain_publishable": True,
            "natural_japanese_required": True,
            "translated_facts_retain_source_spelled_entity_or_exact_numeric_anchor": True,
            "every_summary_point_requires_evidence_ids": True,
            "every_summary_point_requires_source_fact_ids": True,
            "every_required_source_fact_must_be_covered": True,
            "every_published_item_requires_information_complete": True,
            "summary_review_steps": [
                "Vision: identify consequential new evidence of future technical capability, adoption, economics, supply constraints, regulation, investment, execution, or changed competitive position. Review every category and topic, including weak or unexpected signals; no quota or padding. Distinguish observations from inference and alternative explanations.",
                "Lead with the specific new change, not the old event or headline of a recent retelling. Separate each fact by its event date and subject; retain only the minimum older context needed for the new change. Never repeat release specs or prior facts as fresh news. If an old article contains a distinct recently disclosed change, report that change independently.",
                "A job advertisement is a signal, not proof of a new project or headcount growth. Seek dated postings, role or location changes, permits, contracts, commissioning, trials and actual operating evidence; distinguish newly observed from newly created. An undated listing alone is not a new event.",
                "Before accepting an event, identify what changed in the issue window and where the article body establishes when it changed. A recently republished article, related link, past reporting period, or a planned effective date cannot establish a new announcement. Keep historical details only as context for a supported current change.",
                *(["Resolve relative calendar dates from the cited source publication day, not the current issue or discovery day. Use explicit calendar years; distinguish announcement, effective date and deadline. If a newer official source in the event explicitly supersedes an earlier deadline or status, keep the newer state and attribute the earlier fact as history; do not treat a separate measure as the same agreement."] if issue_date >= "2027-01-01" else []),
                "Read current article body facts first. Separate the actual event, attribution, dates, numbers, scope, and conditions before writing the title.",
                "Each summary point must be an object with nonempty text, evidence_ids, and source_fact_ids. Replace any point that merely repeats the headline with a concrete additional fact from the cited body.",
                "Write one independently supported assertion per point. Cite only the Evidence and source fact IDs that support that exact statement. Split clauses supported by different facts.",
                "Keep each amount, currency, unit, date, time zone and comparison basis traceable to a cited fact. Keep plans, reports, approvals and completed actions distinct. Do not add arithmetic, causation or a market high unless the cited text explicitly supports it.",
                "When a body-supported event has one failed claim, repair that claim using its cited body fact, or remove only the unsupported clause while retaining the verified event and its required facts. Do not replace a body-supported event with insufficient_evidence merely because its draft failed validation.",
                "Omit unrelated live quote widgets, navigation and generic filler. Before submission, compare the draft back to all material body facts and confirm that each required fact is represented in an actual sentence.",
                "Where a fact list overflowed, inspect available body text for omitted material qualifiers. Never cite a missing fact ID or present a missing qualifier as verified.",
            ],
            "allowed_topic_value_classes": sorted(core.ALLOWED_TOPIC_VALUES),
            "one_point_only_for_one_distinct_supported_delta": True,
            "omit_generic_background_but_retain_current_source_context": True,
            "retain_subject_change_numbers_dates_scope_conditions_reasons_results": True,
            "headline_only_cannot_be_published": True,
            "prefer_official_specialist_and_primary_body_sources": True,
            "preserve_distinct_facts_from_multiple_sources_in_one_event": True,
            "optional_analysis_requires_two_independent_body_sources": True,
            "analysis_separates_inference_counterargument_uncertainty": True,
            "analysis_must_not_pad_or_repeat_confirmed_facts": True,
            "earnings_results_and_material_market_moves_are_not_routine": True,
            "headline_only_requires_insufficient_evidence": True,
            "body_without_a_substantive_supported_delta_requires_no_material_update": True,
        },
        "requests": [public_request(request) for request in requests],
        "metrics": {
            "categories": len(core.category_contracts()),
            "coverage_by_category": coverage_by_category,
            "requests": len(requests),
            "candidate_events": sum(
                len(request["payload"].get("events", [])) for request in requests
            ),
            "candidate_payload_bytes": sum(
                len(
                    json.dumps(
                        request["payload"],
                        ensure_ascii=False,
                        separators=(",", ":"),
                    ).encode("utf-8")
                )
                for request in requests
            ),
            "source_fact_candidates": sum(
                int(item.get("article_fact_count", 0))
                for request in requests
                for event in request["payload"].get("events", [])
                for item in event.get("evidence", [])
                if isinstance(item, dict)
            ),
            "required_source_facts": sum(
                len(item.get("required_fact_ids", []))
                for request in requests
                for event in request["payload"].get("events", [])
                for item in event.get("evidence", [])
                if isinstance(item, dict)
            ),
            "source_fact_overflow": sum(
                int(item.get("source_fact_overflow_count", 0))
                for request in requests
                for event in request["payload"].get("events", [])
                for item in event.get("evidence", [])
                if isinstance(item, dict)
            ),
            "sources_with_fact_overflow": sum(
                int(item.get("source_fact_overflow_count", 0) > 0)
                for request in requests
                for event in request["payload"].get("events", [])
                for item in event.get("evidence", [])
                if isinstance(item, dict)
            ),
            "source_checks": report["source_checks"],
            "discovery_checks": report["discovery_checks"],
            "publisher_portfolio_version": evidence.get(
                "publisher_portfolio_contract", {}
            ).get("portfolio_version"),
            "depth_recovery_queries": sum(
                1
                for entry in evidence.get("categories", {}).values()
                if isinstance(entry, dict)
                for check in entry.get("discovery_checks", [])
                if isinstance(check, dict)
                and str(check.get("query_id", "")).startswith("depth:")
            ),
            "depth_recovery_resolved_candidates": sum(
                int(check.get("resolved_candidate_count", 0))
                for entry in evidence.get("categories", {}).values()
                if isinstance(entry, dict)
                for check in entry.get("discovery_checks", [])
                if isinstance(check, dict)
                and str(check.get("query_id", "")).startswith("depth:")
            ),
            "observed_urls": len(report["observed_urls"]),
            "reported_editor_coverage_gaps": len(reported_gaps),
            "unattempted_editor_coverage_gaps": len(gaps),
        },
    }
    write_json_compact_atomic(output_path, packet)
    return {
        "issue_date": issue_date,
        "packet": str(output_path),
        **packet["metrics"],
        "model_requests": 0,
        "additional_paid_api_requests": 0,
    }


# Keep frozen pre-incident review replay behavior unchanged.
EARLY_READER_GATES_FROM = "2026-12-04"
# Ignore only standalone rhetorical labels, not numbers, negation or names.
NONFACTUAL_REISSUE_PREFIX = re.compile(r"(?<!\S)(?:新リリースには|今回の発表では|発表によると)[、,:：]?")


def sealed_reader_defect(card: dict[str, Any], previous_updates: list[dict[str, Any]]) -> str:
    """Return an event-local reason for correction, never silently exclude."""
    detail = card.get("detail", {})
    basis = detail.get("summary_basis", {})
    summary = str(card.get("summary", ""))
    for text in (summary, detail.get("summary", ""), *basis.get("confirmed_facts", [])):
        if state.public_summary_has_repeated_punctuation(str(text)):
            return "repeated_public_summary_punctuation"
    title = state.copy_signature(str(card.get("title", "")))
    signature = " ".join(NONFACTUAL_REISSUE_PREFIX.sub("", summary).split())
    if title and signature and any(
        title == state.copy_signature(str(previous.get("title", "")))
        and signature == " ".join(
            NONFACTUAL_REISSUE_PREFIX.sub("", str(previous.get("summary", ""))).split()
        )
        for previous in previous_updates if isinstance(previous, dict)
    ):
        return "unchanged_previous_issue_copy"
    return ""


def evidence_scope_errors(item, evidence):
    """Use the full supplied body, independently of required_fact_ids."""
    points = item.get("summary_points") or []
    points = [p for p in points if isinstance(p, dict)]
    title = str(item.get("title", ""))
    by_id = {}
    for point in points:
        for eid in point.get("evidence_ids") or []:
            if not isinstance(eid, str):
                continue
            by_id.setdefault(eid, []).append(point)
    errors = []
    # A common publisher, topic tag or publication date cannot bind two events.
    def anchors(text):
        words = set(re.findall(r"[a-z][a-z0-9-]{2,}", text.lower()))
        for word in re.findall(r"[一-龥]{2,}|[ァ-ヶー]{3,}", text):
            if re.match(r"[ァ-ヶー]", word):
                words.add(word)
            else:
                words.update(word[i:i+2] for i in range(len(word)-1))
        return words - {"した", "発表", "予定", "開始", "公開", "提供", "向上", "開発"}
    if re.search(r"(?:^|[。！？]\s*)(?:次の記事|関連ニュース|関連記事|こちらもおすすめ|もっと見る)(?:[：:\s。]|$)", "。".join(str(p.get("text", "")) for p in points)):
        errors.append("unrelated_page_tail")
    headline = anchors(title)
    evidence = [v for v in evidence if isinstance(v, dict)]
    for rec in evidence:
        eid = rec.get("id")
        group = by_id.get(eid, [])
        if not group:
            continue
        text = " ".join(str(p.get("text", "")) for p in group)
        if len(by_id) > 1 and len(headline) >= 2 and len(text) >= 40:
            others = " ".join(str(p.get("text", "")) for p in points if p not in group)
            peer_titles = [v.get("title") for v in evidence if v.get("id") in by_id and v.get("id") != eid]
            primary = max((q for q in points if q not in group), key=lambda q: len(headline & anchors(str(q.get("text", "")))), default={})
            shared = anchors(text).intersection(anchors(str(primary.get("text", ""))))
            local = headline.intersection(anchors(text))
            if (others and rec.get("title") not in peer_titles
                    and len(headline.intersection(anchors(others))) >= 2
                    and (not shared and not local or
                         len(text) >= 80 and len(local) <= 1 and not (shared - local))):
                errors.append("unlinked_event:" + eid)
        body = str(rec.get("body", ""))
        # Check the action, specific object and recipient in the same clause.
        # Do not infer completion from a plan, or merge different senders.
        for fid, fact in re.findall(r"\[([^\]]+:f\d+)\]\s*(.*?)(?=\[[^\]]+:f\d+\]|\Z)", body, re.S):
            match = re.search(r"\b([A-Z][\w.-]+)(?:\s+desktop app)?\s+(?:disclosed that it |said it )?(?:mistakenly |unintentionally )?(?:sent|transmitted|shared|uploaded)\s+(.{2,85}?)\s+(?:to|with)\s+([A-Z][A-Za-z0-9.-]+)\b", fact)
            if not match:
                continue
            actor, obj, recipient = match.groups()
            recipient = recipient.rstrip(".")
            if not re.search(r"analytics|privacy|mistakenly|unintentionally|fraud|without consent", fact, re.I):
                continue
            objects = [(r"code changes|diffs", r"コード.{0,6}(?:変更|差分)|変更差分"),
                       (r"titles?", r"タイトル|件名"), (r"location", r"位置情報"),
                       (r"emails?", r"メール"), (r"contacts?", r"連絡先")]
            terms = [jp for en, jp in objects if re.search(en, obj, re.I)]
            clauses = [s for p in group if fid in (p.get("source_fact_ids") or [])
                       for s in re.split(r"[。！？\n]", str(p.get("text", "")))]
            if not any(re.search(re.escape(actor) + r"(?:の[^。、]{1,16})?(?:は|が|では|から)", s, re.I)
                       and re.search(re.escape(recipient) + r"(?:の(?:自社)?サーバー?)?(?:に|へ|と)", s, re.I)
                       and re.search("送信|送った|共有|転送|渡した|提供", s)
                       and all(re.search(t, s) for t in terms)
                       and (not re.search(r"analytics (?:disabled|off)", fact, re.I)
                            or re.search(r"(解析|分析|アナリティクス).{0,12}(オフ|無効|停止)", s))
                       for s in clauses):
                errors.append("missing_transfer_context:" + fid)
    return errors


def cards_from_response(
    raw: dict[str, Any],
    request: dict[str, Any],
    issue_date: str,
    *, evidence_entries=None,
) -> list[dict[str, Any]]:
    category = request["_category_contract"]
    records = request["_records"]
    flattened, response_accepted, response_feedback = editor.flatten_event_response(
        raw,
        category,
        issue_date,
        records, evidence_entries=evidence_entries,
    )
    flattened = editor.sanitize_model_result(flattened)
    normalized = core.normalize_result(
        flattened,
        category,
        issue_date,
        records,
        require_source_fact_coverage=True, evidence_entries=evidence_entries,
    )
    failures: list[str] = []
    rejected = list(normalized["rejected_items"])
    if issue_date >= "2027-01-02":
        full = {e["id"]: e.get("evidence", []) for e in request.get("payload", {}).get("events", []) if isinstance(e, dict) and "id" in e}
        for event in raw.get("events", []) or []:
            if not isinstance(event, dict) or event.get("decision") != "publish":
                continue
            key = str(event.get("event_id"))
            for candidate in event.get("items", []) or []:
                if isinstance(candidate, dict):
                    problems = evidence_scope_errors(candidate, full.get(key, []))
                    if problems:
                        rejected.append({"event_id": key, "title": candidate.get("title", ""), "reasons": problems})
    cards: list[dict[str, Any]] = []
    prior_by_id = {
        str(event["id"]): event.get("previous_updates", [])
        for event in request.get("payload", {}).get("events", [])
        if isinstance(event, dict) and "id" in event
    }
    for item in normalized["items"]:
        try:
            card = editor.item_card(
                str(category["label"]),
                str(
                    editor.category_config()[str(category["label"])][
                        "section_id"
                    ]
                ),
                item,
                issue_date,
            )
            card["_review_event_id"] = (
                f"{request['request_id']}:{item.get('event_id', '')}"
            )
            if issue_date >= EARLY_READER_GATES_FROM:
                event_id = str(item.get("event_id", ""))
                defect = sealed_reader_defect(card, prior_by_id.get(event_id, []))
                if issue_date >= "2026-12-31" and any(
                    core.nonclaim_reason(str(text))
                    for text in (card.get("title"), card.get("summary"), card.get("detail", {}).get("summary"))
                ):
                    defect = "navigation_not_context"
                from night_signal_reader_claim_binding_v1 import START, claim_defect
                if not defect and issue_date >= START:
                    defect = claim_defect(card, records)
                if defect:
                    rejected.append({"event_id": event_id, "title": card["title"],
                                     "reasons": [defect]})
                    continue
            cards.append(card)
        except editor.UnpublishableItem as exc:
            failures.append(str(exc))
    if (
        not response_accepted
        or not normalized["coverage_complete"]
        or rejected
        or failures
    ):
        raise ReviewResponseValidationError(
            str(request["request_id"]),
            {
                "event_response": response_feedback,
                "missing_event_ids": normalized["missing_event_ids"],
                "conflicting_event_ids": normalized["conflicting_event_ids"],
                "missing_source_fact_ids_by_event": normalized[
                    "missing_source_fact_ids_by_event"
                ],
                "rejected_items": rejected,
                "unpublishable_items": failures,
            },
        )
    return cards


def merge_within_event_boundaries(
    cards: list[dict[str, Any]], *, keep_event_ids: bool = False,
) -> list[dict[str, Any]]:
    """Merge repeated wording only inside one deterministic event boundary."""
    groups: dict[str, list[dict[str, Any]]] = {}
    order: list[str] = []
    for index, card in enumerate(cards):
        event_id = str(card.get("_review_event_id") or f"unbound-{index}")
        if event_id not in groups:
            groups[event_id] = []
            order.append(event_id)
        groups[event_id].append(card)
    merged: list[dict[str, Any]] = []
    for event_id in order:
        for card in editor.merge_repeated_cards(groups[event_id]):
            if not keep_event_ids:
                card.pop("_review_event_id", None)
            merged.append(card)
    return merged


def allocate_unique_detail_slugs(cards, issue_date, previous_cards=()):
    """A title is not an event ID. Preserve every validated card and its sources."""
    ending = f"-{issue_date}.html"

    def key(card):
        detail = {k: v for k, v in card["detail"].items() if k != "slug"}
        return json.dumps({**card, "detail": detail}, sort_keys=True, ensure_ascii=False)

    groups = {}
    for index, card in enumerate(cards):
        groups.setdefault(card["detail"]["slug"], []).append((key(card), index))

    # Reserve both ordinary addresses and prior public URLs. A novel card must
    # never silently replace the destination of a different previous card.
    used = set(groups)
    prior_urls = set()
    previous = {}
    for card in previous_cards:
        slug = card["detail"]["slug"]
        used.add(slug)
        prior_urls.add(slug)
        previous.setdefault(key(card), []).append(slug)
    reused = set()
    assigned = {}
    for original, group in groups.items():
        for identity, index in sorted(group):
            for candidate in sorted(previous.get(identity, ())):
                if candidate not in reused and candidate.endswith(ending):
                    assigned[index] = candidate
                    reused.add(candidate)
                    break
    for original, group in groups.items():
        if not original.endswith(ending):
            continue  # Leave malformed paths to the existing state validator.
        unassigned = [(identity, index) for identity, index in sorted(group)
                      if index not in assigned]
        if (original not in reused and unassigned
                and (original not in prior_urls or len(group) == 1)):
            _, index = unassigned.pop(0)
            assigned[index] = original
        for identity, index in unassigned:
            stem = original[:-len(ending)]
            digest = hashlib.sha256(identity.encode()).hexdigest()[:16]
            candidate = f"{stem}-{digest}{ending}"
            suffix = 2
            while candidate in used:
                candidate = f"{stem}-{digest}-{suffix}{ending}"
                suffix += 1
            used.add(candidate)
            assigned[index] = candidate
    return [
        card if assigned.get(index, card["detail"]["slug"]) == card["detail"]["slug"]
        else {**card, "detail": {**card["detail"], "slug": assigned[index]}}
        for index, card in enumerate(cards)
    ]


def official_results_already_covered(state_root: Path, issue_date: str) -> dict:
    """Use earlier edition results, never unspecific prompt history, for recall proof."""
    prior = sorted((path for path in state_root.glob("20??-??-??/issue.json")
                    if path.parent.name < issue_date), reverse=True)[:3]
    covered = {}
    for path in prior:
        try:
            issue = read_json(path)
        except (OSError, ValueError):
            continue
        if issue.get("issue_date") != path.parent.name:
            continue
        for card in issue.get("cards", []):
            date = card.get("source_published_date")
            if not isinstance(date, str) or date >= issue_date or not re.fullmatch(r"20\d{2}-\d{2}-\d{2}", date):
                continue
            detail = card.get("detail", {})
            urls = {source.get("url") for source in detail.get("sources", [])}
            if len(urls) != 1:
                continue
            for row in detail.get("summary_basis", {}).get("fact_sources", []):
                url = next(iter(urls))
                fact = " ".join(str(row.get("fact", "")).split())
                if url and fact and row.get("source_urls") == [url]:
                    covered.setdefault((card["category"], url, date), set()).add(fact)
    return covered


def result_identity(text, team, date):
    """Parse the completed-results contract. No fuzzy headline or URL-only match."""
    if not team or not isinstance(date, str):
        return None
    from datetime import date as calendar
    try:
        played = calendar.fromisoformat(date).strftime("%Y年%m月%d日")
    except ValueError:
        return None
    match = re.fullmatch(
        re.escape(team) + "[はが]" + re.escape(played)
        + r"、(ホーム|アウェー)で([^。、]+)と対戦し、([0-9]+)対([0-9]+)で(勝利|敗戦)した。",
        text,
    )
    if match:
        return (team, date, *match.groups())
    return None


def prior_result_matches(request, record, covered):
    date = record.get("published_date")
    facts = covered.get((request.get("category"), record["url"], date), ())
    text = " ".join(str(record.get("excerpt", "")).split())
    if text and text in facts:
        return True
    team = record.get("result_team")
    identity = result_identity(text, team, date)
    return identity is not None and any(result_identity(fact, team, date) == identity for fact in facts)


def verify_event_accounting(requests, responses, ledger, routes):
    """Every input must reach exactly one disposition, even across merged reader cards."""
    def unique(keys, stage):
        seen = set()
        for key in keys:
            if key in seen:
                raise ValueError(f"duplicate {stage} identity: {key}")
            seen.add(key)
        return seen

    expected = unique(((r["request_id"], e["id"]) for r in requests
                       for e in r["payload"]["events"]), "candidate")
    rows = [((rid, e["event_id"]), e["decision"])
            for rid, response in responses.items() for e in response["events"]]
    if not expected or unique((key for key, _ in rows), "review") != expected:
        raise ValueError("candidate/review identity mismatch")
    target = unique((tuple(key) for group in routes.values() for key in group), "recovery")
    if target != {key for key, decision in rows if decision == "pending_validation"}:
        raise ValueError("pending/recovery identity mismatch")
    published = unique((f"{rid}:{eid}" for (rid, eid), decision in rows
                        if decision == "publish"), "publication")
    visible = {key for group in ledger["groups"] for member in group["members"]
               for key in member["events"]}
    if published != visible:
        raise ValueError("published/reader identity mismatch")
    return len(expected), len(published), len(target)


def recovery_routes(pending, audits):
    """Plan only. Keep the original verdict and every outstanding ID intact."""
    from night_signal_coverage_triage import stage_of
    routes = {}
    for event in pending:
        reason = event["reason"]
        lane = stage_of(reason)
        if reason.startswith("Provider rate-limited this run;"):
            lane = "wait_for_provider"
        elif reason.startswith("every submitted fact repeats a previous issue;"):
            lane = "reader_duplicate"
        routes.setdefault(lane, []).append([event["request_id"], event["event_id"]])
    gaps = {}
    for audit in audits:
        row = {k: audit[k] for k in (
            "unreported_official_result_urls", "watch_topics_unverified",
            "unavailable_sources", "unresolved_body_observations", "truncated_source_urls",
            "coverage_limit_reasons", "strategic_follow_up", "recall_risk",
        ) if audit.get(k)}
        if row:
            gaps[audit["category"]] = row
    return {"routes": routes, "gaps": gaps, "independent_recall": "unmeasured"}


def unreported_official_result_urls(
    requests: list[dict[str, Any]], cards: list[dict[str, Any]],
    *, already_covered: dict | None = None,
) -> list[str]:
    """Flag only real omissions; an identical official result in a prior issue is not new."""
    cited = {
        str(source.get("url"))
        for card in cards
        for source in card.get("detail", {}).get("sources", [])
    }
    return sorted({
        str(record["url"])
        for request in requests
        for record in request.get("_records", [])
        if record.get("result_team")
        and record.get("source_class") == "official"
        and record.get("url")
        and str(record["url"]) not in cited
        and not prior_result_matches(request, record, already_covered or {})
    })


def topic_discovery_audit(category, checks, *, strict=True):
    """Trace actual attempted discovery by watch topic, not article counts."""
    audit = []
    for topic in category.get("watch_topics", []):
        if not isinstance(topic, dict) or not topic.get("id"):
            continue
        tid = str(topic["id"])
        matching = [check for check in checks if isinstance(check, dict) and
                    (tid in check.get("watch_topic_ids", []) or
                     str(check.get("query_id", "")).startswith(("topic:" + tid + ":", "depth:" + tid + ":")))]
        completed = {"searched_no_results", "searched_no_material_results", "searched_resolved"}
        failed = sum(c.get("slot_state") == "search_unavailable" for c in matching)
        unknown = sum(c.get("slot_state") not in completed | {"searched_unresolved", "search_unavailable"}
                      for c in matching)
        unresolved = sum(c.get("slot_state") == "searched_unresolved" or
                         (strict and bool(c.get("unresolved_body_candidate_count") or c.get("unresolved_body_urls")))
                         for c in matching)
        status = ("not_checked" if not matching else
                  "unresolved" if unresolved else
                  "search_unavailable" if strict and failed else
                  "unknown_result" if strict and unknown else
                  "checked_not_proof_of_completeness")
        audit.append({
            "topic": tid,
            "queries_recorded": len(matching),
            "resolved_candidates": sum(int(c.get("resolved_candidate_count", 0)) for c in matching),
            "unresolved_queries": unresolved,
            **({"failed_queries": failed, "unknown_queries": unknown} if strict else {}),
            "leading_signal_queries": sum(":vision-leading:" in str(c.get("query_id", "")) for c in matching),
            "status": status,
        })
    return audit


def strategic_coverage_audit(requests, response_by_id, cards):
    """Record omissions and source/analysis gaps separately from publication quotas."""
    published_by_event = {}
    for card in cards:
        published_by_event.setdefault(str(card.get("_review_event_id", "")), []).append(card)
    audit = []
    for request in requests:
        rid = str(request.get("request_id", ""))
        decisions = {str(e.get("event_id")): str(e.get("decision")) for e in
                     response_by_id.get(rid, {}).get("events", []) if isinstance(e, dict)}
        for event in request.get("payload", {}).get("events", []):
            rows = event.get("evidence", [])
            if not any(core.ai_control_material_title(str(row.get("title", ""))) for row in rows):
                continue
            eid = str(event.get("id", ""))
            selected = published_by_event.get(f"{rid}:{eid}", [])
            # Public packet rows intentionally omit URLs. Resolve the URLs from
            # the matching internal records, not from invented packet fields.
            official_titles = {str(row.get("title", "")) for row in rows
                               if row.get("evidence_depth") == "body" and row.get("source_class") == "official"}
            official = {str(record.get("url", "")) for record in request.get("_records", [])
                        if str(record.get("_editor_event_id", "")) == eid
                        and core.effective_source_class(record) == "official"
                        and core.record_public_title(record) in official_titles}
            cited = {str(source.get("url", "")) for card in selected
                     for source in card.get("detail", {}).get("sources", [])}
            has_analysis = any(card.get("detail", {}).get("summary_basis", {}).get("analysis_basis")
                               for card in selected)
            audit.append({
                "request_id": rid, "event_id": eid, "titles": [row.get("title", "") for row in rows],
                "decision": decisions.get(eid, "unreviewed"),
                "body_source_count": sum(row.get("evidence_depth") == "body" for row in rows),
                "primary_body_available": bool(official - {""}),
                "primary_body_cited": bool((official - {""}) & cited),
                "published": bool(selected),
                "analysis_published": has_analysis,
                "had_previous_updates": bool(event.get("previous_updates")),
            })
    return audit


def category_review_audit(
    evidence: dict[str, Any],
    requests: list[dict[str, Any]],
    response_by_id: dict[str, dict[str, Any]],
    cards_by_category: dict[str, list[dict[str, Any]]],
    *, already_covered: dict | None = None,
) -> list[dict[str, Any]]:
    """Explain every low-count category without imposing a publication quota."""
    evidence_categories = evidence.get("categories", {})
    audits: list[dict[str, Any]] = []
    for category in core.category_contracts():
        label = str(category["label"])
        category_requests = [
            request for request in requests if str(request.get("category")) == label
        ]
        decisions: dict[str, int] = {}
        body_events = 0
        body_events_without_previous_updates = 0
        no_material_body_events_without_previous_updates = 0
        headline_only_events = 0
        candidate_events = 0
        body_claims_without_fact_text = 0
        source_fact_overflow = 0
        for request in category_requests:
            payload_events = request.get("payload", {}).get("events", [])
            payload_by_id = {
                str(event.get("id", "")): event
                for event in payload_events
                if isinstance(event, dict)
            }
            for event in payload_events:
                if not isinstance(event, dict):
                    continue
                candidate_events += 1
                for item in event.get("evidence", []):
                    if isinstance(item,dict):
                        source_fact_overflow += int(item.get("source_fact_overflow_count",0))
                        if item.get("evidence_depth")=="body" and not str(item.get("body","")).strip():
                            body_claims_without_fact_text += 1
                depths = {
                    str(item.get("evidence_depth", ""))
                    for item in event.get("evidence", [])
                    if isinstance(item, dict)
                }
                if "body" in depths:
                    body_events += 1
                    if not event.get("previous_updates"):
                        body_events_without_previous_updates += 1
                elif "headline" in depths:
                    headline_only_events += 1
            response = response_by_id.get(str(request.get("request_id")), {})
            for event in response.get("events", []):
                if not isinstance(event, dict):
                    continue
                decision = str(event.get("decision", ""))
                decisions[decision] = decisions.get(decision, 0) + 1
                payload_event = payload_by_id.get(str(event.get("event_id", "")), {})
                if (
                    decision == "no_material_update"
                    and not payload_event.get("previous_updates")
                    and any(
                        isinstance(item, dict)
                        and item.get("evidence_depth") == "body"
                        for item in payload_event.get("evidence", [])
                    )
                ):
                    no_material_body_events_without_previous_updates += 1
        entry = (
            evidence_categories.get(label, {})
            if isinstance(evidence_categories, dict)
            else {}
        )
        source_checks = entry.get("source_checks", []) if isinstance(entry, dict) else []
        discovery_checks = (
            entry.get("discovery_checks", []) if isinstance(entry, dict) else []
        )
        strict = str(evidence.get("issue_date", "")) >= "2026-12-31"
        topic_audit = topic_discovery_audit(category, discovery_checks, strict=strict)
        unavailable_sources = sum(
            isinstance(check, dict)
            and check.get("slot_state") == "source_unavailable"
            for check in source_checks
        )
        resolved_searches = sum(
            isinstance(check, dict)
            and int(check.get("resolved_candidate_count", 0)) > 0
            for check in discovery_checks
        )
        unresolved_searches = sum(
            isinstance(check, dict)
            and (check.get("slot_state") == "searched_unresolved" or int(check.get("unresolved_body_candidate_count",0))>0)
            for check in discovery_checks
        )
        depth_queries = sum(
            isinstance(check, dict)
            and str(check.get("query_id", "")).startswith("depth:")
            for check in discovery_checks
        )
        depth_resolved = sum(
            int(check.get("resolved_candidate_count", 0))
            for check in discovery_checks
            if isinstance(check, dict)
            and str(check.get("query_id", "")).startswith("depth:")
        )
        depth_targeted = sum(
            isinstance(check, dict)
            and str(check.get("query_id", "")).startswith("depth:")
            and bool(check.get("allowed_hosts"))
            for check in discovery_checks
        )
        depth_specialist_resolved = sum(
            int(check.get("resolved_candidate_count", 0))
            for check in discovery_checks
            if isinstance(check, dict)
            and str(check.get("query_id", "")).startswith("depth:")
            and check.get("target_source_class") == "specialist_media"
        )
        depth_fallbacks = sum(
            isinstance(check, dict)
            and str(check.get("query_id", "")).startswith("depth:")
            and bool(check.get("fallback_attempted"))
            for check in discovery_checks
        )
        category_cards = cards_by_category.get(label, [])
        missing_official_results = unreported_official_result_urls(
            category_requests, category_cards, already_covered=already_covered
        )
        strategic = strategic_coverage_audit(category_requests, response_by_id, category_cards)
        strategic_follow_up = any(
            row["decision"] in {"pending_validation", "unreviewed", "insufficient_evidence"}
            or (row["published"] and (not row["primary_body_cited"] or not row["analysis_published"]))
            or (not row["published"] and row["primary_body_available"] and not row["had_previous_updates"]
                and row["decision"] not in {"duplicate_current_issue_event", "duplicate_previous_event"})
            for row in strategic
        )
        final_cards = len(category_cards)
        low_count = final_cards <= 1
        recall_risk = bool(missing_official_results) or bool(
            candidate_events >= 4
            and body_events_without_previous_updates >= 3
            and no_material_body_events_without_previous_updates >= 2
            and no_material_body_events_without_previous_updates * 2
            >= body_events_without_previous_updates
            and final_cards * 5 <= candidate_events
        )
        unresolved_body_observations=sum(int(check.get("unresolved_body_candidate_count",0)) for check in discovery_checks if isinstance(check,dict))
        unresolved_body_urls=sorted({str(url) for check in discovery_checks if isinstance(check,dict) for url in check.get("unresolved_body_urls",[])})
        transport_limited_sources=sum(bool(record.get("body_transport_limit_reached")) for record in entry.get("records",[]) if isinstance(record,dict))
        coverage_limit_reasons = []
        cut_urls = sorted({str(row["url"]) for row in entry.get("records", [])
                           if isinstance(row, dict) and row.get("url")
                           and core.nonclaim_reason(str(row.get("excerpt") or "")) == "truncated_source"}) if strict else []
        if cut_urls:
            coverage_limit_reasons.append("truncated_source")
        if strict:
            if any(row["failed_queries"] for row in topic_audit):
                coverage_limit_reasons.append("topic_search_unavailable")
            if any(row["unknown_queries"] or row["status"] == "not_checked" for row in topic_audit):
                coverage_limit_reasons.append("topic_search_unverified")
        if unresolved_body_observations:
            coverage_limit_reasons.append("unresolved_material_body_candidates")
        if transport_limited_sources:
            coverage_limit_reasons.append("body_transport_limit_reached")
        if unresolved_searches:
            coverage_limit_reasons.append("unresolved_searches")
        if body_claims_without_fact_text:
            coverage_limit_reasons.append("body_claim_without_fact_text")
        if source_fact_overflow:
            coverage_limit_reasons.append("source_fact_inventory_overflow")
        if unavailable_sources:
            coverage_limit_reasons.append("source_unavailable")
        needs_follow_up = bool(
            recall_risk or strategic_follow_up or decisions.get("pending_validation", 0)
            or (str(evidence.get("issue_date","")) >= core.EDITOR_SCOPE_POLICY_V3_FROM and coverage_limit_reasons)
            or (
                low_count
                and (
                    decisions.get("insufficient_evidence", 0)
                    or unresolved_searches
                    or resolved_searches == 0
                    or (
                        source_checks
                        and unavailable_sources * 3 >= len(source_checks)
                    )
                )
            )
        )
        audits.append(
            {
                "category": label,
                "candidate_events": candidate_events,
                "watch_topic_discovery": topic_audit,
                "watch_topics_unverified": [row["topic"] for row in topic_audit if row["status"] != "checked_not_proof_of_completeness"],
                "body_events": body_events,
                "body_events_without_previous_updates": (
                    body_events_without_previous_updates
                ),
                "no_material_body_events_without_previous_updates": (
                    no_material_body_events_without_previous_updates
                ),
                "headline_only_events": headline_only_events,
                "decisions": decisions,
                "final_cards": final_cards,
                "source_checks": len(source_checks),
                "unavailable_sources": unavailable_sources,
                "resolved_searches": resolved_searches,
                "unresolved_searches": unresolved_searches,
                "coverage_limit_reasons": coverage_limit_reasons,
                "body_claims_without_fact_text": body_claims_without_fact_text,
                "unresolved_body_observations": unresolved_body_observations,
                "unresolved_body_urls": unresolved_body_urls,
                **({"truncated_source_urls": cut_urls} if cut_urls else {}),
                "transport_limited_sources": transport_limited_sources,
                "source_fact_overflow": source_fact_overflow,
                "depth_recovery_queries": depth_queries,
                "depth_recovery_resolved_candidates": depth_resolved,
                "depth_recovery_targeted_queries": depth_targeted,
                "depth_recovery_specialist_resolved_candidates": (
                    depth_specialist_resolved
                ),
                "depth_recovery_fallback_queries": depth_fallbacks,
                "pending_validation": decisions.get("pending_validation", 0),
                "low_count_status": (
                    "recall_risk"
                    if recall_risk
                    else "pending_validation" if decisions.get("pending_validation", 0)
                    else "limited_evidence"
                    if needs_follow_up
                    else "supported"
                    if low_count
                    else "not_low_count"
                ),
                "recall_risk": recall_risk,
                "unreported_official_result_urls": missing_official_results,
                "strategic_coverage": strategic,
                "strategic_follow_up": strategic_follow_up,
                "needs_follow_up": needs_follow_up,
            }
        )
    return audits


def cross_request_reader_conflicts(issue_date, cards, events_by_slug):
    """Locate ambiguous display collisions without changing the editorial state."""
    from collections import defaultdict

    from html import escape
    from quality_gate import card_cluster_key, seen_card_cluster

    reader_cards, verified_groups = group_reader_events(issue_date, cards)
    grouped_leads = {group['lead'] for group in verified_groups}
    groups = defaultdict(list)
    seen = {}
    for card in reader_cards:
        slug = card["detail"]["slug"]
        title = str(card.get("title"))
        key = card_cluster_key("<h3>" + escape(title) + "</h3>")
        lead = seen_card_cluster(seen, key)
        if key and lead is None:
            seen[key] = title
        groups[lead if lead is not None else title].append({
            "detail_slug": slug, "event_keys": sorted(events_by_slug.get(slug, set())),
        })
    conflicts = [{"reason": "unresolved_duplicate_reader_headline", "occurrences": entries}
                 for entries in groups.values() if len(entries) > 1]
    by_event = defaultdict(set)
    for slug, keys in events_by_slug.items():
        for key in keys:
            by_event[key].add(slug)
    # Pending is event-scoped. Never automatically hold another good card
    # from a colliding event, or infer which candidate from an already grouped card.
    for conflict in conflicts:
        for row in conflict["occurrences"]:
            keys = row["event_keys"]
            row["isolatable"] = (
                len(keys) == 1 and row["detail_slug"] not in grouped_leads
                and by_event[keys[0]] == {row["detail_slug"]}
            )
    return conflicts


def rendered_detail_conflict(card, issue_date, previous_date, old_slug):
    """Compare against the published artifact using the final gate's threshold."""
    import quality_gate as gate
    from difflib import SequenceMatcher

    if Path(old_slug).name != old_slug or gate.previous_issue_date(issue_date) != previous_date:
        return False
    path = gate.SITE_ROOT / previous_date / "details" / old_slug
    if not path.is_file():
        path = gate.ROOT / "details" / old_slug
    if not path.is_file():
        return False
    detail = dict(card["detail"])
    for field, value in (("issue_date", issue_date), ("section_id", card["section_id"]),
                         ("kicker", card["category"]), ("title", card["title"]),
                         ("h1", card["title"]), ("summary", card["summary"])):
        detail.setdefault(field, value)
    current = gate.normalize_for_similarity(state.render_detail_html(detail))
    prior = gate.normalize_for_similarity(gate.read(path))
    return SequenceMatcher(None, current, prior).ratio() > gate.MAX_DETAIL_SIMILARITY_VS_PREVIOUS


def previous_issue_detail_conflicts(issue_date, cards, events_by_slug, state_root):
    """Bind a near-copy to its event, without declaring a genuine update old."""
    from collections import Counter
    from difflib import SequenceMatcher

    prior_paths = editor.previous_issue_paths(state_root, issue_date, history_issues=1)
    if not prior_paths:
        return []
    previous = read_json(prior_paths[0])
    previous_date = prior_paths[0].parent.name
    if previous.get("issue_date") != previous_date:
        return []
    suffix = f"-{issue_date}.html"
    previous_cards = {
        c.get("detail", {}).get("slug"): c for c in previous.get("cards", [])
        if isinstance(c, dict)
    }
    counts = Counter(key for keys in events_by_slug.values() for key in keys)
    _, grouped = group_reader_events(issue_date, cards)
    leads = {group["lead"] for group in grouped}

    def facts(card):
        return card["detail"].get("summary_basis", {}).get("confirmed_facts", [])

    def sources(card):
        return {item.get("url") for item in card["detail"].get("sources", [])
                if isinstance(item, dict) and item.get("url")}

    def strip_editorial(text):
        return re.sub(r"[、。\s]", "", text)

    conflicts = []
    for card in cards:
        slug = card.get("detail", {}).get("slug", "")
        if not slug.endswith(suffix):
            continue
        old_slug = slug[:-len(suffix)] + f"-{previous_date}.html"
        old = previous_cards.get(old_slug)
        if old and rendered_detail_conflict(card, issue_date, previous_date, old_slug):
            keys = sorted(events_by_slug.get(slug, ()))
            conflicts.append({"reason": "suspected_previous_issue_detail_copy",
                              "previous_detail_slug": old_slug, "occurrences": [{
                                  "detail_slug": slug, "event_keys": keys,
                                  "isolatable": len(keys) == 1 and counts[keys[0]] == 1 and slug not in leads,
                              }]})
            continue
        if not old or card.get("title") != old.get("title"):
            continue
        published = card.get("source_published_date")
        if not published or published != old.get("source_published_date") or not (sources(card) and sources(card) == sources(old)):
            continue
        before, after = facts(old), facts(card)
        if not before or len(before) != len(after) or not all(isinstance(t, str) for t in before + after):
            continue
        edits = 0
        for left, right in zip(map(strip_editorial, before), map(strip_editorial, after)):
            if left == right:
                continue
            # A single non-numeric substitution is only a reason to recheck.
            # An inserted/removed character, changed number, or new claim is not a copy signal.
            changes = [x for x in SequenceMatcher(None, left, right, autojunk=False).get_opcodes() if x[0] != "equal"]
            if len(changes) != 1:
                edits = 2
                break
            op, a, b, c, d = changes[0]
            if op != "replace" or b-a != 1 or d-c != 1 or left[a].isnumeric() or right[c].isnumeric():
                edits = 2
                break
            edits += 1
        if edits > 1:
            continue
        keys = sorted(events_by_slug.get(slug, ()))
        conflicts.append({"reason": "suspected_previous_issue_detail_copy",
                          "previous_detail_slug": old_slug, "occurrences": [{
                              "detail_slug": slug, "event_keys": keys,
                              "isolatable": len(keys) == 1 and counts[keys[0]] == 1 and slug not in leads,
                          }]})
    return conflicts


class RetainedRequestCache:
    """Reuse only the immutable inputs of one local recovery invocation."""

    def __init__(self):
        self._key = None
        self._requests = None
        self._bound_key = None
        self._bound = None

    @staticmethod
    def _history(issue_date, state_root):
        try:
            return tuple(
                (path.parent.name, hashlib.sha256(path.read_bytes()).hexdigest())
                for path in editor.previous_issue_paths(state_root, issue_date)
            )
        except OSError as exc:
            fail(f"cannot seal prior-issue inputs for recovery: {exc}")

    def _input_key(self, issue_date, evidence_hash, state_root):
        return (issue_date, evidence_hash, state_root.resolve(), self._history(issue_date, state_root))

    def requests(self, issue_date, evidence, evidence_hash, state_root):
        key = self._input_key(issue_date, evidence_hash, state_root)
        history = key[-1]
        if self._key is None:
            requests = review_requests(issue_date, evidence, state_root)
            if self._history(issue_date, state_root) != history:
                fail("prior-issue inputs changed during saved-review recovery")
            self._key = key
            self._requests = requests
        elif key != self._key:
            fail("review inputs changed during saved-review recovery")
        return copy.deepcopy(self._requests)

    def bind(self, packet, issue_date, evidence, evidence_hash, state_root):
        # In one invocation the same sealed inputs are bound before inference
        # and again for each final gate pass. Never reuse editorial output here.
        packet_hash = hashlib.sha256(json.dumps(packet, ensure_ascii=False,
                                                separators=(",", ":")).encode()).hexdigest()
        key = (self._input_key(issue_date, evidence_hash, state_root), packet_hash)
        if self._bound_key is None:
            self._bound = bind_immutable_packet_requests(
                packet, self.requests(issue_date, evidence, evidence_hash, state_root))
            self._bound_key = key
        elif key != self._bound_key:
            fail("immutable packet or Evidence inputs changed during saved-review recovery")
        return copy.deepcopy(self._bound)


def apply_review(
    issue_date: str,
    *,
    evidence_path: Path,
    review_path: Path,
    state_root: Path,
    structured_rejections: bool = False,
    retained_request_cache: RetainedRequestCache | None = None,
) -> dict[str, Any]:
    try:
        evidence_bytes = evidence_path.read_bytes()
        evidence = json.loads(evidence_bytes.decode("utf-8"))
    except (OSError, ValueError) as exc:
        fail(f"cannot read saved Evidence: {exc}")
    if not isinstance(evidence, dict):
        fail("saved Evidence must be a JSON object")
    try:
        evidence_store.validate_bundle(evidence, issue_date)
    except evidence_store.EvidenceContractError as exc:
        fail(str(exc))
    evidence_hash = hashlib.sha256(evidence_bytes).hexdigest()
    review = read_json(review_path)
    if review.get("contract") != PACKET_CONTRACT:
        fail(f"review contract must be {PACKET_CONTRACT}")
    if review.get("issue_date") != issue_date:
        fail("review issue date does not match")
    if review.get("evidence_sha256") != evidence_hash:
        fail("review was generated from different Evidence")
    responses = review.get("responses")
    if not isinstance(responses, list):
        fail("review responses must be an array")
    response_by_id: dict[str, dict[str, Any]] = {}
    duplicates: set[str] = set()
    for entry in responses:
        if not isinstance(entry, dict):
            fail("each review response must be an object")
        identifier = str(entry.get("request_id", ""))
        response = entry.get("response")
        if identifier in response_by_id:
            duplicates.add(identifier)
        if not identifier or not isinstance(response, dict):
            fail("each review response needs request_id and response")
        response_by_id[identifier] = response
    if duplicates:
        fail("duplicate review request ids: " + ", ".join(sorted(duplicates)))
    packet_path = state_root / issue_date / "editor_packet.json"
    packet = read_json(packet_path)
    if packet.get("contract") != PACKET_CONTRACT:
        fail(f"saved editor packet contract must be {PACKET_CONTRACT}")
    if packet.get("issue_date") != issue_date:
        fail("saved editor packet issue date does not match")
    if packet.get("evidence_sha256") != evidence_hash:
        fail("saved editor packet was generated from different Evidence")
    requests = (retained_request_cache.bind(packet, issue_date, evidence, evidence_hash, state_root)
                if retained_request_cache is not None else
                bind_immutable_packet_requests(packet, review_requests(issue_date, evidence, state_root)))
    expected_ids = {str(request["request_id"]) for request in requests}
    supplied_ids = set(response_by_id)
    if expected_ids != supplied_ids:
        fail(
            "review must account for every request exactly once: "
            + json.dumps(
                {
                    "missing_request_ids": sorted(expected_ids - supplied_ids),
                    "unknown_request_ids": sorted(supplied_ids - expected_ids),
                },
                ensure_ascii=False,
            )
        )
    cards_by_category: dict[str, list[dict[str, Any]]] = {}
    pending = []
    rejected_requests: list[dict[str, Any]] = []
    for request in requests:
        try:
            response = response_by_id[str(request["request_id"])]
            events = response.get("events", [])
            if any(isinstance(e, dict) and e.get("decision") == "pending_validation" for e in events):
                expected = sorted(e["id"] for e in request["payload"]["events"])
                if sorted(e["event_id"] for e in events) != expected:
                    fail("partial review must account for every event exactly once")
                groups = {}
                for eid, record in core.editor_evidence_records(request["_category_contract"], issue_date, request["_records"]):
                    groups.setdefault(record["_editor_event_id"], []).append((eid, record))
                request_cards = []
                for event in events:
                    event_id = event["event_id"]
                    if event.get("decision") == "pending_validation":
                        if event.get("items") != [] or not event.get("reason"):
                            fail("pending review requires a reason and no published items")
                        pending.append({"category": request["category"], "request_id": request["request_id"],
                                        "event_id": event_id, "reason": event["reason"]})
                    else:
                        request_cards.extend(cards_from_response({"events": [event]}, request,
                            issue_date, evidence_entries=groups[event_id]))
            else:
                request_cards = cards_from_response(response, request, issue_date)
        except ReviewResponseValidationError as exc:
            rejected_requests.append(
                {"request_id": exc.request_id, **exc.details}
            )
            continue
        cards_by_category.setdefault(str(request["category"]), []).extend(
            request_cards
        )
    if rejected_requests:
        if structured_rejections:
            raise ReviewBatchValidationError(rejected_requests)
        fail(
            "review responses failed deterministic validation: "
            + json.dumps(
                {"rejected_requests": rejected_requests},
                ensure_ascii=False,
                separators=(",", ":"),
            )
        )
    cards_with_events = [
        card
        for category_label in editor.category_config()
        for card in merge_within_event_boundaries(
            cards_by_category.get(category_label, []), keep_event_ids=True
        )
    ]
    issue_path = state_root / issue_date / "issue.json"
    previous_cards = read_json(issue_path).get("cards", []) if issue_path.is_file() else []
    cards = allocate_unique_detail_slugs(
        [{k: v for k, v in card.items() if k != "_review_event_id"} for card in cards_with_events],
        issue_date, previous_cards,
    )
    events_by_slug = {
        card["detail"]["slug"]: {original["_review_event_id"]}
        for card, original in zip(cards, cards_with_events)
        if original.get("_review_event_id")
    }
    if not cards:
        fail("review produced no evidence-backed important update")
    category_audit = category_review_audit(
        evidence,
        requests,
        response_by_id,
        cards_by_category,
        already_covered=official_results_already_covered(state_root, issue_date),
    )
    plan = recovery_routes(pending, category_audit)
    if pending or plan["gaps"]:
        print("NIGHT_SIGNAL_RECOVERY " + json.dumps({
            "date": issue_date, "evidence_sha256": evidence_hash,
            "pending_by_route": {k: len(v) for k, v in plan["routes"].items()},
            "gap_categories": list(plan["gaps"]),
            "missing_result_counts": {k: len(v["unreported_official_result_urls"])
                                      for k, v in plan["gaps"].items()
                                      if v.get("unreported_official_result_urls")},
        }, ensure_ascii=False))
    if pending:
        risk_categories = [row["category"] for row in category_audit if row["recall_risk"]]
        if risk_categories:
            fail("provisional edition would omit important coverage: " + ", ".join(risk_categories))
    manifest = state.build_coverage_manifest(
        issue_date,
        collection_mode=str(evidence.get("collection_mode")),
        collection_completed_at_jst=str(evidence.get("checked_at_jst")),
        evidence_sha256=evidence_hash,
    )
    issue = {
        "issue_date": issue_date,
        "cards": cards,
        "coverage_manifest": manifest,
    }
    if pending:
        issue["pending_editorial_events"] = pending
        counts = {}
        for entry in pending:
            category = entry["category"]
            counts[category] = counts.get(category, 0) + 1
        issue["hero_copy"] = "眠りにつく前に、世界の輪郭を整える。次の朝に見落としたくない変化だけを、出典と日付を残して読む。 速報版。原典照合を通過した記事を掲載しています。編集確認中 " + "、".join(
            f"{category} {count}件" for category, count in counts.items()) + "。"
    # Preserve event keys when a collision spans requests. Never use the
    # matching title as proof of equivalence or bypass the publication gate.
    affected = cross_request_reader_conflicts(issue_date, cards, events_by_slug)
    if issue_date >= "2026-12-11":
        affected.extend(previous_issue_detail_conflicts(issue_date, cards, events_by_slug, state_root))
    if affected:
        write_json_atomic(state_root / issue_date / "reader_conflicts.json", {
            "issue_date": issue_date, "evidence_sha256": evidence_hash,
            "conflicts": affected,
        })
        if structured_rejections:
            raise ReaderProjectionConflict(affected)
    state.validate_issue_state(issue, issue_path, evidence)
    reader_cards, reader_groups = group_reader_events(issue_date, cards)
    ledger = None
    if issue_date >= "2026-12-12":
        ledger = edition_ledger(issue_date, cards, reader_cards, events_by_slug)
    if issue_date >= "2026-12-31":
        verify_event_accounting(requests, response_by_id, ledger, plan["routes"])
    write_json_atomic(issue_path, issue)
    receipt = {
        "contract": PACKET_CONTRACT,
        "issue_date": issue_date,
        "evidence_sha256": evidence_hash,
        "requests": len(requests),
        "candidate_events": sum(
            len(request["payload"].get("events", [])) for request in requests
        ),
        "published_cards": len(cards),
        "reader_update_cards": len(reader_cards),
        "reader_duplicate_groups": [
            {**group, "events_by_slug": {
                slug: sorted(events_by_slug.get(slug, set()))
                for slug in [group["lead"], *group["related"]]
            }}
            for group in reader_groups
        ],
        "pending_events": len(pending),
        "artifact_binding": edition_binding(issue_date, evidence=evidence_path,
                                            packet=packet_path, review=review_path, issue=issue_path),
        "excluded_events": sum(
            1
            for response in response_by_id.values()
            for event in response.get("events", [])
            if isinstance(event, dict) and event.get("decision") not in {"publish", "pending_validation"}
        ),
        "model_requests_from_repository": 0,
        "additional_paid_api_requests": 0,
        "category_audit": category_audit,
        "recovery_plan": plan,
        "strategic_follow_up_categories": [audit["category"] for audit in category_audit if audit["strategic_follow_up"]],
        "coverage_limited_categories": [audit["category"] for audit in category_audit if audit["coverage_limit_reasons"]],
        "low_count_categories_needing_follow_up": [
            audit["category"]
            for audit in category_audit
            if audit["needs_follow_up"]
        ],
        "recall_risk_categories": [
            audit["category"]
            for audit in category_audit
            if audit["recall_risk"]
        ],
    }
    if ledger is not None:
        receipt["event_ledger"] = ledger
    write_json_atomic(state_root / issue_date / "plus_review_receipt.json", receipt)
    return {**receipt, "issue_state": str(issue_path)}


def self_test() -> None:
    ev = [{"id":"e001","body":"[e001:f02] Atlas sent code changes to Orion servers with analytics disabled."}]
    point = {"text":"Atlasはデータを削除中。", "evidence_ids":["e001"], "source_fact_ids":["e001:f01"]}
    sample = {"title":"情報送信", "summary_points":[point]}
    assert evidence_scope_errors(sample, ev) == ["missing_transfer_context:e001:f02"]
    point.update(text="Atlasは解析をオフにしてもコード変更差分をOrionへ送信した。", source_fact_ids=["e001:f02"])
    assert not evidence_scope_errors(sample, ev)
    point["text"] = "Orionが解析をオフにしてもコード変更差分をAtlasへ送信した。"
    assert evidence_scope_errors(sample, ev)
    point["text"] = "関連ニュース 別の記事。"
    assert "unrelated_page_tail" in evidence_scope_errors(sample, [])
    # The last gate also matches normalized prefixes. Keep event provenance.
    headline = "OpenAI、Telangana向けAIインフラ投資ロードマップ策定へ"
    sample = [{"title": title, "detail": {"slug": slug, "sources": []},
               "category": "OpenAI", "section_id": "openai", "summary": title,
               "source_published_date": "2026-12-16"}
              for slug, title in (("a", headline), ("b", headline + "、Davosで合意"),
                                  ("c", "別件の研究成果を公表"))]
    matches = cross_request_reader_conflicts("2026-12-16", sample,
                                              {k: {"r:" + k} for k in "abc"})
    assert len(matches) == 1
    assert [x["detail_slug"] for x in matches[0]["occurrences"]] == ["a", "b"]
    assert all(x["isolatable"] for x in matches[0]["occurrences"])
    coverage = topic_discovery_audit({"watch_topics": [{"id": "a"}, {"id": "b"}]}, [
        {"query_id": "topic:a:vision-leading:en", "slot_state": "searched_unresolved", "resolved_candidate_count": 0}
    ])
    assert coverage[0]["status"] == "unresolved" and coverage[0]["leading_signal_queries"] == 1
    assert coverage[1]["status"] == "not_checked"
    strategic_request = {"request_id": "r", "payload": {"events": [{"id": "g", "evidence": [{"title": "BIS restricts GPU remote access", "source_class": "official", "evidence_depth": "body"}]}]}, "_records": [{"_editor_event_id": "g", "title": "BIS restricts GPU remote access", "url": "https://bis.gov/example", "source_class": "official", "source_role": "primary_or_official", "excerpt": "BIS restricts GPU remote access. The new rule covers advanced computing systems used by companies headquartered in China. A license is required for certain data centers."}]}
    strategic = strategic_coverage_audit([strategic_request], {"r": {"events": [{"event_id": "g", "decision": "pending_validation"}]}}, [])
    assert len(strategic) == 1 and strategic[0]["primary_body_available"] and not strategic[0]["published"]
    result_url = "https://example.invalid/result"
    result_request = {
        "category": "Test league",
        "payload": {"events": [{"id": "g001", "previous_updates": []}]},
        "_records": [{
            "_editor_event_id": "g001", "url": result_url,
            "published_date": "2099-01-01", "excerpt": "Test team lost 71 to 83.",
            "result_team": "Test team", "source_class": "official",
        }],
    }
    if unreported_official_result_urls([result_request], []) != [result_url]:
        fail("a single omitted official result did not trigger recall review")
    result_card = {"detail": {"sources": [{"url": result_url}]}}
    if unreported_official_result_urls([result_request], [result_card]):
        fail("a published official result was flagged as missing")
    result_request["payload"]["events"][0]["previous_updates"] = [{"title": "Archived result"}]
    if unreported_official_result_urls([result_request], []) != [result_url]:
        fail("generic history improperly hid an official result")
    proven = {("Test league", result_url, "2099-01-01"): {"Test team lost 71 to 83."}}
    if unreported_official_result_urls([result_request], [], already_covered=proven):
        fail("an exactly sourced prior result triggered a missing-result alert")
    result_request["_records"][0]["excerpt"] = "Test team won 83 to 71."
    if unreported_official_result_urls([result_request], [], already_covered=proven) != [result_url]:
        fail("a revised result was hidden as old news")

    raw = "Test teamは2099年01月01日、ホームでOpponentと対戦し、83対71で勝利した。"
    old = raw.replace("は", "が")
    proven = {("Test league", result_url, "2099-01-01"): {old}}
    record = result_request["_records"][0]
    record["excerpt"] = raw
    assert not unreported_official_result_urls([result_request], [], already_covered=proven)
    for field, value in (("url", result_url + "/2"), ("published_date", "2099-01-02"),
                         ("excerpt", raw + "追記"), ("excerpt", raw.replace("83", "84")),
                         ("excerpt", raw.replace("Opponent", "Another")),
                         ("excerpt", raw.replace("ホーム", "アウェー"))):
        assert not prior_result_matches(result_request, {**record, field: value}, proven)
    routes = recovery_routes([{"request_id": "r", "event_id": str(i), "reason": reason}
                              for i, reason in enumerate(["source_recovery_required: missing",
                                  "Provider rate-limited this run; wait", "unknown"])], [])
    assert routes["routes"] == {"source_recovery": [["r", "0"]], "wait_for_provider": [["r", "1"]],
                                "undetermined": [["r", "2"]]}

    payload = {
        "category": "OpenAI",
        "events": [{"id": "g001", "previous_updates": [], "evidence": []}],
    }
    first = request_id("OpenAI", 1, payload)
    if first != request_id("OpenAI", 1, json.loads(json.dumps(payload))):
        fail("review request id is not deterministic")
    if first != request_id(
        "OpenAI",
        1,
        {
            **payload,
            "allowed_topic_value_classes": sorted(core.ALLOWED_TOPIC_VALUES),
        },
    ):
        fail("policy-only guidance changed an existing request identity")
    if first == request_id("OpenAI", 2, payload):
        fail("review request id did not bind its chunk position")
    saved_request = {
        "request_id": "openai-01-saved",
        "category": "OpenAI",
        "quality_route": True,
        "payload": {
            "category": "OpenAI",
            "events": [
                {
                    "id": "g001",
                    "evidence": [
                        {
                            "id": "e001",
                            "body": "[e001:f01] saved fact",
                            "required_fact_ids": ["e001:f01"],
                        }
                    ],
                }
            ],
        },
    }
    current_request = {
        **saved_request,
        "request_id": "openai-01-recomputed",
        "payload": {
            "category": "OpenAI",
            "events": [
                {
                    "id": "g001",
                    "evidence": [
                        {
                            "id": "e001",
                            "body": "[e001:f01] revised validation view",
                            "required_fact_ids": [],
                        }
                    ],
                }
            ],
        },
        "_records": [{"title": "internal Evidence"}],
        "_category_contract": {"label": "OpenAI"},
    }
    rebound = bind_immutable_packet_requests(
        {"requests": [saved_request]}, [current_request]
    )
    if (
        rebound[0]["request_id"] != "openai-01-saved"
        or rebound[0]["payload"] != saved_request["payload"]
        or rebound[0]["_records"] != current_request["_records"]
    ):
        fail("immutable packet binding regenerated a completed review identity")
    drifted_request = json.loads(json.dumps(current_request))
    drifted_request["payload"]["events"][0]["id"] = "g002"
    try:
        bind_immutable_packet_requests(
            {"requests": [saved_request]}, [drifted_request]
        )
    except SystemExit:
        pass
    else:
        fail("immutable packet binding accepted an event-boundary drift")
    repeated = {
        "category": "OpenAI",
        "title": "OpenAIが新機能を公開",
        "detail": {"sources": [], "summary_basis": {"confirmed_facts": []}},
    }
    bounded = merge_within_event_boundaries(
        [
            {**repeated, "_review_event_id": "request:g001"},
            {**repeated, "_review_event_id": "request:g002"},
        ]
    )
    if len(bounded) != 2:
        fail("Plus review merged cards across event boundaries")
    headline_category = {
        "label": "OpenAI",
        "watch_topics": [
            {
                "id": "product_release",
                "terms": ["OpenAI", "GPT", "release"],
                "event_classes": ["technical_or_product_shift"],
            }
        ],
    }
    headline_record = {
        "label": "Example Technology News",
        "url": "https://example.com/openai-new-model",
        "source_role": "independent_media_or_data",
        "channel": "web",
        "source_class": "discovered_media",
        "observed": True,
        "published_date": "2099-01-02",
        "title": "OpenAI releases GPT-9 with a new reasoning mode",
        "excerpt": (
            "OpenAI releases GPT-9 with a new reasoning mode "
            "Example Technology News"
        ),
        "watch_topic_ids": ["product_release"],
        "_editor_event_id": "g001",
    }
    _, accepted_no_material, no_material_feedback = editor.flatten_event_response(
        {
            "events": [
                {
                    "event_id": "g001",
                    "decision": "no_material_update",
                    "items": [],
                }
            ]
        },
        headline_category,
        "2099-01-02",
        [headline_record],
    )
    if accepted_no_material or no_material_feedback["invalid_event_decisions"].get(
        "g001"
    ) != "headline_only_requires_insufficient_evidence":
        fail("Plus review allowed a headline-only event to be silently discarded")
    _, accepted_insufficient, _ = editor.flatten_event_response(
        {
            "events": [
                {
                    "event_id": "g001",
                    "decision": "insufficient_evidence",
                    "items": [],
                }
            ]
        },
        headline_category,
        "2099-01-02",
        [headline_record],
    )
    if not accepted_insufficient:
        fail("Plus review rejected an honest headline-only evidence hold")
    body_record = {
        **headline_record,
        "title": "OpenAI releases GPT-9 for enterprise developers",
        "excerpt": (
            "OpenAI released GPT-9 for enterprise developers on January 2, 2099. "
            "The model supports a 1 million token context window."
        ),
    }
    _, accepted_unknown_fact, unknown_fact_feedback = editor.flatten_event_response(
        {
            "events": [
                {
                    "event_id": "g001",
                    "decision": "publish",
                    "items": [
                        {
                            "summary_points": [
                                {
                                    "text": "GPT-9は企業開発者向けに公開された。",
                                    "evidence_ids": ["e001"],
                                    "source_fact_ids": ["e001:f99"],
                                }
                            ]
                        }
                    ],
                }
            ]
        },
        headline_category,
        "2099-01-02",
        [body_record],
    )
    if accepted_unknown_fact or unknown_fact_feedback["unknown_source_fact_ids"] != [
        "e001:f99"
    ]:
        fail("Plus review accepted an unknown source fact id")
    merged_points = editor.sanitize_model_result(
        {
            "items": [
                {
                    "title": "OpenAIがGPT-9を公開",
                    "summary_points": [
                        {
                            "text": "GPT-9は企業開発者向けに公開された。",
                            "evidence_ids": ["e001"],
                            "source_fact_ids": ["e001:f01"],
                        },
                        {
                            "text": "GPT-9は企業開発者向けに公開された。",
                            "evidence_ids": ["e001"],
                            "source_fact_ids": ["e001:f02"],
                        },
                    ],
                }
            ]
        }
    )["items"][0]["summary_points"]
    if len(merged_points) != 1 or merged_points[0]["source_fact_ids"] != [
        "e001:f01",
        "e001:f02",
    ]:
        fail("Plus review sanitizer discarded source fact coverage while merging")
    recall_events = [
        {
            "id": f"g{index:03d}",
            "previous_updates": [],
            "evidence": [{"evidence_depth": "body"}],
        }
        for index in range(1, 6)
    ]
    recall_audit = category_review_audit(
        {"categories": {"OpenAI": {"source_checks": [], "discovery_checks": []}}},
        [
            {
                "request_id": "openai-recall",
                "category": "OpenAI",
                "payload": {"events": recall_events},
            }
        ],
        {
            "openai-recall": {
                "events": [
                    {
                        "event_id": event["id"],
                        "decision": "no_material_update",
                        "items": [],
                    }
                    for event in recall_events
                ]
            }
        },
        {},
    )
    openai_recall = next(
        audit for audit in recall_audit if audit["category"] == "OpenAI"
    )
    if (
        not openai_recall["recall_risk"]
        or openai_recall["low_count_status"] != "recall_risk"
        or openai_recall["no_material_body_events_without_previous_updates"] != 5
    ):
        fail("Plus review did not flag concentrated body-event exclusions")
    with tempfile.TemporaryDirectory() as temporary_directory:
        path = Path(temporary_directory) / "value.json"
        write_json_atomic(path, {"日本語": "根拠"})
        if read_json(path) != {"日本語": "根拠"}:
            fail("review JSON round trip failed")
    source = Path(__file__).read_text(encoding="utf-8")
    if "models." + "github.ai" in source:
        fail("Plus review module must never call GitHub Models")
    if "api." + "openai.com" in source:
        fail("Plus review module must never call a paid OpenAI API")
    print("NIGHT SIGNAL PLUS REVIEW SELF-TEST PASSED")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("issue_date", nargs="?", default=state.jst_today())
    parser.add_argument("--state-root", type=Path, default=STATE_ROOT)
    parser.add_argument("--evidence", type=Path)
    parser.add_argument("--prepare", action="store_true")
    parser.add_argument("--apply-review", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        self_test()
        return 0
    evidence_path = args.evidence or args.state_root / args.issue_date / "evidence.json"
    if args.prepare == bool(args.apply_review):
        fail("choose exactly one of --prepare or --apply-review")
    if args.prepare:
        output = args.output or args.state_root / args.issue_date / "editor_packet.json"
        result = prepare_packet(
            args.issue_date,
            evidence_path=evidence_path,
            state_root=args.state_root,
            output_path=output,
        )
    else:
        result = apply_review(
            args.issue_date,
            evidence_path=evidence_path,
            review_path=args.apply_review,
            state_root=args.state_root,
        )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
