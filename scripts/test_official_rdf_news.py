"""Test bounded RSS 1.0 discovery and the official appointment admission."""
import json
import subprocess
import unittest
from unittest.mock import patch

import night_signal_core as core
import night_signal_editor as editor


class OfficialRdfTest(unittest.TestCase):
    day = "2026-12-11"
    source = next(r for r in core.load_object(core.SOURCE_CONFIG)["categories"]["Honda"]
                  if r.get("official_rss_article_prefix"))
    category = next(r for r in core.category_contracts() if r["label"] == "Honda")
    first = "https://global.honda/jp/news/2026/appointment-a.html"
    second = "https://global.honda/jp/news/2026/appointment-b.html"
    precise = "Hondaは、取締役 執行役の渡辺 和也（わたなべ かずや）が、2027年4月1日付で取締役 代表執行役社長に就任することを決定しました。本人事は本日開催された取締役会において決定しました。"
    table = ("Hondaは、本日開催の取締役会において、2027年4月1日付の代表執行役の異動について決定しました。"
             "2027年4月1日付 氏名 現職 新職 高木 健一 取締役 代表執行役社長 取締役 会長 "
             "渡辺 和也 取締役 執行役 取締役 代表執行役社長。取締役会の正式決定とは別に株主総会で決める事項があります。")

    def fetch(self):
        def item(url, stamp):
            return f"<item><link>{url}</link><dc:date>{stamp}</dc:date><description>Unverified preview only.</description></item>"
        items = "".join(item(url, stamp) for url, stamp in (
            (self.first, "2026-12-10T16:00:00Z"), (self.first + "?ref=home", "2026-12-11"),
            (self.second, "2026-12-11T09:00:00+09:00"),
            ("https://example.org/jp/news/2026/external.html", "2026-12-11"),
            ("https://global.honda/jp/info/notice.html", "2026-12-11"),
            ("https://global.honda/jp/news/2026/nozone.html", "2026-12-11T08:00:00"),
            ("https://global.honda/jp/news/2026/old.html", "2026-11-29"),
        ))
        rdf = ('<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" '
               'xmlns="http://purl.org/rss/1.0/" xmlns:dc="http://purl.org/dc/elements/1.1/"><channel/>'
               + items + '</rdf:RDF>')
        def page(title, body):
            return f"<title>{title}</title><article><h1>{title}</h1><p>{body}</p><p>同社は、現社長が同日付で取締役会長に就任することも発表しました。その他の人事は正式に決定し次第、別途発表します。</p></article>"
        files = {self.source["url"]: rdf, self.first: page("社長人事について", self.precise),
                 self.second: page("代表執行役の異動について", self.table)}
        with patch.object(core, "request_bytes", side_effect=lambda u, **kw: (files[u].encode(), "text/html; charset=utf-8", u)) as request:
            result = core.fetch_official_rss_articles(self.source, self.day)
        self.assertEqual([c.args[0] for c in request.call_args_list], [self.source["url"], self.first, self.second])
        return result

    def test_feed_original_and_effective_date(self):
        check, a, b = self.fetch()
        self.assertIn("article bodies verified: 2", check["evidence"])
        self.assertEqual(a["published_date"], self.day)
        self.assertEqual(a["publisher_published_at"], "2026-12-10T16:00:00Z")
        self.assertIn("2027年4月1日付", a["excerpt"])
        self.assertNotIn("Unverified preview", a["excerpt"])
        for record in (a, b):
            self.assertTrue(core.publication_evidence_record(self.category, self.day, record))
            self.assertFalse(core.publication_evidence_record(self.category, "2026-12-10", record))
            self.assertFalse(core.official_honda_leadership_notice(self.category, record["title"],
                             {**record, "url": "https://other.example/jp/news/2026/appointment.html"}))
            self.assertFalse(core.official_honda_leadership_notice(self.category, record["title"],
                             {**record, "excerpt": "Hondaは、新社長を決定したという報道について説明しません。"}))

    def test_same_appointment_keeps_distinct_sources_and_excludes_other_subjects(self):
        _, a, b = self.fetch()
        media = {**a, "url":"https://reporter.example/article", "title":"ホンダの新社長に渡辺和也氏が就任",
                 "source_class":"major_media", "publisher_url":"https://reporter.example"}
        other_date = {**media, "url":"https://reporter.example/earlier", "excerpt":media["excerpt"].replace("2027年4月1日", "2027年3月1日")}
        correction = {**media, "url":"https://reporter.example/corrected", "title":"ホンダの新社長に渡辺和也氏が就任との報道を訂正"}
        keys = editor.official_honda_appointment_keys(self.category, [a, b, media, other_date, correction])
        self.assertEqual(set(keys), {a["url"], b["url"], media["url"]})
        self.assertEqual(len(set(keys.values())), 1)
        self.assertFalse(editor.official_honda_appointment_keys(self.category, [media, other_date]))
        groups = editor.publication_candidate_groups(self.category, self.day, [a, b, media])
        self.assertEqual(len(groups), 1)
        self.assertEqual({r["url"] for r in groups[0]}, set(keys))



