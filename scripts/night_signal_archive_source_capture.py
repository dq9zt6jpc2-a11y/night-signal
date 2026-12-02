#!/usr/bin/env python3
"""Read-only late historical primary-source capture tied to a frozen pending event.

This never mutates historical Evidence, editor packet, issue, or publication
time. It emits a separately timestamped capture for subsequent reviewed
correction. Direct PDF text is supported; snippets never suffice.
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
from pathlib import Path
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
    if "application/pdf" not in kind.lower() and not raw.startswith(b"%PDF-"):
        raise ValueError("this capture requires a direct primary PDF")
    text = extract_pdf(raw)
    published = document_date(text)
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
