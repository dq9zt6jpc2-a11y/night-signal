"""Build a late-source preview from an immutable, already validated draft.

This entry point writes a separate preview and proof only. It never installs
a review, advances the live marker, dispatches Pages, or certifies a release.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import date, datetime
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import night_signal_core as core
import night_signal_evidence as evidence
from night_signal_edition_chain import binding
import night_signal_plus_editor as editor
from night_signal_reader_events import group_reader_events
import night_signal_state as state

JST = ZoneInfo("Asia/Tokyo")
SCHEMA = "night-signal-late-draft-preview-v1"


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def source_record(spec, raw, category, now):
    url = spec["source_url"]
    parts = urlsplit(url)
    if (spec["source_profile"] != "conasami_press" or category != "北米経済"
            or parts.scheme != "https" or parts.netloc != "www.gob.mx"
            or not re.fullmatch(r"/conasami/prensa/[a-z0-9-]+", parts.path)
            or parts.query not in ("", "state=published") or parts.fragment):
        raise ValueError("unregistered source profile or article URL")
    if not 1000 < len(raw) <= 2_000_000 or digest(raw) != spec["source_sha256"]:
        raise ValueError("missing, truncated or changed source")
    html = raw.decode("utf-8", errors="strict")
    stamps = re.findall(r'properties\.published_on\s*=\s*"(20\d\d-\d\d-\d\d) [\d:]+ [+-]\d{4}"', html)
    policy_date = spec["source_published_date"]
    day = date.fromisoformat(policy_date)
    months = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre")
    visible_dates = re.findall(r"Comisión Nacional de los Salarios Mínimos\s*\|\s*(\d{1,2} de [a-z]+ de 20\d{2})", html, re.I)
    if stamps != [policy_date] or visible_dates != [f"{day.day:02d} de {months[day.month - 1]} de {day.year}"]:
        raise ValueError("visible publication date and metadata do not uniquely agree")
    title, body = core.page_text(raw, "text/html", full=True)
    body = core.clean_extracted_body_v2(body)
    record = {
        "category": category, "title": title, "url": url, "publisher_url": "https://www.gob.mx/conasami",
        "label": "CONASAMI", "observed": True, "published_date": policy_date,
        "excerpt": body, "evidence": body[:700], "source_class": "official",
        "verification_method": "direct_fetch", "article_body_policy": core.ARTICLE_BODY_POLICY_V2,
        "body_transport_limit_reached": False, "watch_topic_ids": spec["watch_topic_ids"],
        "late_acquired_at_jst": now.isoformat(), "late_document_sha256": digest(raw),
    }
    if not core.actual_article_body(record):
        raise ValueError("source has no usable article body")
    return record


def verify_conasami_daily_rates(record, card):
    """Bind original and revised daily rates to each named region, not a number bag."""
    patterns = (
        (r"salario mínimo general pasa de (\d+\.\d{2}) a (\d+\.\d{2}) pesos diarios",
         r"一般最低賃金(?:は|が)(?:1日|日額)\s*(\d+\.\d{2})ペソから\s*(\d+\.\d{2})ペソ"),
        (r"ZLFN de (\d+\.\d{2}) a (\d+\.\d{2}) pesos diarios",
         r"北部国境地域(?:は|が)[^。、]{0,24}?(\d+\.\d{2})ペソから\s*(\d+\.\d{2})ペソ"),
    )
    confirmed = "\n".join(card["detail"]["summary_basis"]["confirmed_facts"])
    for source_pattern, article_pattern in patterns:
        official = re.findall(source_pattern, record["excerpt"])
        published = re.findall(article_pattern, confirmed)
        if len(official) != 1 or official != published:
            raise ValueError("daily peso-rate comparison does not match the named source region")
    # A monthly equivalent or currency conversion must not be inserted in the daily-rate comparison.
    for point in confirmed.splitlines():
        if ("ペソから" in point and ("月額" in point or "ドル" in point or "換算" in point)):
            raise ValueError("currency or reporting unit changed in the daily-rate comparison")


def preview(base, spec_path, source_path, review_path, out, *, now=None):
    base, out = base.resolve(), out.resolve()
    if out.exists() or base in out.parents or out in base.parents:
        raise ValueError("preview must use a new directory outside the immutable base")
    paths = {n: base / n for n in ("evidence.json", "editor_packet.json", "editor_review.json", "issue.json")}
    spec = read(spec_path)
    day = spec["issue_date"]
    issue_date = date.fromisoformat(day)
    now = now or datetime.now(JST)
    if now.tzinfo is None:
        raise ValueError("preview time requires a timezone")
    current = now.astimezone(JST)
    if (current.date() - issue_date).days not in (0, 1):
        raise ValueError("preview is limited to a known late draft, at most one day old")
    if current.date() == issue_date and current.hour < 19:
        raise ValueError("use the regular same-day route before cutoff")
    pinned = binding(day, evidence=paths["evidence.json"], packet=paths["editor_packet.json"],
                     review=paths["editor_review.json"], issue=paths["issue.json"])
    if (spec["contract"] != SCHEMA or spec["base_binding"] != pinned
            or read(base / "plus_review_receipt.json")["artifact_binding"] != pinned):
        raise ValueError("validated base artifact binding changed")
    before, packet, reviewed, bundle = (read(paths[k]) for k in ("issue.json", "editor_packet.json", "editor_review.json", "evidence.json"))
    if any(x["issue_date"] != day for x in (before, packet, reviewed, bundle)):
        raise ValueError("edition date changed")
    wanted = (spec["request_id"], spec["event_id"])
    pending = [r for r in before["pending_editorial_events"] if (r["request_id"], r["event_id"]) == wanted]
    targets = [(r["category"], e) for r in packet["requests"] for e in r["payload"]["events"]
               if (r["request_id"], e["id"]) == wanted]
    decisions = [e for r in reviewed["responses"] for e in r["response"]["events"]
                 if (r["request_id"], e["event_id"]) == wanted]
    if (len(pending) != 1 or len(targets) != 1 or len(decisions) != 1
            or decisions[0]["decision"] != "pending_validation" or targets[0][0] != pending[0]["category"]):
        raise ValueError("exact original candidate is not pending")
    category_name, target = targets[0]
    topics = set(spec["watch_topic_ids"])
    if not topics or not topics <= {t for r in target["evidence"] for t in r["watch_topic_ids"]}:
        raise ValueError("source would change the candidate's subject")
    # Require the same independently legible anchors in the sealed candidate and primary.
    anchors = spec["anchors"]
    if len(set(anchors)) < 2 or any(len(a.strip()) < 4 for a in anchors):
        raise ValueError("insufficient candidate anchors")
    frozen = " ".join(r["title"] + " " + r["body"] for r in target["evidence"])
    acquired = datetime.fromisoformat(spec["source_acquired_at_jst"])
    if acquired.tzinfo is None or not datetime.fromisoformat(bundle["checked_at_jst"]) < acquired <= current:
        raise ValueError("source acquisition must follow sealing and precede preview")
    record = source_record(spec, source_path.read_bytes(), category_name, acquired.astimezone(JST))
    if ((issue_date - date.fromisoformat(record["published_date"])).days not in (0, 1)
            or any(a not in frozen or a not in record["excerpt"] for a in anchors)):
        raise ValueError("source event, period or numeric anchors do not match")
    if any(r.get("url") == record["url"] for r in bundle["categories"][category_name]["records"]):
        raise ValueError("source already present in immutable evidence")
    category = next(c for c in core.category_contracts() if c["label"] == category_name)
    reviewed_source = {**record, "_editor_event_id": "g001"}
    payload = core.category_prompt(category, day, [reviewed_source])
    if len(payload["events"]) != 1:
        raise ValueError("original has not passed the candidate and source gates")
    review = read(review_path)
    if spec["candidate_review_sha256"] != digest(review_path.read_bytes()):
        raise ValueError("source review changed")
    request = {"request_id": "late-draft:" + ":".join(wanted), "category": category_name,
               "payload": payload, "_records": [reviewed_source], "_category_contract": category}
    cards = editor.cards_from_response(review, request, day)
    if len(cards) != 1 or record["url"] not in {s["url"] for s in cards[0]["detail"]["sources"]}:
        raise ValueError("requires one individually validated, directly cited card")
    card = cards[0]
    verify_conasami_daily_rates(record, card)
    if any(card["title"] == c["title"] or card["detail"]["slug"] == c["detail"]["slug"] for c in before["cards"]):
        raise ValueError("preview would duplicate a prior card")
    after = dict(before)
    after["pending_editorial_events"] = [r for r in before["pending_editorial_events"] if r != pending[0]]
    after["cards"] = [*before["cards"], card]
    # Preserve the existing wording prefix, change only the structured counts.
    counts = Counter(r["category"] for r in after["pending_editorial_events"])
    if counts:
        prefix = before["hero_copy"].split("編集確認中 ", 1)[0]
        after["hero_copy"] = prefix + "編集確認中 " + "、".join(f"{k} {v}件" for k, v in counts.items()) + "。"
    else:
        after.pop("hero_copy", None)
    bundle["categories"][category_name]["records"].append(record)
    evidence.validate_bundle(bundle, day)
    after["coverage_manifest"] = dict(before["coverage_manifest"])
    out.mkdir(parents=True)
    try:
        evidence.write_bundle(out / "evidence.json", bundle)
        after["coverage_manifest"]["evidence_sha256"] = digest((out / "evidence.json").read_bytes())
        state.validate_issue_state(after, out / "issue.json", bundle)
        editor.write_json_atomic(out / "issue.json", after)
        displayed, groups = group_reader_events(day, after["cards"])
        receipt = {
            "contract": SCHEMA, "status": "not_publishable_preview", "publish_authorized": False,
            "issue_date": day, "prepared_at_jst": current.isoformat(), "base_binding": pinned,
            "request_id": wanted[0], "event_id": wanted[1], "source_url": record["url"],
            "source_sha256": spec["source_sha256"], "source_acquired_at_jst": record["late_acquired_at_jst"],
            "candidate_review_sha256": spec["candidate_review_sha256"],
            "preview_issue_sha256": digest((out / "issue.json").read_bytes()),
            "preview_evidence_sha256": after["coverage_manifest"]["evidence_sha256"],
            "article_count": len(after["cards"]), "reader_update_count": len(displayed),
            "pending_count": len(after["pending_editorial_events"]),
        }
        if pinned != binding(day, evidence=paths["evidence.json"], packet=paths["editor_packet.json"],
                             review=paths["editor_review.json"], issue=paths["issue.json"]):
            raise ValueError("immutable base moved during preview")
        editor.write_json_atomic(out / "preview_receipt.json", receipt)
        return receipt
    except Exception:
        for name in ("evidence.json", "issue.json", "preview_receipt.json"):
            (out / name).unlink(missing_ok=True)
        out.rmdir()
        raise


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("base", type=Path)
    p.add_argument("request", type=Path)
    p.add_argument("source", type=Path)
    p.add_argument("review", type=Path)
    p.add_argument("output", type=Path)
    a = p.parse_args()
    print(json.dumps(preview(a.base, a.request, a.source, a.review, a.output), ensure_ascii=False, indent=2))
