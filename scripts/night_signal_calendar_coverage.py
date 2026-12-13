"""Verify selected calendar entries against their first-party release documents."""
from datetime import datetime, timezone
from hashlib import sha256
from html.parser import HTMLParser
import re
from urllib.error import URLError
from zoneinfo import ZoneInfo

EASTERN = ZoneInfo("America/New_York")
SERIES = {"Consumer Price Index": "cpi", "Employment Situation": "empsit",
          "Real Earnings": "realer"}


class BLSCalendar(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.cells = None
        self.cell = None
        self.rows = []

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.cells = {}
        if tag == "td" and self.cells is not None:
            for name in ("date", "time", "desc"):
                if name + "-cell" in (dict(attrs).get("class") or "").split():
                    self.cell = name
                    self.cells[name] = []
                    break

    def handle_data(self, data):
        if self.cell:
            self.cells[self.cell].append(data)

    def handle_endtag(self, tag):
        if tag == "td":
            self.cell = None
        if tag == "tr" and self.cells is not None:
            if set(self.cells) == {"date", "time", "desc"}:
                self.rows.append({key: " ".join("".join(words).split())
                                  for key, words in self.cells.items()})
            self.cells = self.cell = None


EMBARGO = re.compile(
    r"embargoed\s+until\s+(?:USDL-\d{2}-\d+\s+)?(\d{1,2}:\d{2})\s*([ap])\.m\.\s*\(ET\)\s+"
    r"([A-Za-z]+,\s+[A-Za-z]+\s+\d{1,2},\s+20\d{2})(?:\s+USDL-\d{2}-\d+)?",
    re.I,
)


def anchored_release(raw, title, when):
    text = raw.decode("ascii", errors="replace")
    if not re.search(r"<h1[^>]*>\s*" + re.escape(title) + r"\s+News Release\s*</h1>", text, re.I):
        return False
    stamps = {
        datetime.strptime(day + " " + hhmm + " " + am_or_pm.upper() + "M",
                          "%A, %B %d, %Y %I:%M %p").replace(tzinfo=EASTERN)
        for hhmm, am_or_pm, day in EMBARGO.findall(text)
    }
    return bool(re.search(r"USDL-\d{2}-\d+", text, re.I)) and stamps == {when}


def bls_expected(start, end, fetch, acquisition):
    """Calendar rows alone are scheduled, not confirmed releases."""
    years = sorted({start.astimezone(EASTERN).year, end.astimezone(EASTERN).year})
    routes = []
    for year in years:
        index = f"https://www.bls.gov/schedule/{year}/home.htm"
        route = {"route": "bls-calendar", "category": "北米経済", "index_url": index}
        parser = BLSCalendar()
        try:
            raw = fetch(index)
            parser.feed(raw.decode("utf-8", errors="strict"))
            parser.close()
        except (URLError, OSError, ValueError) as exc:
            routes.append({**route,"status":"index_unavailable","http_status":getattr(exc,"code",None),
                           "releases":None})
            continue
        expected = set()
        gaps = []
        known = 0
        newest_day = None
        calendar_day = end.astimezone(EASTERN).date()
        for row in parser.rows:
            try:
                observed_day = datetime.strptime(row["date"], "%A, %B %d, %Y").date()
            except ValueError:
                continue
            if observed_day.year != year:
                continue
            newest_day = max(newest_day or observed_day, observed_day)
            name = next((n for n in SERIES if row["desc"].startswith(n + " for ")), None)
            if not name:
                continue
            try:
                when = datetime.strptime(row["date"] + " " + row["time"],
                                         "%A, %B %d, %Y %I:%M %p").replace(tzinfo=EASTERN)
            except ValueError:
                gaps.append("unparseable_calendar_time")
                continue
            known += 1
            if start < when <= end:
                expected.add((when, name))
        if newest_day is None or (year == calendar_day.year and newest_day < calendar_day):
            gaps.append("calendar_rows_do_not_cover_cutoff_date")
        if not known:
            gaps.append("no_known_series_in_calendar")
        if len(expected) > 3:
            gaps.append("document_fetch_bound_reached")
        releases = []
        for when, name in sorted(expected)[:3]:
            url = f"https://www.bls.gov/news.release/archives/{SERIES[name]}_{when:%m%d%Y}.htm"
            try:
                document = fetch(url)
                verified = anchored_release(document, name, when)
                release_hash = sha256(document).hexdigest()
            except (URLError, OSError, ValueError):
                verified = False
                release_hash = None
            if not verified:
                gaps.append("scheduled_release_not_confirmed")
            releases.append({"url":url, "scheduled_at":when.isoformat(), "document_confirmed":verified,"document_sha256":release_hash,
                             "acquisition":acquisition(url) if verified else "unverified_release"})
        routes.append({**route, "status":"partial_index" if gaps else "checked_index_only",
                       "gaps":sorted(set(gaps)),"in_window_rows":len(expected),"releases":releases,
                       "index_sha256":sha256(raw).hexdigest(), "index_read_at":datetime.now(timezone.utc).isoformat()})
    return routes
