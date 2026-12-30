"""Observe first-party release indexes independently of the collection feeds.

This measures one explicit audit population, not the web or editorial recall.
It never follows listed links, modifies a source or starts an editor.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo
from hashlib import sha256
from html.parser import HTMLParser
import json
import re
from urllib.error import URLError
from urllib.parse import urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from night_signal_core import record_evidence_depth, record_public_title
from night_signal_calendar_coverage import bls_expected
from publication_timing import load_policy

ROUTES = (
    ("openai-product", "OpenAI", "https://openai.com/news/product-releases/?display=list", "/index/"),
)
MAX_INDEX_BYTES = 1_000_000
MAX_RESULTS = 50


def instant(raw):
    if not isinstance(raw, str) or "T" not in raw:
        raise ValueError("exact release time required")
    value = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    if value.utcoffset() is None:
        raise ValueError("release time zone required")
    return value


def canonical(url):
    if not isinstance(url, str) or not url:
        return None
    try:
        parts = urlsplit(url)
        if (parts.scheme != "https" or not parts.hostname or parts.username or parts.password
                or parts.port is not None or parts.query or parts.fragment):
            return None
        return parts.hostname, parts.path.rstrip("/") or "/"
    except ValueError:
        return None


class Index(HTMLParser):
    def __init__(self, origin, prefix):
        super().__init__(convert_charrefs=True)
        self.origin = origin
        self.prefix = prefix
        self.anchor = None
        self.links = set()
        self.rows = {}
        self.ambiguous = set()
        self.date_only = {}

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "a":
            self.anchor = None
            href = attrs.get("href")
            if not href:
                return
            url = urljoin(self.origin, href)
            key = canonical(url)
            if (key and key[0] == urlsplit(self.origin).hostname
                    and re.fullmatch(re.escape(self.prefix) + r"[A-Za-z0-9_-]+", key[1])):
                self.links.add(key)
                self.anchor = (key, url)
        elif tag == "time" and self.anchor:
            key, url = self.anchor
            raw = attrs.get("datetime")
            try:
                when = instant(raw)
            except (ValueError, OverflowError):
                try:
                    local = datetime.fromisoformat(raw)
                    if local.utcoffset() is not None:
                        raise ValueError("inconsistent timestamp")
                except (TypeError, ValueError, OverflowError):
                    self.ambiguous.add(key)
                else:
                    # Without an offset, only the release's civil day is known.
                    self.date_only.setdefault(key, set()).add(local.date())
            else:
                if key in self.rows and self.rows[key][1] != when:
                    self.ambiguous.add(key)
                self.rows[key] = (url, when)

    def handle_endtag(self, tag):
        if tag == "a":
            self.anchor = None


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def fetch(url):
    opener = build_opener(NoRedirect)
    with opener.open(Request(url, headers={"User-Agent":"NIGHT SIGNAL coverage audit"}), timeout=8) as resp:
        if (resp.status != 200 or resp.geturl() != url
                or resp.headers.get_content_type() != "text/html"):
            raise ValueError("unexpected_index_response")
        raw = resp.read(MAX_INDEX_BYTES + 1)
    if not raw or len(raw) > MAX_INDEX_BYTES:
        raise ValueError("index_empty_or_over_limit")
    return raw


def pick_releases(raw, index, prefix, start, end):
    parser = Index(index, prefix)
    parser.feed(raw.decode("utf-8", errors="strict"))
    parser.close()
    uncertain_window = set(parser.ambiguous)
    for key, days in parser.date_only.items():
        if key in parser.rows and len(days) == 1 and parser.rows[key][1].date() in days:
            continue
        for day in days:
            midnight_reference = datetime.combine(day, time.min, tzinfo=timezone.utc)
            if midnight_reference - timedelta(hours=14) <= end and midnight_reference + timedelta(hours=36) > start:
                uncertain_window.add(key)
                break
    dates = [when for key, (_, when) in parser.rows.items() if key not in uncertain_window]
    hits = [(key, url, when) for key, (url, when) in parser.rows.items()
            if key not in uncertain_window and start < when <= end]
    hits.sort(key=lambda row: (-row[2].timestamp(), row[0]))
    gaps = []
    if parser.links - parser.rows.keys() - parser.date_only.keys() - parser.ambiguous:
        gaps.append("release_link_without_timestamp")
    if not dates:
        gaps.append("index_has_no_parseable_dated_releases")
    elif min(dates) > start:
        gaps.append("index_does_not_reach_start_of_window")
    if uncertain_window:
        gaps.append("ambiguous_index_release_dates")
    if len(hits) > MAX_RESULTS:
        gaps.append("in_window_results_exceed_reporting_bound")
    return hits[:MAX_RESULTS], gaps, len(dates), len(hits)


def acquisition_index(records):
    by_key = {}
    for record in records:
        for field in ("url", "resolved_url", "publisher_url"):
            if key := canonical(record.get(field)):
                by_key.setdefault(key, []).append(record)
    return by_key


def acquisition(key, by_key):
    matched = by_key.get(key, ())
    observed = [r for r in matched if r.get("observed") is True]
    if not matched:
        return "release_url_absent"
    if not observed:
        return "release_attempted_not_observed"
    if not any(record_evidence_depth(record_public_title(r), r) == "body" for r in observed):
        return "release_present_no_material_body"
    return "release_present_material_body"


def citation_trace(path, issue, digest, routes):
    """Match exact official URLs in the bound issue, never infer reader delivery."""
    try:
        doc = json.loads(path.read_bytes())
        manifest = doc["coverage_manifest"]
        if (doc["issue_date"] != issue or manifest["date"] != issue
                or manifest["evidence_sha256"] != digest or not isinstance(doc["cards"], list)):
            raise ValueError
        cited = {}
        for card in doc["cards"]:
            sources = card["detail"]["sources"]
            if not isinstance(sources, list):
                raise ValueError
            for source in sources:
                key = canonical(source["url"])
                if key:
                    cited.setdefault(key, set()).add(card["category"])
    except (OSError, KeyError, ValueError, TypeError):
        return {"status": "unverified_issue_cards"}
    rows = []
    for route in routes:
        for item in route.get("releases") or []:
            key = canonical(item.get("url"))
            if not key or item.get("acquisition") == "unverified_release":
                continue
            categories = sorted(cited.get(key, ()))
            rows.append({"url": item["url"], "route": route["route"],
                         "acquisition": item.get("acquisition"),
                         "cited_categories": categories,
                         "status": ("same_category" if route["category"] in categories
                                    else "other_category" if categories else "no_direct_citation")})
    return {"status": "exact_issue_urls_only" if rows else "no_comparable_release",
            "reader_delivery": "not_measured", "matches": rows}


def review_queue(evidence, routes, late_routes, trace):
    """Exact URL discrepancies are leads, never proof of an omitted event."""
    by_category = {
        label: acquisition_index([r for r in part["records"] if isinstance(r, dict)])
        for label, part in evidence["categories"].items()
        if isinstance(part, dict) and isinstance(part.get("records"), list)
    }
    citations = {(r["route"], canonical(r["url"])): r["status"]
                 for r in trace.get("matches", [])}
    unresolved = []
    leads = []
    for window, rows in (("collection", routes), ("after_seal", late_routes)):
        for row in rows:
            if row["status"] not in ("checked_index_only", "empty_time_window") or row.get("gaps"):
                unresolved.append({"window": window, "route": row["route"],
                                   "status": row["status"], "gaps": row.get("gaps", [])})
            for item in row.get("releases") or []:
                key = canonical(item["url"])
                if not key:
                    continue
                status = item.get("acquisition", item.get("acquisition_in_sealed_evidence"))
                citation = citations.get((row["route"], key), "unverified")
                elsewhere = {name: acquisition(key, index) for name, index in by_category.items()
                             if name != row["category"] and key in index}
                if window == "after_seal":
                    action = "check_next_collection"
                elif status == "unverified_release":
                    action = "verify_release"
                elif status == "release_url_absent" and elsewhere:
                    action = "check_category_mapping"
                elif status != "release_present_material_body":
                    action = {"release_url_absent": "check_discovery",
                              "release_attempted_not_observed": "check_fetch",
                              "release_present_no_material_body": "check_body"}.get(status, "verify_release")
                elif citation != "same_category":
                    action = "check_editorial_disposition"
                else:
                    continue
                leads.append({"window": window, "route": row["route"], "url": item["url"],
                              "time": item.get("released_at", item.get("scheduled_at")),
                              "action": action, "acquisition": status, "other_categories": elsewhere,
                              "direct_citation": citation})
    return {"scope": "exact_urls_only", "unresolved_windows": unresolved, "leads": leads,
            "event_recall": "not_proven"}


def from_sealed(root, issue, expected_digest, *, fetch_index=fetch, now=None):
    base = {"issue_date": issue, "scope": "configured_official_index_only",
            "independent_web_coverage": "not_proven", "candidate_and_reader_matching": "not_measured"}
    if not re.fullmatch(r"20\d{2}-\d{2}-\d{2}", str(issue)):
        return {**base, "status": "unverified_issue"}
    try:
        issue_day = date.fromisoformat(issue)
        previous = (issue_day - timedelta(days=1)).isoformat()
        raw = (root / "state" / issue / "evidence.json").read_bytes()
        actual = sha256(raw).hexdigest()
        if not expected_digest or expected_digest != actual:
            return {**base, "status": "unbound_sealed_evidence"}
        evidence = json.loads(raw)
        end = instant(evidence["checked_at_jst"])
        zone = ZoneInfo("Asia/Tokyo")
        if evidence["issue_date"] != issue or end.astimezone(zone).date() != issue_day:
            raise ValueError("invalid current seal")
        try:
            raw_prior = (root / "state" / previous / "evidence.json").read_bytes()
            prior = json.loads(raw_prior)
            start = instant(prior["checked_at_jst"])
            if (prior["issue_date"] != previous
                    or start.astimezone(zone).date() != issue_day - timedelta(days=1)
                    or end <= start or end - start > timedelta(hours=48)):
                raise ValueError("invalid prior seal")
        except (OSError, TypeError, ValueError, KeyError, OverflowError):
            # Exclusive lower bound includes exactly midnight in Japan.
            raw_prior = None
            start = datetime.combine(issue_day, time.min, zone) - timedelta(microseconds=1)
    except (OSError, TypeError, ValueError, KeyError, OverflowError):
        return {**base, "status":"unverified_collection_window"}

    policy = load_policy()
    deadline = datetime.combine(issue_day, policy.publication_deadline, ZoneInfo(policy.timezone))
    clock = now or (lambda: datetime.now(timezone.utc))
    post_seal = {"start_exclusive":end.isoformat(), "deadline_inclusive":deadline.isoformat(),
                 "scope":"configured_official_indexes_only",
                 "candidate_and_reader_matching":"not_measured",
                 "independent_web_coverage":"not_proven", "routes":[]}
    outcomes = []
    # One request across research, safety, engineering and products.
    indexes = ROUTES if issue < "2026-12-31" else (
        ("openai-all", "OpenAI", "https://openai.com/news/?display=list", "/index/"),
    )
    for route, category, index, prefix in indexes:
        row = {"route": route, "category": category, "index_url": index}
        section = evidence.get("categories", {}).get(category)
        post = {**row, "status":"not_measured", "releases":None}
        post_seal["routes"].append(post)
        if not isinstance(section, dict) or not isinstance(section.get("records"), list):
            outcomes.append({**row, "status":"unverified_category", "releases":None})
            post["status"] = "unverified_category"
            continue
        try:
            index_bytes = fetch_index(index)
            observed = clock()
            if observed.utcoffset() is None:
                raise ValueError("unverified_index_observation_time")
            hits, gaps, dates_count, hits_count = pick_releases(index_bytes, index, prefix, start, end)
        except (URLError, OSError, ValueError, OverflowError) as exc:
            outcomes.append({**row, "status":"index_unavailable", "error_type":type(exc).__name__,
                             "http_status":getattr(exc, "code", None), "releases":None})
            post.update(status="index_unavailable", http_status=getattr(exc,"code",None))
            continue
        records = acquisition_index(section["records"])
        results = [{"url":url, "released_at":when.isoformat(), "acquisition":acquisition(key, records)}
                   for key, url, when in hits]
        outcomes.append({**row, "status":"partial_index" if gaps else "checked_index_only",
                         "gaps":gaps, "dated_rows": dates_count, "in_window_rows":hits_count,
                         "index_sha256":sha256(index_bytes).hexdigest(),
                         "index_read_at":observed.isoformat(), "releases":results})
        post.update(index_sha256=outcomes[-1]["index_sha256"], index_read_at=observed.isoformat())
        if end > deadline:
            post["status"] = "seal_after_deadline"
        elif end == deadline:
            post["status"] = "empty_time_window"
        elif observed <= end:
            post["status"] = "window_not_yet_observable"
        else:
            # Reuse the same bytes, never perform an extra website request.
            upper = min(deadline, observed)
            late, late_gaps, _, late_count = pick_releases(index_bytes, index, prefix, end, upper)
            if observed < deadline:
                late_gaps.append("observed_before_deadline")
            post.update(status="partial_index" if late_gaps else "checked_index_only",
                        observed_through=upper.isoformat(), gaps=late_gaps,
                        in_window_rows=late_count,
                        releases=[{"url":url, "released_at":when.isoformat(),
                                   "acquisition_in_sealed_evidence":acquisition(key,records)}
                                  for key,url,when in late])
    north_america = evidence.get("categories", {}).get("北米経済")
    if isinstance(north_america, dict) and isinstance(north_america.get("records"), list):
        bls_records = acquisition_index(north_america["records"])
        bls_rows = bls_expected(start, end, fetch_index, lambda url: acquisition(canonical(url), bls_records))
        outcomes.extend(bls_rows)
        # Verification of later BLS documents would require extra network work.
        # Do not imply that the pre-seal calendar coverage extends to 19:00.
        post_seal["routes"].extend({"route": row["route"], "category":row["category"],
                                    "index_url":row["index_url"], "status":"not_measured", "releases":None}
                                   for row in bls_rows)
    if raw_prior is None:
        for row in outcomes:
            row.setdefault("gaps", []).append("previous_cutoff_unverified")
            if row["status"] == "checked_index_only":
                row["status"] = "partial_index"
    trace = citation_trace(root / "state" / issue / "issue.json", issue, actual, outcomes)
    return {**base, "status":"scope_limited_audit" if raw_prior else "partial_current_day_only",
            "issue_card_trace": trace,
            "review_queue": review_queue(evidence, outcomes, post_seal["routes"], trace),
            "evidence_sha256":actual,
            "previous_seal_sha256":sha256(raw_prior).hexdigest() if raw_prior else None,
            "window_start_exclusive":start.isoformat(), "window_end_inclusive":end.isoformat(),
            "routes":outcomes, "post_seal_through_deadline":post_seal}
