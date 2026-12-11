#!/usr/bin/env python3
"""Read-only late historical primary-source capture tied to a frozen pending event.

This never mutates historical Evidence, editor packet, issue, or publication
time. It emits a separately timestamped capture for subsequent reviewed
correction. Direct PDF text and explicitly registered primary HTML are
supported; snippets never suffice.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import tempfile
import unicodedata
from datetime import date, datetime, timedelta
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import night_signal_core as core
import night_signal_recovery_revision as recovery

CONTRACT = "night-signal-archive-source-capture-v1"
JST = ZoneInfo("Asia/Tokyo")


def norm(value):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", value))


def frozen_request(repo, request):
    issue, commit = request["issue_date"], request["source_commit"]
    if request.get("contract") != CONTRACT or date.fromisoformat(issue).isoformat() != issue or not re.fullmatch(r"[a-f0-9]{40}", commit):
        raise ValueError("invalid archive capture request")
    subprocess.run(["git", "merge-base", "--is-ancestor", commit, "HEAD"], cwd=repo, check=True)
    def read(name):
        return subprocess.check_output(["git", "show", f"{commit}:state/{issue}/{name}"], cwd=repo)
    marker = subprocess.check_output(["git", "show", f"{commit}:.night-signal-issue-date"], cwd=repo).decode().strip()
    if marker != issue:
        raise ValueError("wrong original publication commit")
    raws = {name: read(name) for name in recovery.NAMES}
    hashes = {key: hashlib.sha256(raw).hexdigest() for key, raw in raws.items()}
    if hashes != request.get("base_sha256"):
        raise ValueError("frozen source artifacts changed")
    original = json.loads(raws["issue.json"])
    packet = json.loads(raws["editor_packet.json"])
    key = request["request_id"], request["event_id"]
    if sum((row["request_id"], row["event_id"]) == key and row["category"] == request["category"]
           for row in original.get("pending_editorial_events", [])) != 1:
        raise ValueError("capture target must be an exact original pending event")
    matches = [(row, event) for row in packet["requests"] for event in row["payload"]["events"]
               if (row["request_id"], event["id"]) == key and row["category"] == request["category"]]
    if len(matches) != 1:
        raise ValueError("capture target ambiguous or missing")
    row, event = matches[0]
    anchors = request.get("event_anchors", [])
    if not isinstance(anchors, list) or len(anchors) < 2 or any(not isinstance(a,str) or len(norm(a))<2 for a in anchors):
        raise ValueError("minimum two literal event anchors required")
    old_text = norm(" ".join(str(e.get("title",""))+" "+str(e.get("body","")) for e in event["evidence"]))
    if not all(norm(anchor) in old_text for anchor in anchors):
        raise ValueError("capture doesn't match the frozen event")
    return hashes


def extract_pdf(raw):
    if not raw.startswith(b"%PDF-"):
        raise ValueError("document is not a PDF")
    with tempfile.TemporaryDirectory() as directory:
        doc = Path(directory)/"source.pdf"
        doc.write_bytes(raw)
        result = subprocess.run(["pdftotext", "-enc", "UTF-8", str(doc), "-"], check=True, stdout=subprocess.PIPE, timeout=12)
    text = result.stdout.decode("utf-8")
    if len(text.strip()) < 100:
        raise ValueError("no usable PDF text")
    return text


def document_date(text):
    # Explicit dated document headers only; never infer from URL or retrieval date.
    header = unicodedata.normalize("NFKC", text[:1600])
    candidates = set()
    for m in re.finditer(r"(?:No\.\s*\d+\s*\(\s*(20\d{2})\.(\d{1,2})\.(\d{1,2})\s*\)|(?<!\d)(20\d{2})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日\s*(?:公表|発行))", header):
        parts = m.groups()[:3] if m.group(1) else m.groups()[3:]
        candidates.add(date(*map(int, parts)))
    if len(candidates) != 1:
        raise ValueError("missing or conflicting explicit document publication date")
    return candidates.pop()


def pdf_publication_date(text, resolved_url):
    """Recognize a date-only header on the designated BoJ statistics notices."""
    url = urlsplit(resolved_url)
    if (url.scheme == "https" and url.hostname == "www.boj.or.jp"
            and re.fullmatch(r"/statistics/outline/notice_20\d{2}/[^/]+\.pdf", url.path)):
        # The first-page issuer line anchors publication. Dates later in the
        # PDF describe planned statistics releases, not this notice's date.
        header = unicodedata.normalize("NFKC", text.partition("\f")[0])
        first = [line.strip() for line in header.splitlines() if line.strip()][:3]
        match = re.fullmatch(r"(20\d{2})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日", first[1]) if len(first) == 3 else None
        if not match or not re.fullmatch(r"日本銀行(?:[\u3400-\u9fff]{1,12}局)?", norm(first[2])):
            raise ValueError("missing Bank of Japan statistics notice date/issuer header")
        return date(*map(int, match.groups()))
    return document_date(text)


class HistoricalArticleParser(HTMLParser):
    """Extract only visible article text and explicitly designated release dates."""

    VOID = core.ArticleContainerParser.VOID_TAGS
    HIDDEN = core.VisibleTextParser.HIDDEN_TAGS | {"aside", "footer", "header", "template", "figure", "svg"}
    BODY_TAGS = {"p", "h2", "h3", "h4", "li", "dd", "dt", "td", "th", "blockquote"}

    def __init__(self, body_class, date_class, date_parent_class):
        super().__init__(convert_charrefs=True)
        self.body_class, self.date_class = body_class, date_class
        self.date_parent_class = date_parent_class
        self.stack = []
        self.bodies = []
        self.canonicals = []
        self.dates = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = set((attrs.get("class") or "").split())
        visible = tag not in self.HIDDEN and "hidden" not in attrs and attrs.get("aria-hidden") != "true"
        if self.stack:
            visible = visible and self.stack[-1][1]
        in_body = any(frame[2] for frame in self.stack)
        in_main = any(frame[0] == "main" for frame in self.stack)
        if visible and tag == "link" and "canonical" in (attrs.get("rel") or "").split():
            self.canonicals.append(attrs.get("href") or "")
        if visible and tag == "meta" and (
            attrs.get("property") == "article:published_time" or attrs.get("itemprop") == "datePublished"
        ):
            self.dates.append(attrs.get("content") or "")
        if tag in self.VOID:
            return
        opens_body = visible and (
            (self.body_class is None and tag == "article")
            or (in_main and self.body_class is not None and self.body_class in classes)
        )
        if opens_body:
            self.bodies.append([])
        opens_date = visible and (
            (tag == "time" and attrs.get("itemprop") == "datePublished" and (in_body or in_main))
            or (tag == "date" and self.date_class is not None and self.date_class in classes
                and in_main and not in_body and self.stack and self.date_parent_class in self.stack[-1][5])
        )
        self.stack.append((tag, visible, opens_body, [] if opens_date else None,
                           attrs.get("datetime"), classes))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in self.VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        matching = next((i for i in range(len(self.stack)-1, -1, -1) if self.stack[i][0] == tag), None)
        if matching is None:
            return
        for _, _, _, parts, machine_date, _ in self.stack[matching:]:
            if parts is not None:
                visible_date = "".join(parts).strip()
                if machine_date:
                    self.dates.append(machine_date)
                    # Corroborate only when the label itself is a complete date
                    # rather than a localized/partial representation.
                    if HTML_DAY.fullmatch(visible_date):
                        self.dates.append(visible_date)
                else:
                    self.dates.append(visible_date)
        del self.stack[matching:]

    def handle_data(self, value):
        if not self.stack or not self.stack[-1][1]:
            return
        value = " ".join(value.split())
        if not value:
            return
        for _, _, _, parts, _, _ in self.stack:
            if parts is not None:
                parts.append(value)
        body = next((i for i, frame in enumerate(self.stack) if frame[2]), None)
        if body is not None and any(frame[0] in self.BODY_TAGS for frame in self.stack[body+1:]):
            self.bodies[-1].append(value)


HTML_DAY = re.compile(r"(20[0-9]{2})(?:-(\d{2})-(\d{2})|年\s*(\d{1,2})月\s*(\d{1,2})日)")
HTML_TIMESTAMP = re.compile(r"20[0-9]{2}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]+)?(?:Z|[+-][0-9]{2}:[0-9]{2})")


def historical_html_day(value):
    value = unicodedata.normalize("NFKC", value).strip()
    match = HTML_DAY.fullmatch(value)
    if match:
        year, month, day, jp_month, jp_day = match.groups()
        return date(int(year), int(month or jp_month), int(day or jp_day))
    if HTML_TIMESTAMP.fullmatch(value):
        return datetime.fromisoformat(value).astimezone(JST).date()
    raise ValueError("missing or ambiguous explicit HTML publication date")


def html_url_key(value):
    recovery.host(value)
    url = urlsplit(value)
    if url.query or url.fragment or any(p in {".", ".."} for p in url.path.split("/")):
        raise ValueError("historical HTML URL must be a clean canonical document")
    return url.hostname.lower(), url.port or 443, url.path.rstrip("/")


def extract_historical_html(raw, content_type, requested, resolved, publisher):
    profile = publisher.get("historical_html_capture")
    if not isinstance(profile, dict) or set(profile) - {"path_prefix", "body_class", "date_class", "date_parent_class"}:
        raise ValueError("HTML capture requires a registered official article profile")
    key = html_url_key(requested)
    prefix = profile.get("path_prefix")
    if (publisher.get("source_class") != "official"
            or html_url_key(publisher["url"])[:2] != key[:2]
            or html_url_key(resolved) != key
            or not isinstance(prefix, str) or not re.fullmatch(r"/(?:[A-Za-z0-9_-]+/)+", prefix)
            or not key[2].startswith(prefix)):
        raise ValueError("historical HTML URL is outside the registered publisher article path")
    tokens = [profile.get("body_class"), profile.get("date_class"), profile.get("date_parent_class")]
    if ((tokens[1] is None) != (tokens[2] is None)
            or any(token is not None and (not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", token))
                   for token in tokens)):
        raise ValueError("invalid registered article or publication date class")
    parser = HistoricalArticleParser(*tokens)
    parser.feed(core.decode_http_text(raw, content_type))
    parser.close()
    if not parser.canonicals or {html_url_key(url) for url in parser.canonicals} != {key}:
        raise ValueError("HTML canonical URL does not match the registered article")
    if len(parser.bodies) != 1 or any(frame[2] for frame in parser.stack):
        raise ValueError("missing, unclosed, or ambiguous HTML article body")
    # Never consider update/modified times, URL components, free text, or retrieval time.
    dates = {historical_html_day(value) for value in parser.dates}
    if len(dates) != 1:
        raise ValueError("missing or conflicting explicit HTML publication date")
    text = "\n".join(parser.bodies[0])
    if len(norm(text)) < 100 or not re.search(r"[。.!?]", text):
        raise ValueError("no substantive HTML article body")
    return text, dates.pop()


def capture(repo, request, output, now=None):
    hashes = frozen_request(repo, request)
    issue = date.fromisoformat(request["issue_date"])
    now = now or datetime.now(JST)
    if now.tzinfo is None or now.astimezone(JST).date() <= issue:
        raise ValueError("historical capture must be after the original issue date")
    registry = core.load_object(core.SOURCE_CONFIG)
    category, url = request["category"], request["url"]
    publisher = recovery.source_for(category, url, registry)
    raw, kind, resolved = recovery.direct_source_bytes(category, url, registry)
    if recovery.host(resolved) != recovery.host(url):
        raise ValueError("publisher redirect")
    mime = kind.split(";", 1)[0].strip().lower()
    if "application/pdf" in kind.lower() or raw.startswith(b"%PDF-"):
        text = extract_pdf(raw)
        published = pdf_publication_date(text, resolved)
    elif mime in {"text/html", "application/xhtml+xml"}:
        text, published = extract_historical_html(raw, kind, url, resolved, publisher)
    else:
        raise ValueError("this capture requires a direct primary PDF or registered primary HTML")
    if (published.isoformat() != request["published_date"] or not issue-timedelta(days=1)<=published<=issue):
        raise ValueError("publication date mismatch")
    # Section markers are literal unique source strings, not a supplied summary.
    # Keep complete extracted PDF text in the artifact to enable independent review.
    full = norm(text)
    start, end = norm(request["section_start"]), norm(request["section_end"])
    if not start or not end or full.count(start)!=1 or full.count(end)!=1:
        cjk = len(re.findall(r"[\u3400-\u9fff]", full))
        raise ValueError(f"section markers absent/ambiguous: start={full.count(start)} end={full.count(end)} CJK={cjk}")
    first=full.index(start); last=full.index(end)
    if not first < last:
        raise ValueError("section bounds reversed")
    section=full[first:last]
    anchor_checks = [norm(a) in section for a in request["event_anchors"]]
    if not all(anchor_checks):
        raise ValueError("primary source section does not match original event")
    if len(section)<80:
        raise ValueError("source section is not a substantive document")
    receipt={"contract":CONTRACT,"issue_date":request["issue_date"],"source_commit":request["source_commit"],
             "request_id":request["request_id"],"event_id":request["event_id"],"category":category,
             "base_sha256": hashes,"source_class":publisher["source_class"],"url":resolved,
             "published_date":published.isoformat(),"acquired_at_jst":now.astimezone(JST).isoformat(),
             "raw_sha256":hashlib.sha256(raw).hexdigest(),"extracted_sha256":hashlib.sha256(text.encode()).hexdigest(),
             "section":section,"production_changed":False,"reader_publication_verified":False}
    output.mkdir(parents=True,exist_ok=False)
    (output/"source.txt").write_text(text,encoding="utf-8")
    (output/"capture.json").write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({k:v for k,v in receipt.items() if k!="section"},ensure_ascii=False))
    return receipt


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo",type=Path)
    parser.add_argument("request",type=Path)
    parser.add_argument("output",type=Path)
    a=parser.parse_args()
    capture(a.repo.resolve(),json.loads(a.request.read_text()),a.output)
