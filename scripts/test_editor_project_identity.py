#!/usr/bin/env python3
"""Offline regressions for project identity, independent of retrieval or date gates."""

import itertools
import unittest
from unittest.mock import patch

import night_signal_editor as editor


CATEGORY = {"label": "北米経済"}
GOOGLE = "https://blog.google/innovation-and-ai/infrastructure-and-cloud/global-network/"


def record(title, lead, slug, *, host=GOOGLE, role="primary_or_official", published="2026-12-03"):
    # Reproduce a date-window-equivalent pair without changing real historical dates.
    return dict(title=title, excerpt=lead, url=host + slug, source_role=role,
                source_class="official", published_date=published,
                watch_topic_ids=["ai_infrastructure"])


GA = record(
    "We’re announcing new energy, infrastructure, and community investments in Columbia County, Georgia.",
    "Today, we’re announcing a $17 billion investment to develop a new data center campus in Columbia County, Georgia. "
    "The investment will deliver thousands of construction jobs and 450 long-term operational roles.",
    "columbia-county-georgia/",
)
WY = record(
    "Investing in Wyoming’s infrastructure, energy and workforce",
    "We’re building our first data center in Wyoming, representing a $17 billion investment in the Cowboy State. "
    "Google is making a long-term $17 billion investment in the Cowboy State, designed to deliver lasting benefits "
    "for Laramie County families and businesses.",
    "wyoming-data-center/",
)
GA_REPHRASED = record(
    "Google invests $17 billion in a new data center campus in Georgia",
    GA["excerpt"], "georgia-project/",
)
MIRROR = record(
    "Google invests $17 billion in a new data center campus in Georgia",
    GA["excerpt"], "data-center/", host="https://example.com/", role="syndicated_media",
)


class ProjectIdentityTest(unittest.TestCase):
    def test_actual_wyoming_release_was_not_in_december_5_issue_window(self):
        self.assertTrue(editor.core.valid_date("2026-12-03", "2026-12-05"))
        self.assertFalse(editor.core.valid_date("2026-11-06", "2026-12-05"))

    def test_equal_investment_two_different_projects_survive_existing_semantic_match(self):
        self.assertNotEqual(editor.core.record_cluster_key(GA), editor.core.record_cluster_key(WY))
        self.assertTrue(editor.records_describe_same_information(GA, WY))
        self.assertEqual(("blog.google", "georgia"), editor.official_data_center_project_site(GA))
        self.assertEqual(("blog.google", "wyoming"), editor.official_data_center_project_site(WY))
        for strict_actions in (False, True):
            groups = editor.semantically_merge_event_groups(CATEGORY, [[GA], [WY]], strict_actions=strict_actions)
            self.assertEqual(2, len(groups))
            self.assertCountEqual([GA["url"], WY["url"]], [g[0]["url"] for g in groups])

    def test_same_event_source_and_different_publisher_still_merge(self):
        self.assertTrue(editor.records_describe_same_information(GA, GA_REPHRASED))
        self.assertTrue(editor.records_describe_same_information(GA_REPHRASED, MIRROR))
        groups = editor.semantically_merge_event_groups(CATEGORY, [[GA], [GA_REPHRASED], [MIRROR]])
        self.assertEqual(1, len(groups))
        self.assertEqual(3, len(groups[0]))

    def test_ambiguity_or_context_does_not_create_a_project_identity(self):
        cases = [
            {**WY, "title": "A $17 billion infrastructure investment"},
            {**WY, "title": "Google invests in data centers in Wyoming and Georgia"},
            {**WY, "excerpt": WY["excerpt"] + " We are building a first data center in Utah."},
            {**WY, "excerpt": "Our new Wyoming office will serve an existing data center and the electric grid."},
            {**WY, "excerpt": "Building new data centers in Wyoming over the next decade."},
            {**WY, "source_role": "journalism"},
            {**WY, "source_class": "discovered_media"},
        ]
        for candidate in cases:
            with self.subTest(candidate=candidate):
                self.assertIsNone(editor.official_data_center_project_site(candidate))

    def test_registered_host_cannot_upgrade_missing_or_untrusted_record_provenance(self):
        for untrusted in (
            {**WY, "source_role": "journalism"},
            {**WY, "source_class": "discovered_media"},
            {k: v for k, v in WY.items() if k not in {"source_role", "source_class"}},
        ):
            with self.subTest(record=untrusted), patch.object(
                editor.core, "effective_source_role", return_value="primary_or_official",
            ), patch.object(editor.core, "effective_source_class", return_value="official"):
                self.assertIsNone(editor.official_data_center_project_site(untrusted))

    def test_ambiguous_bridge_cannot_connect_contradictory_official_projects(self):
        bridge = {**GA, "title": "Google plans a $17 billion infrastructure expansion"}
        with patch.object(editor, "records_describe_same_information", return_value=True):
            for variant in itertools.permutations((GA, WY, bridge)):
                groups = editor.semantically_merge_event_groups(CATEGORY, [[r] for r in variant])
                self.assertEqual(2, len(groups))
                self.assertFalse(any(GA in group and WY in group for group in groups))

    def test_explicit_same_project_precedes_incidental_location(self):
        candidate = {**GA_REPHRASED, "excerpt": GA["excerpt"] + " An energy supplier in Wyoming will support the site."}
        groups = editor.semantically_merge_event_groups(CATEGORY, [[GA], [candidate]])
        self.assertEqual(1, len(groups))

    def test_other_official_issuer_not_used_as_contradicting_same_issuer(self):
        candidate = {**WY, "url": "https://example.com/wyoming-data-center/"}
        a = {editor.official_data_center_project_site(GA)}
        b = {editor.official_data_center_project_site(candidate)}
        self.assertFalse(editor.distinct_official_project_sites(a, b))


