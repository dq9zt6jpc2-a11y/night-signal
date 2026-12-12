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
    def test_explicit_action_conflict_vetoes_real_cross_topic_title_match(self):
        import night_signal_editor as editor
        raw = git("show", "c60f0f198ac5f268cd6f4e9d86a1c30e7cf75510:state/2026-12-10/evidence.json")
        records = json.loads(raw)["categories"]["宇都宮ブレックス"]["records"]
        def titled(text):
            return next(r for r in records if text in editor.core.record_public_title(r))
        book = titled("【メディア】2/8")
        syndicated = titled("＜好評につき第2弾！＞男子プロバスケットボールチーム")
        movement = titled("アースフレンズ東京Zに期限付き移籍している")
        roster = titled("契約情報（2026年12月9日")
        self.assertTrue(editor.records_describe_same_information(book, movement))
        self.assertTrue(editor.records_describe_same_information(book, roster))
        self.assertTrue(editor.different_explicit_sports_actions(book, movement))
        self.assertTrue(editor.different_explicit_sports_actions(book, roster))
        self.assertFalse(editor.different_explicit_sports_actions(book, syndicated))
        self.assertTrue(editor.different_explicit_sports_actions(syndicated, movement))
        self.assertFalse(editor.different_explicit_sports_actions(book, {"title": "その他のお知らせ"}))
        # Use the same grouper with and without the new prospective policy.
        pool = [[r] for r in (book, syndicated, movement, roster)]
        config = {"label":"宇都宮ブレックス"}
        legacy = editor.semantically_merge_event_groups(config, pool)
        checked = editor.semantically_merge_event_groups(config, pool, separate_sports_actions=True)
        self.assertTrue(any(book in row and (movement in row or roster in row) for row in legacy))
        self.assertTrue(editor.records_describe_same_information(book, syndicated))
        shared_topic = [dict(r, watch_topic_ids=["same-discovery-lane"])
                        for r in (book, syndicated)]
        equivalent = editor.semantically_merge_event_groups(
            config, [[r] for r in shared_topic], separate_sports_actions=True)
        self.assertEqual([len(row) for row in equivalent], [2])
        for row in checked:
            self.assertTrue(not(book in row and (movement in row or roster in row)))
        self.assertCountEqual([r["url"] for row in checked for r in row],
                              [r["url"] for row in pool for r in row])
        from unittest.mock import patch
        cfg = json.loads((state.ROOT / "config/night_signal_coverage.json").read_bytes())
        brex = next(c for c in cfg["categories"] if c["label"] == "宇都宮ブレックス")
        day = "2026-12-10"
        priors = editor.previous_category_updates(state.ROOT / "state", day, brex["label"])
        before = editor.publication_candidate_groups(brex, day, records, previous_updates=priors)
        with patch.object(editor, "_EXPLICIT_SPORTS_ACTIONS_FROM", day):
            after = editor.publication_candidate_groups(brex, day, records, previous_updates=priors)
        for row in after:
            self.assertTrue(all(not editor.different_explicit_sports_actions(a, b)
                                for a in row for b in row))
        self.assertTrue(any(any(editor.different_explicit_sports_actions(a, b)
                                for a in row for b in row) for row in before))
        self.assertCountEqual([r["url"] for row in before for r in row],
                              [r["url"] for row in after for r in row])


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


FROZEN_DEC5 = "78ff1ad843cb34784ff9cb8fe872e2f0e4f676a9"
DEC5 = "2026-12-05"
DEC5_GROUPS = {
    "origin:mda-chorus-launch-2026-12-04": {"acf2083e75a7", "24361a85af27"},
    "origin:intuit-nightfalcon-initial-release-2026-12-03": {"3a8e60060387", "4de7a3c057d2"},
    "openai-funding-report-2026-12-01": {"fa6fb23f4148", "414a77d0ee51", "f4bed05705d7"},
    "origin:openai-nov-revenue-wsj-2026-12-04": {"12e470722a37", "d8b49bdacb92"},
}
INDEPENDENT_DEC5 = {"778a7025acda", "de261f3a9d57", "5369b70aa242",
                    "b10a73df9b65", "aa3b4e059162", "d395b1b3434e"}


