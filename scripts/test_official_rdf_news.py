"""Test bounded RSS 1.0 discovery and the official appointment admission."""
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


if __name__ == "__main__":
    unittest.main()
