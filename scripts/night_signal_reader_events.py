"""Edition-wide display identities; never merge or discard Evidence or reviews."""

from __future__ import annotations

import re
import unicodedata
from urllib.parse import urlsplit

# Dated, reviewed release identities. Restrict to the contemporary reporting
# window: a later rollout, a second agreement, or a round closing is new.
EDITORIALLY_CONFIRMED = (
    ("openai-spacex-grok-build-agreement-2026-12-02", "2026-12-02", "2026-12-04",
     "releases", ("openai", "spacex"), (
         r"openai", r"spacex", r"cursor|grok\s*build",
         r"再合意|(?:契約|合意).*(?:継続|締結)|(?:継続|技術利用).*合意",
     ), r"ブランド変更|買収完了|契約終了|契約を解除"),
    ("openai-dots-rollout-2026-12-02", "2026-12-02", "2026-12-04",
     "releases", ("openai",), (
         r"openai", r"\bdots\b", r"提供.*(?:開始|拡大)",
     ), r"不具合|提供終了|追加機能|障害"),
    ("openai-funding-report-2026-12-01", "2026-12-01", "2026-12-04",
     "reported_financing", ("openai",), (
         r"openai", r"(?<![0-9])200億ドル", r"調達", r"難航|苦戦|引き下げ|下方修正",
     ), r"調達(?:を|が)?完了|調達に成功|上場を実施"),
)

_PRIORITY = {"top": 0, "priority": 1, "standard": 2}
_TRACKING = {"fbclid", "gclid"}
_ACTIVATION_DATE = "2026-12-04"


def normalize(text):
    return unicodedata.normalize("NFKC", str(text)).casefold().strip()


def confirmed_event_identity(card):
    """Known event fingerprint, not a topic or fuzzy sentence match."""
    title = normalize(card["title"])
    source_day = card["source_published_date"]
    for key, start, end, _, sections, required, veto in EDITORIALLY_CONFIRMED:
        if (start <= source_day <= end and card["section_id"] in sections
                and all(re.search(pattern, title) for pattern in required)
                and not re.search(veto, title)):
            return key
    return ""


def article_urls(card):
    for source in card["detail"].get("sources", []):
        parts = urlsplit(str(source.get("url", "")))
        if parts.scheme not in {"https", "http"} or not parts.netloc or not parts.path.strip("/"):
            continue
        # Drop tracking only; article selectors and language variants are significant.
        query = "&".join(pair for pair in parts.query.split("&") if pair and
                         not pair.split("=", 1)[0].lower().startswith("utm_") and
                         pair.split("=", 1)[0].lower() not in _TRACKING)
        yield (parts.netloc.lower(), parts.path.rstrip("/"), query)


def exact_reissue_keys(card):
    # Common article URL alone is insufficient: one report can discuss several events.
    title_key = re.sub(r"[\s、，,。.!！?？:：「」『』]+", "", normalize(card["title"]))
    if title_key:
        return {(card["source_published_date"], title_key, url) for url in article_urls(card)}
    return set()


def lead_rank(card, identity):
    title = normalize(card["title"])
    key = card["detail"]["slug"]
    if identity.startswith("openai-spacex-"):
        return (card["section_id"] != "openai", "grok build" not in title,
                "spacexsi" in title, -len(card["detail"]["summary_basis"]["confirmed_facts"]), key)
    if identity.startswith("openai-dots-"):
        return ("plus" not in title, "全法人" in title,
                -len(card["detail"]["summary_basis"]["confirmed_facts"]), key)
    if identity.startswith("openai-funding-"):
        return ("ipo" in title, key)
    return (_PRIORITY.get(card.get("priority_class"), 3), key)


def group_reader_events(issue_date, cards):
    """Return projection rows and audit data. Every input slug remains reachable."""
    if issue_date < _ACTIVATION_DATE:
        return cards, []
    clusters = []
    for card in cards:
        identity = confirmed_event_identity(card)
        keys = exact_reissue_keys(card)
        for group in clusters:
            if identity and group["identity"] == identity:
                break
            if not identity and not group["identity"] and keys & group["keys"]:
                # Common key across *all* members; no A→B→C chaining.
                group["keys"] &= keys
                break
        else:
            clusters.append({"identity": identity, "keys": keys, "cards": [card]})
            continue
        group["cards"].append(card)
    display, audit = [], []
    for group in clusters:
        members = group["cards"]
        if len(members) == 1:
            display.append(members[0])
            continue
        identity = group["identity"]
        representative = min(members, key=lambda card: lead_rank(card, identity))
        related = sorted((card for card in members if card is not representative),
                         key=lambda card: card["detail"]["slug"])
        remark = next((kind for key, _, _, kind, _, _, _ in EDITORIALLY_CONFIRMED
                       if key == identity), "same_article")
        priority = min((card.get("priority_class", "standard") for card in members),
                       key=lambda value: _PRIORITY.get(value, 3))
        display.append({**representative, "priority_class": priority,
                        "_reader_related": [card["detail"]["slug"] for card in related],
                        "_reader_event_kind": remark})
        audit.append({"rule": identity or "same_date_source_and_headline",
                      "lead": representative["detail"]["slug"],
                      "related": [card["detail"]["slug"] for card in related]})
    return display, audit
