"""After sealing, independently detect and qualify omitted source documents.

The output is an audit-to-recovery receipt, not a publishable editor packet or
authority to start inference. This lane does not edit sealed files or dispatch.
"""
from __future__ import annotations

import argparse
from datetime import date, datetime, time, timedelta
from hashlib import sha256
from html.parser import HTMLParser
import json
from pathlib import Path
import re
from urllib.error import URLError
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

import night_signal_core as core
from night_signal_independent_coverage import canonical, fetch, instant
from night_signal_recovery_revision import direct_source_bytes
from night_signal_release_routes import RESEARCH_RELEASE_INDEX
from night_signal_v3_ledger import load, check_date

JST = ZoneInfo("Asia/Tokyo")
INDEX = RESEARCH_RELEASE_INDEX
CATEGORY = "OpenAI"
MAX_CAPTURE = 2
SCHEMA = "night-signal-prepublication-recovery-v1"


class ReleaseRows(HTMLParser):
    """Bind sibling time and article link from one issuer listing row."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.level = 0
        self.base = None
        self.times = set()
        self.links = set()
        self.rows = []
        self.ambiguous_rows = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "div":
            self.level += 1
            if self.base is None and {"group","relative","border-b","border-primary-12"} <= set((attrs.get("class") or "").split()):
                self.base = self.level
        if self.base is None:
            return
        if tag == "time":
            self.times.add(attrs.get("datetime"))
        if tag == "a" and attrs.get("href"):
            url = urljoin(INDEX, attrs["href"])
            key = canonical(url)
            label = (attrs.get("aria-label") or "").split(" - ")
            if (key and key[0] == "openai.com"
                    and re.fullmatch(r"/index/[A-Za-z0-9_-]+", key[1])
                    and len(label) == 3 and label[1] == "Product" and label[0].strip()):
                self.links.add((url,label[0].strip()))

    def handle_endtag(self, tag):
        if tag != "div":
            return
        if self.base == self.level:
            if len(self.links)==1 and len(self.times)==1:
                url,title=next(iter(self.links))
                self.rows.append((url,title,next(iter(self.times))))
            elif self.links:
                self.ambiguous_rows+=1
            self.base=None
            self.links.clear()
            self.times.clear()
        self.level-=1


def load_seals(state_root, sealed_dir, issue):
    current, digest = load(sealed_dir / "evidence.json")
    packet, packet_digest = load(sealed_dir / "editor_packet.json")
    check_date(current,issue,"Evidence")
    check_date(packet,issue,"packet")
    if packet.get("evidence_sha256") != digest:
        raise ValueError("packet does not bind exact Evidence")
    prev_day=(date.fromisoformat(issue)-timedelta(days=1)).isoformat()
    prior, prior_digest=load(state_root / prev_day / "evidence.json")
    check_date(prior,prev_day,"previous Evidence")
    start, sealed = (instant(doc["checked_at_jst"]).astimezone(JST) for doc in (prior,current))
    if start.date().isoformat()!=prev_day or sealed.date().isoformat()!=issue or not timedelta(0)<sealed-start<=timedelta(hours=48):
        raise ValueError("unverified or incompatible seal window")
    return current, {"evidence_sha256":digest,"packet_sha256":packet_digest,
                     "previous_evidence_sha256":prior_digest}, start, sealed


def qualified_body(url, title, fetch_body):
    raw,mime,resolved=fetch_body(url)
    if (canonical(resolved)!=canonical(url) or not raw or len(raw)>=2_000_000):
        raise ValueError("document identity or transport mismatch")
    real_title, body=core.page_text(raw,mime,full=True)
    body=core.clean_extracted_body_v2(body)
    # The listing title must agree with the document title, not a substring of it.
    real_title=re.sub(r"\s*[|｜]\s*OpenAI\s*$","",real_title or "",flags=re.I).strip()
    if core.normalized_ocr_digits(real_title).casefold()!=core.normalized_ocr_digits(title).casefold():
        raise ValueError("official listing and document have different titles")
    record={"article_body_policy":core.ARTICLE_BODY_POLICY_V2,"observed":True,
            "source_class":"official","excerpt":body,"title":real_title}
    if not core.actual_article_body(record) or not core.category_identity_ok(CATEGORY,real_title,body):
        raise ValueError("source has no suitable article body")
    article_day=core.embedded_document_date(raw.decode("utf-8",errors="ignore"))
    return {"document_sha256":sha256(raw).hexdigest(),"body_sha256":sha256(body.encode()).hexdigest(),
            "body_chars":len(body),"document_date":article_day.isoformat() if article_day else None}


def plan(state_root, sealed_dir, issue, *, now=None, fetch_index=fetch, fetch_body=None):
    now=(now or datetime.now(JST)).astimezone(JST)
    base={"schema":SCHEMA,"issue_date":issue,"observed_at":now.isoformat(),"index_url":INDEX,
          "publication_or_inference_started":False,"scope":"OpenAI release-list product rows",
          "recovery_applied":False}
    internal=datetime.combine(date.fromisoformat(issue),time(18,30),tzinfo=JST)
    deadline=datetime.combine(date.fromisoformat(issue),time(19),tzinfo=JST)
    try:
        evidence,bindings,start,sealed=load_seals(Path(state_root),Path(sealed_dir),issue)
    except (OSError,ValueError,KeyError,TypeError):
        return {**base,"status":"unbound_or_missing_seals","rows":None}
    base.update(bindings=bindings, start_exclusive=start.isoformat(),initial_seal=sealed.isoformat())
    if now<sealed:
        return {**base,"status":"audit_time_precedes_seal","rows":None}
    try:
        index_bytes=fetch_index(INDEX)
        parser=ReleaseRows()
        parser.feed(index_bytes.decode("utf-8"))
        parser.close()
    except (URLError,OSError,ValueError):
        return {**base,"status":"independent_index_unavailable","rows":None}
    if not parser.rows:
        return {**base,"status":"independent_index_structure_unverified","rows":None}
    records={}
    for r in evidence["categories"][CATEGORY]["records"]:
        for field in ("url","resolved_url","publisher_url"):
            if key:=canonical(r.get(field)):
                records.setdefault(key,[]).append(r)
    if fetch_body is None:
        registry=core.load_object(core.SOURCE_CONFIG)
        fetch_body=lambda url:direct_source_bytes(CATEGORY,url,registry)
    # Reject inconsistent stamps or titles for the same article across index rows.
    grouped={}
    for url,title,when in parser.rows:
        grouped.setdefault(canonical(url),set()).add((title,when))
    rows=[]
    captures=0
    old_exact=False
    for url,title,stamp in dict.fromkeys(parser.rows):
        key=canonical(url)
        if key is None:
            continue
        row={"url":url,"title":title}
        if len(grouped[key])>1:
            rows.append({**row,"state":"publication_time_or_identity_conflict"})
            continue
        try:
            if not isinstance(stamp,str) or not re.match(r"^\d{4}-\d{2}-\d{2}T",stamp):
                raise ValueError("extended publication timestamp required")
            when=instant(stamp).astimezone(JST)
        except (ValueError,OverflowError):
            # A date-only or timezone-less value is not proof of punctual release.
            rows.append({**row,"state":"publication_time_unknown","published_raw":stamp})
            continue
        if when<=start:
            old_exact=True
            continue
        row["official_published_at"]=when.isoformat()
        if when>deadline:
            state="release_after_deadline"
        elif when>now:
            state="not_yet_observed_in_time"
        elif any(r.get("observed") is True and
                 core.record_evidence_depth(core.record_public_title(r),r)=="body"
                 for r in records.get(key,())):
            state="already_has_material_body"
        elif now>=internal:
            state="recovery_window_closed"
        elif captures>=MAX_CAPTURE:
            state="capture_limit_preserved_pending"
        else:
            captures+=1
            row["found_after_seal"]=when>sealed
            row["official_source_published_at"]=stamp
            row["original_acquisition"]="record_without_material_body" if key in records else "release_url_absent"
            try:
                row.update(qualified_body(url,title,fetch_body))
            except (URLError,OSError,ValueError,TypeError):
                state="original_body_unavailable_or_unverified"
            else:
                # Existing late-source intake needs an independently verified date
                # in the document. Do not synthesize that field from the listing.
                published=row["document_date"]
                state=("body_verified_ready_for_existing_intake"
                       if published in {when.date().isoformat(), date.fromisoformat(stamp[:10]).isoformat()}
                       else "body_verified_existing_intake_date_unproven")
        rows.append({**row,"state":state})
    return {**base,"status":"read_only_recovery_receipt","index_sha256":sha256(index_bytes).hexdigest(),
            "index_reaches_window_start":old_exact,"ambiguous_list_rows":parser.ambiguous_rows,
            "source_fetches":captures,"rows":rows,
            "next_gate":"reconcile_issuer_date_proof_and_edition_before_append"}


def main():
    p=argparse.ArgumentParser()
    p.add_argument("issue")
    p.add_argument("--state-root",type=Path,required=True)
    p.add_argument("--sealed-dir",type=Path,required=True)
    args=p.parse_args()
    print(json.dumps(plan(args.state_root,args.sealed_dir,args.issue),ensure_ascii=False,indent=2))


if __name__=="__main__":
    main()
