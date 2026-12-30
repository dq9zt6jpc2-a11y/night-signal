#!/usr/bin/env python3
"""Edit collected Evidence into the canonical NIGHT SIGNAL Issue."""

from __future__ import annotations

import argparse
import copy
import hashlib
import calendar
import json
import re
import sys
import tempfile
import unicodedata
from datetime import date
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit

import night_signal_evidence as evidence_store
import night_signal_state as state
import night_signal_core as core
from night_signal_event_contract import verified_adapter_key


ROOT = Path(__file__).resolve().parents[1]
STATE_ROOT = ROOT / "state"
TOPIC_VALUE_CLASS_MAP = {
    "capital_market_shift": "market_or_financial_impact",
    "market_or_financial_shift": "market_or_financial_impact",
    "competitive_result": "event_result_or_outcome",
    "macro_policy_data": "market_or_financial_impact",
    "business_or_operational_shift": "operational_status_change",
    "policy_or_regulatory_shift": "decision_or_policy",
    "roster_change": "operational_status_change",
}
SUMMARY_LABEL_RE = re.compile(r"(?:変更点|重要性|確認事実|未確定点)\s*[:：]")
MAX_EDITOR_RECORDS_PER_EVENT = 2
MAX_MODEL_RESPONSES_PER_SCOPE = 2
NOVELTY_HISTORY_ISSUES = 3
# Existing immutable requests keep their original context and request IDs.
SOURCE_HISTORY_START = "2026-12-07"
EVENT_DECISIONS = {
    "publish",
    "duplicate_previous_event",
    "duplicate_current_issue_event",
    "background_or_navigation",
    "wrong_entity_or_category",
    "no_material_update",
    "insufficient_evidence",
}
NOVELTY_CHANGE_RE = re.compile(
    r"(決定|合意|契約|申請|成立|結果|延期|中止|承認|却下|開始|終了|発売|提供開始|公開|更新|"
    r"増加|減少|上昇|下落|急落|契約|提携|買収|出資|資金調達|"
    r"就任|退任|移籍|獲得|勝利|敗北|達成|突破|過去最高|過去最低|"
    r"decide|agree|sign|file|complete|result|delay|cancel|approve|reject|"
    r"launch|release|update|appoint|resign|increase|decrease|rise|fall|"
    r"acquire|invest|raise|record high|record low)",
    re.I,
)


class UnpublishableItem(RuntimeError):
    """A single evidence item cannot support reader-facing copy."""


def fail(message: str) -> None:
    print(f"NIGHT SIGNAL RESEARCH IMPORT FAILED: {message}", file=sys.stderr)
    raise SystemExit(1)


def topic_value_class(value: Any) -> str:
    normalized = str(value)
    return TOPIC_VALUE_CLASS_MAP.get(normalized, normalized)


def compact_text(value: Any, limit: int = 1600) -> str:
    return " ".join(str(value).split())[:limit]


def public_card_title(item: dict[str, Any]) -> str:
    return compact_text(item.get("title", ""), 180)


def summary_is_reader_facing(title: str, summary: str) -> bool:
    if state.public_render_copy_violations(summary, kind="summary"):
        return False
    if state.GENERIC_CONTEXT_RE.search(summary):
        return False
    return not state.reader_summary_violations(title, summary)


def public_card_summary(item: dict[str, Any], title: str) -> str:
    facts = state.normalize_material_facts(
        title,
        item.get("confirmed_facts", []),
    )
    summary = compact_text(item.get("summary", ""), 2600)
    if (
        summary_is_reader_facing(title, summary)
        and state.summary_covers_material_facts(f"{title}。 {summary}", facts)
    ):
        return summary
    raise UnpublishableItem(f"model summary violates the canonical content contract: {title}")


def public_item_copy(item: dict[str, Any]) -> tuple[str, str]:
    title = public_card_title(item)
    summary = public_card_summary(item, title)
    return title, summary


def quality_model_required(category_payload: dict[str, Any]) -> bool:
    for event in category_payload.get("events", []):
        if not isinstance(event, dict):
            continue
        body_sources = {
            str(item.get("source", ""))
            for item in event.get("evidence", [])
            if isinstance(item, dict)
            and item.get("evidence_depth") == "body"
            and str(item.get("source", ""))
        }
        if len(body_sources) >= 2:
            return True
    evidence = [
        item
        for event in category_payload.get("events", [])
        if isinstance(event, dict)
        for item in event.get("evidence", [])
        if isinstance(item, dict)
    ]
    for item in evidence:
        title = str(item.get("title", ""))
        body = str(item.get("body", ""))
        if (
            state.analysis_headline(title)
            or bool(re.search(r"(?:\|\s*-{3,}\s*\||表\s*[:：]|グラフ|チャート|図\s*[:：]|chart|table|graph)", body, re.I))
            or len(re.findall(r"\d+(?:\.\d+)?", body)) >= 18
        ):
            return True
    return False


def validation_attempt_limit(successful_response_seen: bool) -> int:
    """Allow one correction on the first model that actually returns a response."""
    return 1 if successful_response_seen else 2


def sanitize_editor_title(value: Any) -> str:
    title = core.reader_facing_text(value, 180)
    title = re.split(r"[。！？!?](?:\s+|$)", title, maxsplit=1)[0]
    for character in state.TITLE_FORBIDDEN_CHARS:
        title = title.replace(character, " ")
    for phrase in state.VAGUE_TITLE_PHRASES:
        title = re.sub(
            rf"(?:と|、|・)\s*[^、。]{{0,24}}{re.escape(phrase)}\s*$",
            "",
            title,
        )
        title = title.replace(phrase, "")
    return compact_text(title.strip(" 、・"), 180)


def sanitize_model_result(raw: dict[str, Any]) -> dict[str, Any]:
    """Merge repeated model points without changing their supported wording."""
    sanitized = {**raw, "items": []}
    for raw_item in raw.get("items", []):
        if not isinstance(raw_item, dict):
            sanitized["items"].append(raw_item)
            continue
        points: list[dict[str, Any]] = []
        for raw_point in raw_item.get("summary_points", []):
            if not isinstance(raw_point, dict):
                points.append(raw_point)
                continue
            text = compact_text(raw_point.get("text", ""), 500)
            evidence_ids = list(
                dict.fromkeys(
                    value
                    for value in raw_point.get("evidence_ids", [])
                    if isinstance(value, str) and value
                )
            )
            source_fact_ids = list(
                dict.fromkeys(
                    value
                    for value in raw_point.get("source_fact_ids", [])
                    if isinstance(value, str) and value
                )
            )
            duplicate = next(
                (
                    point
                    for point in points
                    if isinstance(point, dict)
                    and state.materially_same_fact(
                        str(point.get("text", "")),
                        text,
                    )
                ),
                None,
            )
            if duplicate is None:
                points.append(
                    {
                        "text": text,
                        "evidence_ids": evidence_ids,
                        "source_fact_ids": source_fact_ids,
                    }
                )
            else:
                duplicate["evidence_ids"] = list(
                    dict.fromkeys([*duplicate.get("evidence_ids", []), *evidence_ids])
                )
                duplicate["source_fact_ids"] = list(
                    dict.fromkeys(
                        [
                            *duplicate.get("source_fact_ids", []),
                            *source_fact_ids,
                        ]
                    )
                )
        sanitized["items"].append(
            {
                **raw_item,
                "title": sanitize_editor_title(raw_item.get("title", "")),
                "summary_points": points,
                "topic_value_class": topic_value_class(
                    raw_item.get("topic_value_class", "")
                ),
            }
        )
    return sanitized


def flatten_event_response(
    raw: dict[str, Any],
    category: dict[str, Any],
    issue_date: str,
    records: list[dict[str, Any]],
    *, evidence_entries=None,
) -> tuple[dict[str, Any], bool, dict[str, Any]]:
    if evidence_entries is None:
        evidence_entries = core.editor_evidence_records(category, issue_date, records)
    event_evidence_ids: dict[str, set[str]] = {}
    event_evidence_depths: dict[str, set[str]] = {}
    event_source_fact_ids: dict[str, set[str]] = {}
    for evidence_id, record in evidence_entries:
        event_id = str(record.get("_editor_event_id") or evidence_id)
        event_evidence_ids.setdefault(event_id, set()).add(evidence_id)
        event_evidence_depths.setdefault(event_id, set()).add(
            core.record_evidence_depth(core.record_public_title(record), record)
        )
        event_source_fact_ids.setdefault(event_id, set()).update(
            fact["id"]
            for fact in core.editor_source_fact_inventory(evidence_id, record, issue_date)
        )
    expected_event_ids = set(event_evidence_ids)
    seen_event_ids: list[str] = []
    unknown_event_ids: set[str] = set()
    cross_event_evidence_ids: set[str] = set()
    cross_event_source_fact_ids: set[str] = set()
    unknown_source_fact_ids: set[str] = set()
    invalid_event_decisions: dict[str, str] = {}
    malformed_event_results = 0
    flattened = {"items": [], "excluded_events": []}
    for event_result in raw.get("events", []):
        if not isinstance(event_result, dict):
            malformed_event_results += 1
            continue
        event_id = str(event_result.get("event_id", ""))
        if event_id not in expected_event_ids:
            unknown_event_ids.add(event_id)
            continue
        seen_event_ids.append(event_id)
        allowed_ids = event_evidence_ids[event_id]
        decision = str(event_result.get("decision", ""))
        event_items = event_result.get("items", [])
        if not isinstance(event_items, list):
            malformed_event_results += 1
            continue
        if decision not in EVENT_DECISIONS:
            invalid_event_decisions[event_id] = "unknown_decision"
        elif decision == "publish" and not event_items:
            invalid_event_decisions[event_id] = "publish_without_items"
        elif decision == "publish" and "body" not in event_evidence_depths.get(
            event_id, set()
        ):
            invalid_event_decisions[event_id] = "headline_only_cannot_publish"
        elif decision != "publish" and event_items:
            invalid_event_decisions[event_id] = "excluded_event_with_items"
        elif (
            decision in {"no_material_update", "background_or_navigation"}
            and "body" not in event_evidence_depths.get(event_id, set())
        ):
            invalid_event_decisions[event_id] = (
                "headline_only_requires_insufficient_evidence"
            )
        elif decision == "insufficient_evidence" and "body" in event_evidence_depths.get(
            event_id, set()
        ):
            invalid_event_decisions[event_id] = "body_evidence_cannot_be_insufficient"
        elif decision != "publish":
            flattened["excluded_events"].append(
                {"event_id": event_id, "reason": decision}
            )
        for item in event_items:
            if not isinstance(item, dict):
                malformed_event_results += 1
                continue
            flattened["items"].append({**item, "event_id": event_id})
            cited_ids = {
                str(evidence_id)
                for point in item.get("summary_points", [])
                if isinstance(point, dict)
                for evidence_id in point.get("evidence_ids", [])
                if isinstance(evidence_id, str)
            }
            cited_source_fact_ids = {
                str(source_fact_id)
                for point in item.get("summary_points", [])
                if isinstance(point, dict)
                for source_fact_id in point.get("source_fact_ids", [])
                if isinstance(source_fact_id, str)
            }
            analysis = item.get("analysis")
            if isinstance(analysis, dict):
                cited_ids.update(
                    str(evidence_id)
                    for evidence_id in analysis.get("evidence_ids", [])
                    if isinstance(evidence_id, str)
                )
            cross_event_evidence_ids.update(cited_ids - allowed_ids)
            all_source_fact_ids = set().union(*event_source_fact_ids.values())
            unknown_source_fact_ids.update(
                cited_source_fact_ids - all_source_fact_ids
            )
            cross_event_source_fact_ids.update(
                (cited_source_fact_ids & all_source_fact_ids)
                - event_source_fact_ids.get(event_id, set())
            )
    duplicate_event_ids = sorted(
        event_id
        for event_id in set(seen_event_ids)
        if seen_event_ids.count(event_id) > 1
    )
    missing_event_ids = sorted(expected_event_ids - set(seen_event_ids))
    feedback = {
        "missing_event_ids": missing_event_ids,
        "duplicate_event_ids": duplicate_event_ids,
        "unknown_event_ids": sorted(unknown_event_ids),
        "cross_event_evidence_ids": sorted(cross_event_evidence_ids),
        "cross_event_source_fact_ids": sorted(cross_event_source_fact_ids),
        "unknown_source_fact_ids": sorted(unknown_source_fact_ids),
        "invalid_event_decisions": invalid_event_decisions,
        "malformed_event_results": malformed_event_results,
    }
    accepted = not any(
        (
            missing_event_ids,
            duplicate_event_ids,
            unknown_event_ids,
            cross_event_evidence_ids,
            cross_event_source_fact_ids,
            unknown_source_fact_ids,
            invalid_event_decisions,
            malformed_event_results,
        )
    )
    return flattened, accepted, feedback


def record_material_sentences(record: dict[str, Any]) -> list[str]:
    return [
        sentence
        for sentence in core.sentence_parts(core.editor_source_text(record, 2400))
        if len(state.copy_signature(sentence)) >= 18
        and not state.material_fact_violations(sentence)
        and not state.GENERIC_ENTITY_OVERVIEW_RE.search(sentence)
        and not core.INVESTMENT_GUIDE_RE.search(sentence)
        and not core.NON_NEWS_GUIDE_RE.search(sentence)
    ]


def novelty_numbers(text: str) -> set[str]:
    without_dates = re.sub(
        r"20\d{2}(?:年|[-/.])\d{1,2}(?:月|[-/.])\d{1,2}日?|"
        r"(?<!\d)\d{1,2}(?:月|/)\d{1,2}日?",
        " ",
        str(text),
    )
    without_variant_counts = re.sub(
        r"(?<![\d.])\d+(?:\.\d+)?\s*"
        r"(?=(?:モデル|種類|階層)|(?:tiers?|models?|variants?)\b)",
        " ",
        without_dates,
        flags=re.I,
    )
    return set(re.findall(r"\d+(?:\.\d+)?", without_variant_counts))