class VerifiedOriginTests(unittest.TestCase):
    def test_artist_and_report_keep_one_tour_announcement_without_hiding_later_milestones(self):
        from night_signal_reader_events import verified_origin

        def make(slug, title, url, day):
            return {
                "title": title, "section_id": "yoasobi_ikuta", "source_published_date": day,
                "detail": {
                    "slug": slug, "sources": [{"url": url}],
                    "summary_basis": {"confirmed_facts": [
                        "YOASOBI 2MAN ARENA TOUR 2027は2027年10月から6都市12公演。"
                    ]},
                },
            }

        report = make("report", "YOASOBI、2027年10月より全国6都市12公演のツーマン・アリーナ・ツアー開催を発表",
                      "https://skream.jp/news/2026/12/yoasobi_2man_arena_tour_2027.php", "2026-12-07")
        artist = make("artist", "YOASOBI、2027年秋に自身初のツーマン・アリーナ・ツアー開催を発表",
                      "https://x.com/YOASOBI_staff/status/2129531316689326395", "2026-12-06")
        later = make("later", report["title"] + "、ゲスト決定", report["detail"]["sources"][0]["url"], "2026-12-07")
        wrong_source = make("unlinked", report["title"], "https://x.com/YOASOBI_staff/status/123456", "2026-12-07")
        wrong_size = copy.deepcopy(report)
        wrong_size["detail"]["summary_basis"]["confirmed_facts"][0] = "YOASOBI 2MAN ARENA TOUR 2027は2027年10月から16都市12公演。"
        self.assertIsNone(verified_origin(wrong_size, "2026-12-08"))
        source = [artist, report, later, wrong_source]
        frozen = copy.deepcopy(source)
        display, groups = group_reader_events("2026-12-08", source)
        self.assertEqual([row["detail"]["slug"] for row in display], ["report", "later", "unlinked"])
        self.assertEqual(groups[0]["related"], ["artist"])
        self.assertEqual(source, frozen)

    def fixture(self, name):
        return git("show", f"{FROZEN_DEC5}:state/{DEC5}/{name}.json")

    def test_four_groups_from_frozen_review_preserve_full_reader_links(self):
        issue = json.loads(self.fixture("issue"))
        pinned = copy.deepcopy(issue)
        review = json.loads(self.fixture("editor_review"))
        packet = json.loads(self.fixture("editor_packet"))
        roll = json.loads(self.fixture("plus_review_receipt"))
        events = {(row["request_id"], e["event_id"]): e for row in review["responses"]
                  for e in row["response"]["events"]}
        self.assertEqual(set(events), {(req["request_id"], e["id"]) for req in packet["requests"]
                                      for e in req["payload"]["events"]})
        self.assertEqual((roll["published_cards"], len(issue["pending_editorial_events"])), (76, 46))
        display, groups = group_reader_events(DEC5, issue["cards"])
        self.assertEqual(len(display), 71)
        slugkey = lambda slug: slug.split("-")[1]
        self.assertEqual({group["rule"]: {slugkey(s) for s in [group["lead"], *group["related"]]}
                          for group in groups}, DEC5_GROUPS)
        self.assertTrue(all(group["verified_origin"].startswith("https://") for group in groups))
        self.assertTrue(INDEPENDENT_DEC5 <= {slugkey(c["detail"]["slug"]) for c in display})
        self.assertEqual(issue, pinned)
        proof_events = {i["title"]: key for key, e in events.items()
                        if e["decision"] == "publish" for i in e["items"]}
        titles = {c["detail"]["slug"]: c["title"] for c in issue["cards"]}
        for g in groups:
            self.assertEqual(len({proof_events[titles[s]] for s in [g["lead"], *g["related"]]}),
                             1 + len(g["related"]))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            directory = root / "state" / DEC5
            directory.mkdir(parents=True)
            for n in ("issue", "evidence"):
                (directory / f"{n}.json").write_bytes(self.fixture(n))
            rendered = state.generate_issue(directory / "issue.json", root, write_marker=False)
            self.assertEqual((rendered["cards"], rendered["display_cards"]), (76, 71))
            dated = Path(rendered["sample_html"]).read_text()
            import sync_site
            prior = sync_site.ISSUE_DATE
            try:
                sync_site.ISSUE_DATE = DEC5
                reader_root = sync_site.rewrite_root_links(dated)
            finally:
                sync_site.ISSUE_DATE = prior
            for page in (dated, reader_root):
                self.assertEqual(len(normal_card_blocks(page)), 71)
                validate_unique_detail_links("Dec 5 replay", page)
                validate_unique_display_clusters("Dec 5 replay", page)
                self.assertEqual(page.count("未確認の見通しを含む"), 2)
            links = linked_detail_names(DEC5, reader_root, dated)
            expected = {c["detail"]["slug"] for c in issue["cards"]}
            self.assertEqual(links - {"policy.html"}, expected)
            self.assertTrue(all((root / "details" / name).is_file() for name in expected))
            self.assertEqual((directory / "issue.json").read_bytes(), self.fixture("issue"))

    def test_close_titles_do_not_override_event_stage_or_provenance(self):
        from night_signal_reader_events import verified_origin
        cards = {c["detail"]["slug"].split("-")[1]: c for c in json.loads(self.fixture("issue"))["cards"]}
        chorus = cards["acf2083e75a7"]
        launch_facts = chorus["detail"]["summary_basis"]["confirmed_facts"]
        night = cards["3a8e60060387"]
        funding = cards["414a77d0ee51"]
        for mutation in (
            {**chorus, "title": chorus["title"] + "予定"},
            {**chorus, "title": chorus["title"] + "第2回"},
            {**chorus, "source_published_date": "2026-12-06"},
            {**chorus, "detail": {**chorus["detail"], "summary_basis": {"confirmed_facts": [
                launch_facts[0].replace("7時55分", "8時55分"), *launch_facts[1:]]}}},
            {**night, "title": "OpenAIとIntuit、NightFalconの新バージョンをオープンソース公開"},
            {**night, "detail": {**night["detail"], "sources": [{"url": "https://ai.freelance-job.com/article/other"}]}},
            {**funding, "title": "OpenAI、200億ドルの資金調達を完了"},
            cards["de261f3a9d57"], cards["5369b70aa242"], cards["d395b1b3434e"],
        ):
            self.assertIsNone(verified_origin(mutation, DEC5), mutation["title"])
        self.assertIsNone(verified_origin(chorus, DATE))
        self.assertIsNone(verified_origin(night, DATE))


    def test_dual_filing_does_not_merge_new_merger_stages_or_market_action(self):
        from night_signal_reader_events import verified_origin

        day = "2026-12-08"

        def card(slug, title, source, fact):
            return {"section_id": "spacex", "source_published_date": day, "title": title,
                    "detail": {"slug": slug, "sources": [{"url": "https://" + source}],
                               "summary_basis": {"confirmed_facts": [fact]}}}

        price = card("price", "テスラとスペースX、合併協議を終了し、株価が下落",
                     "www.businessinsider.com/tesla-spacex-merger-off-elon-musk-talks-over-valuation-fail-2026-12",
                     "両社は合併協議を終了した。")
        lead = card("lead", "SpaceXとテスラ、合併協議を打ち切り",
                    "www.itmedia.co.jp/news/article/2612/08/2000003804",
                    "両社は合併協議を打ち切った。")
        alternate = card("alternate", "SpaceXとTesla、経営統合協議を断念",
                         "xenospectrum.com/tesla-spacex-merger-talks-end-megapack",
                         "評価額で合意に至らなかったため特別委員会を解散した。")
        inputs = [price, lead, alternate]
        pinned = copy.deepcopy(inputs)
        displayed, groups = group_reader_events(day, inputs)
        self.assertEqual([c["detail"]["slug"] for c in displayed], ["lead"])
        self.assertEqual(groups[0]["related"], ["alternate", "price"])
        self.assertEqual(inputs, pinned)
        for candidate in (
            {**lead, "title": "SpaceXとTesla、経営統合の協議再開"},
            {**lead, "title": "SpaceXとTesla、合併協議を終了後に最終契約を締結"},
            {**lead, "title": "Tesla株価が10%低下"},
            {**lead, "source_published_date": "2026-12-09"},
            {**lead, "detail": {**lead["detail"], "sources": [{"url": "https://example.com/same-title"}]}},
            {**lead, "detail": {**lead["detail"], "summary_basis": {"confirmed_facts": ["株価は下落した"]}}},
        ):
            self.assertIsNone(verified_origin(candidate, day))


