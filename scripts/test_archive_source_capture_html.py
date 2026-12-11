#!/usr/bin/env python3
"""Read-only historical HTML capture, using a simulated opt-in and publisher response."""

import hashlib
import subprocess
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import night_signal_archive_source_capture as capture

ROOT = Path(__file__).resolve().parents[1]
CATEGORY = "アジア経済"
URL = "https://www.cypremos.com/jp/news/463/"
ISSUE = "2026-12-05"
FROZEN_COMMIT = "78ff1ad843cb34784ff9cb8fe872e2f0e4f676a9"
MOCK_LATER = datetime.fromisoformat("2026-12-06T00:05:00+09:00")
MOCK_SAME_DAY = datetime.fromisoformat("2026-12-05T23:59:00+09:00")
PROFILE = {"path_prefix": "/jp/news/", "body_class": "bl_article",
           "date_class": "date", "date_parent_class": "heading"}
PUBLISHER = {"url": "https://www.cypremos.com/jp/news/", "source_class": "official",
             "source_role": "official_primary", "historical_html_capture": PROFILE}
REGISTRY = {"categories": {CATEGORY: [PUBLISHER]}}
MIME = "text/html; charset=UTF-8"
START, END = "Partnership announcement.", "About the publisher."
BODY = (f"<p>{START} The Astemo subsidiary entered a collaboration on SDV software development.</p>"
        "<p>The parties will work with partners in インド and seek opportunities to improve the quality "
        "and productivity of their vehicle software development.</p>"
        f"<h2>{END}</h2><p>Company background is not part of the reviewed section.</p>")


def html(*, body=BODY, date="2026年12月4日", title="Astemo publishes SDV update in インド",
         meta="", canonical=URL.rstrip("/")):
    return (f'<html><head><link rel="canonical" href="{canonical}">{meta}</head><body><main>'
            f'<nav><p>{START} Decoy story, Dec 10. {END}</p></nav>'
            f'<div class="heading"><date class="date">{date}</date><h1>{title}</h1></div>'
            f'<div class="bl_article">{body}<aside><p>Sidebar-only text and stale items.</p></aside></div>'
            '</main></body></html>').encode()


def frozen_hashes():
    # Archive state can be pruned from HEAD; the immutable source commit is
    # the fixture and must remain available in the git history.
    return {
        name: hashlib.sha256(subprocess.check_output(
            ["git", "show", f"{FROZEN_COMMIT}:state/{ISSUE}/{name}"], cwd=ROOT
        )).hexdigest()
        for name in capture.recovery.NAMES
    }


def checkout_state():
    paths = [ROOT / ".night-signal-issue-date"]
    paths.extend(ROOT / "state" / ISSUE / name for name in capture.recovery.NAMES)
    return {path: path.read_bytes() if path.exists() else None for path in paths}


def request():
    return dict(contract=capture.CONTRACT, issue_date=ISSUE, source_commit=FROZEN_COMMIT,
                request_id="asia-01-ea7cde1088ed2cfb", event_id="g008", category=CATEGORY,
                url=URL, published_date="2026-12-04", section_start=START, section_end=END,
                event_anchors=["Astemo", "SDV", "インド"], base_sha256=frozen_hashes())


