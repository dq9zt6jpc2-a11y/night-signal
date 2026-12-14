"""Read-only probes. Absence of links never certifies editorial coverage."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, Request
import re
import xml.etree.ElementTree as ET

INDEX = {
    "OpenAI": "https://openai.com/news/rss.xml",
    "SoftBank": "https://group.softbank/news/press",
    "Honda": "https://global.honda/jp/rss/hotnews.xml",
    "F1": "https://www.fia.com/news",
    "SpaceX": "https://www.spacex.com/launches/",
    "日本経済": "https://www.boj.or.jp/rss/statistics.xml",
    "アジア経済": "https://www.mofcom.gov.cn/zcfb/",
    "北米経済": "https://www.federalreserve.gov/feeds/press_all.xml",
    "YOASOBI / 幾田りら": "https://lilasikuta.jp/news/",
    "宇都宮ブレックス": "https://www.utsunomiyabrex.com/news/",
}


class Direct(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def fetch(url):
    with build_opener(Direct).open(Request(url, headers={"User-Agent": "NIGHT SIGNAL public index check"}), timeout=4) as r:
        raw = r.read(1500001)
        if r.status != 200 or not raw or len(raw) > 1500000:
            raise ValueError("index unavailable")
        return raw


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows = []
        self.anchor = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "a":
            self.anchor = [attrs.get("href", ""), ""]
        if tag == "time" and self.anchor:
            self.anchor[1] += " " + attrs.get("datetime", "") + " "

    def handle_data(self, data):
        if self.anchor:
            self.anchor[1] += data[:512]

    def handle_endtag(self, tag):
        if tag == "a" and self.anchor:
            url, label = self.anchor
            days = set(re.findall(r"(?<!\d)(20\d\d)[./年-]?(\d{2})[./月-]?(\d{2})(?!\d)", label+" "+url))
            if url and len(days) == 1:
                self.rows.append((url, "-".join(days.pop())))
            self.anchor = None


def entries(raw, url):
    if not url.endswith(".xml"):
        p = Links()
        p.feed(raw.decode("utf-8"))
        return p.rows
    if b"<!DOCTYPE" in raw.upper():
        raise ValueError("doctype")
    rows = []
    for item in ET.fromstring(raw).iter():
        if item.tag.split("}")[-1] not in ("item", "entry"):
            continue
        fields = {x.tag.split("}")[-1]: (x.get("href") or x.text or "").strip() for x in item}
        when = next((fields[k] for k in ("pubDate", "published", "date") if fields.get(k)), "")
        if when and fields.get("link"):
            rows.append((fields["link"], when))
    return rows


def review(doc, get=fetch):
    cards = doc.get("cards", [])
    counts = Counter(c["category"] for c in cards)
    refs = {s["url"].split("#")[0].rstrip("/") for c in cards for s in c["detail"]["sources"]}
    pending = Counter()
    work = {}
    for p in doc.get("pending_editorial_events", []):
        pending[p["category"]] += 1
        reason = p["reason"]
        key = ("source" if reason.startswith("source_recovery_required") else
               "compare" if reason.startswith("reader_duplicate_conflict") else
               "split" if "output exceeded" in reason else
               "timeout" if "timed out" in reason else
               "validate_facts" if reason.startswith("{") else "editor")
        work.setdefault(key, []).append([p["request_id"], p["event_id"]])

    def probe(topic):
        url = INDEX[topic]
        row = dict(index=url, published=counts[topic], pending=pending[topic], status="unavailable")
        try:
            end = datetime.fromisoformat(doc["coverage_manifest"]["collection_completed_at_jst"])
            if end.tzinfo is None or end.date().isoformat() != doc["issue_date"]:
                return row
            start = end - timedelta(days=3)
            hits, uncertain = set(), set()
            for href, stamp in entries(get(url), url):
                target = urljoin(url, href).split("#")[0].rstrip("/")
                if urlsplit(target).netloc != urlsplit(url).netloc or not target.startswith("https://"):
                    continue
                try:
                    when = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
                except ValueError:
                    when = parsedate_to_datetime(stamp)
                if when.tzinfo is None:
                    if start.date() <= when.date() <= end.date():
                        uncertain.add(target)
                elif start < when <= end:
                    hits.add(target)
            row.update(status="sample_only" if hits or uncertain else "no_window_evidence",
                       cited=len(hits & refs), check_uncited=sorted(hits - refs),
                       verify_time=sorted(uncertain - refs - hits))
        except Exception as exc:
            row["error"] = type(exc).__name__
        return row
    with ThreadPoolExecutor(max_workers=5) as pool:
        rows = dict(zip(INDEX, pool.map(probe, INDEX)))
    return dict(certifies_coverage=False, window_hours=72, topics=rows, pending_by_action=work,
                unmapped=sorted((set(counts) | set(pending)) - set(INDEX)))