class December10VerifiedOrigins(unittest.TestCase):
    day = "2026-12-10"
    ref = "a38cd5ed003bbf2bff6ba6c88acb1afa1f193a24"

    def original(self, name):
        return git("show", f"{self.ref}:state/{self.day}/{name}.json")

    def test_deployed_input_has_two_duplicate_families(self):
        from unittest.mock import patch
        import night_signal_reader_events as reader
        import sync_site

        raw = self.original("issue")
        issue = json.loads(raw)
        old_rules = tuple(r for r in reader.VERIFIED_ORIGINS if r.first_issue_day != self.day)
        with patch.object(reader, "VERIFIED_ORIGINS", old_rules):
            old_rows, old_groups = group_reader_events(self.day, issue["cards"])
        self.assertEqual((len(old_rows), old_groups), (37, []))
        display, groups = group_reader_events(self.day, issue["cards"])
        self.assertEqual((len(display), len(groups), len(issue["pending_editorial_events"])), (34, 2, 95))
        self.assertEqual(
            [({g["lead"].split("-")[1], *(v.split("-")[1] for v in g["related"])},
              g["verified_origin"]) for g in groups],
            [({"49d9021e9c3f", "721533c9e988", "f027f66c48b8"},
              "https://global.honda/jp/news/2026/c261210b.html"),
             ({"a07e485a3d9e", "b8a5187b6816"}, "https://f1-gate.com/honda/235716.html")])
        self.assertTrue(any(c["section_id"] == "f1" and c["detail"]["slug"] == groups[1]["lead"]
                            for c in display))
        members = {slug for g in groups for slug in [g["lead"], *g["related"]]}
        self.assertEqual([c for c in old_rows if c["detail"]["slug"] not in members],
                         [c for c in display if c["detail"]["slug"] not in members])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "state" / self.day
            folder.mkdir(parents=True)
            (folder/"issue.json").write_bytes(raw)
            (folder/"evidence.json").write_bytes(self.original("evidence"))
            rendered = state.generate_issue(folder/"issue.json", root, write_marker=False)
            self.assertEqual((rendered["cards"], rendered["display_cards"]), (37, 34))
            dated = Path(rendered["sample_html"]).read_text()
            with patch.object(sync_site, "ISSUE_DATE", self.day):
                home = sync_site.rewrite_root_links(dated)
            expected = {c["detail"]["slug"] for c in issue["cards"]}
            for page in (dated, home):
                self.assertEqual(len(normal_card_blocks(page)), 34)
                validate_unique_detail_links("Dec 10 replay", page)
                validate_unique_display_clusters("Dec 10 replay", page)
            self.assertEqual(linked_detail_names(self.day, home, dated) - {"policy.html"}, expected)
            self.assertEqual({p.name for p in (root/"details").glob("*.html")}, expected)
            self.assertEqual((folder/"issue.json").read_bytes(), raw)

    def test_origin_selector_and_stages_fail_closed(self):
        from night_signal_reader_events import verified_origin
        cards = {c["detail"]["slug"].split("-")[1]: c for c in json.loads(self.original("issue"))["cards"]}
        brief = cards["721533c9e988"]
        self.assertIsNotNone(verified_origin(brief, self.day))
        self.assertIsNone(verified_origin(brief, "2026-12-09"))
        for suffix in ("", "?display=a", "?display=b&version=2"):
            card = copy.deepcopy(brief)
            card["detail"]["sources"][0]["url"] = "https://toyokeizai.net/articles/-/967182" + suffix
            self.assertIsNone(verified_origin(card, self.day))
        for title in (brief["title"] + "・就任会見", brief["title"] + "・就任日変更",
                      brief["title"].replace("四竃真人", "四竃正人")):
            self.assertIsNone(verified_origin({**brief, "title": title}, self.day))
        launch = cards["a07e485a3d9e"]
        self.assertIsNotNone(verified_origin(launch, self.day))
        # The October decision shares a person and effective date but not the
        # actual Dec 9 farewell fact or the underlying source.
        different = copy.deepcopy(launch)
        section = different["detail"]["summary_basis"]
        section["confirmed_facts"] = [f for f in section["confirmed_facts"] if "10月5日" in f]
        self.assertIsNone(verified_origin(different, self.day))
        self.assertIsNone(verified_origin({**launch, "title": launch["title"] + "・新体制発足"}, self.day))



