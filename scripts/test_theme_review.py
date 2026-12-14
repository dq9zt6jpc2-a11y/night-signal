import unittest
from night_signal_theme_review import INDEX, review


class Review(unittest.TestCase):
    def test_probe(self):
        def mock(url):
            if url == INDEX["Honda"]:
                raise TimeoutError()
            if url.endswith(".xml"):
                return b"<rss><channel><item><link>/a</link><pubDate>Mon, 14 Dec 2026 04:00:00 GMT</pubDate></item><item><link>/b</link><pubDate>Mon, 14 Dec 2026 07:00:00 GMT</pubDate></item></channel></rss>"
            return b'<a href="/news/20261214">notice</a>'
        doc = {"issue_date":"2026-12-14","cards":[{"category":"OpenAI","detail":{"sources":[{"url":"https://openai.com/a/"}]}}],
               "coverage_manifest":{"collection_completed_at_jst":"2026-12-14T14:00:00+09:00"}}
        result = review(doc, mock)
        self.assertFalse(result["certifies_coverage"])
        rows = result["topics"]
        self.assertEqual(len(rows), 10)
        self.assertEqual(rows["Honda"]["status"], "unavailable")
        self.assertEqual(rows["OpenAI"]["cited"], 1)
        self.assertEqual(rows["OpenAI"]["check_uncited"], [])
        self.assertEqual(len(rows["SoftBank"]["verify_time"]), 1)
        self.assertEqual(len(rows["日本経済"]["check_uncited"]), 1)