class OfficialBlsAtomTest(unittest.TestCase):
    day = "2026-12-11"
    source = next(r for r in core.load_object(core.SOURCE_CONFIG)["categories"]["北米経済"]
                  if r.get("official_atom_preformatted_release"))
    category = next(r for r in core.category_contracts() if r["label"] == "北米経済")
    url = "https://www.bls.gov/news.release/archives/cpi_12102026.htm"
    page = b"""<html><title>Consumer Price Index News Release</title>
    <nav>Unrelated local headlines and predictions should not be included.</nav>
    <PRE>Transmission of material in this release is embargoed until
    8:30 a.m. (ET) Thursday, December 10, 2026          USDL-26-1764

    CONSUMER PRICE INDEX - NOVEMBER 2026

    The Consumer Price Index for All Urban Consumers (CPI-U) decreased 0.1 percent on a seasonally adjusted basis in November.
    Over the last 12 months, the all items index increased 3.7 percent before seasonal adjustment.

    The index for all items less food and energy rose 0.2 percent in November.
    The all items less food and energy index rose 2.9 percent over the year.

    Technical Note
    This page describes the methodology only.
    </PRE><pre>No official release marker in this second box.</pre></html>"""

    def feed(self):
        return (f'<feed xmlns="http://www.w3.org/2005/Atom"><entry>'
                f'<title>CPI for all items decreases 0.1% in November</title>'
                f'<link href="{self.url}"/><published>2026-12-10T08:00:44.161-05:00</published>'
                f'<content>Never cite this preview as an article.</content></entry>'
                f'<entry><title>Offsite</title><link href="https://invalid.example/news.release/archives/cpi_12102026.htm"/>'
                f'<published>2026-12-10T08:00:44.161-05:00</published></entry>'
                f'<entry><title>Old</title><link href="https://www.bls.gov/news.release/archives/cpi_11102026.htm"/>'
                f'<published>2026-11-10T08:00:44.161-05:00</published></entry></feed>').encode()

    def fetch(self):
        fixtures = {self.source["url"]:self.feed(), self.url:self.page}
        with patch.object(core, "request_bytes", side_effect=lambda u, **kw: (fixtures[u], "text/html; charset=utf-8", u)) as calls:
            result = core.fetch_official_rss_articles(self.source, self.day)
        self.assertEqual([x.args[0] for x in calls.call_args_list], [self.source["url"],self.url])
        self.assertEqual(len(result), 2)
        return result[1]

    def test_atom_uses_dated_release_prose_and_embargo_not_summary(self):
        from datetime import datetime
        release = self.fetch()
        self.assertEqual(release["publisher_published_at"], "2026-12-10T08:30:00-05:00")
        self.assertTrue(core.publication_evidence_record(self.category,self.day,release))
        for value in ("0.1 percent","3.7 percent","0.2 percent","2.9 percent"):
            self.assertIn(value,release["excerpt"])
        for text in ("Unrelated local", "Never cite", "Technical Note","second box"):
            self.assertNotIn(text,release["excerpt"])
        path = "/news.release/archives/cpi_12102026.htm"
        self.assertIsNone(core.official_preformatted_release(self.page,"text/html",path,now=datetime.fromisoformat("2026-12-10T08:29:59-05:00")))
        self.assertIsNone(core.official_preformatted_release(self.page,"text/html",path.replace("1210","1211")))
        self.assertIsNone(core.official_preformatted_release(b"<pre>Not an authenticated release.</pre>","text/html",path))

    def test_program_bound_header_accepts_release_id_before_the_clock(self):
        from datetime import datetime
        for program, heading in (("empsit", "THE EMPLOYMENT SITUATION"),
                                 ("realer", "REAL EARNINGS")):
            page = self.page.replace(b"embargoed until\n", b"embargoed until USDL-26-1766\n")
            page = page.replace(b"USDL-26-1764", b"")
            page = page.replace(b"CONSUMER PRICE INDEX - NOVEMBER", (heading + " — NOVEMBER").encode())
            path = f"/news.release/archives/{program}_12102026.htm"
            now = datetime.fromisoformat("2026-12-10T08:31:00-05:00")
            result = core.official_preformatted_release(page, "text/html; charset=utf-8", path, now=now)
            self.assertIsNotNone(result)
            self.assertTrue(result[1].startswith(heading))
            self.assertIsNone(core.official_preformatted_release(
                page, "text/html; charset=utf-8", "/news.release/archives/cpi_12102026.htm", now=now))

    def test_primary_key_separates_related_but_distinct_updates(self):
        release = self.fetch()
        base = {**release, "official_atom_preformatted_release":False,
                "url":"https://example.invalid/cpi", "title":"米国11月の消費者物価指数 前年同月比3．7％上昇"}
        def alt(t):
            return {**base,"url":"https://example.invalid/other","title":t}
        for other in (
            alt("米国11月の消費者物価指数 前年同月比3.7%上昇で金価格下落"),
            alt("米国11月の消費者物価指数 前年同月比3.7%上昇と予想"),
            alt("米国11月の消費者物価指数 前年同月比3.7%低下"),
            alt("米国10月の消費者物価指数 前年同月比3.7%上昇"),
            alt("日本11月の消費者物価指数 前年同月比3.7%上昇"),
        ):
            keys=editor.official_us_cpi_release_keys(self.category,[base,other,release])
            self.assertEqual(set(keys),{self.url,base["url"]})
            self.assertEqual(keys[self.url],keys[base["url"]])
        self.assertEqual(editor.official_us_cpi_release_keys(self.category,[base]), {})

