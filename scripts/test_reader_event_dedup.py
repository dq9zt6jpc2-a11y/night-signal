"""Trace the actual Dec 4 review, render both reader surfaces, and test nonmatches."""

import copy
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

import night_signal_state as state
from night_signal_reader_events import group_reader_events
from quality_gate import (linked_detail_names, normal_card_blocks,
                          validate_unique_detail_links, validate_unique_display_clusters)

DATE = "2026-12-04"
FIXTURE = "d531eeb8b17300da7ed3d74582dbd0c7b0920fef"
SUPPRESSED = {
    "a06238ba908e", "a9438ad3fb35", "165c3fd00933", "3868f6c42550",
    "a63818e9fd0a", "c7c3f937d11b", "e261b1938be8", "c0b91c9153b0",
}


def git(*args):
    return subprocess.check_output(["git", *args], cwd=state.ROOT)


def fixture(name):
    return json.loads(git("show", f"{FIXTURE}:state/{DATE}/{name}.json"))


class ReaderDedupTests(unittest.TestCase):
    def test_frozen_editor_to_dated_page_and_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            day = root / "state" / DATE
            day.mkdir(parents=True)
            for name in ("evidence.json", "issue.json"):
                (day/name).write_bytes(git("show", f"{FIXTURE}:state/{DATE}/{name}"))
            issue = json.loads((day/"issue.json").read_bytes())
            review, packet, receipt = (fixture(name) for name in
                                       ("editor_review", "editor_packet", "plus_review_receipt"))
            actual = {(row["request_id"], event["event_id"]): event
                      for row in review["responses"] for event in row["response"]["events"]}
            expected = {(row["request_id"], event["id"])
                        for row in packet["requests"] for event in row["payload"]["events"]}
            self.assertEqual(set(actual), expected)
            self.assertEqual(len(actual), 142)
            self.assertEqual(len(issue["pending_editorial_events"]), 52)
            self.assertEqual(receipt["published_cards"], 84)
            visible, groups = group_reader_events(DATE, issue["cards"])
            self.assertEqual(len(visible), 76)
            self.assertEqual(len(groups), 3)
            self.assertEqual({slug.split("-")[1] for group in groups
                              for slug in group["related"]}, SUPPRESSED)
            titles = {card["detail"]["slug"]: card["title"] for card in issue["cards"]}
            accepted_titles = {item["title"]: key for key, event in actual.items()
                               if event["decision"] == "publish" for item in event["items"]}
            for group in groups:
                member_keys = {accepted_titles[titles[slug]]
                               for slug in [group["lead"], *group["related"]]}
                self.assertEqual(len(member_keys), 1 + len(group["related"]))
            rendered = state.generate_issue(day/"issue.json", root, write_marker=False)
            self.assertEqual((rendered["cards"], rendered["display_cards"]), (84, 76))
            dated = Path(rendered["sample_html"]).read_text()
            import sync_site
            sync_site.ISSUE_DATE = DATE
            reader_root = sync_site.rewrite_root_links(dated)
            for page in (dated, reader_root):
                self.assertEqual(len(normal_card_blocks(page)), 76)
                validate_unique_detail_links("Dec 4 replay", page)
                validate_unique_display_clusters("Dec 4 replay", page)
            links = linked_detail_names(DATE, reader_root, dated)
            self.assertEqual(links - {"policy.html"}, {card["detail"]["slug"] for card in issue["cards"]})
            self.assertTrue(all((root/"details"/slug).is_file() for slug in links - {"policy.html"}))
            self.assertIn("未確認の見通しを含む", dated)
            self.assertIn("CursorをGrok Buildにブランド変更", dated)

    def test_no_fuzzy_merges_or_historical_rewrite(self):
        cards = fixture("issue")["cards"]
        base = next(card for card in cards if "旧Cursor向けモデル提供をSpaceXSI" in card["title"])
        rename = {**copy.deepcopy(base), "title": "SpaceX、CursorをGrok Buildにブランド変更"}
        new_deal = {**copy.deepcopy(base), "source_published_date": "2026-12-05"}
        for candidate in (rename, new_deal):
            self.assertEqual(group_reader_events(DATE, [base, candidate]), ([base, candidate], []))
        self.assertEqual(group_reader_events("2026-12-03", cards), (cards, []))

    def test_generic_exact_proof_not_url_or_title_only(self):
        def row(slug, title, url):
            return {"title": title, "section_id": "honda", "source_published_date": DATE,
                    "detail": {"slug": slug, "sources": [{"url": url}]}}
        a = row("a", "Honda、新型EVを発売", "https://example.com/a?item=1")
        b = row("b", "Honda、新型EVを発売。", "https://example.com/a?item=1&utm_source=feed")
        c = row("c", "Honda、新型EVを発売", "https://example.com/a?item=2")
        d = row("d", "Honda、新型EVの発売を延期", "https://example.com/a?item=1")
        visible, groups = group_reader_events(DATE, [a, b, c, d])
        self.assertEqual([r["detail"]["slug"] for r in visible], ["a", "c", "d"])
        self.assertEqual(groups[0]["related"], ["b"])


if __name__ == "__main__":
    unittest.main()