class GeneralDedupeTests(unittest.TestCase):
    day = "2026-12-11"
    a = "https://wire.example/releases/421?edition=global"
    b = "https://issuer.example/releases/421"

    def card(self, slug, title, urls=None, section="industry", day=None):
        urls = urls or [self.a]
        facts = [
            "Aurora Roboticsは次世代の物流ロボットの量産開始を発表した。",
            "北部の新工場に専用生産ラインを設置したと公式報告で明らかにした。",
            "物流会社向けの初回出荷は翌四半期に予定されている。",
        ]
        return {"title": title, "section_id": section, "source_published_date": day or self.day,
                "priority_class": "standard", "change_class": "material_update",
                "detail": {"slug": slug, "sources": [{"url": u} for u in urls],
                           "summary_basis": {"confirmed_facts": facts, "fact_sources": [
                               {"fact": f, "source_urls": list(urls)} for f in facts]}}}

    def pair(self):
        return (
            self.card("a.html", "Aurora Robotics、新型物流ロボットの量産開始を発表"),
            self.card("b.html", "物流ロボットの量産開始、Aurora Roboticsが発表",
                      [self.a + "&utm_campaign=copy"], section="market"),
        )

    def test_general_proof_across_categories_no_original_mutation(self):
        a, b = self.pair()
        originals = copy.deepcopy([a, b])
        for order in ([a, b], [b, a]):
            display, audit = group_reader_events(self.day, order)
            self.assertEqual([x["detail"]["slug"] for x in display], ["a.html"])
            self.assertEqual(display[0]["_reader_related"], ["b.html"])
            self.assertEqual(audit[0]["rule"], "same_date_source_and_bound_facts")
        self.assertEqual([a, b], originals)
        self.assertEqual(group_reader_events("2026-12-10", [a,b]), ([a,b], []))

    def test_same_article_with_other_stage_quantity_or_evidence_not_merged(self):
        a, b = self.pair()
        variants = []
        for title in (b["title"].replace("開始", "開始を延期"), b["title"] + "、第2期",
                      b["title"] + "、量産しない", b["title"].replace("開始", "計画")):
            variants.append({**b, "title": title})
        for urls in ([self.a.replace("global", "domestic")], [self.b]):
            variants.append(self.card("b.html", b["title"], urls))
        variants.extend([{**b,"source_published_date":"2026-12-10"},{**b,"change_class":"correction"}])
        c = copy.deepcopy(b)
        c["detail"]["summary_basis"]["fact_sources"][1]["source_urls"] = [self.b]
        variants.append(c)
        c = copy.deepcopy(b)
        fact = c["detail"]["summary_basis"]["confirmed_facts"][1].replace("北部", "東部")
        c["detail"]["summary_basis"]["confirmed_facts"][1] = fact
        c["detail"]["summary_basis"]["fact_sources"][1]["fact"] = fact
        variants.append(c)
        for variant in variants:
            with self.subTest(title=variant["title"], detail=variant["detail"]):
                self.assertEqual(group_reader_events(self.day, [a, variant]), ([a, variant], []))

    def test_no_transitive_bridge_and_no_category_name_dependency(self):
        a, b = self.pair()
        b = self.card("b.html", b["title"], [self.a, self.b], section="world")
        c = self.card("c.html", "量産開始を発表、Aurora Roboticsの物流ロボット", [self.b], section="regional")
        display, audit = group_reader_events(self.day, [a, b, c])
        self.assertEqual(len(display), 2)
        self.assertEqual(len(audit), 1)
        self.assertEqual(audit[0]["related"], ["b.html"])

    def test_same_background_with_different_lead_fact_is_not_a_duplicate(self):
        a, b = self.pair()
        facts = b["detail"]["summary_basis"]["confirmed_facts"]
        facts[0], facts[1] = facts[1], facts[0]
        self.assertEqual(group_reader_events(self.day, [a,b]), ([a,b], []))


    def test_verb_tense_changes_stay_separate_even_with_identical_source_facts(self):
        planned = self.card("future.html", "Aurora Roboticsが物流ロボットを発売する")
        performed = self.card("actual.html", "Aurora Roboticsが物流ロボットを発売した")
        self.assertEqual(group_reader_events(self.day, [planned, performed]), ([planned, performed], []))
        reprint = {**planned, "title": "詳報｜" + planned["title"],
                   "detail": {**planned["detail"], "slug": "reprint.html"}}
        self.assertEqual(len(group_reader_events(self.day, [planned, reprint])[0]), 1)

    def test_fourfold_copies_have_one_row_and_no_lost_detail(self):
        a, _ = self.pair()
        inputs = [a] + [self.card(f"replica-{i:03}.html", f"{'詳報' * i}｜" + a["title"], section=f"cat-{i}")
                        for i in range(1, 4)]
        display, audit = group_reader_events(self.day, inputs)
        self.assertEqual((len(display), len(audit)), (1, 1))
        self.assertEqual({display[0]["detail"]["slug"], *display[0]["_reader_related"]},
                         {c["detail"]["slug"] for c in inputs})

    def test_real_prior_assertions_across_three_sections_without_case_specific_rules(self):
        from unittest.mock import patch
        import night_signal_reader_events as reader
        # Only copy the headline presentation/section. The saved assertions,
        # source URL bindings and original documents are used verbatim.
        raw = git("show", "c60f0f198ac5f268cd6f4e9d86a1c30e7cf75510:state/2026-12-10/issue.json")
        saved = json.loads(raw)["cards"]
        targets = ("20977bc39714", "3a2bf4c16359", "ca1786e5b590")
        with patch.object(reader, "_FACT_PROOF_FROM", "2026-12-10"):
            for key in targets:
                original = next(c for c in saved if key in c["detail"]["slug"])
                clone = copy.deepcopy(original)
                clone["title"] = "詳報｜" + original["title"]
                clone["section_id"] = "another_section"
                clone["detail"]["slug"] = "zzz-copy.html"
                display, audit = group_reader_events("2026-12-10", [original, clone])
                self.assertEqual((len(display), len(audit)), (1, 1), key)
                self.assertEqual(audit[0]["rule"], "same_date_source_and_bound_facts")
                self.assertEqual(display[0]["_reader_related"], ["zzz-copy.html"])
                self.assertEqual(clone["detail"]["summary_basis"], original["detail"]["summary_basis"])