class DatedNewsListBoundaryTest(unittest.TestCase):
    def test_list_is_not_a_fact_and_single_inline_reference_is_not_truncated(self):
        article = "米国11月の物価を発表。米労働統計局は11月の消費者物価指数が前年同月比3.7％上昇したと伝えた。"
        chrome = " 長崎の新着一覧 12/11(金) 12:13 港の水産物を紹介 12/11(金) 12:12 別の地域イベントを発表"
        record = {"title":"米国11月の物価を発表", "excerpt": core.clean_extracted_body_v2(article + chrome)}
        self.assertEqual(core.article_source_window(record).replace(" ", ""),article)
        self.assertIn("地域イベント",core.article_source_window({**record,"excerpt":article+chrome}))
        self.assertNotIn("地域イベント", " ".join(core.editor_article_facts(record)))
        sentence = article + " 公式サイトの新着一覧 12/11(金) 12:13 の一件を資料として確認した。"
        self.assertIn("資料として確認した",core.clean_extracted_body_v2(sentence))


class OfficialBojPdfTest(unittest.TestCase):
    day = "2026-12-11"
    url = "https://www.boj.or.jp/statistics/outline/notice_2026/not261211a.pdf"
    source = next(r for r in core.load_object(core.SOURCE_CONFIG)["categories"]["日本経済"]
                  if r.get("official_boj_statistics_pdf"))
    category = next(r for r in core.category_contracts() if r["label"] == "日本経済")
    title = "「貸出約定平均金利の推移」における一部系列の更新取止めについて"
    body = (core.ROOT / "archive-recovery/source-captures/2026-12-11/boj-shinkin-series/source.txt").read_bytes()
    pdf = b"%PDF-1.7\nfixture\n%%EOF\n"

    def run_feed(self, *, raw=pdf, mime="application/pdf", body=body, failure=None):
        def item(target):
            return (f"<item><title>{self.title}</title><link>{target}</link>"
                    "<pubDate>Fri, 11 Dec 2026 08:50:00 +0900</pubDate>"
                    "<description>RSS説明は原典ではない</description></item>")
        feed = ("<rss version='2.0'><channel>" + item(self.url.replace("https:", "http:"))
                + item(self.url + "?tracking=true")
                + item(self.url.replace("www.boj.or.jp", "www.boj.or.jp.invalid"))
                + item(self.url.replace(".pdf", ".html")) + "</channel></rss>").encode()
        def request(url, **kw):
            if url == self.source["url"]:
                return feed, "application/xml", url
            if url == self.url:
                return raw, mime, url
            raise AssertionError(url)
        with patch.object(core, "request_bytes", side_effect=request) as req, patch.object(
            core.subprocess, "run", side_effect=failure,
            return_value=core.subprocess.CompletedProcess([], 0, stdout=body),
        ) as converter:
            records = core.fetch_official_rss_articles(self.source, self.day)
        self.assertEqual([x.args[0] for x in req.call_args_list], [self.source["url"], self.url])
        return records, converter

    def test_daily_source_captures_the_missed_notice_and_passes_category_gate(self):
        (status, article), converter = self.run_feed()
        converter.assert_called_once()
        self.assertEqual(article["published_date"], self.day)
        self.assertEqual(article["url"], self.url)
        self.assertIn("日本銀行金融機構局", article["excerpt"])
        self.assertIn("ストック", article["excerpt"])
        self.assertNotIn("RSS説明", article["excerpt"])
        self.assertTrue(core.publication_evidence_record(self.category, self.day, article))
        self.assertIn("verified: 1", status["evidence"])

    def test_truncated_or_non_pdf_does_not_call_converter(self):
        for kwargs in ({"raw": b"%PDF-1.7\n"}, {"mime": "text/html"}, {"raw": self.pdf + b"x" * 800001}):
            records, converter = self.run_feed(**kwargs)
            converter.assert_not_called()
            self.assertEqual(len(records), 1)
            self.assertIn("ValueError=1", records[0]["evidence"])

    def test_no_unverified_body_on_wrong_date_issuer_or_missing_converter(self):
        for body in (
            self.body.replace("2026 年 12 月 11 日".encode(), "2026 年 12 月 10 日".encode(), 1),
            self.body.replace("日本銀行金融機構局".encode(), "別の機関".encode(), 1),
            self.body.replace(self.title.encode(), "別の統計公表".encode(), 1),
        ):
            records, _ = self.run_feed(body=body)
            self.assertEqual(len(records), 1)
            self.assertIn("ValueError=1", records[0]["evidence"])
        records, _ = self.run_feed(failure=FileNotFoundError())
        self.assertEqual(len(records), 1)
        self.assertIn("FileNotFoundError=1", records[0]["evidence"])


