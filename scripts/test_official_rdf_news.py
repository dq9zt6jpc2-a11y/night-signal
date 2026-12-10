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


if __name__ == "__main__":
    unittest.main()
