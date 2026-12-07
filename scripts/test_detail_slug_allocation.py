#!/usr/bin/env python3
"""A shared headline cannot overwrite an independently supported detail record."""
from copy import deepcopy
import unittest

from night_signal_plus_editor import allocate_unique_detail_slugs
from night_signal_state import validate_reader_title_uniqueness

DATE = "2026-12-07"
BASE = f"auto-855740cacb97-{DATE}.html"


def card(source, *, slug=BASE):
    return {"category": "Example", "section_id": "example", "source_published_date": DATE,
            "title": "Same title",
            "summary": f"Facts from {source}",
            "detail": {"slug": slug, "sources": [{"url": f"https://example.org/{source}"}]}}


class DetailSlugAllocation(unittest.TestCase):
    def test_different_evidence_is_preserved_without_global_renaming(self):
        cards = [card("b"), card("a"), card("unique", slug=f"auto-else-{DATE}.html")]
        before = deepcopy(cards)
        resolved = allocate_unique_detail_slugs(cards, DATE)
        self.assertEqual(cards, before)
        self.assertEqual(len({c["detail"]["slug"] for c in resolved}), len(cards))
        self.assertEqual(resolved[-1], cards[-1])
        self.assertEqual(resolved, list(reversed(allocate_unique_detail_slugs(cards[::-1], DATE))))
        for old, new in zip(cards, resolved):
            self.assertEqual({**new, "detail": {**new["detail"], "slug": old["detail"]["slug"]}}, old)

    def test_published_links_are_stable_across_add_or_remove(self):
        original = [card("z")]
        added = [card("a"), *original]
        revised = allocate_unique_detail_slugs(added, DATE, original)
        self.assertEqual(revised[-1], original[0])
        self.assertEqual(allocate_unique_detail_slugs(added[:1], DATE, revised), revised[:1])

    def test_identical_payloads_do_not_overwrite_before_event_grouping(self):
        cards = [card("a"), card("a"), card("a")]
        paths = [c["detail"]["slug"] for c in allocate_unique_detail_slugs(cards, DATE)]
        self.assertEqual(len(set(paths)), len(cards))
        self.assertTrue(all(path.endswith(f"-{DATE}.html") for path in paths))

    def test_title_gate_uses_grouped_reader_projection_not_raw_source_records(self):
        one = card("a")
        two = {**card("a"), "section_id": "second", "category": "Second"}
        validate_reader_title_uniqueness(DATE, allocate_unique_detail_slugs([one, two], DATE))
        two["detail"]["sources"][0]["url"] = "https://example.org/independent-event"
        with self.assertRaises(SystemExit):
            validate_reader_title_uniqueness(DATE, allocate_unique_detail_slugs([one, two], DATE))

    def test_single_card_and_malformed_url_validation_unchanged(self):
        for value in (card("a"), card("a", slug="bad.html")):
            self.assertEqual(allocate_unique_detail_slugs([value], DATE), [value])


if __name__ == "__main__":
    unittest.main()