class HondaReaderNameAndDuplicateTest(unittest.TestCase):
    day = "2026-12-11"

    @classmethod
    def setUpClass(cls):
        base = "5b6350693f9859f25a478ba12648cbdaa2fc2f0a"
        def read(name):
            return json.loads(subprocess.check_output(
                ["git", "show", f"{base}:state/{cls.day}/{name}"], cwd=core.ROOT))
        cls.raw = read("evidence.json")["categories"]["Honda"]["records"]
        cls.issue = read("issue.json")
        cls.category = next(c for c in core.category_contracts() if c["label"] == "Honda")
        cls.selected = [record for _, record in core.editor_evidence_records(cls.category, cls.day, cls.raw)]

    def test_all_four_published_headlines_map_to_one_official_event(self):
        keys = editor.honda_bilingual_appointment_keys(self.category, self.selected)
        official = "https://global.honda/jp/news/2026/c261210b.html"
        cards = [c for c in self.issue["cards"] if c["category"] == "Honda"
                 and any(name in c["title"] for name in ("島間真人", "四竈真人", "四竃真人", "マヒト・シカマ"))]
        self.assertEqual(len(cards), 4)
        for c in cards:
            matched = {keys[s["url"]] for s in c["detail"]["sources"] if s["url"] in keys}
            self.assertEqual(matched, {keys[official]}, c["title"])

    def test_different_date_or_new_factory_announcement_is_not_reclassified(self):
        different = {"url":"https://test.example/later", "title":"Honda appoints Mahito Shikama as CEO",
                     "excerpt":"Toshihiro Mibe becomes chair. The appointment is effective April 2, 2027.",
                     "published_date":self.day}
        new = {**different, "url":"https://test.example/factory",
               "title":"Honda appoints Mahito Shikama as CEO and announces a new factory"}
        keys = editor.honda_bilingual_appointment_keys(self.category,self.selected+[different,new])
        self.assertFalse({different["url"],new["url"]} & keys.keys())

    def test_yesterday_same_appointment_is_not_a_new_event(self):
        before = json.loads(subprocess.check_output(
            ["git", "show", "5b6350693f9859f25a478ba12648cbdaa2fc2f0a:state/2026-12-10/issue.json"],
            cwd=core.ROOT))
        prior = [{"date": "2026-12-10", "title": c["title"], "summary": c["summary"]}
                 for c in before["cards"] if c["category"] == "Honda"]
        source = [dict(r, _editor_previous_updates=prior) for r in self.selected]
        check = core.verified_honda_appointment_reader_conflict
        c, day = self.category, "2026-12-12"
        self.assertTrue(check(c,day,"ホンダ、四竈真人氏が2027年4月1日付で新社長に就任",[],source))
        self.assertFalse(check(c,day,"ホンダ新社長の四竈真人氏、初会見で方針を説明",[],source))

    def test_official_name_and_decision_body_must_survive_editing(self):
        check = core.verified_honda_appointment_reader_conflict
        c, day = self.category, "2026-12-12"
        right = "ホンダ、四竈真人氏が2027年4月1日付で新社長に就任"
        self.assertFalse(check(c,day,right,[],self.selected))
        self.assertTrue(check(c,day,right.replace("四竈","島間"),[],self.selected))
        self.assertTrue(check(c,day,right.replace("4月1日","4月2日"),[],self.selected))
        self.assertTrue(check(c,day,right,["臨時株主総会で四竈真人氏を任命した。"],self.selected))
        self.assertFalse(check(c,self.day,right.replace("四竈","島間"),[],self.selected))


