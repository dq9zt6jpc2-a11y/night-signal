"""Independent observation, collection cutoff, and acquisition are distinct."""
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from night_signal_independent_coverage import from_sealed, pick_releases, ROUTES, instant
from night_signal_calendar_coverage import bls_expected, anchored_release

DAY = "2026-12-12"
PRIOR = "2026-12-11"
FROZEN = "41a9986fc5077719c05fca454e1f00ad1f02ffe3"
ROOT = Path(__file__).resolve().parents[1]
INDEX = ROUTES[0][2]
ARTICLE = "https://openai.com/index/introducing-gpt-6-3-astra/"
def link(path, when):
    return f'<a href="{path}"><time datetime="{when}"></time></a>'

def markup(*items):
    return ("<!doctype html><html>" + "".join(items) + "</html>").encode()

REAL_RELEASE_INDEX_SHAPE = markup(
    link("/index/introducing-gpt-6-3-astra/", "2026-12-11T19:00:00.000Z"),
    link("/index/introducing-gpt-6-2-astra-sol/", "2026-11-17T17:45:00.000Z"),
)

class IndependentCoverageTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.sealed = self.root / "state" / DAY / "evidence.json"
        self.sealed.parent.mkdir(parents=True)
        self.prior = self.root / "state" / PRIOR / "evidence.json"
        self.prior.parent.mkdir()
        self.prior.write_text(json.dumps({"issue_date":PRIOR,"checked_at_jst":PRIOR+"T13:26:28+09:00"}))

    def write(self, records, other_records=()):
        self.sealed.write_text(json.dumps({"issue_date":DAY, "checked_at_jst":DAY+"T13:23:01+09:00",
            "categories":{"OpenAI":{"records":records},"Other":{"records":list(other_records)}}}))

    def run_audit(self, content=REAL_RELEASE_INDEX_SHAPE):
        digest = hashlib.sha256(self.sealed.read_bytes()).hexdigest()
        return from_sealed(self.root, DAY, digest, fetch_index=lambda _:content)

    def test_missing_prior_keeps_midnight_and_marks_gap(self):
        self.write([])
        self.prior.unlink()
        result = self.run_audit(markup(
            link("/index/midnight/", DAY+"T00:00:00+09:00"),
            link("/index/earlier/", PRIOR+"T23:59:59+09:00")))
        self.assertEqual(result["status"], "partial_current_day_only")
        self.assertIsNone(result["previous_seal_sha256"])
        row = result["routes"][0]
        self.assertIn("previous_cutoff_unverified", row["gaps"])
        self.assertEqual(row["status"], "partial_index")
        self.assertEqual([r["url"] for r in row["releases"]], ["https://openai.com/index/midnight/"])
        self.assertEqual(result["issue_card_trace"]["status"], "unverified_issue_cards")

    def test_only_bound_cards_supply_citations(self):
        self.write([])
        digest = hashlib.sha256(self.sealed.read_bytes()).hexdigest()
        for category, url, bound, expected in [
            ("OpenAI", ARTICLE, True, "same_category"),
            ("Other", ARTICLE, True, "other_category"),
            ("OpenAI", ARTICLE+"extra", True, "no_direct_citation"),
            ("OpenAI", ARTICLE, False, "unverified_issue_cards"),
        ]:
            self.sealed.with_name("issue.json").write_text(json.dumps({
                "issue_date": DAY, "coverage_manifest": {"date": DAY,
                    "evidence_sha256": digest if bound else "old"},
                "cards": [{"category":category, "detail":{"sources":[{"url":url}]}}]}))
            trace = self.run_audit()["issue_card_trace"]
            if bound:
                self.assertEqual(trace["matches"][0]["status"], expected)
                self.assertEqual(trace["reader_delivery"], "not_measured")
            else:
                self.assertEqual(trace["status"], expected)

    def test_replay_verified_official_release_against_frozen_real_evidence(self):
        for day, target in [(DAY, self.sealed),(PRIOR,self.prior)]:
            target.write_bytes(subprocess.check_output(
                ["git","show",f"{FROZEN}:state/{day}/evidence.json"],cwd=ROOT))
        result = self.run_audit()
        self.assertEqual(result["routes"][0]["releases"],
                         [{"url":ARTICLE,"released_at":"2026-12-11T19:00:00+00:00",
                           "acquisition":"release_url_absent"}])
        self.assertEqual(result["candidate_and_reader_matching"],"not_measured")
        self.assertEqual(result["independent_web_coverage"], "not_proven")

    def test_previous_cutoff_exclusive_current_inclusive_and_no_future_leak(self):
        self.write([])
        result = self.run_audit(markup(
            link("/index/already-in-prior/", PRIOR+"T13:26:28+09:00"),
            link("/index/on-final-cutoff/", DAY+"T13:23:01+09:00"),
            link("/index/past-final-cutoff/", DAY+"T13:23:02+09:00")))
        self.assertEqual(result["routes"][0]["status"],"checked_index_only")
        self.assertEqual([x["url"].split("/")[-2] for x in result["routes"][0]["releases"]],
                         ["on-final-cutoff"])

    def test_postseal_window_reuses_index_and_preserves_deadline_boundary(self):
        self.write([])
        urls = []
        listing = markup(link("/index/on-seal/", DAY+"T13:23:01+09:00"),
                         link("/index/after-seal/", DAY+"T13:23:02+09:00"),
                         link("/index/on-deadline/", DAY+"T19:00:00+09:00"),
                         link("/index/after-deadline/", DAY+"T19:00:01+09:00"))
        digest = hashlib.sha256(self.sealed.read_bytes()).hexdigest()
        result = from_sealed(self.root, DAY, digest,
            fetch_index=lambda url: (urls.append(url) or listing),
            now=lambda: instant(DAY+"T19:15:00+09:00"))
        self.assertEqual(urls,[INDEX])
        self.assertTrue(result["routes"][0]["releases"][0]["url"].endswith("on-seal/"))
        post = result["post_seal_through_deadline"]
        self.assertEqual(post["candidate_and_reader_matching"],"not_measured")
        self.assertEqual({x["url"].split("/")[-2] for x in post["routes"][0]["releases"]},
                         {"after-seal","on-deadline"})
        self.assertEqual(result["routes"][0]["index_sha256"],post["routes"][0]["index_sha256"])

    def test_before_deadline_never_claims_future_postseal_observation(self):
        self.write([])
        listing = markup(link("/index/on-seal/", DAY+"T13:23:01+09:00"),
                         link("/index/not-yet/", DAY+"T18:00:01+09:00"))
        digest = hashlib.sha256(self.sealed.read_bytes()).hexdigest()
        result = from_sealed(self.root, DAY, digest, fetch_index=lambda _:listing,
            now=lambda: instant(DAY+"T18:00:00+09:00"))
        row = result["post_seal_through_deadline"]["routes"][0]
        self.assertEqual((row["status"],row["gaps"],row["releases"]),
            ("partial_index",["observed_before_deadline"],[]))

    def test_date_only_inside_window_is_not_a_missing_article_claim(self):
        self.write([])
        result = self.run_audit(markup(
            link("/index/unknown-time/", PRIOR),
            link("/index/old-date-only/", "2026-11-18"),
            link("/index/old-with-time/", "2026-11-18T18:00:00Z")))
        row = result["routes"][0]
        self.assertEqual(row["status"],"partial_index")
        self.assertIn("ambiguous_index_release_dates",row["gaps"])
        self.assertEqual(row["releases"],[])

    def test_unsupported_relative_origin_and_query_are_excluded(self):
        self.write([])
        listing = markup(
            link("https://openai.com.example/index/foreign/", PRIOR+"T19:00:00Z"),
            link("/index/other?variant=yes", PRIOR+"T19:00:00Z"),
            link("javascript:bad", PRIOR+"T19:00:00Z"))
        row = self.run_audit(listing)["routes"][0]
        self.assertEqual(row["status"],"partial_index")
        self.assertEqual(row["releases"],[])

    def test_unreachable_index_is_not_zero_missing(self):
        self.write([])
        digest = hashlib.sha256(self.sealed.read_bytes()).hexdigest()
        def unavailable(url):
            raise HTTPError(url, 429, "rate limit", None, None)
        row = from_sealed(self.root, DAY, digest, fetch_index=unavailable)["routes"][0]
        self.assertEqual(row["status"],"index_unavailable")
        self.assertIsNone(row["releases"])
        self.assertEqual(row["http_status"],429)

    def test_wrong_seal_never_performs_network_read(self):
        self.write([])
        def forbidden(_):
            self.fail("unbound evidence should not start a capture")
        self.assertEqual(from_sealed(self.root, DAY, "not-real", fetch_index=forbidden)["status"],
                         "unbound_sealed_evidence")

    def test_categories_and_material_body_are_not_interchangeable(self):
        self.write([], [{"url":ARTICLE,"observed":True}])
        self.assertEqual(self.run_audit()["routes"][0]["releases"][0]["acquisition"],"release_url_absent")
        for observed, depth, expected in ((False,"none","release_attempted_not_observed"),
                                           (True,"headline","release_present_no_material_body"),
                                           (True,"body","release_present_material_body")):
            self.write([{"publisher_url":ARTICLE.rstrip("/"),"observed":observed,
                         "title":"GPT-6.3 Astra"}])
            with patch("night_signal_independent_coverage.record_evidence_depth",return_value=depth):
                self.assertEqual(self.run_audit()["routes"][0]["releases"][0]["acquisition"],expected)

    def test_bounded_overflow_and_conflicting_release_dates_never_pass(self):
        self.write([])
        listing = markup(
            link("/index/conflict/", PRIOR+"T19:00:00Z"),
            link("/index/conflict/", PRIOR+"T20:00:00Z"),
            *[link(f"/index/product-{i}/", PRIOR+"T21:00:00Z") for i in range(51)])
        row = self.run_audit(listing)["routes"][0]
        self.assertIn("ambiguous_index_release_dates",row["gaps"])
        self.assertIn("in_window_results_exceed_reporting_bound",row["gaps"])
        self.assertIn("index_does_not_reach_start_of_window",row["gaps"])
        self.assertEqual(len(row["releases"]),50)
        self.assertEqual(row["in_window_rows"],51)

