"""Versioned, conservative event identity before editorial processing.

This module accepts *already attested* typed assertions. It never infers a
canonical actor, a role, a stage, or a translation from a headline or a URL.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
import hashlib
import json
import re

SCHEMA = "night-signal-event-identity-v1"
TOKEN = re.compile(r"[\w][\w.:-]{0,159}", re.UNICODE)
STAGES = frozenset({
    "planned", "announced", "approved", "contracted", "construction", "operational",
    "completed", "reported", "corrected", "cancelled", "scheduled",
})
SHA = re.compile(r"[0-9a-f]{64}")


def token(value, label):
    if not isinstance(value, str) or not TOKEN.fullmatch(value):
        raise ValueError(f"invalid structured {label}")
    return value


def optional_day(value):
    if value is not None and (not isinstance(value, str) or date.fromisoformat(value).isoformat() != value):
        raise ValueError("exact ISO calendar date required")
    return value


def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":")).encode()).hexdigest()


@dataclass(frozen=True)
class EventKey:
    """Stable issuer evidence supplies case, actors and dates; categories are not identity."""
    authority: str
    case: str
    actor: str
    action: str
    object: str
    stage: str
    announced: str | None = None
    effective: str | None = None
    period: str | None = None
    counterparty: str | None = None

    def __post_init__(self):
        for field in ("authority", "case", "actor", "action", "object"):
            token(getattr(self, field), field)
        if self.stage not in STAGES:
            raise ValueError("unknown event stage")
        for value in (self.announced, self.effective):
            optional_day(value)
        if self.period is not None:
            token(self.period, "period")
        if self.counterparty is not None:
            token(self.counterparty, "counterparty")
        if not any((self.announced, self.effective, self.period)):
            raise ValueError("event is unbounded in time")

    @property
    def event_id(self):
        return digest([SCHEMA, asdict(self)])

    @property
    def history_key(self):
        # An update can be related without being reduced to an earlier action.
        return (self.authority, self.case, self.actor, self.object, self.counterparty)


@dataclass(frozen=True)
class Fact:
    dimension: str
    value: str
    unit: str | None = None
    currency: str | None = None
    comparison_basis: str | None = None
    period: str | None = None

    def __post_init__(self):
        token(self.dimension, "fact dimension")
        for field in ("unit", "currency", "comparison_basis", "period"):
            if (v := getattr(self, field)) is not None:
                token(v, field)
        if self.currency is not None and not re.fullmatch(r"[A-Z]{3}", self.currency):
            raise ValueError("currency must be an ISO-style three-letter code")
        if not isinstance(self.value, str) or not self.value.strip():
            raise ValueError("empty structured value")
        if self.unit is not None or self.currency is not None:
            if not re.fullmatch(r"[+-]?\d+(?:\.\d+)?", self.value):
                raise ValueError("normalized decimal required")
            try:
                value = Decimal(self.value)
            except InvalidOperation as exc:
                raise ValueError("invalid decimal") from exc
            plain = format(value, "f")
            if "." in plain:
                plain = plain.rstrip("0").rstrip(".")
            object.__setattr__(self, "value", "0" if value == 0 else plain)

    @property
    def slot(self):
        return self.dimension, self.comparison_basis, self.period


@dataclass(frozen=True)
class Origin:
    source_id: str
    body_sha256: str
    start: int
    end: int
    quote: str

    def check(self, bodies, hashes):
        body = bodies.get(self.source_id)
        if not isinstance(body, str) or not isinstance(self.body_sha256, str):
            return False
        if self.source_id not in hashes:
            hashes[self.source_id] = hashlib.sha256(body.encode()).hexdigest()
        return (SHA.fullmatch(self.body_sha256) is not None
                and hashes[self.source_id] == self.body_sha256
                and type(self.start) is int and type(self.end) is int
                and 0 <= self.start < self.end <= len(body)
                and body[self.start:self.end] == self.quote and bool(self.quote.strip()))


@dataclass(frozen=True)
class BoundFact:
    fact: Fact
    origins: tuple[Origin, ...]


@dataclass(frozen=True)
class Observation:
    ref: str
    category: str
    key: EventKey
    facts: tuple[BoundFact, ...]


def reconciliation(observations, sealed_bodies):
    """Project an event inventory without dropping uncertain claims or source references.

    Equality of structured assertions is not independent semantic entailment.
    A same-slot conflict blocks consolidation of the entire affected event.
    """
    by_event = defaultdict(list)
    hashes = {}
    unbound = []
    seen = set()
    for row in observations:
        if not row.ref or row.ref in seen:
            raise ValueError("duplicate or empty observation reference")
        seen.add(row.ref)
        if (not row.facts or any(not fact.origins or any(not origin.check(sealed_bodies, hashes)
                                                        for origin in fact.origins)
                                 for fact in row.facts)):
            unbound.append(row.ref)
            continue
        by_event[row.key].append(row)
    result = []
    for key, rows in sorted(by_event.items(), key=lambda item: item[0].event_id):
        facts = defaultdict(set)
        by_slot = defaultdict(set)
        for row in rows:
            for point in row.facts:
                by_slot[point.fact.slot].add(point.fact)
                facts[point.fact].update(point.origins)
        conflict = any(len(values) > 1 for values in by_slot.values())
        variants = {frozenset(f.fact for f in row.facts) for row in rows}
        disposition = ("conflict_keep_separate" if conflict else "new_information_preserved"
                       if len(variants) > 1 else "same_attested_facts" if len(rows) > 1 else "single")
        result.append({"event_id":key.event_id, "key":asdict(key), "history_key":key.history_key,
                       "state":disposition, "refs":sorted(row.ref for row in rows),
                       "categories":sorted({row.category for row in rows}),
                       "facts":[{"fact":asdict(f), "origins":[asdict(o) for o in sorted(origins,
                                     key=lambda item:(item.source_id, item.body_sha256, item.start, item.end, item.quote))]}
                                for f, origins in sorted(facts.items(), key=lambda item:digest(asdict(item[0])))]})
    return {"schema":SCHEMA,"events":result,"unbound_refs":sorted(unbound)}


def verified_adapter_key(value):
    """Bridge existing, separately verified assignment adapters; never parse a topic key."""
    if m := re.fullmatch(r"honda-board-appointment:([\w]+):(20\d{2})年(\d{1,2})月(\d{1,2})日", value):
        name, year, month, day = m.groups()
        effective = date(int(year), int(month), int(day)).isoformat()
        return EventKey("honda-board", f"honda-president:{effective}", "honda-board",
                        "appoint", name, "approved", effective=effective)
    if m := re.fullmatch(r"bls-cpi:(20\d{2}-(?:0[1-9]|1[0-2])):(20\d{2}-\d{2}-\d{2})", value):
        period, announced = m.groups()
        return EventKey("us-bls", "consumer-price-index", "us-bls", "publish", "us-cpi",
                        "reported", announced=announced, period=period)
    raise ValueError("unknown verified event adapter identity")


def compare_attested_claims(asserted: Observation, authoritative: Observation, bodies):
    """Distinguish typed contradiction from an unverified or unsupported claim.

    Caller must first establish that these refer to the same issuer case.
    Do not use this to call untranslated natural-language text equivalent.
    """
    if not asserted.facts or not authoritative.facts:
        return {"state":"unverified", "differences":[]}
    hashes = {}
    for row in (asserted, authoritative):
        if any(not point.origins or any(not origin.check(bodies, hashes) for origin in point.origins)
               for point in row.facts):
            return {"state":"unverified", "differences":[]}
    if (asserted.key.authority, asserted.key.case) != (authoritative.key.authority, authoritative.key.case):
        return {"state":"unverified", "differences":[]}
    differences = []
    for label in ("actor", "counterparty", "action", "object", "stage", "announced", "effective", "period"):
        actual, expected = getattr(asserted.key,label), getattr(authoritative.key,label)
        if actual != expected:
            differences.append({"field":label, "kind":"not_attested" if None in (actual,expected)
                                else "contradicts_authority"})
    inventory = defaultdict(set)
    for point in authoritative.facts:
        inventory[point.fact.slot].add(point.fact)
    if any(len(facts) > 1 for facts in inventory.values()):
        return {"state":"unverified", "differences":[]}
    for fact in dict.fromkeys(point.fact for point in asserted.facts):
        choices = inventory.get(fact.slot)
        if not choices or fact not in choices:
            differences.append({"field":fact.slot,
                                "kind":"contradicts_authority" if choices else "not_attested"})
    state = ("contradiction" if any(row["kind"]=="contradicts_authority" for row in differences)
             else "unverified" if differences else "same_typed_claims")
    return {"state":state, "differences":differences}