class VerifiedRssBodyTest(unittest.TestCase):
    source = next(r for r in core.load_object(core.SOURCE_CONFIG)["categories"]["OpenAI"]
                  if r.get("official_rss_verify_article"))
    day = "2026-12-12"
    title = "OpenAI introduces the Relay developer platform"
    good = "https://openai.com/index/relay"
    bad = "https://openai.com/index/mismatch"
    moved = "https://openai.com/index/moved"
    invalid = "https://other.example/index/relay"
    article = (
        "<!doctype html><html><head><title>" + title + " | OpenAI</title></head><body><article>"
        "<p>OpenAI announced its Relay development platform for teams on December 11. "
        "A staged launch starts with eligible developer accounts on the API. "
        "Existing developer accounts continue receiving their current rate limits. "
        "The initial release adds auditable application traces and supports exporting review reports.</p>"
        "</article></body></html>"
    )

    def test_feed_selects_canonical_direct_body_and_rejects_disagreements(self):
        feed = self.source["url"]
        rows = "".join(
            f"<item><title>{self.title}</title><link>{url}</link>"
            "<pubDate>Fri, 11 Dec 2026 19:00:00 GMT</pubDate></item>"
            for url in (self.good, self.good+"?utm_source=feed", self.bad, self.moved, self.invalid)
        )
        rss = f"<rss><channel>{rows}</channel></rss>"
        pages = {
            feed: (rss, feed),
            self.good: (self.article, self.good+"/"),
            self.bad: (self.article.replace(self.title, "Unrelated event held at the city hall"), self.bad),
            self.moved: (self.article, "https://openai.com/index/unrelated"),
        }
        with patch.object(core, "request_bytes", side_effect=lambda u, **kw: (pages[u][0].encode(), "text/html; charset=utf-8", pages[u][1])) as requests:
            check, accepted = core.fetch_official_rss_articles(self.source, self.day)
        self.assertEqual([r.args[0] for r in requests.call_args_list], [feed, self.good, self.bad, self.moved])
        self.assertEqual(accepted["url"], self.good+"/")
        self.assertEqual(accepted["published_date"], self.day)
        self.assertTrue(core.actual_article_body(accepted))
        self.assertIn("rate limits", accepted["excerpt"])
        self.assertIn("ValueError=2", check["evidence"])

    def test_introduction_requires_matching_first_party_body_action(self):
        cat = next(x for x in core.category_contracts() if x["label"] == "OpenAI")
        rec = {**self.source, "url": self.good, "publisher_url": self.source["url"],
               "observed": True, "verification_method": "direct_fetch", "published_date": self.day,
               "title": "Introducing Relay developer platform | OpenAI",
               "article_body_policy": core.ARTICLE_BODY_POLICY_V2,
               "excerpt": ("We’re introducing Relay developer platform today. "
                           "The OpenAI API includes a staged deployment with trace access for eligible teams. "
                           "Existing accounts retain their current limits until a separate notice.")}
        evidence = core.verified_feed_launch_title
        self.assertTrue(evidence(cat, rec["title"], rec))
        self.assertFalse(evidence(cat, rec["title"], {**rec, "excerpt":rec["excerpt"].replace(
            "We’re introducing", "We intend to introduce")}))
        self.assertFalse(evidence(cat, rec["title"], {**rec, "url":self.invalid}))