class BLSCategoryTest(unittest.TestCase):
    def setUp(self):
        self.start = instant("2026-12-10T20:15:15+09:00")
        self.end = instant("2026-12-11T13:26:28+09:00")
        self.day = "Thursday, December 10, 2026"
        self.calendar = (
            '<tr><td class="date-cell">' + self.day + '</td><td class="time-cell">08:30 AM</td>'
            '<td class="desc-cell"><strong>Consumer Price Index</strong> for November 2026</td></tr>'
            '<tr><td class="date-cell">' + self.day + '</td><td class="time-cell">08:30 AM</td>'
            '<td class="desc-cell"><strong>Real Earnings</strong> for November 2026</td></tr>'
        ).encode()

    def release(self, name, clock="8:30", reverse=False):
        leader = "USDL-26-1764 " if reverse else ""
        trailer = "" if reverse else " USDL-26-1764"
        return (f"<h1>{name} News Release</h1><PRE>Transmission embargoed until {leader}"
                f"{clock} a.m. (ET) {self.day}{trailer}\n</PRE>").encode() + bytes([150])

    def test_actual_header_order_variants_and_non_utf8_after_header(self):
        when = instant("2026-12-10T08:30:00-05:00")
        self.assertTrue(anchored_release(self.release("Consumer Price Index"), "Consumer Price Index", when))
        self.assertTrue(anchored_release(self.release("Real Earnings", reverse=True), "Real Earnings", when))
        self.assertFalse(anchored_release(self.release("Real Earnings"), "Consumer Price Index", when))
        self.assertFalse(anchored_release(self.release("Consumer Price Index", "9:30"), "Consumer Price Index", when))

    def test_calendar_needs_document_before_calling_it_missing(self):
        seen = []
        def fetch(url):
            seen.append(url)
            if "/schedule/" in url:
                return self.calendar
            if "/cpi_" in url:
                return self.release("Consumer Price Index")
            raise HTTPError(url, 404, "not yet available", None, None)
        rows = bls_expected(self.start, self.end, fetch, lambda _: "release_url_absent")
        self.assertEqual(len(seen), 3)
        self.assertEqual(rows[0]["status"], "partial_index")
        self.assertEqual(rows[0]["releases"][0]["acquisition"], "release_url_absent")
        self.assertEqual(rows[0]["releases"][1]["acquisition"], "unverified_release")

    def test_nonmatching_header_or_published_date_never_becomes_proof(self):
        found = bls_expected(self.start, self.end,
                             lambda url:self.calendar if "/schedule/" in url else self.release("Consumer Price Index","9:30"),
                             lambda _: self.fail("do not compare an unverified release"))
        self.assertTrue(all(r["acquisition"]=="unverified_release" for r in found[0]["releases"]))

    def test_calendar_only_examines_releases_before_the_exact_cutoff(self):
        count = []
        def fetch(url):
            count.append(url)
            return self.calendar
        before_east = instant("2026-12-10T22:29:59+09:00")
        rows = bls_expected(self.start, before_east, fetch, lambda _: self.fail("too late"))
        self.assertEqual(len(count), 1)
        self.assertEqual(rows[0]["releases"], [])