class SportsStageBoundaryTests(unittest.TestCase):
    def test_qualifying_and_post_race_coverage_never_merge_through_an_ambiguous_title(self):
        category = {"label": "F1"}
        qualifying = record("F1アブダビGP予選速報 イザック・ハジャーがポールポジションを獲得",
                            "結果を公布した。", "qualifying")
        race = record("F1アブダビGP正式結果：マクラーレンはノリスの5秒ペナルティに控訴の意向",
                      "決勝後の正式見解。", "race")
        race_second = record("F1 Abu Dhabi Grand Prix results changed after post-race penalties",
                             "Results reported by stewards.", "race-2")
        ambiguous = record("F1アブダビGPの最新情報", "大会について。", "roundup")
        with (patch.object(editor, "event_group_priority", return_value=1),
              patch.object(editor, "records_describe_same_information", return_value=True)):
            for ordering in itertools.permutations([qualifying, race, race_second, ambiguous]):
                groups = editor.semantically_merge_event_groups(
                    category, [[item] for item in ordering], separate_f1_sessions=True)
                self.assertEqual(len(groups), 2)
                self.assertTrue(any(race in group and race_second in group for group in groups))
                self.assertFalse(any(qualifying in group and race in group for group in groups))
                self.assertEqual(sum(map(len, groups)), 4)
        self.assertEqual(editor.f1_session_stage(
            record("アブダビGP予選速報、ポールから決勝へ", "", "future")), "qualifying")
        self.assertEqual(editor.f1_session_stage(ambiguous), "")
        self.assertEqual(editor.f1_session_stage(
            record("GP予選正式結果と決勝結果", "", "mixed")), "mixed")

    def test_race_and_staff_move_separate_in_future_even_if_metadata_overlaps(self):
        category = {"label": "F1"}
        race = record("F1 Abu Dhabi Grand Prix results changed as FIA announce post-race penalties", "", "race")
        staff = record("BREAKING: Aston Martin suffers major F1 personnel exit as official announcement made", "", "staff")
        followup = record("アストンマーティンF1 チーフ・トラックサイド・オフィサーのクラックが退団", "", "staff2")
        new_role = record("アストンマーティンF1 新チーム代表を任命", "", "new-role")
        ambiguous = record("F1 Abu Dhabi latest updates", "", "roundup")
        mixed = record("アブダビGP決勝結果とアストンマーティンのチーム代表辞任", "", "mixed")
        self.assertEqual(editor.f1_session_stage(staff), "")
        self.assertEqual(editor.f1_session_stage(staff, separate_personnel=True), "staff_exit")
        self.assertEqual(editor.f1_session_stage(mixed, separate_personnel=True), "mixed")
        self.assertEqual(editor.f1_session_stage(ambiguous, separate_personnel=True), "")
        with (patch.object(editor, "event_group_priority", return_value=1),
              patch.object(editor, "records_describe_same_information", return_value=True)):
            for ordering in itertools.permutations([race, staff, followup, new_role, ambiguous]):
                groups = editor.semantically_merge_event_groups(
                    category, [[r] for r in ordering], separate_f1_sessions=True, separate_f1_personnel=True)
                self.assertEqual(len(groups), 3)
                self.assertTrue(any(staff in g and followup in g for g in groups))
                self.assertFalse(any(staff in g and (race in g or new_role in g) for g in groups))
                self.assertEqual(sum(map(len, groups)), 5)

    def test_exact_cluster_key_is_split_only_for_new_f1_issues(self):
        category = {"label": "F1"}
        qualifying = record("アブダビGP予選速報", "予選結果。", "qualifying")
        race = record("アブダビGP決勝：正式結果を発表", "決勝結果。", "race")
        with (patch.object(editor.core, "editor_evidence_records",
                           return_value=[("e1", qualifying), ("e2", race)]),
              patch.object(editor.core, "record_cluster_key", return_value="one-key"),
              patch.object(editor.core, "sources_from_records", return_value=["source"]),
              patch.object(editor, "event_group_priority", return_value=1),
              patch.object(editor, "records_describe_same_information", return_value=True),
              patch.object(editor, "bounded_candidate_groups",
                           side_effect=lambda category, groups, *, issue_date: groups)):
            self.assertEqual(len(editor.publication_candidate_groups(category, "2026-12-08", [])), 1)
            self.assertEqual(len(editor.publication_candidate_groups(category, "2026-12-09", [])), 2)
            self.assertEqual(len(editor.publication_candidate_groups({"label": "別分野"}, "2026-12-09", [])), 1)


if __name__ == "__main__":
    unittest.main()