class IndependentListingAdmission(unittest.TestCase):
    def test_body_confirmed_meets_same_material_gate_without_relabeling_as_rss(self):
        from night_signal_release_routes import LISTING_DATE_CONTRACT,RESEARCH_RELEASE_INDEX
        category=next(x for x in core.category_contracts() if x["label"]=="OpenAI")
        day="2026-12-13"
        checked=day+"T13:30:00+09:00"
        rec={"source_class":"official","url":"https://openai.com/index/relay-platform/",
             "observed":True,"verification_method":"direct_fetch","published_date":day,
             "title":"Introducing Relay developer platform | OpenAI",
             "article_body_policy":core.ARTICLE_BODY_POLICY_V2,
             "excerpt":("We’re introducing Relay developer platform today. "
                         "The OpenAI API includes a staged deployment with trace access for eligible teams. "
                         "Existing accounts retain their current limits until a separate notice."),
             "late_document_sha256":"a"*64,"late_acquired_at_jst":checked,
             "late_publisher_listing_date_proof":{"contract":LISTING_DATE_CONTRACT,
                 "index_url":RESEARCH_RELEASE_INDEX,"document_sha256":"a"*64,
                 "index_sha256":"b"*64,"published_at":day+"T01:00:00Z","revalidated_at_jst":checked}}
        self.assertTrue(core.verified_feed_launch_title(category,rec["title"],rec))
        self.assertNotIn("official_rss_verify_article",rec)
        for patch in ({"document_sha256":"f"*64},{"index_url":"https://other.example/list/"},
                      {"published_at":None},{"published_at":day+"T18:00:00Z"}):
            changed=rec|{"late_publisher_listing_date_proof":rec["late_publisher_listing_date_proof"]|patch}
            self.assertFalse(core.verified_feed_launch_title(category,rec["title"],changed))
        rumor=rec|{"excerpt":rec["excerpt"].replace("We’re introducing","We are considering")}
        self.assertFalse(core.verified_feed_launch_title(category,rec["title"],rumor))
        wrong_origin=rec|{"url":"https://other.example/index/relay-platform/"}
        self.assertFalse(core.verified_feed_launch_title(category,rec["title"],wrong_origin))

if __name__ == "__main__":
    unittest.main()