class ArchiveHtmlCaptureTest(unittest.TestCase):
    def test_readonly_receipt_bound_to_real_frozen_event_with_simulated_transport_and_time(self):
        spec = request()
        before = checkout_state()
        with tempfile.TemporaryDirectory() as tmp, patch.object(
            capture.core, "load_object", return_value=REGISTRY,
        ), patch.object(capture.recovery, "direct_source_bytes", return_value=(html(), MIME, URL)) as transport:
            output = Path(tmp)/"capture"
            receipt = capture.capture(ROOT, spec, output, now=MOCK_LATER)
            self.assertFalse(receipt["production_changed"])
            self.assertFalse(receipt["reader_publication_verified"])
            self.assertEqual(receipt["published_date"], "2026-12-04")
            self.assertEqual(receipt["acquired_at_jst"], MOCK_LATER.isoformat())
            self.assertEqual(receipt["base_sha256"], spec["base_sha256"])
            self.assertEqual(receipt["extracted_sha256"], hashlib.sha256((output/"source.txt").read_bytes()).hexdigest())
            self.assertNotIn("Decoy", (output/"source.txt").read_text())
            self.assertNotIn("Sidebar", (output/"source.txt").read_text())
            self.assertNotIn("Companybackground", receipt["section"])
            with self.assertRaisesRegex(ValueError, "after the original issue date"):
                capture.capture(ROOT, spec, Path(tmp)/"same-day", now=MOCK_SAME_DAY)
            self.assertEqual(transport.call_count, 1)
        self.assertEqual(checkout_state(), before)

    def extract(self, raw, *, publisher=PUBLISHER, requested=URL, resolved=URL):
        return capture.extract_historical_html(raw, MIME, requested, resolved, publisher)

    def test_semantic_article_and_machine_published_timestamp(self):
        meta = '<meta property="article:published_time" content="2026-12-03T16:30:00Z">'
        raw = html(date="", meta=meta).replace(b'<div class="bl_article">', b'<article>').replace(
            b"</aside></div>", b"</aside></article>")
        text, published = self.extract(raw, publisher={**PUBLISHER, "historical_html_capture": {"path_prefix": "/jp/news/"}})
        self.assertEqual(published.isoformat(), "2026-12-04")
        self.assertIn("SDV software development", text)

    def test_non_article_navigation_hidden_and_title_only_are_not_evidence(self):
        for page in (
            html(body=""),
            html().replace(b'bl_article', b'article-teaser'),
            html(body='<h1>' + "A publisher headline with SDV and Astemo. " * 5 + "</h1>"),
            html(body='<div hidden>' + BODY + '</div>'),
        ):
            with self.subTest(page=page), self.assertRaises(ValueError):
                self.extract(page)

    def test_unmarked_update_and_conflicting_date_do_not_establish_publication(self):
        updated = '<meta property="article:modified_time" content="2026-12-04T01:00:00Z">'
        for page in (
            html(date="", meta=updated),
            html(date="更新日 2026年12月4日"),
            html(date="2026年12月4日", meta='<meta property="article:published_time" content="2026-12-05T00:00:00Z">'),
            html().replace(b'class="heading"', b'class="related"'),
        ):
            with self.subTest(page=page), self.assertRaisesRegex(ValueError, "publication date"):
                self.extract(page)
        self.assertEqual(self.extract(html(meta=updated))[1].isoformat(), "2026-12-04")

    def test_only_registered_exact_publisher_document_can_be_captured(self):
        for kwargs in (
            {"publisher": {k: v for k, v in PUBLISHER.items() if k != "historical_html_capture"}},
            {"publisher": {**PUBLISHER, "url": "https://cypremos.com/jp/news/"}},
            {"resolved": "https://www.cypremos.com/jp/news/42"},
            {"requested": "https://www.cypremos.com/jp/news/../elsewhere"},
        ):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                self.extract(html(), **kwargs)
        with self.assertRaisesRegex(ValueError, "canonical URL"):
            self.extract(html(canonical="https://www.cypremos.com/jp/news/42"))

    def test_wrong_page_or_frozen_anchor_cannot_emit_a_receipt(self):
        spec = request()
        with tempfile.TemporaryDirectory() as tmp, patch.object(capture.core, "load_object", return_value=REGISTRY):
            for patch_request, page, pattern in (
                ({"published_date": "2026-12-05"}, html(), "publication date mismatch"),
                ({}, html(body=BODY.replace("インド", "三重")), "does not match original event"),
                ({"event_anchors": ["Astemo", "fictional"]}, html(), "doesn't match the frozen event"),
                ({"base_sha256": {}}, html(), "frozen source artifacts changed"),
            ):
                output = Path(tmp)/"bad"
                with self.subTest(patch_request=patch_request), patch.object(
                    capture.recovery, "direct_source_bytes", return_value=(page, MIME, URL),
                ), self.assertRaisesRegex(ValueError, pattern):
                    capture.capture(ROOT, {**spec, **patch_request}, output, now=MOCK_LATER)
                self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
