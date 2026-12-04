"""Replay the actual Dec 4 packet, render both reader surfaces, and test nonmatches."""

import copy
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

import night_signal_plus_editor as importer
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
            inputs = ("editor_packet.json", "editor_review.json", "evidence.json")
            for name in git("ls-tree", "-r", "--name-only", FIXTURE, "state").decode().splitlines():
                parts = name.split("/")
                if not ((parts[1] < DATE and parts[-1] == "issue.json") or
                        (parts[1] == DATE and parts[-1] in inputs)):
                    continue
                dest = root / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(git("show", f"{FIXTURE}:{name}"))
            day = root / "state" / DATE
            receipt = importer.apply_review(DATE, evidence_path=day/"evidence.json",
                                            review_path=day/"editor_review.json", state_root=root/"state")
            self.assertEqual((receipt["candidate_events"], receipt["published_cards"],
                              receipt["pending_events"], receipt["excluded_events"],
                              receipt["reader_update_cards"]), (142, 84, 52, 6, 76))
            self.assertEqual(len(receipt["reader_duplicate_groups"]), 3)
            self.assertEqual({slug.split("-")[1] for group in receipt["reader_duplicate_groups"]
                              for slug in group["related"]}, SUPPRESSED)
            for group in receipt["reader_duplicate_groups"]:
                self.assertTrue(all(len(keys) == 1 for keys in group["events_by_slug"].values()))
            issue = json.loads((day/"issue.json").read_bytes())
            self.assertEqual(issue["cards"], fixture("issue")["cards"])
            self.assertEqual(issue["pending_editorial_events"], fixture("issue")["pending_editorial_events"])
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
