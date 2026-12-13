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

if __name__ == "__main__":
    unittest.main()