class EditionRegression(unittest.TestCase):
    def test_real_issue_and_complete_detail_coverage(self):
        raw = subprocess.check_output(["git", "show", "bd8b56cdddfd19827d263a8e78bcf4e2cb5b3b89:state/2026-12-11/issue.json"])
        cards = json.loads(raw)["cards"]
        self.assertEqual(group_reader_events("2026-12-11", cards)[0], cards)
        for batch in (cards, cards[::-1]):
            rows, audit = group_reader_events("2026-12-12", batch)
            from night_signal_reader_events import edition_ledger
            refs = {c["detail"]["slug"]: {str(i)} for i,c in enumerate(batch)}
            self.assertEqual(len(edition_ledger("2026-12-12", batch, rows, refs)["groups"]), 61)
            for invalid in (rows[:-1], rows + rows[:1]):
                with self.assertRaises(ValueError):
                    edition_ledger("2026-12-12", batch, invalid, refs)
            self.assertEqual(len(rows), 61)
            self.assertEqual(len(audit), 6)
            self.assertCountEqual([c["detail"]["slug"] for c in cards],
                                  [s for c in rows for s in [c["detail"]["slug"], *c.get("_reader_related", [])]])
            self.assertEqual(len([c for c in rows if "四竈真人" in c["title"]]), 1)
            self.assertFalse(any("島間" in c["title"] for c in rows))

    def test_same_stage_only(self):
        from night_signal_reader_events import edition_identity
        def identity(title):
            return edition_identity(dict(title=title, section_id="spacex", source_published_date="2026-12-12"), "2026-12-12")
        self.assertTrue(identity("SpaceXとテスラの統合が破談に"))
        for title in ("SpaceXとテスラの統合が破談後に再開", "SpaceXがテスラとの統合を発表",
                      "SpaceXとテスラの統合が破談との報道を否定", "SpaceXとテスラの統合が破談、CFOが協業継続に意欲"):
            self.assertFalse(identity(title))

    def test_feed_and_real_conditions(self):
        from night_signal_claim_boundaries import clean_navigation_point
        clean = lambda t: clean_navigation_point("2026-12-12", t)
        self.assertEqual(clean("もっと見る この許可は土地利用に限る。"), "この許可は土地利用に限る。")
        self.assertEqual(clean("もっと見る AWS、発表 Azure、更新 IBM、報告"), "")
        self.assertEqual(clean("費用は2026年と2027年の比較。"), "費用は2026年と2027年の比較。")

    def test_copy(self):
        from night_signal_claim_boundaries import edition_copy_defects
        for title in ("もっと見る この承認は土地利用のみ", "2027年4月の臨時株主総会および取締役会で、新社長を任命した。"):
            self.assertTrue(edition_copy_defects("2026-12-12", title))
        for title in ("2027年4月に就任する人事を発表した。", "2026年4月の取締役会で新社長を任命した。"):
            self.assertFalse(edition_copy_defects("2026-12-12", title))


if __name__ == "__main__":
    unittest.main()
