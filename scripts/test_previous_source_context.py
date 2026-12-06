#!/usr/bin/env python3
"""A prior source/date match supplies context, never a novelty verdict."""
from __future__ import annotations

import unittest
from unittest.mock import patch

import night_signal_editor as editor
from night_signal_independent_editor import repeats_previous_issue

URL = "https://league.example/game_detail/?ScheduleKey=506614&tab=4"
DATE = "2026-12-04"
TITLE = "ホーム対アウェーの試合結果"
PRIOR = {
    "date": "2026-12-05",
    "title": "クラブA、クラブBに71対83で敗戦",
    "summary": "クラブAは71対83で敗戦した。",
    "_source_anchors": [(URL, DATE)],
}


class SameSourceHistory(unittest.TestCase):
    def match(self, previous, **record):
        with patch.object(editor.core, "record_evidence_depth", return_value=record.pop("depth", "body")):
            return editor.matching_previous_updates(
                [TITLE], previous, records=[{"url": URL, "published_date": DATE, **record}],
            )

    def test_exact_dated_body_context_survives_new_headline(self):
        self.assertEqual([], editor.matching_previous_updates([TITLE], [PRIOR]))
        self.assertEqual([PRIOR], self.match([PRIOR]))

    def test_different_games_and_updated_publication_dates_are_not_anchors(self):
        self.assertEqual([], self.match([PRIOR], url=URL.replace("506614", "506615")))
        self.assertEqual([], self.match([PRIOR], published_date="2026-12-05"))

    def test_headline_only_and_ambiguous_prior_are_not_anchors(self):
        self.assertEqual([], self.match([PRIOR], depth="headline"))
        self.assertEqual([], self.match([PRIOR, {**PRIOR, "title": "別の話"}]))

    def test_novel_facts_still_prevent_automatic_repeat_classification(self):
        def result(points):
            return {"decision": "publish", "items": [{"summary_points": [{"text": text} for text in points]}]}
        context = self.match([PRIOR])
        old = "クラブAは71対83で敗戦した。"
        self.assertTrue(repeats_previous_issue(result([old]), context))
        self.assertFalse(repeats_previous_issue(result([old, "主催者は追加で500万円の制裁金を発表した。"]), context))


if __name__ == "__main__":
    unittest.main()