class IndependentQueueTest(unittest.TestCase):
    def test_multifield_one_read_and_phase_diagnostics(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            day = "2026-12-31"
            paths = ["research", "safety", "engineering", "company", "product", "late"]
            urls = ["https://openai.com/index/"+p+"/" for p in paths]
            raw = markup(link("/index/old/", "2026-12-28T00:00:00Z"),
                         *(link(url, day+("T18:30:00" if i==5 else "T11:00:00")+"+09:00")
                           for i, url in enumerate(urls)), '<a href="/index/undated/">News</a>')
            records = [{"url": urls[2], "observed": False},
                       {"url": urls[3], "observed": True, "title": "short"},
                       {"url": urls[4], "observed": True, "title": "body"}]
            for d in ("2026-12-30", day):
                folder = root / "state" / d
                folder.mkdir(parents=True)
                data = json.dumps({"issue_date": d, "checked_at_jst": d+"T13:00:00+09:00",
                    "categories": {"OpenAI": {"records": records},
                                   "Other": {"records": [{"url": urls[1]}]}}}).encode()
                (folder / "evidence.json").write_bytes(data)
            calls = []
            with patch("night_signal_independent_coverage.record_evidence_depth",
                       side_effect=lambda _, r: r["title"]):
                result = from_sealed(root, day, hashlib.sha256(data).hexdigest(),
                    fetch_index=lambda url: calls.append(url) or raw,
                    now=lambda: instant(day+"T19:05:00+09:00"))
            self.assertEqual(calls, ["https://openai.com/news/?display=list"])
            queue = result["review_queue"]
            self.assertIn("release_link_without_timestamp", queue["unresolved_windows"][0]["gaps"])
            self.assertEqual([x["action"] for x in queue["leads"]],
                             ["check_body", "check_fetch", "check_editorial_disposition",
                              "check_discovery", "check_category_mapping", "check_next_collection"])
            self.assertEqual(queue["leads"][-1]["window"], "after_seal")


if __name__ == "__main__":
    unittest.main()