def summary_output_budget(record_count: int) -> int:
    """Bound generated JSON to the number of Evidence records in one request."""
    return min(4_000, max(1_600, 700 + 550 * max(1, record_count)))


def matching_previous_updates(
    titles: list[str],
    previous_updates: list[dict[str, Any]],
    *,
    records: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Keep one contextual prior update per issue; never decide novelty from a URL."""
    anchors = {
        (str(record.get("url") or ""), str(record.get("published_date") or ""))
        for record in records or []
        if core.record_evidence_depth(core.record_public_title(record), record) == "body"
    }
    by_date: dict[object, list[int]] = {}
    for position, update in enumerate(previous_updates):
        if anchors.intersection(update.get("_source_anchors", [])):
            by_date.setdefault(update.get("date"), []).append(position)
    unambiguous = {members[0] for members in by_date.values() if len(members) == 1}
    best_by_issue: dict[str, tuple[tuple[int, int, int, int, int], int, dict[str, Any]]] = {}
    for position, update in enumerate(previous_updates):
        previous_title = str(update.get("title", ""))
        matching_titles = [
            title
            for title in titles
            if core.same_material_event(title, previous_title)
            or event_identity_terms(title) & event_identity_terms(previous_title)
        ]
        anchored = position in unambiguous
        if not matching_titles and not anchored:
            continue
        score = max(
            (
                int(anchored),
                int(state.materially_same_fact(title, previous_title)),
                len(novelty_numbers(title) & novelty_numbers(previous_title)),
                round(100 * state.title_repetition_score(title, previous_title)),
                state.text_overlap(title, previous_title),
            )
            for title in matching_titles or [""]
        )
        issue_key = str(update.get("date") or f"unknown-{position}")
        current = best_by_issue.get(issue_key)
        if current is None or score > current[0]:
            best_by_issue[issue_key] = (score, position, update)
    return [
        value[2]
        for value in sorted(best_by_issue.values(), key=lambda value: value[1])[
            :NOVELTY_HISTORY_ISSUES
        ]
    ]


def event_identity_terms(value: Any) -> set[str]:
    """Return distinctive product/event anchors, excluding broad organisation names."""
    generic = {
        "openai",
        "softbank",
        "honda",
        "spacex",
        "apple",
        "microsoft",
        "google",
        "amazon",
        "news",
        "model",
        "update",
        "updates",
        "release",
        "releases",
        "launches",
        "announces",
        "company",
        "business",
        "enterprise",
        "customer",
        "customers",
        "technology",
        "software",
        "platform",
        "service",
        "services",
        "product",
        "expansion",
        "quarterly",
        "official",
        "market",
    }
    terms = {
        term.casefold().strip("-.")
        for term in re.findall(r"[A-Za-z][A-Za-z0-9.-]{2,}", str(value))
    }
    return {
        term
        for term in terms
        if term not in generic
        and (
            re.search(r"\d", term)
            or "-" in term
            or "." in term
            or len(term) >= 7
        )
    }


def records_describe_same_information(
    left: dict[str, Any],
    right: dict[str, Any],
) -> bool:
    left_title = core.record_public_title(left)
    right_title = core.record_public_title(right)
    if core.same_material_event(left_title, right_title):
        return True
    title_overlap = state.text_overlap(left_title, right_title)
    shared_identity = event_identity_terms(left_title) & event_identity_terms(
        right_title
    )
    if title_overlap == 0 and not shared_identity:
        # Syndicated pages often share long navigation/recommendation blocks.
        # Without a title-level event anchor, body similarity must never merge
        # two otherwise unrelated stories from the same publisher.
        return False
    left_body = core.editor_source_text(left, 2400)
    right_body = core.editor_source_text(right, 2400)
    if (title_overlap or shared_identity) and state.materially_same_fact(
        left_body, right_body
    ):
        return True
    if title_overlap < 2 and not shared_identity:
        return False
    return any(
        state.materially_same_fact(left_fact, right_fact)
        for left_fact in record_material_sentences(left)
        for right_fact in record_material_sentences(right)
    )


def event_group_has_new_information(
    group: list[dict[str, Any]],
    previous_updates: list[dict[str, Any]],
    issue_date: str,
) -> bool:
    """Reject an event unless it adds a concrete delta to the recent archive."""
    if not previous_updates:
        return True
    issue_day = date.fromisoformat(issue_date)
    for record in group:
        title = core.record_public_title(record)
        record_text = f"{title}。 {core.editor_source_text(record, 1600)}"
        matches = matching_previous_updates([title], previous_updates)
        if not matches:
            matches = [
                update
                for update in previous_updates
                if state.text_overlap(title, str(update.get("title", ""))) >= 2
                and core.same_material_event(
                    record_text,
                    f"{update.get('title', '')}。 {update.get('summary', '')}",
                )
            ][:NOVELTY_HISTORY_ISSUES]
        if not matches:
            return True
        prior_facts = [
            sentence
            for update in matches
            for sentence in core.sentence_parts(
                f"{update.get('title', '')}。 {update.get('summary', '')}"
            )
        ]
        title_numbers = novelty_numbers(title)
        prior_numbers = novelty_numbers(" ".join(prior_facts))
        title_changes = {
            value.casefold() for value in NOVELTY_CHANGE_RE.findall(title)
        }
        prior_changes = {
            value.casefold()
            for value in NOVELTY_CHANGE_RE.findall(" ".join(prior_facts))
        }
        explicit_dates = core.record_explicit_event_dates(record, issue_day)
        recent_event_date = any(
            event_day <= issue_day and (issue_day - event_day).days <= 2
            for event_day in explicit_dates
        )
        record_delta_is_eligible = bool(
            core.record_has_trusted_editor_source(record)
            or recent_event_date
            or core.ACTUAL_EARNINGS_EVENT_RE.search(title)
            or core.MATERIAL_EARNINGS_EXCEPTION_RE.search(title)
            or core.ROUTINE_MARKET_EXCEPTION_RE.search(title)
            or (
                state.ANALYSIS_HEADLINE_RE.search(title)
                and state.ANALYSIS_REASONING_RE.search(record_text)
            )
        )
        if (title_changes - prior_changes) or (title_numbers - prior_numbers):
            return True
        for fact in (core.editor_article_facts(record) if core.lossless_fact_policy(issue_date) else record_material_sentences(record)):
            if re.search(r"20\d{2}年.{0,30}(?:設立|創業|移行)", fact):
                continue
            fact_dates = core.explicit_title_event_dates(fact, issue_day)
            if fact_dates and all(
                event_date <= issue_day and (issue_day - event_date).days > 7
                for event_date in fact_dates
            ):
                continue
            if any(
                state.materially_same_fact(fact, prior_fact)
                for prior_fact in prior_facts
            ):
                continue
            fact_numbers = novelty_numbers(fact)
            fact_changes = {
                value.casefold() for value in NOVELTY_CHANGE_RE.findall(fact)
            }
            if (
                record_delta_is_eligible
                and (fact_numbers - prior_numbers or fact_changes - prior_changes)
                and (
                    core.same_material_event(title, fact)
                    or core.same_material_event(record_text, fact)
                )
            ):
                return True
    return False


def event_record_priority(record: dict[str, Any]) -> tuple[int, int, int, int, str]:
    title = core.record_public_title(record)
    role_score = {
        "official_primary": 4,
        "primary_or_official": 4,
        "independent_media_or_data": 3,
        "social_or_video_signal": 2,
    }.get(core.effective_source_role(record), 1)
    return (
        role_score,
        int(core.record_evidence_depth(title, record) == "body"),
        int(bool(core.PUBLICATION_EVENT_RE.search(title))),
        int(bool(re.search(r"\d+(?:\.\d+)?", title))),
        compact_text(title, 180),
    )


def bounded_event_records(
    group: list[dict[str, Any]],
    *,
    max_records: int = MAX_EDITOR_RECORDS_PER_EVENT,
) -> list[dict[str, Any]]:
    """Keep a small, source-diverse evidence set for one material event."""
    ranked = sorted(group, key=event_record_priority, reverse=True)
    selected: list[dict[str, Any]] = []
    seen_routes: set[tuple[str, str, str]] = set()
    for record in ranked:
        route = (
            core.effective_source_role(record),
            str(record.get("channel", "")),
            str(record.get("label", "")),
        )
        if route in seen_routes:
            continue
        selected.append(record)
        seen_routes.add(route)
        if len(selected) >= max_records:
            return selected
    for record in ranked:
        if record in selected:
            continue
        selected.append(record)
        if len(selected) >= max_records:
            break
    return selected


def event_group_priority(
    category: dict[str, Any],
    group: list[dict[str, Any]],
) -> tuple[int, int, int, int, int, int, str]:
    topics = {
        str(topic_id)
        for record in group
        for topic_id in record.get("watch_topic_ids", [])
        if str(topic_id)
    }
    titles = " ".join(core.record_public_title(record) for record in group)
    roles = {core.effective_source_role(record) for record in group}
    configured_topics = {
        str(topic.get("id"))
        for topic in category.get("watch_topics", [])
        if isinstance(topic, dict) and topic.get("id")
    }
    return (
        int(bool({"official_primary", "primary_or_official"} & roles)),
        int(bool(core.PUBLICATION_EVENT_RE.search(titles))),
        int(bool(core.MATERIAL_SIGNAL_RE.search(titles))),
        int(bool(re.search(r"\d+(?:\.\d+)?", titles))),
        sum(
            core.record_evidence_depth(core.record_public_title(record), record)
            == "body"
            for record in group
        ),
        len(topics & configured_topics),
        compact_text(titles, 300),
    )


def bounded_candidate_groups(
    category: dict[str, Any],
    event_groups: list[list[dict[str, Any]]],
    *,
    max_events: int | None = None,
    issue_date: str = "",
) -> list[list[dict[str, Any]]]:
    """Preserve watch-topic breadth and order every qualifying event."""
    ranked = sorted(
        event_groups,
        key=lambda group: event_group_priority(category, group),
        reverse=True,
    )
    selection_limit = len(ranked) if max_events is None else max_events
    selected: list[list[dict[str, Any]]] = []
    for topic in category.get("watch_topics", []):
        if not isinstance(topic, dict) or not topic.get("id"):
            continue
        topic_id = str(topic["id"])
        group = next(
            (
                candidate
                for candidate in ranked
                if candidate not in selected
                and any(
                    topic_id in {
                        str(value) for value in record.get("watch_topic_ids", [])
                    }
                    for record in candidate
                )
            ),
            None,
        )
        if group is not None:
            selected.append(group)
        if len(selected) >= selection_limit:
            break
    for group in ranked:
        if len(selected) >= selection_limit:
            break
        if group not in selected:
            selected.append(group)
    if core.lossless_fact_policy(issue_date):
        return [list(group) for group in selected]
    return [bounded_event_records(group) for group in selected]


def event_action_tags(title: str) -> set[str]:
    patterns = {
        "usage_metering": r"利用枠|利用上限|使用制限|課金|usage limits?|usage caps?|metering|billing",
        "memory_performance": r"メモリ使用|メモリ消費|memory (?:usage|consumption|footprint)",
        "export_policy": r"MATCH\s*(?:Act|法)|輸出規制|export (?:controls?|restrictions?)|servicing curbs",
        "buyback": r"自社株買い|buybacks?|share repurchases?",
    }
    return {key for key, pattern in patterns.items() if re.search(pattern, title, re.I)}


def conflicting_event_actions(left: dict[str, Any], right: dict[str, Any]) -> bool:
    a = event_action_tags(core.record_public_title(left))
    b = event_action_tags(core.record_public_title(right))
    return bool(a and b and not a.intersection(b))


# Strong, explicitly stated actions only. A team, league, edition year or
# calendar number cannot bridge a transfer, roster reference and media release.
# Preserve already sealed event boundaries when older packets are restored.
_EXPLICIT_SPORTS_ACTIONS_FROM = "2026-12-11"
_SPORTS_ACTIONS = {
    "loan_movement": re.compile(r"期限付(?:き)?移籍|\b(?:player )?loan (?:deal|move|extension)\b", re.I),
    "roster_reference": re.compile(r"シーズン.{0,8}契約情報.{0,32}時点|\bseason roster (?:as of|update)\b", re.I),
    "printed_media_release": re.compile(
        r"(?=.*(?:ムック本|フォトブック|\bphoto ?book\b))(?=.*(?:発売|刊行|\brelease(?:d|s)?\b))"
        r"|『[^』]{3,100}』\s*(?:[0-9]{4}年)?[0-9]{1,2}月[0-9]{1,2}日発売(?:決定)?"
        r"|\b(?:announces?|publishes?) (?:a |the )?\w{0,18} ?(?:photo ?book|mook)\b", re.I),
}


def explicit_sports_actions(record: dict[str, Any]) -> set[str]:
    title = unicodedata.normalize("NFKC", core.record_public_title(record))
    return {name for name, pattern in _SPORTS_ACTIONS.items() if pattern.search(title)}


def different_explicit_sports_actions(left: dict[str, Any], right: dict[str, Any]) -> bool:
    a, b = explicit_sports_actions(left), explicit_sports_actions(right)
    # Unknown or genuinely multi-action headlines are not thrown away. A
    # conflict requires both headlines to assert different known actions.
    return bool(a and b and a.isdisjoint(b))


# A location must be the grammatical site of an explicitly new singular
# facility, not another location mentioned in a source (power supply, company
# headquarters, comparisons, or regional context).
_US_STATE_NAMES = (
    "Alabama|Alaska|Arizona|Arkansas|California|Colorado|Connecticut|Delaware|Florida|"
    "Georgia|Hawaii|Idaho|Illinois|Indiana|Iowa|Kansas|Kentucky|Louisiana|Maine|Maryland|"
    "Massachusetts|Michigan|Minnesota|Mississippi|Missouri|Montana|Nebraska|Nevada|"
    "New Hampshire|New Jersey|New Mexico|New York|North Carolina|North Dakota|Ohio|"
    "Oklahoma|Oregon|Pennsylvania|Rhode Island|South Carolina|South Dakota|Tennessee|"
    "Texas|Utah|Vermont|Virginia|Washington|West Virginia|Wisconsin|Wyoming"
)
_US_STATE_RE = re.compile(rf"\b(?:{_US_STATE_NAMES})\b", re.IGNORECASE)
_NEW_DATA_CENTER_SITE_RE = re.compile(
    r"\b(?:first|new) data cent(?:er|re)(?: (?:campus|facility))? (?:in|at) "
    r"(?:(?:[\w'-]+ ){1,5}County, |the state of )?"
    rf"(?P<state>{_US_STATE_NAMES})\b",
    re.IGNORECASE,
)


def official_data_center_project_site(record: dict[str, Any]) -> tuple[str, str] | None:
    """Return a corroborated (official issuer host, US state) or abstain."""
    # Host registration can infer a stronger role for an indirectly sourced
    # record. Only the actual record's declared provenance can authorize a veto.
    official_roles = ("official_primary", "primary_or_official")
    if (
        record.get("source_role") not in official_roles
        or record.get("source_class") != "official"
        or core.effective_source_role(record) not in official_roles
        or core.effective_source_class(record) != "official"
    ):
        return None
    try:
        source_url = urlsplit(str(record.get("url") or ""))
        issuer = source_url.hostname if source_url.scheme == "https" else None
    except ValueError:
        return None
    if not issuer:
        return None
    title = core.record_public_title(record)
    lead = core.reader_facing_text(
        str(record.get("excerpt") or record.get("evidence") or ""), 1200
    )
    states = {
        match.group("state").casefold()
        for match in _NEW_DATA_CENTER_SITE_RE.finditer(f"{title}。 {lead}")
    }
    # If the title doesn't name the one explicitly anchored site, a comparison
    # or a multi-site announcement may be masquerading as the main project.
    if len(states) != 1:
        return None
    site = next(iter(states))
    title_states = {match.group().casefold() for match in _US_STATE_RE.finditer(title)}
    if title_states != {site}:
        return None
    return issuer, site


def distinct_official_project_sites(
    left: set[tuple[str, str]], right: set[tuple[str, str]],
) -> bool:
    return any(
        a_issuer == b_issuer and a_site != b_site
        for a_issuer, a_site in left
        for b_issuer, b_site in right
    )


# Apply prospectively: never rebuild the immutable event boundary of older
# evidence packs with a different stage classification.
_F1_SESSION_BOUNDARY_FROM = "2026-12-09"
_F1_QUALIFYING = re.compile(
    r"予選(?:速報|正式結果|結果|決着|で|に)|ポールポジション|"
    r"\bqualifying\s+(?:result|report|session)|\bpole position\b", re.I
)
_F1_RACE = re.compile(
    r"(?:グランプリ|gp)(?:の)?正式結果|決勝[：:]|決勝(?:正式|結果|後|レポート|で|を制)|レース後|"
    r"\bpost[ -]race\b|\brace[ -]day\s+results?\b|\brace\s+(?:final\s+)?results?\b", re.I
)


_F1_PERSONNEL_BOUNDARY_FROM = "2026-12-10"
_F1_STAFF_ROLE = re.compile(
    r"チーム代表|技術責任者|トラックサイド(?:・)?オフィサー|"
    r"\b(?:team principal|technical director|chief trackside officer)\b", re.I)
_F1_STAFF_EXIT = re.compile(
    r"退任|退団|辞任|更迭|離脱|\b(?:depart(?:ure|s|ed)?|steps? down|leav(?:es|ing)|exit)\b", re.I)
_F1_STAFF_APPOINTMENT = re.compile(
    r"就任|新任|任命|昇格|\b(?:appointed|appoints|named|promoted)\b", re.I)
_F1_EXPLICIT_PERSONNEL_EXIT = re.compile(
    r"\b(?:personnel|staff|leadership)\s+(?:departure|exit)\b", re.I)
_F1_EXPLICIT_PERSONNEL_APPOINTMENT = re.compile(
    r"\b(?:personnel|staff|leadership)\s+appointment\b", re.I)


# A shared GP is context, not event identity. Do not attach a broadcaster's
# job change to a sporting adjudication because circuit and date coincide.
_F1_ADJUDICATION_BOUNDARY_FROM = "2026-12-12"
_F1_MEDIA_ROLE = re.compile(
    r"司会者|実況担当|解説者|プレゼンター|\b(?:presenter|commentator|press conference host|broadcaster)\b", re.I)
_F1_ADJUDICATION = re.compile(
    r"再審査|異議申立|処分.{0,20}(?:審理|見直し)|"
    r"\b(?:right of review|review update|penalty (?:review|appeal|hearing)|"
    r"(?:launch(?:es)? (?:a )?bid|request(?:s|ed)?|petition(?:s|ed)?).{0,55}\bresult changed)\b", re.I)


def f1_subject_family(record: dict[str, Any]) -> str:
    title = core.record_public_title(record)
    if _F1_MEDIA_ROLE.search(title) and (_F1_STAFF_EXIT.search(title) or _F1_STAFF_APPOINTMENT.search(title)):
        return "media_personnel"
    if _F1_ADJUDICATION.search(title):
        return "adjudication"
    return ""


def different_explicit_f1_subjects(left, right) -> bool:
    return {f1_subject_family(left), f1_subject_family(right)} == {"media_personnel", "adjudication"}



def f1_session_stage(record: dict[str, Any], *, separate_personnel: bool = False) -> str:
    """Use explicit headline scope; do not infer a session from keyword overlap."""
    title = core.record_public_title(record)
    quali, race = bool(_F1_QUALIFYING.search(title)), bool(_F1_RACE.search(title))
    scopes = ["qualifying"] if quali else []
    if race:
        scopes.append("race")
    if separate_personnel:
        role = _F1_STAFF_ROLE.search(title)
        if _F1_EXPLICIT_PERSONNEL_EXIT.search(title) or (role and _F1_STAFF_EXIT.search(title)):
            scopes.append("staff_exit")
        if _F1_EXPLICIT_PERSONNEL_APPOINTMENT.search(title) or (role and _F1_STAFF_APPOINTMENT.search(title)):
            scopes.append("staff_appointment")
    return "mixed" if len(scopes) > 1 else scopes[0] if scopes else ""


def semantically_merge_event_groups(
    category: dict[str, Any],
    event_groups: list[list[dict[str, Any]]],
    *, strict_actions: bool = False, separate_f1_sessions: bool = False,
    separate_f1_personnel: bool = False, separate_sports_actions: bool = False,
    separate_f1_subjects: bool = False,
) -> list[list[dict[str, Any]]]:
    """Merge similar events unless corroborated sites or explicit actions oppose."""
    ordered = sorted(
        event_groups,
        key=lambda group: event_group_priority(category, group),
        reverse=True,
    )
    merged: list[list[dict[str, Any]]] = []
    merged_project_sites: list[set[tuple[str, str]]] = []
    merged_f1_stages: list[set[str]] = []
    topic_index: dict[str, set[int]] = {}
    music_milestone_index: dict[tuple[str, float], int] = {}
    for group in ordered:
        race_stages = (
            {stage for record in group
             if (stage := f1_session_stage(record, separate_personnel=separate_f1_personnel))}
            if separate_f1_sessions else set()
        )
        project_sites = {
            site
            for record in group
            if (site := official_data_center_project_site(record)) is not None
        }
        topics = {
            str(topic_id)
            for record in group
            for topic_id in record.get("watch_topic_ids", [])
            if str(topic_id)
        } or {"__unmapped__"}
        milestones = set()
        if category.get("label") == "YOASOBI / 幾田りら":
            for record in group:
                title = core.record_public_title(record)
                song = re.search(r"「([^」]+)」", title)
                count = re.search(r"累積再生数?\s*([0-9][0-9,万億千]*)\s*回\s*(?:を)?突破", title)
                if song and count:
                    milestones.update(
                        (song.group(1).strip(), value)
                        for value in core.numeric_claims(count.group(1))
                    )
        candidate_indexes = sorted(
            {
                index
                for topic in topics
                for index in topic_index.get(topic, set())
            } | {music_milestone_index[key] for key in milestones if key in music_milestone_index}
        )
        matching_index = next(
            (
                index
                for index in candidate_indexes
                if not distinct_official_project_sites(project_sites, merged_project_sites[index])
                and not (race_stages and merged_f1_stages[index] and race_stages.isdisjoint(merged_f1_stages[index]))
                and (not strict_actions or not any(conflicting_event_actions(record, existing)
                        for record in group for existing in merged[index]))
                and (not separate_f1_subjects or not any(
                    different_explicit_f1_subjects(record, existing)
                    for record in group for existing in merged[index]))
                and (not separate_sports_actions or not any(
                    different_explicit_sports_actions(record, existing)
                    for record in group for existing in merged[index]))
                and any(
                    records_describe_same_information(record, existing)
                    for record in group
                    for existing in merged[index]
                )
            ),
            None,
        )
        if matching_index is None:
            matching_index = len(merged)
            merged.append(list(group))
            merged_project_sites.append(set(project_sites))
            merged_f1_stages.append(set(race_stages))
        else:
            merged[matching_index].extend(group)
            merged_project_sites[matching_index].update(project_sites)
            merged_f1_stages[matching_index].update(race_stages)
        for key in milestones:
            music_milestone_index[key] = matching_index
        for topic in topics:
            topic_index.setdefault(topic, set()).add(matching_index)
    return merged


def official_honda_appointment_keys(category, records):
    """Unify the official announcement and clearly matching Japanese reports."""
    if category.get("label") != "Honda":
        return {}
    date_pattern = r"20[0-9]{2}年[0-9]{1,2}月[0-9]{1,2}日"
    name_pattern = r"([一-龥々]{2,4})\s+([一-龥々]{2,4})"
    anchors = {}
    for record in records:
        title = core.record_public_title(record)
        if not core.official_honda_leadership_notice(category, title, record):
            continue
        body = core.reader_facing_text(record.get("excerpt") or "", 1400)
        decision = re.search(
            rf"{name_pattern}(?:\s*[（(][^）)]{{2,25}}[）)])?\s*が\s*[、,]?"
            rf"\s*({date_pattern})付で[^。]{{0,24}}代表執行役\s*社長に就任", body,
        )
        if decision:
            surname, given, effective = decision.groups()
        else:
            table = re.search(
                rf"({date_pattern})付\s*氏名\s*現職\s*新職.{{0,140}}?"
                rf"{name_pattern}\s*取締役\s*執行役\s*取締役\s*代表執行役\s*社長", body,
            )
            if not table:
                continue
            effective, surname, given = table.groups()
        name = (surname + given).replace("竃", "竈")
        anchors.setdefault((name, effective), set()).add(str(record.get("url", "")))
    keys = {}
    for record in records:
        url = str(record.get("url", ""))
        title = core.record_public_title(record)
        body = core.reader_facing_text(record.get("excerpt") or "", 1400)
        headline = re.sub(r"\s+", "", title).replace("竃", "竈")
        matches = [
            key for key, originals in anchors.items()
            if url in originals or (
                key[0] in headline
                and key[1] in body
                and re.search(r"新社長|社長(?:に|へ|就任|昇格|交代)", headline)
                and re.search(r"Honda|ホンダ|本田技研工業", headline, re.I)
                and not re.search(r"候補|観測|噂|誤報|撤回|白紙|否定|訂正|別人", headline)
            )
        ]
        if url and len(matches) == 1:
            keys[url] = "honda-board-appointment:" + ":".join(matches[0])
    return keys


_HONDA_BILINGUAL_APPOINTMENTS_FROM = "2026-12-12"
_HONDA_APPOINTMENT = re.compile(
    r"新社長|次期社長|社長(?:に|へ|就任|昇格|交代|誕生)|"
    r"\b(?:appoints?|names?|taps?|announces?|promotes?).{0,100}\b(?:president|ceo)\b", re.I)
_HONDA_APPOINTMENT_CONFLICT = re.compile(
    r"候補|観測|噂|誤報|撤回|白紙|否定|訂正|別人|"
    r"\b(?:rumo[u]r|shortlist|withdraws?|revokes?|denies|correction|considers?)\b", re.I)
_HONDA_APPOINTMENT_MATERIAL_OTHER = re.compile(
    r"(?:買収|合併|新工場|価格|生産|発売).{0,15}(?:を発表|を決定|を開始)|"
    r"\b(?:announces?|launches?|opens?|cancels?)\b.{0,48}\b(?:plant|factory|merger|acquisition|recall)\b", re.I)


def honda_name_form(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).replace("竃", "竈").casefold()
    text = "".join(chr(ord(ch) - 96) if "ァ" <= ch <= "ヶ" else ch for ch in text)
    return re.sub(r"[\s·・‐-]+", "", text)


def honda_month_day(text, month, day):
    text = unicodedata.normalize("NFKC", text)
    numeric = re.findall(rf"(?<!\d){month}\s*月\s*(\d{{1,2}})\s*日\s*(?:付|に(?:就任|発効)|から)", text)
    numeric += re.findall(rf"(?:effective|from|on|takes? office)\s+{calendar.month_name[month]}\s+(\d{{1,2}})\b", text, re.I)
    return bool(numeric) and set(map(int, numeric)) == {day}


def honda_bilingual_appointment_keys(category, records):
    """Join a verified appointment across language, distinguishing report angle from action."""
    keys = official_honda_appointment_keys(category, records)
    by_url = {str(r.get("url") or ""): r for r in records}
    anchors = {}
    # The publisher's matched JP/EN document identifier is the translation
    # identity. Transliteration is never guessed from arbitrary secondary copy.
    for url, key in list(keys.items()):
        japanese = re.fullmatch(r"https://global\.honda/jp/news/(20\d{2})/(c\d+[A-Za-z])\.html", url)
        if not japanese or not core.official_honda_leadership_notice(
                category, core.record_public_title(by_url[url]), by_url[url]):
            continue
        canonical, effective = key.removeprefix("honda-board-appointment:").split(":")
        month, day = map(int, re.search(r"年(\d+)月(\d+)日", effective).groups())
        body = core.reader_facing_text(by_url[url].get("excerpt") or "", 1400)
        kana = re.search(r"([一-龥々]{2,4})\s+([一-龥々]{2,4})[（(]([ぁ-ゖ ]{4,24})[）)]", body)
        forms = {canonical}
        if kana and honda_name_form(kana[1]+kana[2]) == canonical:
            forms.add(honda_name_form(kana[3]))
        en_url = f"https://global.honda/en/newsroom/news/{japanese[1]}/{japanese[2]}eng.html"
        english = by_url.get(en_url)
        if english and english.get("observed") is True:
            en = core.reader_facing_text(english.get("excerpt") or "", 1700)
            person = re.search(r"\b([A-Z][a-z'-]+ [A-Z][a-z'-]+), currently.{0,150}\bwill become Director, President\b", en)
            if person and honda_month_day(en, month, day):
                forms.add(honda_name_form(person[1]))
                keys[en_url] = key
        slot = anchors.setdefault(key,(set(), month, day, effective, str(by_url[url].get("published_date") or "")))
        slot[0].update(forms)
    for url, record in by_url.items():
        if not url or url in keys:
            continue
        title = core.record_public_title(record)
        if (not _HONDA_APPOINTMENT.search(title)
                or _HONDA_APPOINTMENT_CONFLICT.search(title)
                or _HONDA_APPOINTMENT_MATERIAL_OTHER.search(title)
                or re.search(r"副社長.{0,10}(?:に|を)任命|HRC.{0,16}(?:代表|新体制)", title)
                or not re.search(r"\bHonda\b|ホンダ|本田(?:技研工業|汽車)", title, re.I)):
            continue
        body = core.reader_facing_text(record.get("excerpt") or "", 1500)
        text = unicodedata.normalize("NFKC", title + " " + body)
        named = honda_name_form(title + " " + body[:650])
        matched = []
        for key, (forms, month, day, effective, decided) in anchors.items():
            if not any(form in named for form in forms):
                continue
            try:
                near = abs((date.fromisoformat(str(record.get("published_date"))) - date.fromisoformat(decided)).days) <= 2
            except ValueError:
                near = False
            # A more precise contradictory date never collapses into the
            # same event. Only the original supplies the missing exact day.
            explicit = re.findall(r"(20\d{2})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日\s*(?:付|に就任)", text)
            expected_year = int(effective[:4])
            explicit_short = re.findall(r"(?<!\d)(\d{1,2})\s*月\s*(\d{1,2})\s*日\s*(?:付|に就任)", text)
            explicit_en = [(i, int(d)) for i in range(1,13)
                           for d in re.findall(rf"(?:effective|from)\s+{calendar.month_name[i]}\s+(\d{{1,2}})\b", text, re.I)]
            if (any((int(y),int(m),int(d)) != (expected_year,month,day) for y,m,d in explicit)
                    or any((int(m),int(d)) != (month,day) for m,d in explicit_short + explicit_en)):
                continue
            if (honda_month_day(text, month, day)
                    or (near and re.search(rf"(?:{expected_year}\s*年|来年)\s*{month}\s*月(?:付|に|就任)|"
                                          rf"(?:in|from|effective)\s+{calendar.month_name[month]}\s+{expected_year}", text, re.I))
                    or (near and re.search(r"三部敏宏.{0,220}会長|Toshihiro Mibe.{0,90}chair", text, re.I))):
                matched.append(key)
        if len(matched)==1:
            keys[url] = matched[0]
    return keys


def official_us_cpi_release_keys(category, records):
    """Use the signed year-on-year figure, report month and geography, not a shared topic."""
    if category.get("label") != "北米経済":
        return {}
    from datetime import datetime, timedelta
    anchors = {}
    for r in records:
        url = str(r.get("url", ""))
        if (r.get("official_atom_preformatted_release") is not True
                or r.get("verification_method") != "direct_fetch"
                or not re.fullmatch(r"https://www\.bls\.gov/news\.release/archives/cpi_\d{8}\.htm", url)):
            continue
        body = str(r.get("excerpt") or "")[:1400]
        month_text = re.search(r"CONSUMER PRICE INDEX\s*[-–]\s*([A-Za-z]+) (20\d{2})", body, re.I)
        measure = re.search(r"all items index (increased|decreased) (\d+(?:\.\d+)?) percent before seasonal adjustment", body, re.I)
        if month_text and measure:
            try:
                month = datetime.strptime(month_text.group(1), "%B").month
                release_day = datetime.fromisoformat(r["published_date"]).date()
            except (KeyError, TypeError, ValueError):
                continue
            year = int(month_text.group(2))
            direction = 1 if measure.group(1).lower() == "increased" else -1
            anchors[(year, month, direction, float(measure.group(2)), release_day)] = url
    keys = {}
    for r in records:
        url = str(r.get("url", ""))
        title = core.reader_facing_text(core.record_public_title(r), 220)
        lead = re.sub(r"\s+", "", unicodedata.normalize("NFKC", title))
        event = re.search(r"(?:米国|アメリカ|米)(?:の)?(?:(20\d{2})年)?(\d{1,2})月(?:の)?(?:消費者物価指数|CPI)", lead, re.I)
        amount = re.search(r"(?:前年同月比|前年比)(?:で)?(\d+(?:\.\d+)?)%?(上昇|低下|下落)", lead)
        if not url:
            continue
        matches = []
        for key, orig in anchors.items():
            if url == orig:
                matches.append(key)
                continue
            if not event or not amount or re.search(r"予想|予測|訂正|改定|反応|金価格|株価|ドル円|先物|次回", lead):
                continue
            try:
                reported = datetime.fromisoformat(r["published_date"]).date()
            except (KeyError, TypeError, ValueError):
                continue
            year, month, direction, value, released = key
            if (released <= reported <= released + timedelta(days=1)
                    and (event.group(1) is None or int(event.group(1)) == year)
                    and int(event.group(2)) == month
                    and float(amount.group(1)) == value
                    and (1 if amount.group(2) == "上昇" else -1) == direction):
                matches.append(key)
        if len(matches) == 1:
            year, month, _, _, released = matches[0]
            keys[url] = f"bls-cpi:{year:04d}-{month:02d}:{released.isoformat()}"
    return keys


def combine_filing_groups(groups):
    """Require a common dated filing anchor, not transitive title similarity."""
    def anchors(group):
        keys = set()
        for row in group:
            title = unicodedata.normalize("NFKC", core.record_public_title(row))
            if not re.search(r"\b(?:asks?|seeks?|applies|files?|requests?)\b|申請", title, re.I):
                continue
            if re.search(r"承認した|却下|撤回|変更|延期|更新|修正|拒否|\b(?:approved|denied|amend\w*|renew\w*|delay\w*|withdraw\w*)\b", title, re.I):
                continue
            agencies = re.findall(r"\b(?:FCC|FAA|FDA|SEC|FERC|NRC|EMA)\b|(?:FCC|FAA|FDA|SEC|FERC|NRC|EMA)(?=[にへ])", title)
            names = set(re.findall(r"[A-Z][a-z][A-Za-z0-9-]{3,}", title)) - {
                "Satellite", "Asks", "Approval", "Approve", "Seeks", "Files",
                "Network", "Requests", "Service", "Moon", "Earth", "Satellites", "Project", "Plan"}
            if len(set(agencies)) == 1 and len(names) >= 2:
                keys.add((agencies[0], frozenset(names), frozenset(re.findall(r"\d+",title))))
        return keys
    result, signatures = [], []
    for group in groups:
        keys = anchors(group)
        days = {str(r.get("published_date",""))[:10] for r in group}
        matches = []
        for i,(prior, dates) in enumerate(signatures):
            if not keys or not prior:
                continue
            try:
                if (date.fromisoformat(max(days|dates))-date.fromisoformat(min(days|dates))).days > 1:
                    continue
            except ValueError:
                continue
            shared = {(a, n&m, v|w) for a,n,v in prior for b,m,w in keys
                      if a == b and len(n&m)>=2 and (not v or not w or v==w)
                      and (n<=m or m<=n)}
            if shared:
                matches.append((i,shared))
        if len(matches)==1:
            i, shared = matches[0]
            result[i].extend(group)
            signatures[i] = (shared, signatures[i][1]|days)
        else:
            result.append(list(group))
            signatures.append((keys,days))
    return result


def publication_candidate_groups(
    category: dict[str, Any],
    issue_date: str,
    records: list[dict[str, Any]],
    *,
    previous_updates: list[dict[str, Any]] | None = None,
) -> list[list[dict[str, Any]]]:
    """Deduplicate and suppress unchanged prior events without an item cap."""
    selected = [
        record
        for _, record in core.editor_evidence_records(category, issue_date, records)
    ]
    separate_f1_sessions = (
        category.get("label") == "F1" and issue_date >= _F1_SESSION_BOUNDARY_FROM
    )
    separate_f1_personnel = separate_f1_sessions and issue_date >= _F1_PERSONNEL_BOUNDARY_FROM
    separate_sports_actions = (issue_date >= _EXPLICIT_SPORTS_ACTIONS_FROM
                               and category.get("label") in {"F1", "宇都宮ブレックス"})
    separate_f1_subjects = separate_f1_sessions and issue_date >= _F1_ADJUDICATION_BOUNDARY_FROM
    exact_groups: dict[object, list[dict[str, Any]]] = {}
    appointment_keys = (honda_bilingual_appointment_keys(category, selected)
                        if issue_date >= _HONDA_BILINGUAL_APPOINTMENTS_FROM
                        else official_honda_appointment_keys(category, selected))
    cpi_keys = official_us_cpi_release_keys(category, selected)
    for record in selected:
        url = str(record.get("url", ""))
        verified = appointment_keys.get(url) or cpi_keys.get(url)
        # Keep older frozen editions byte-compatible. New validated decisions
        # have a separate typed identity namespace from title/topic heuristics.
        key: object = verified or core.record_cluster_key(record) or url
        if verified and issue_date >= "2026-12-13":
            try:
                key = verified_adapter_key(verified)
            except ValueError:
                # Never let a malformed adapter value stop other events or
                # gain a verified identity. Keep that record independent.
                key = ("unverified-event-identity", url)

        if separate_f1_sessions:
            key = (key, f1_session_stage(record, separate_personnel=separate_f1_personnel))
            if separate_f1_subjects:
                key = (*key, f1_subject_family(record))
        exact_groups.setdefault(key, []).append(record)
    event_groups = list(exact_groups.values())
    grouped_events = len(event_groups)
    expanded_grouped_events = sum(
        any(core.record_from_expanded_scope(record) for record in group)
        for group in event_groups
    )
    event_groups = [
        group for group in event_groups if core.sources_from_records(group)
    ]
    publishable_source_events = len(event_groups)
    if previous_updates:
        event_groups = [
            group
            for group in event_groups
            if event_group_has_new_information(group, previous_updates, issue_date)
        ]
    novel_events = len(event_groups)
    expanded_novel_events = sum(
        any(core.record_from_expanded_scope(record) for record in group)
        for group in event_groups
    )
    # A market reaction is not an observation in the statistical release.
    # Keep exact CPI clusters out of heuristic merges; only their proven
    # members above can contribute facts to the release.
    verified_keys = set(cpi_keys)
    if issue_date >= _HONDA_BILINGUAL_APPOINTMENTS_FROM:
        verified_keys.update(appointment_keys)
    anchored = [g for g in event_groups if any(str(r.get("url","")) in verified_keys for r in g)]
    independent = [g for g in event_groups if not any(str(r.get("url","")) in verified_keys for r in g)]
    semantically_merged = anchored + semantically_merge_event_groups(
        category, independent, strict_actions=issue_date >= core.EDITOR_SCOPE_POLICY_V2_FROM,
        separate_f1_sessions=separate_f1_sessions,
        separate_f1_personnel=separate_f1_personnel, separate_sports_actions=separate_sports_actions,
        separate_f1_subjects=separate_f1_subjects,
    )
    if issue_date >= "2026-12-31":
        semantically_merged = anchored + combine_filing_groups(semantically_merged[len(anchored):])
    bounded = bounded_candidate_groups(category, semantically_merged, issue_date=issue_date)
    print(
        json.dumps(
            {
                "phase": "deterministic_candidate_filter",
                "category": str(category.get("label", "")),
                "expanded_input_records": sum(
                    core.record_from_expanded_scope(record) for record in records
                ),
                "expanded_evidence_records": sum(
                    core.record_from_expanded_scope(record) for record in selected
                ),
                "expanded_grouped_events": expanded_grouped_events,
                "expanded_novel_events": expanded_novel_events,
                "expanded_model_candidates": sum(
                    any(core.record_from_expanded_scope(record) for record in group)
                    for group in bounded
                ),
                "evidence_records": len(selected),
                "grouped_events": grouped_events,
                "publishable_source_events": publishable_source_events,
                "novel_events": novel_events,
                "semantic_dedup_pool": len(event_groups),
                "model_candidates": len(bounded),
            },
            ensure_ascii=False,
        ),
        flush=True,
    )
    return bounded


def previous_issue_paths(
    state_root: Path, issue_date: str, history_issues: int = NOVELTY_HISTORY_ISSUES,
) -> list[Path]:
    return sorted(
        (path for path in state_root.glob("20??-??-??/issue.json") if path.parent.name < issue_date),
        reverse=True,
    )[:history_issues]


def previous_category_updates(
    state_root: Path,
    issue_date: str,
    category_label: str,
    *,
    history_issues: int = NOVELTY_HISTORY_ISSUES,
) -> list[dict[str, Any]]:
    """Return the latest three prior issues as novelty context, never Evidence."""
    issue_paths = previous_issue_paths(state_root, issue_date, history_issues)
    updates: list[dict[str, Any]] = []
    seen: set[str] = set()
    for issue_path in issue_paths:
        try:
            issue = json.loads(issue_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        cards = issue.get("cards")
        if not isinstance(cards, list):
            continue
        for card in cards:
            if (
                not isinstance(card, dict)
                or str(card.get("category", "")) != category_label
            ):
                continue
            title = compact_text(card.get("title", ""), 180)
            summary = compact_text(card.get("summary", ""), 700)
            signature = state.copy_signature(f"{title} {summary}")
            if not title or signature in seen:
                continue
            update = {"date": issue.get("issue_date"), "title": title, "summary": summary}
            source_date = card.get("source_published_date")
            detail = card.get("detail")
            sources = detail.get("sources") if isinstance(detail, dict) else None
            # Only use the source/date pair that the card actually associates
            # with a single source. Never assign a card date to every citation.
            if (issue_date >= SOURCE_HISTORY_START and isinstance(source_date, str)
                and re.fullmatch(r"\d{4}-\d{2}-\d{2}", source_date)
                and isinstance(sources, list) and len(sources) == 1
                and isinstance(sources[0], dict)):
                url = str(sources[0].get("url") or "")
                try:
                    parsed = urlsplit(url)
                    if parsed.scheme in ("http", "https") and parsed.hostname and (parsed.path not in ("", "/") or parsed.query):
                        update["_source_anchors"] = [(url, source_date)]
                except ValueError:
                    pass
            updates.append(update)
            seen.add(signature)
    return updates


def model_payload_bytes(
    category: dict[str, Any],
    issue_date: str,
    records: list[dict[str, Any]],
) -> int:
    return len(
        json.dumps(
            core.category_prompt(category, issue_date, records),
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
    )


def representative_event_records(
    category: dict[str, Any],
    issue_date: str,
    records: list[dict[str, Any]],
    *,
    max_payload_bytes: int = 20_000,
    selection_limit: int = 12,
) -> list[dict[str, Any]]:
    """Deduplicate source copies, not source count or distinct facts."""
    if core.lossless_fact_policy(issue_date):
        # Keep source order/identity stable and preserve all distinct evidence.
        selected = []
        for record in records:
            if any(core.exact_fact_subset(record, old, issue_date) for old in selected):
                continue
            selected.append(record)
        return selected
    if len(records) == 1:
        if model_payload_bytes(category, issue_date, records) <= 30_000:
            return list(records)
        raise ValueError("one complete Evidence record exceeds the event request limit")
    if (
        model_payload_bytes(category, issue_date, records) <= max_payload_bytes
    ):
        return list(records)

    def record_fact_keys(record: dict[str, Any]) -> set[str]:
        return {
            state.copy_signature(fact)
            for fact in record_material_sentences(record)
            if state.copy_signature(fact)
        }

    def rank(
        indexed: tuple[int, dict[str, Any]],
        seen_fact_keys: set[str],
    ) -> tuple[int, int, int, int, int]:
        index, record = indexed
        title = core.record_public_title(record)
        body = str(record.get("excerpt") or record.get("evidence") or "")
        japanese = len(re.findall(r"[\u3040-\u30ff\u3400-\u9fff]", f"{title} {body}"))
        authority = core.SOURCE_AUTHORITY_RANK.get(
            core.effective_source_class(record), 0
        )
        novel_facts = len(record_fact_keys(record) - seen_fact_keys)
        return (
            novel_facts,
            authority,
            int(japanese >= 12),
            min(len(body), 8000),
            -index,
        )

    selected: list[dict[str, Any]] = []
    remaining = list(enumerate(records))
    seen_fact_keys: set[str] = set()
    while remaining and len(selected) < selection_limit:
        indexed = max(
            remaining,
            key=lambda value: rank(value, seen_fact_keys),
        )
        remaining.remove(indexed)
        _, record = indexed
        proposed = [*selected, record]
        if model_payload_bytes(category, issue_date, proposed) <= max_payload_bytes:
            selected = proposed
            seen_fact_keys.update(record_fact_keys(record))
    if not selected:
        raise ValueError("no complete representative source fits the event request limit")
    return selected


def publication_record_chunks(
    category: dict[str, Any],
    issue_date: str,
    records: list[dict[str, Any]],
    *,
    event_groups: list[list[dict[str, Any]]] | None = None,
    previous_updates: list[dict[str, Any]] | None = None,
    max_records: int = 10,
    max_payload_bytes: int = 25_000,
) -> list[list[dict[str, Any]]]:
    """Pack complete events without splitting one event across requests."""
    raw_groups = (
        event_groups
        if event_groups is not None
        else publication_candidate_groups(category, issue_date, records)
    )
    groups: list[list[dict[str, Any]]] = []
    for index, group in enumerate(raw_groups, start=1):
        titles = [core.record_public_title(record) for record in group]
        matching_previous = [
            {
                "date": update.get("date"),
                "title": compact_text(update.get("title", ""), 180),
                "summary": compact_text(update.get("summary", ""), 700),
            }
            for update in matching_previous_updates(
                titles, previous_updates or [],
                records=group if issue_date >= SOURCE_HISTORY_START else None,
            )
        ]
        if category.get("label") == "Honda" and issue_date >= _HONDA_BILINGUAL_APPOINTMENTS_FROM:
            attached = {(r["date"], r["title"]) for r in matching_previous}
            for key in set(official_honda_appointment_keys(category, group).values()):
                person, effective = key.removeprefix("honda-board-appointment:").split(":")
                for update in previous_updates or []:
                    title = compact_text(update.get("title") or "", 180)
                    summary = compact_text(update.get("summary") or "", 700)
                    day = update.get("date")
                    if (person in honda_name_form(title) and "社長" in title
                            and effective in unicodedata.normalize("NFKC", title + summary)
                            and (day, title) not in attached):
                        matching_previous.append({"date":day, "title":title, "summary":summary})
                        attached.add((day,title))
        decorated_group = [
            {
                **record,
                "_editor_event_id": f"g{index:03d}",
                "_editor_previous_updates": matching_previous,
            }
            for record in group
        ]
        groups.append(
            representative_event_records(
                category,
                issue_date,
                decorated_group,
            )
        )
    chunks: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    for group in groups:
        group_payload_size = model_payload_bytes(category, issue_date, group)
        if current:
            combined = [*current, *group]
            combined_size = model_payload_bytes(category, issue_date, combined)
            if len(combined) <= max_records and combined_size <= max_payload_bytes:
                current = combined
                continue
            chunks.append(current)
            current = []
        if group_payload_size <= max_payload_bytes:
            current = list(group)
            if len(current) >= max_records:
                chunks.append(current)
                current = []
            continue
        if core.lossless_fact_policy(issue_date):
            # An unusually rich event is one independent request. No truncation.
            chunks.append(list(group))
            continue
        raise ValueError("representative event payload still exceeds the chunk limit")
    if current:
        chunks.append(current)
    return [chunk for chunk in chunks if chunk]


def fit_model_payload(
    payload: dict[str, Any],
    *,
    max_bytes: int = 26_000,
    issue_date: str = "",
) -> dict[str, Any]:
    size = len(
        json.dumps(
            payload,
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
    )
    if size > max_bytes and not core.lossless_fact_policy(issue_date):
        raise ValueError(
            f"model payload exceeds the lossless request limit: {size} > {max_bytes}"
        )
    return payload


def read_evidence(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        fail(f"missing research bundle: {path}")
    except json.JSONDecodeError as exc:
        fail(f"invalid research bundle JSON: {exc}")
    if not isinstance(value, dict):
        fail("research bundle must be an object")
    return value


def write_json_atomic(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def category_config() -> dict[str, dict[str, Any]]:
    contract = state.read_json(state.CONFIG_PATH)
    return {
        str(category["label"]): category
        for category in contract.get("categories", [])
        if isinstance(category, dict)
    }


def item_card(
    category: str,
    section_id: str,
    item: dict[str, Any],
    issue_date: str,
) -> dict[str, Any]:
    card_title, card_summary = public_item_copy(item)
    facts = [
        fact
        for fact in state.normalize_material_facts(
            card_title,
            item["confirmed_facts"],
        )
        if state.fact_adds_information(card_title, fact)
    ]
    if not facts:
        raise UnpublishableItem(
            f"item lacks a confirmed fact beyond its public title: {card_title}"
        )
    slug = str(item["slug"])
    slug_stem = slug[:-5] if slug.endswith(".html") else slug
    if not slug_stem.endswith(f"-{issue_date}"):
        slug_stem = f"{slug_stem}-{issue_date}"
    slug = f"{slug_stem}.html"
    analysis = item.get("analysis") if isinstance(item.get("analysis"), dict) else None
    summary_basis: dict[str, Any] = {
        "confirmed_facts": facts,
        "fact_sources": item["fact_sources"],
        "source_dates": sorted(
            {
                str(source.get("published_date"))
                for source in item["sources"]
                if source.get("published_date")
            }
        ),
    }
    if analysis:
        summary_basis.update(
            {
                "why_it_matters": str(analysis["inference"]),
                "limits_or_unknowns": (
                    f"反証: {analysis['counterargument']} "
                    f"残る不確実性: {analysis['remaining_uncertainty']}"
                ),
                "analysis_basis": {
                    "confidence": str(analysis["confidence"]),
                    "source_urls": list(analysis["source_urls"]),
                },
            }
        )
    return {
        "watch_topic_id": str(item["watch_topic_id"]),
        "title": card_title,
        "summary": card_summary,
        "section_id": section_id,
        "category": category,
        "source_published_date": str(item["source_published_date"]),
        "topic_value_class": topic_value_class(item["topic_value_class"]),
        "priority_class": str(item["priority_class"]),
        "change_class": str(item["change_class"]),
        "detail": {
            "slug": slug,
            "sources": [
                {
                    "label": str(source["label"]),
                    "url": str(source["url"]),
                }
                for source in item["sources"]
            ],
            "summary": card_summary,
            "summary_basis": summary_basis,
        },
    }


def synchronize_card_source_links(card: dict[str, Any]) -> dict[str, Any]:
    """Expose every validated fact-source URL in the card's clickable sources."""
    detail = card.get("detail")
    if not isinstance(detail, dict):
        return card
    sources = detail.get("sources")
    basis = detail.get("summary_basis")
    if not isinstance(sources, list) or not isinstance(basis, dict):
        return card
    facts = [
        str(value)
        for value in basis.get("confirmed_facts", [])
        if isinstance(value, str) and value.strip()
    ]
    mappings = [
        mapping
        for mapping in basis.get("fact_sources", [])
        if isinstance(mapping, dict)
    ]
    aligned_mappings: list[dict[str, Any]] = []
    for fact in facts:
        urls = list(
            dict.fromkeys(
                str(url)
                for mapping in mappings
                if state.materially_same_fact(fact, str(mapping.get("fact", "")))
                for url in mapping.get("source_urls", [])
                if isinstance(url, str) and url
            )
        )
        if urls:
            aligned_mappings.append({"fact": fact, "source_urls": urls})
    if len(aligned_mappings) == len(facts):
        basis["fact_sources"] = aligned_mappings
    by_url = {
        str(source.get("url")): source
        for source in sources
        if isinstance(source, dict) and source.get("url")
    }
    for mapping in basis.get("fact_sources", []):
        if not isinstance(mapping, dict):
            continue
        for value in mapping.get("source_urls", []):
            url = str(value)
            if not url.startswith(("http://", "https://")):
                continue
            by_url.setdefault(
                url,
                {
                    "label": core.reader_facing_source_label("", url),
                    "url": url,
                },
            )
    detail["sources"] = list(by_url.values())
    source_dates = [
        str(value)
        for value in basis.get("source_dates", [])
        if str(value).strip()
    ]
    card_source_date = str(card.get("source_published_date", "")).strip()
    basis["source_dates"] = list(
        dict.fromkeys(
            [*source_dates, *([card_source_date] if card_source_date else [])]
        )
    )
    return card


def cards_describe_same_information(
    left: dict[str, Any],
    right: dict[str, Any],
) -> bool:
    if core.same_material_event(left.get("title"), right.get("title")):
        return True
    left_title = str(left.get("title", ""))
    right_title = str(right.get("title", ""))
    overlap = state.text_overlap(left_title, right_title)
    if preview_result_pair(left, right) or shared_version_tokens(
        left_title, right_title
    ):
        return True
    shared_numbers = novelty_numbers(left_title) & novelty_numbers(right_title)
    if overlap >= 4 and shared_numbers:
        return True
    if overlap < 2:
        return False
    left_facts = (
        left.get("detail", {}).get("summary_basis", {}).get("confirmed_facts", [])
    )
    right_facts = (
        right.get("detail", {}).get("summary_basis", {}).get("confirmed_facts", [])
    )
    if not left_facts or not right_facts:
        return False
    matching = sum(
        any(state.materially_same_fact(str(fact), str(other)) for other in right_facts)
        for fact in left_facts
    )
    return matching >= min(len(left_facts), len(right_facts))


PREVIEW_CARD_RE = re.compile(
    r"(発表を控え|発表予定|予定され|予想|見通し|プレビュー|"
    r"ahead\s+of|preview|expected)",
    re.I,
)
REALIZED_CARD_RE = re.compile(
    r"(結果|発表|公表|決定|判明|達成|低下|上昇|減少|増加|"
    r"reported|released|fell|rose|declined|increased)",
    re.I,
)
EVENT_SUBJECT_RE = re.compile(
    r"(CPI|GDP|雇用統計|失業率|決算|会談|投票|試合|グランプリ)",
    re.I,
)


def shared_version_tokens(left: str, right: str) -> bool:
    def tokens(value: str) -> set[str]:
        return {
            match.casefold()
            for match in re.findall(
                r"(?:chatgpt|gpt|version|ver\.?|v)\s*[- ]?"
                r"(\d+(?:\.\d+){1,3})(?!\d)",
                value,
                flags=re.I,
            )
        }

    return bool(tokens(left) & tokens(right))


def preview_result_pair(left: dict[str, Any], right: dict[str, Any]) -> bool:
    left_title = str(left.get("title", ""))
    right_title = str(right.get("title", ""))
    left_preview = bool(PREVIEW_CARD_RE.search(left_title))
    right_preview = bool(PREVIEW_CARD_RE.search(right_title))
    if left_preview == right_preview:
        return False
    realized_title = right_title if left_preview else left_title
    if not REALIZED_CARD_RE.search(realized_title):
        return False
    left_subjects = {
        value.casefold() for value in EVENT_SUBJECT_RE.findall(left_title)
    }
    right_subjects = {
        value.casefold() for value in EVENT_SUBJECT_RE.findall(right_title)
    }
    return bool(
        left_subjects & right_subjects
        and state.text_overlap(left_title, right_title) >= 2
    )


def card_focus_score(card: dict[str, Any]) -> int:
    title = str(card.get("title", ""))
    category = str(card.get("category", ""))
    position = title.casefold().find(category.casefold()) if category else -1
    if position == 0:
        identity_score = 4
    elif 0 < position <= 15:
        identity_score = 1
    elif position > 15:
        identity_score = -2
    else:
        identity_score = 0
    facts = card.get("detail", {}).get("summary_basis", {}).get(
        "confirmed_facts", []
    )
    return identity_score + min(5, len(facts) if isinstance(facts, list) else 0)


def merge_repeated_cards(cards: list[dict[str, Any]]) -> list[dict[str, Any]]:
    merged: list[dict[str, Any]] = []
    priority_rank = {"top": 0, "priority": 1, "standard": 2}
    for card in cards:
        card = synchronize_card_source_links(card)
        existing = next(
            (
                candidate
                for candidate in merged
                if candidate.get("category") == card.get("category")
                and cards_describe_same_information(candidate, card)
            ),
            None,
        )
        if existing is None:
            merged.append(card)
            continue

        if preview_result_pair(existing, card):
            if PREVIEW_CARD_RE.search(str(existing.get("title", ""))):
                merged[merged.index(existing)] = card
            continue
        existing_focus = card_focus_score(existing)
        incoming_focus = card_focus_score(card)
        if abs(existing_focus - incoming_focus) >= 2:
            if incoming_focus > existing_focus:
                merged[merged.index(existing)] = card
            continue

        existing_basis = existing["detail"]["summary_basis"]
        incoming_basis = card["detail"]["summary_basis"]
        raw_facts = [
            *existing_basis.get("confirmed_facts", []),
            *incoming_basis.get("confirmed_facts", []),
        ]
        facts = [
            fact
            for fact in state.normalize_material_facts(
                str(existing["title"]), raw_facts, limit=max(1, len(raw_facts))
            )
            if state.fact_adds_information(str(existing["title"]), fact)
        ]
        mappings = [
            mapping
            for mapping in [
                *existing_basis.get("fact_sources", []),
                *incoming_basis.get("fact_sources", []),
            ]
            if isinstance(mapping, dict)
        ]
        fact_sources = []
        for fact in facts:
            urls = list(
                dict.fromkeys(
                    str(url)
                    for mapping in mappings
                    if state.materially_same_fact(fact, str(mapping.get("fact", "")))
                    for url in mapping.get("source_urls", [])
                    if isinstance(url, str) and url
                )
            )
            if urls:
                fact_sources.append({"fact": fact, "source_urls": urls})
        if len(fact_sources) != len(facts):
            merged.append(card)
            continue

        existing["summary"] = " ".join(facts)
        existing["detail"]["summary"] = existing["summary"]
        existing_basis["confirmed_facts"] = facts
        existing_basis["fact_sources"] = fact_sources
        existing_basis["source_dates"] = sorted(
            set(existing_basis.get("source_dates", []))
            | set(incoming_basis.get("source_dates", []))
        )
        existing["detail"]["sources"] = list(
            {
                str(source.get("url")): source
                for source in [
                    *existing["detail"].get("sources", []),
                    *card["detail"].get("sources", []),
                ]
                if isinstance(source, dict) and source.get("url")
            }.values()
        )
        existing["source_published_date"] = max(
            str(existing.get("source_published_date", "")),
            str(card.get("source_published_date", "")),
        )
        if priority_rank.get(str(card.get("priority_class")), 2) < priority_rank.get(
            str(existing.get("priority_class")), 2
        ):
            existing["priority_class"] = card["priority_class"]
        if existing.get("change_class") != card.get("change_class"):
            existing["change_class"] = "material_update"
    return merged


def postprocess_existing_issue(
    issue_date: str,
    state_root: Path,
) -> dict[str, Any]:
    """Reapply deterministic public-copy rules without entering a model path."""
    issue_path = state_root / issue_date / "issue.json"
    evidence_path = state_root / issue_date / "evidence.json"
    try:
        evidence = read_evidence(evidence_path)
        evidence_store.validate_bundle(evidence, issue_date)
        issue = json.loads(issue_path.read_text(encoding="utf-8"))
        state.validate_issue_state(issue, issue_path, evidence)
    except evidence_store.EvidenceContractError as exc:
        fail(f"cannot postprocess an invalid Evidence checkpoint: {exc}")
    except (FileNotFoundError, json.JSONDecodeError) as exc:
        fail(f"cannot postprocess an invalid issue checkpoint: {exc}")

    cards = issue.get("cards")
    if not isinstance(cards, list) or not all(
        isinstance(card, dict) for card in cards
    ):
        fail("cannot postprocess an issue without validated cards")
    before = len(cards)
    ordered_categories = list(category_config())
    rebuilt = [
        card
        for category in ordered_categories
        for card in merge_repeated_cards(
            [
                candidate
                for candidate in cards
                if candidate.get("category") == category
            ]
        )
    ]
    unexpected = [
        card for card in cards if card.get("category") not in ordered_categories
    ]
    if unexpected:
        fail("cannot postprocess cards outside the configured category contract")
    issue["cards"] = rebuilt
    state.validate_issue_state(issue, issue_path, evidence)
    write_json_atomic(issue_path, issue)
    return {
        "issue_date": issue_date,
        "cards_before": before,
        "cards_after": len(rebuilt),
        "model_requests": 0,
    }


def checkpoint_cards(checkpoint: dict[str, Any]) -> list[dict[str, Any]]:
    """Return each previously validated card once, independent of old chunking."""
    chunks = checkpoint.get("chunks", {})
    if not isinstance(chunks, dict):
        return []
    unique: dict[str, dict[str, Any]] = {}
    for cards in chunks.values():
        if not isinstance(cards, list):
            continue
        for card in cards:
            if not isinstance(card, dict):
                continue
            fingerprint = hashlib.sha256(
                json.dumps(
                    card,
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                ).encode("utf-8")
            ).hexdigest()
            unique.setdefault(fingerprint, card)
    return list(unique.values())


def event_checkpoint_key(
    category_label: str,
    event_records: list[dict[str, Any]],
) -> str:
    """Bind one decision to its complete Evidence and novelty context."""
    payload = {
        "category": category_label,
        "records": [
            {
                key: value
                for key, value in record.items()
                if key != "_editor_event_id"
            }
            for record in event_records
        ],
    }
    return hashlib.sha256(
        json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()


def reusable_event_decision(
    decisions: dict[str, Any],
    category_label: str,
    event_records: list[dict[str, Any]],
) -> list[dict[str, Any]] | None:
    """Return a validated publish or exclusion decision for this exact event."""
    value = decisions.get(event_checkpoint_key(category_label, event_records))
    if not isinstance(value, list) or not all(isinstance(card, dict) for card in value):
        return None
    event_urls = {
        str(record.get("url"))
        for record in event_records
        if record.get("url")
    }
    for card in value:
        if str(card.get("category", "")) != category_label:
            return None
        detail = card.get("detail")
        if not isinstance(detail, dict):
            return None
        sources = detail.get("sources", [])
        if not isinstance(sources, list):
            return None
        source_urls = {
            str(source.get("url"))
            for source in sources
            if isinstance(source, dict) and source.get("url")
        }
        if not source_urls or not source_urls <= event_urls:
            return None
    return copy.deepcopy(value)


def event_decisions_from_result(value: Any) -> dict[str, list[dict[str, Any]]]:
    """Expose only validated per-event decisions from an Editor result."""
    if not isinstance(value, tuple) or len(value) < 5 or not isinstance(value[4], dict):
        return {}
    return {
        str(event_id): cards
        for event_id, cards in value[4].items()
        if isinstance(cards, list)
        and all(isinstance(card, dict) for card in cards)
    }


def unresolved_event_records(
    records: list[dict[str, Any]],
    event_decisions: dict[str, list[dict[str, Any]]],
) -> list[dict[str, Any]]:
    """Return only events that have not passed deterministic validation."""
    resolved = set(event_decisions)
    return [
        record
        for record in records
        if str(record.get("_editor_event_id", "")) not in resolved
    ]


def result_has_partial_event_progress(
    records: list[dict[str, Any]],
    value: Any,
) -> bool:
    """Stop a large retry once at least one event is durably resolved."""
    event_ids = {
        str(record.get("_editor_event_id", ""))
        for record in records
        if record.get("_editor_event_id")
    }
    decisions = event_decisions_from_result(value)
    resolved = event_ids & set(decisions)
    return bool(resolved) and bool(event_ids - resolved)


def reusable_cards_for_event(
    cards: list[dict[str, Any]],
    category_label: str,
    event_records: list[dict[str, Any]],
) -> list[dict[str, Any]] | None:
    """Reuse validated output only when every cited source belongs to this event."""
    event_urls = {
        str(record.get("url"))
        for record in event_records
        if record.get("url")
    }
    matched: list[dict[str, Any]] = []
    for card in cards:
        if str(card.get("category", "")) != category_label:
            continue
        detail = card.get("detail")
        if not isinstance(detail, dict):
            continue
        sources = detail.get("sources", [])
        if not isinstance(sources, list):
            continue
        source_urls = {
            str(source.get("url"))
            for source in sources
            if isinstance(source, dict) and source.get("url")
        }
        if source_urls and source_urls == event_urls:
            matched.append(copy.deepcopy(card))
    return merge_repeated_cards(matched) if matched else None


def edit_evidence(
    issue_date: str,
    evidence_path: Path,
    state_root: Path,
    token: str,
) -> dict[str, Any]:
    """Reject the retired hosted-model path at its old public boundary."""
    del issue_date, evidence_path, state_root, token
    fail(
        "direct hosted-model editing is retired; use "
        "night_signal_plus_editor.py --prepare/--apply-review"
    )

def self_test() -> None:
    core.self_test()
    if not core.record_from_expanded_scope({"official_scope": "canada"}):
        fail("expanded official source was not identified for efficiency metrics")
    if not core.record_from_expanded_scope(
        {"discovery_query_ids": ["horizon:local-language:fr-CA:identity-1"]}
    ):
        fail("local-language discovery was not identified for efficiency metrics")
    if core.record_from_expanded_scope({"discovery_query_ids": ["topic:test:ja-JP"]}):
        fail("baseline discovery was misclassified as expanded coverage")
    if sanitize_editor_title(
        "OpenAIの政府株式提供提案とAI業界の最新動向"
    ) != "OpenAIの政府株式提供提案":
        fail("Editor did not remove a trailing vague title phrase")
    if sanitize_editor_title(
        "8歳の候補者が選出された。 今後の活躍に期待。 夢は続く。"
    ) != "8歳の候補者が選出された":
        fail("Editor did not remove sentence padding from a model title")
    with tempfile.TemporaryDirectory() as temporary_directory:
        sample_evidence = Path(temporary_directory) / "evidence.json"
        sample_evidence.write_bytes(b"canonical evidence")
        expected_hash = hashlib.sha256(b"canonical evidence").hexdigest()
        if evidence_store.bundle_sha256(sample_evidence) != expected_hash:
            fail("Evidence checkpoint hash is not reproducible")
    sanitized = sanitize_model_result(
        {
            "items": [
                {
                    "topic_value_class": "business_or_operational_shift",
                    "summary_points": [
                        {
                            "text": "投資額は500億円。",
                            "evidence_ids": ["e001"],
                            "support_quotes": [
                                {"evidence_id": "e001", "quote": "投資額は500億円。"}
                            ],
                        },
                        {
                            "text": "投資額は500億円。",
                            "evidence_ids": ["e002"],
                            "support_quotes": [
                                {"evidence_id": "e002", "quote": "投資額は500億円。"}
                            ],
                        },
                    ]
                }
            ],
            "excluded_events": [],
        }
    )
    if sanitized["items"][0]["topic_value_class"] != "operational_status_change":
        fail("Editor did not normalize a supported topic-value alias")
    for alias, expected in {
        "policy_or_regulatory_shift": "decision_or_policy",
        "market_or_financial_shift": "market_or_financial_impact",
        "business_or_operational_shift": "operational_status_change",
    }.items():
        if topic_value_class(alias) != expected:
            fail(f"Editor did not normalize topic-value alias: {alias}")
    sanitized_points = sanitized["items"][0]["summary_points"]
    if len(sanitized_points) != 1 or sanitized_points[0]["evidence_ids"] != [
        "e001",
        "e002",
    ]:
        fail("Editor did not merge repeated model points and their evidence ids")
    bounded_payload = {
        "category": "Test",
        "allowed_watch_topic_ids": [],
        "events": [
            {
                "id": "g001",
                "previous_updates": [],
                "evidence": [
                    {
                        "id": f"e{index:03d}",
                        "title": f"題名{index}",
                        "body": "詳しい本文。" * 400,
                    }
                    for index in range(1, 4)
                ],
            }
        ],
    }
    fitted_payload = fit_model_payload(bounded_payload)
    fitted_bytes = len(
        json.dumps(
            fitted_payload,
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
    )
    if fitted_bytes > 32_000 or {
        item["id"] for item in fitted_payload["events"][0]["evidence"]
    } != {"e001", "e002", "e003"}:
        fail("Editor payload fitting dropped evidence or exceeded the request bound")
    if fitted_payload != bounded_payload:
        fail("Editor payload fitting altered source bodies")
    too_large = {
        **bounded_payload,
        "events": [
            {
                **bounded_payload["events"][0],
                "evidence": [
                    {
                        "id": f"e{index:03d}",
                        "title": f"題名{index}",
                        "body": "詳しい本文。" * 2000,
                    }
                    for index in range(1, 4)
                ],
            }
        ],
    }
    try:
        fit_model_payload(too_large)
    except ValueError:
        pass
    else:
        fail("Editor accepted a payload only by silently shortening its source body")
    if quality_model_required(
        {"events": [{"evidence": [{"title": "企業が新製品を発売", "body": "企業は新製品を7月に発売した。"}]}]}
    ):
        fail("Editor routed a routine factual extraction to the quality model")
    if not quality_model_required(
        {"events": [{"evidence": [{"title": "【分析】市場構造を検証", "body": "複数の数値から市場構造を分析した。"}]}]}
    ):
        fail("Editor did not route analysis work to the quality model")
    if quality_model_required(
        {"events": [{"evidence": [{"title": "Product update", "body": "The company released a major product update with new enterprise controls."}]}]}
    ):
        fail("Editor routed a short factual translation to the quality model")
    if quality_model_required(
        {"events": [{"evidence": [{"title": "詳細発表", "body": "具体的な変更内容。" * 100}]}]}
    ):
        fail("Editor routed length alone to the quality model")
    if validation_attempt_limit(False) != 2 or validation_attempt_limit(True) != 1:
        fail("Editor did not preserve one correction for the first responding model")
    if not quality_model_required(
        {
            "events": [
                {
                    "evidence": [
                        {
                            "title": "統計表を公表",
                            "body": "| 指標 | 前月 | 今月 |\n| --- | --- | --- |\n| 生産 | 10 | 12 |",
                        }
                    ]
                }
            ]
        }
    ):
        fail("Editor did not route a table-dependent summary to the quality model")
    review_category = {
        "label": "OpenAI",
        "watch_topics": [
            {"id": "product_release", "terms": ["OpenAI", "release"]},
            {"id": "ipo_financing", "terms": ["OpenAI", "IPO"]},
        ],
    }
    review_records = [
        {
            "label": "OpenAI",
            "url": "https://openai.com/release",
            "source_role": "official_primary",
            "channel": "web",
            "source_class": "discovered_media",
            "observed": True,
            "published_date": "2099-01-02",
            "title": "OpenAIが新モデルを公開",
            "excerpt": "OpenAIは新モデルを公開し、企業向け制御を追加した。",
            "watch_topic_ids": ["product_release"],
        },
        {
            "label": "Market Data",
            "url": "https://example.com/static-quote",
            "source_role": "independent_media_or_data",
            "channel": "web",
            "source_class": "discovered_media",
            "observed": True,
            "published_date": "2099-01-02",
            "title": "OpenAI IPOの価格情報",
            "excerpt": "OpenAI IPOの価格情報を表示する静的ページ。",
            "watch_topic_ids": ["ipo_financing"],
        },
    ]
    if novelty_numbers("2099年1月2日更新、利用上限は2倍") != {"2"}:
        fail("Editor novelty comparison treated a date stamp as new information")
    if novelty_numbers("GPT-5.6を3モデルで展開") != {"5.6"}:
        fail("Editor novelty comparison treated a model-count recap as a delta")
    if summary_output_budget(1) != 1_600 or summary_output_budget(6) != 4_000:
        fail("Editor summary output budget is outside its bounded range")
    previous_openai_update = [
        {
            "date": "2099-01-01",
            "title": "OpenAIが新モデルを公開",
            "summary": "OpenAIは新モデルを公開し、企業向け制御を追加した。",
        }
    ]
    if publication_candidate_groups(
        review_category,
        "2099-01-02",
        [review_records[0]],
        previous_updates=previous_openai_update,
    ):
        fail("Editor sent an unchanged prior update back to the model")
    novel_limit_update = {
        **review_records[0],
        "url": "https://openai.com/release-limit-update",
        "title": "OpenAIが新モデルを更新、利用上限を2倍に拡大",
        "excerpt": "OpenAIは新モデルの利用上限を2倍に拡大した。",
    }
    if not publication_candidate_groups(
        review_category,
        "2099-01-02",
        [novel_limit_update],
        previous_updates=previous_openai_update,
    ):
        fail("Editor removed a prior event that contained a new material number")
    previous_model_release = [
        {
            "date": "2099-01-01",
            "title": "OpenAIがGPT-5.6 Solを公開",
            "summary": "OpenAIはGPT-5.6 Solを公開した。",
        }
    ]
    late_secondary_model_recap = {
        **review_records[0],
        "label": "Unregistered AI blog",
        "url": "https://unregistered.example/gpt-5-6-overview",
        "publisher_url": "https://unregistered.example",
        "title": "GPT-5.6正式発表、Sol・Terra・Lunaの3モデルを投入",
        "excerpt": (
            "OpenAIはGPT-5.6をSol、Terra、Lunaの3モデルで投入した。"
            "Terraは従来モデル並みの性能と半分のコストをうたう。"
        ),
    }
    if publication_candidate_groups(
        review_category,
        "2099-01-02",
        [late_secondary_model_recap],
        previous_updates=previous_model_release,
    ):
        fail("Editor treated an untrusted retelling of a known model release as new")
    dated_model_update = {
        **late_secondary_model_recap,
        "url": "https://unregistered.example/gpt-5-6-current-update",
        "title": "OpenAIがGPT-5.6の利用上限を2倍に更新",
        "excerpt": "OpenAIは2099年1月2日、GPT-5.6の利用上限を2倍に更新した。",
    }
    if not publication_candidate_groups(
        review_category,
        "2099-01-02",
        [dated_model_update],
        previous_updates=previous_model_release,
    ):
        fail("Editor removed a dated current update from an unregistered source")
    if records_describe_same_information(
        {
            **review_records[0],
            "title": "OpenAIがGPT-5.6搭載のChatGPT WorkとCodex統合アプリを発表",
            "excerpt": "ChatGPT WorkとCodex統合デスクトップアプリを公開した。",
        },
        {
            **review_records[0],
            "title": "GPT-5.6正式発表、OpenAIとAnthropicのモデル競争が激化",
            "excerpt": "Sol、Terra、Lunaの3モデル構成と価格を発表した。",
        },
    ):
        fail("Editor merged distinct products that only shared a model version")
    unresolved_body_relay = {
        **review_records[0],
        "url": "https://news.google.com/rss/articles/unresolved-body?oc=5",
        "publisher_url": "https://example.com",
        "title": "OpenAI、今期売上高を10％上方修正",
        "excerpt": (
            "OpenAIは2099年1月2日に決算を発表した。通期売上高予想を"
            "従来の100億ドルから110億ドルに10％上方修正し、営業利益予想も"
            "20億ドルから24億ドルへ引き上げた。年間配当は2ドル増額した。"
        ),
    }
    if publication_candidate_groups(
        review_category,
        "2099-01-02",
        [unresolved_body_relay],
    ):
        fail("Editor sent an unresolved body-rich relay source to the model")
    duplicate_sources = [
        {
            **review_records[0],
            "url": f"https://example.com/openai-release-{index}",
            "label": f"Release Source {index}",
        }
        for index in range(5)
    ]
    if len(bounded_event_records(duplicate_sources)) != MAX_EDITOR_RECORDS_PER_EVENT:
        fail("Editor retained too many duplicate source records for one event")
    budget_groups = [
        [
            {
                **review_records[0],
                "url": f"https://example.com/openai-event-{index}",
                "label": f"Source {index}",
                "title": f"OpenAIが製品機能{index}を公開",
                "excerpt": f"OpenAIは製品機能{index}を公開し、対象条件を発表した。",
                "watch_topic_ids": [
                    "product_release" if index % 2 == 0 else "ipo_financing"
                ],
            }
        ]
        for index in range(20)
    ]
    if len(bounded_candidate_groups(review_category, budget_groups)) != len(
        budget_groups
    ):
        fail("Editor imposed a publication candidate count limit")
    merged_budget_groups = semantically_merge_event_groups(
        review_category,
        [budget_groups[0], [{**budget_groups[0][0], "url": "https://mirror.example/release"}]],
    )
    if len(merged_budget_groups) != 1:
        fail("Editor retained semantically repeated candidate groups")
    with tempfile.TemporaryDirectory() as temporary_directory:
        history_root = Path(temporary_directory)
        for offset in range(1, 5):
            history_date = f"2099-01-0{offset}"
            history_dir = history_root / history_date
            history_dir.mkdir()
            (history_dir / "issue.json").write_text(
                json.dumps(
                    {
                        "issue_date": history_date,
                        "cards": [
                            {
                                "category": "OpenAI",
                                "title": f"OpenAI履歴{offset}",
                                "summary": f"OpenAIの更新{offset}。",
                            }
                        ],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
        history_updates = previous_category_updates(
            history_root,
            "2099-01-05",
            "OpenAI",
        )
    if (
        not history_updates
        or history_updates[0]["date"] != "2099-01-04"
        or {update["date"] for update in history_updates} != {
        "2099-01-02",
        "2099-01-03",
        "2099-01-04",
        }
    ):
        fail("Editor novelty context did not retain exactly the latest three issues")
    matched_history = matching_previous_updates(
        ["OpenAIが新モデルを公開、利用上限を2倍に拡大"],
        [
            {
                "date": "2099-01-04",
                "title": "OpenAIが新モデルを公開、利用上限を拡大",
                "summary": "利用上限を2倍にした。",
            },
            {
                "date": "2099-01-04",
                "title": "OpenAIが別の製品を公開",
                "summary": "別製品の更新。",
            },
            {
                "date": "2099-01-03",
                "title": "OpenAIが新モデルを公開",
                "summary": "新モデルを公開した。",
            },
            {
                "date": "2099-01-02",
                "title": "OpenAIが新モデルを発表",
                "summary": "新モデルを発表した。",
            },
        ],
    )
    if len(matched_history) != 3 or matched_history[0]["date"] != "2099-01-04":
        fail("Editor did not keep one strongest comparison from each recent issue")
    bridging_records = [
        review_records[0],
        {
            **review_records[0],
            "url": "https://example.com/openai-profile",
            "title": "OpenAI",
            "excerpt": "OpenAIの企業プロフィールとフォロワー数を掲載するページ。",
        },
        {
            **review_records[0],
            "url": "https://example.com/openai-lawsuit",
            "title": "新聞社がOpenAI著作権訴訟で制裁を申し立て",
            "excerpt": "新聞社は著作権訴訟でOpenAIへの制裁を裁判所に申し立てた。",
        },
    ]
    bridging_groups = publication_candidate_groups(
        review_category,
        "2099-01-02",
        bridging_records,
    )
    if any(
        {record.get("url") for record in group}
        >= {
            "https://openai.com/release",
            "https://example.com/openai-lawsuit",
        }
        for group in bridging_groups
    ):
        fail("Generic entity page bridged separate publication events")
    duplicate_report = {
        **review_records[0],
        "label": "Example News",
        "url": "https://example.com/openai-release",
        "title": "OpenAI、新モデルを一般公開",
    }
    grouped_summary_chunks = publication_record_chunks(
        review_category,
        "2099-01-02",
        review_records,
        event_groups=[[review_records[0], duplicate_report]],
        max_records=1,
    )
    if len(grouped_summary_chunks) != 1 or len(grouped_summary_chunks[0]) != 2:
        fail("Summary chunking split one event despite fitting the payload bound")
    oversized_event = [
        {
            **review_records[0],
            "url": f"https://example.com/large-duplicate-{index}",
            "title": (
                "OpenAIが新モデルを公開"
                if index == 0
                else f"OpenAI launches the model with enterprise feature {index}"
            ),
            "excerpt": (
                "OpenAIは新モデルを公開し、企業向け制御を追加した。"
                + " ".join(f"固有情報{number}" for number in range(500))
                if index == 0
                else " ".join(
                    f"source{index}_detail{number}" for number in range(500)
                )
            ),
        }
        for index in range(12)
    ]
    oversized_chunks = publication_record_chunks(
        review_category,
        "2099-01-02",
        oversized_event,
        event_groups=[oversized_event],
    )
    if len(oversized_chunks) != 1:
        fail("A duplicate-heavy event was split across model requests")
    oversized_payload = core.category_prompt(
        review_category,
        "2099-01-02",
        oversized_chunks[0],
    )
    if (
        len(oversized_payload["events"]) != 1
        or model_payload_bytes(
            review_category,
            "2099-01-02",
            oversized_chunks[0],
        )
        > 20_000
        or not any("新モデル" in str(record.get("title")) for record in oversized_chunks[0])
    ):
        fail("Representative event selection lost its event boundary or strongest source")
    grouped_payload = core.category_prompt(
        review_category,
        "2099-01-02",
        grouped_summary_chunks[0],
    )
    if len(grouped_payload["events"]) != 1 or not grouped_payload["events"][0][
        "evidence"
    ]:
        fail("Editor prompt lost the deterministic event boundary")
    event_result = {
        "events": [
            {
                "event_id": grouped_payload["events"][0]["id"],
                "decision": "duplicate_previous_event",
                "items": [],
            }
        ]
    }
    flattened, event_accepted, event_feedback = flatten_event_response(
        event_result,
        review_category,
        "2099-01-02",
        grouped_summary_chunks[0],
    )
    if (
        not event_accepted
        or event_feedback["missing_event_ids"]
        or len(flattened["excluded_events"]) != 1
    ):
        fail("Editor did not account for one complete event response")
    _, missing_event_accepted, missing_event_feedback = flatten_event_response(
        {"events": []},
        review_category,
        "2099-01-02",
        grouped_summary_chunks[0],
    )
    if missing_event_accepted or missing_event_feedback["missing_event_ids"] != [
        grouped_payload["events"][0]["id"]
    ]:
        fail("Editor accepted a missing event result")
    summary_chunks = publication_record_chunks(
        review_category,
        "2099-01-02",
        review_records,
        event_groups=[[review_records[0]]],
        max_records=1,
    )
    if len(summary_chunks) != 1 or summary_chunks[0][0]["url"] != review_records[0]["url"]:
        fail("Summary chunking reintroduced an excluded event")
    item = {
        "evidence_ids": ["e001"],
        "watch_topic_id": "product_release",
        "title": "OpenAIがCodex Security更新版を公開",
        "source_published_date": "2099-01-01",
        "topic_value_class": "technical_or_product_shift",
        "priority_class": "priority",
        "change_class": "material_update",
        "slug": "openai-codex-security",
        "confirmed_facts": [
            "更新版には脆弱性検出後の修正支援が追加された。",
            "企業向けコード監査で検出から修正までを一つの流れで扱える。",
        ],
        "summary": (
            "更新版には脆弱性検出後の修正支援が追加された。 "
            "企業向けコード監査で検出から修正までを一つの流れで扱える。"
        ),
        "fact_sources": [
            {
                "fact": "更新版には脆弱性検出後の修正支援が追加された。",
                "source_urls": ["https://openai.com/example"],
            },
            {
                "fact": "企業向けコード監査で検出から修正までを一つの流れで扱える。",
                "source_urls": ["https://openai.com/example"],
            },
        ],
        "sources": [
            {
                "label": "OpenAI",
                "url": "https://openai.com/example",
                "published_date": "2099-01-01",
            }
        ],
    }
    card = item_card("OpenAI", "openai", item, "2099-01-01")
    analysis_item = copy.deepcopy(item)
    analysis_item["sources"].append(
        {
            "label": "Security Specialist",
            "url": "https://specialist.example/analysis",
            "published_date": "2099-01-01",
        }
    )
    analysis_item["analysis"] = {
        "inference": "二つの本文根拠は、修正工程まで自動化が進む兆しを示唆する。",
        "counterargument": "単一製品の事例だけでは市場全体への波及を確認できない。",
        "remaining_uncertainty": "他社環境での再現性は未確認である。",
        "confidence": "medium",
        "source_urls": [
            "https://openai.com/example",
            "https://specialist.example/analysis",
        ],
    }
    analysis_card = item_card(
        "OpenAI", "openai", analysis_item, "2099-01-01"
    )
    analysis_basis = analysis_card["detail"]["summary_basis"]
    if (
        analysis_basis.get("why_it_matters") != analysis_item["analysis"]["inference"]
        or analysis_basis.get("analysis_basis", {}).get("confidence") != "medium"
    ):
        fail("Editor mixed or dropped the optional analysis layer")
    state.validate_public_card_copy(
        analysis_card,
        analysis_card["detail"],
        issue_date="2099-01-01",
        card_index=1,
    )
    if set(card) != {
        "title",
        "watch_topic_id",
        "summary",
        "section_id",
        "category",
        "source_published_date",
        "topic_value_class",
        "priority_class",
        "change_class",
        "detail",
    }:
        fail("Editor emitted fields outside the minimal public update contract")
    if not summary_is_reader_facing(card["title"], card["summary"]):
        fail("Editor emitted a title-only or repetitive summary")

    def duplicate_test_card(
        category: str,
        title: str,
        facts: list[str],
    ) -> dict[str, Any]:
        candidate = copy.deepcopy(card)
        candidate["category"] = category
        candidate["title"] = title
        candidate["summary"] = " ".join(facts)
        candidate["detail"]["summary"] = candidate["summary"]
        basis = candidate["detail"]["summary_basis"]
        basis["confirmed_facts"] = facts
        basis["fact_sources"] = [
            {
                "fact": fact,
                "source_urls": ["https://openai.com/example"],
            }
            for fact in facts
        ]
        return candidate

    if not shared_version_tokens(
        "OpenAIがGPT-5.6を公開",
        "OpenAIがChatGPT 5.6を正式リリース",
    ):
        fail("Editor did not recognize equivalent product version tokens")
    if shared_version_tokens("CPIは3.8%", "GDPは3.8%"):
        fail("Editor treated an ordinary decimal as a product version")

    generic_roundup = duplicate_test_card(
        "OpenAI",
        "Microsoft Edge更新とOpenAIのGPT-5.6公開",
        [f"関連情報{index}が確認された。" for index in range(1, 6)],
    )
    focused_release = duplicate_test_card(
        "OpenAI",
        "OpenAIが安全審査後にGPT-5.6を一般公開",
        ["安全審査を経て一般公開された。", "公開対象が明らかになった。"],
    )
    focused_cards = merge_repeated_cards([generic_roundup, focused_release])
    if (
        len(focused_cards) != 1
        or focused_cards[0]["title"] != focused_release["title"]
    ):
        fail("Editor retained a generic roundup over the focused product update")

    softbank_rich = duplicate_test_card(
        "SoftBank",
        "孫正義氏、2040年にAIが世界GDPの20％、7,000兆円規模に成長と予測",
        [f"予測の具体情報{index}が確認された。" for index in range(1, 6)],
    )
    softbank_repeat = duplicate_test_card(
        "SoftBank",
        "孫正義氏、2040年に世界GDPの20％がAI関連に達すると発表",
        ["2040年の予測が発表された。", "世界GDP比率が示された。"],
    )
    softbank_cards = merge_repeated_cards([softbank_rich, softbank_repeat])
    if (
        len(softbank_cards) != 1
        or softbank_cards[0]["title"] != softbank_rich["title"]
    ):
        fail("Editor retained repeated information with the same subject and figures")

    cpi_preview = duplicate_test_card(
        "日本経済",
        "米国6月CPI発表を控えたドル円相場の見通し",
        ["CPI発表前の市場見通しが示された。"],
    )
    cpi_result = duplicate_test_card(
        "日本経済",
        "米国6月CPIが0.4%低下、FRBの政策観測に影響",
        ["米国6月CPIが0.4%低下した。"],
    )
    cpi_cards = merge_repeated_cards([cpi_preview, cpi_result])
    if len(cpi_cards) != 1 or cpi_cards[0]["title"] != cpi_result["title"]:
        fail("Editor retained a preview after the corresponding result was available")

    stale_source_card = copy.deepcopy(card)
    relay_url = "https://news.google.com/rss/articles/example"
    stale_source_card["detail"]["summary_basis"]["fact_sources"][0][
        "source_urls"
    ] = [relay_url]
    stale_source_card["detail"]["summary_basis"]["source_dates"] = []
    synchronized_card = merge_repeated_cards([stale_source_card])[0]
    if relay_url not in {
        source.get("url")
        for source in synchronized_card["detail"]["sources"]
        if isinstance(source, dict)
    }:
        fail("Editor did not expose a validated relay URL from an old checkpoint")
    if synchronized_card["source_published_date"] not in synchronized_card[
        "detail"
    ]["summary_basis"]["source_dates"]:
        fail("Editor did not restore a card source date in an old checkpoint")
    extra_mapping_card = copy.deepcopy(card)
    extra_mapping_card["detail"]["summary_basis"]["fact_sources"].append(
        copy.deepcopy(
            extra_mapping_card["detail"]["summary_basis"]["fact_sources"][0]
        )
    )
    aligned_card = merge_repeated_cards([extra_mapping_card])[0]
    aligned_basis = aligned_card["detail"]["summary_basis"]
    if len(aligned_basis["fact_sources"]) != len(aligned_basis["confirmed_facts"]):
        fail("Editor retained duplicate fact-source mappings from an old checkpoint")
    cached_cards = checkpoint_cards(
        {"chunks": {"old-a": [card], "old-b": [copy.deepcopy(card)]}}
    )
    if len(cached_cards) != 1:
        fail("Editor event checkpoint did not deduplicate validated cards")
    partial_records = [
        {"title": "OpenAI更新1", "_editor_event_id": "g001"},
        {"title": "OpenAI更新2", "_editor_event_id": "g002"},
    ]
    partial_result = ([], 0, False, {}, {"g001": []})
    if not result_has_partial_event_progress(partial_records, partial_result):
        fail("Editor did not stop a large retry after partial event progress")
    if unresolved_event_records(
        partial_records,
        event_decisions_from_result(partial_result),
    ) != [partial_records[1]]:
        fail("Editor retried an event that had already passed validation")
    if result_has_partial_event_progress(
        [partial_records[0]],
        partial_result,
    ):
        fail("Editor treated a complete single-event decision as partial progress")
    matching_event = [
        {
            "title": card["title"],
            "url": "https://openai.com/example",
            "_editor_event_id": "g001",
        }
    ]
    exclusion_decisions = {
        event_checkpoint_key("OpenAI", matching_event): []
    }
    if reusable_event_decision(
        exclusion_decisions,
        "OpenAI",
        [{**matching_event[0], "_editor_event_id": "g099"}],
    ) != []:
        fail("Editor did not reuse an exact validated exclusion decision")
    if reusable_event_decision(
        exclusion_decisions,
        "OpenAI",
        [{**matching_event[0], "title": "OpenAIが別製品を公開"}],
    ) is not None:
        fail("Editor reused an exclusion after its Evidence changed")
    publish_decisions = {
        event_checkpoint_key("OpenAI", matching_event): [card]
    }
    if reusable_event_decision(
        publish_decisions,
        "OpenAI",
        matching_event,
    ) != [card]:
        fail("Editor did not reuse an exact validated publish decision")
    if reusable_cards_for_event(cached_cards, "OpenAI", matching_event) != [card]:
        fail("Editor did not reuse a validated card for its exact source event")
    if reusable_cards_for_event(
        cached_cards,
        "OpenAI",
        [{**matching_event[0], "url": "https://example.com/unrelated"}],
    ) is not None:
        fail("Editor reused a validated card for an unrelated source event")
    if reusable_cards_for_event(
        cached_cards,
        "OpenAI",
        [
            *matching_event,
            {
                **matching_event[0],
                "url": "https://example.com/additional-source",
            },
        ],
    ) is not None:
        fail("Editor reused a card after its source event expanded")
    mixed_source_card = copy.deepcopy(card)
    mixed_source_card["detail"]["sources"].append(
        {"label": "Unrelated", "url": "https://example.com/unrelated"}
    )
    if reusable_cards_for_event(
        [mixed_source_card], "OpenAI", matching_event
    ) is not None:
        fail("Editor reused a card whose sources cross an event boundary")
    basis = card["detail"]["summary_basis"]
    if set(basis["confirmed_facts"]) != {
        mapping["fact"] for mapping in basis["fact_sources"]
    }:
        fail("Editor did not map every confirmed fact to evidence")
    rich_item = {
        **item,
        "title": "ベトナム、初の原子力発電所建設計画を加速",
        "confirmed_facts": [
            "建設候補地はニントゥアン省に置かれる。",
            "第1原発はロシアの協力で建設する計画となっている。",
            "第1原発はロシアの協力で建設する計画である。",
            "第2原発は日本との協力を想定している。",
            "政府は2030年までの着工を目標に掲げた。",
            "初号機の運転開始時期は2035年を想定している。",
            "設備容量は合計4ギガワットを計画している。",
        ],
        "sources": [
            {
                "label": "Government",
                "url": "https://example.com/nuclear",
                "published_date": "2099-01-01",
            }
        ],
    }
    rich_item["confirmed_facts"] = state.normalize_material_facts(
        rich_item["title"], rich_item["confirmed_facts"]
    )
    rich_item["summary"] = " ".join(rich_item["confirmed_facts"])
    rich_item["fact_sources"] = [
        {"fact": fact, "source_urls": ["https://example.com/nuclear"]}
        for fact in rich_item["confirmed_facts"]
    ]
    rich_card = item_card("日本経済", "japan-economy", rich_item, "2099-01-01")
    rich_facts = rich_card["detail"]["summary_basis"]["confirmed_facts"]
    if len(rich_facts) != 6:
        fail("Editor truncated distinct facts or retained a duplicate paraphrase")
    if not state.summary_covers_material_facts(
        f"{rich_card['title']}。 {rich_card['summary']}", rich_facts
    ):
        fail("Editor summary did not preserve every distinct confirmed fact")
    thin_item = {
        **item,
        "title": "企業が国内工場への追加投資を決定",
        "confirmed_facts": ["追加投資額は500億円で、2027年に新設備を稼働する。"],
        "summary": "追加投資額は500億円で、2027年に新設備を稼働する。",
        "fact_sources": [
            {
                "fact": "追加投資額は500億円で、2027年に新設備を稼働する。",
                "source_urls": ["https://openai.com/example"],
            }
        ],
    }
    thin_card = item_card("日本経済", "japan-economy", thin_item, "2099-01-01")
    if thin_card["summary"] != "追加投資額は500億円で、2027年に新設備を稼働する。":
        fail("Editor padded a thin source instead of keeping its supported fact concise")
    if SUMMARY_LABEL_RE.search(card["detail"]["summary"]):
        fail("Editor kept label-heavy detail copy")
    if set(card["detail"]["summary_basis"]) != {
        "confirmed_facts",
        "fact_sources",
        "source_dates",
    }:
        fail("Editor retained a second prose path in the summary basis")
    shared_navigation = (
        "World Asia Economy Markets Latest News Sign in Subscribe "
        "World Asia Economy Markets Latest News Sign in Subscribe"
    )
    if records_describe_same_information(
        {
            **review_records[0],
            "title": "Vietnam starts a 500MW hydropower expansion",
            "excerpt": (
                "Vietnam approved a 500MW hydropower expansion. "
                + shared_navigation
            ),
        },
        {
            **review_records[0],
            "title": "India revises quarterly GDP growth to 6.8%",
            "excerpt": (
                "India revised quarterly GDP growth to 6.8%. "
                + shared_navigation
            ),
        },
    ):
        fail("Editor merged unrelated events because publisher navigation matched")
    gpt_red_history = matching_previous_updates(
        ["OpenAI expands GPT-Red access to enterprise customers"],
        [
            {
                "date": "2098-12-31",
                "title": "OpenAI launches GPT-Red safety testing model",
                "summary": "GPT-Red was released for safety evaluations.",
            }
        ],
    )
    if not gpt_red_history:
        fail("Editor missed a prior event with the same distinctive product identity")
    print("NIGHT SIGNAL EDITOR SELF-TEST PASSED")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("issue_date", nargs="?", default=state.jst_today())
    parser.add_argument(
        "--evidence",
        type=Path,
        help="defaults to state/YYYY-MM-DD/evidence.json",
    )
    parser.add_argument("--state-root", type=Path, default=STATE_ROOT)
    parser.add_argument(
        "--postprocess-existing",
        action="store_true",
        help="reapply deterministic card rules to a validated issue without models",
    )
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        self_test()
        return 0
    if args.postprocess_existing:
        print(
            json.dumps(
                postprocess_existing_issue(args.issue_date, args.state_root),
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0
    fail(
        "direct hosted-model editing is retired; use "
        "night_signal_plus_editor.py --prepare/--apply-review"
    )


if __name__ == "__main__":
    raise SystemExit(main())
