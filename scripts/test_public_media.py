"""Offline regression checks for public index discovery."""
import unittest
import night_signal_core as c
import night_signal_media as m

ROOT = "https://www.technologyreview.jp/"


class Checks(unittest.TestCase):
    def test_jst_origin_and_duplicate(self):
        def row(link):
            return f"<item><link>{link}</link><title>研究と実用化の変化</title><pubDate>Sun, 27 Dec 2026 21:22:22 +0000</pubDate></item>"
        xml = ("<rss>"+row(ROOT+"s/1")*2+row("https://invalid.example/s/1")+"</rss>").encode()
        self.assertEqual(m.discover(ROOT, xml, "2026-12-28", c), [("2026-12-28","研究と実用化の変化",ROOT+"s/1")])
        self.assertFalse(m.discover(ROOT, xml, "2026-12-27", c))
        self.assertFalse(m.discover(ROOT, xml, "2026-12-31", c))

    def test_unverified(self):
        class Snap:
            count=0
            def request(self,url,timeout):
                self.count+=1
                raise TimeoutError()
        snap=Snap()
        rows,report=m.collect([dict(url=ROOT,source_role="independent_media_or_data",category=k)
                               for k in ("OpenAI","SoftBank")],"2026-12-28",snap,c)
        self.assertEqual(snap.count,1)
        self.assertEqual(rows,[])
        self.assertEqual(report[0]["status"],"unverified")

    def test_article_not_shell(self):
        title="日本企業の設備投資が増加"
        for tag in ("<nav>","<article>会員限定記事です"):
            raw=("<html><title>"+title+"</title>"+tag+title*30+"</article></html>").encode()
            self.assertFalse(m.extract(raw,"text/html; charset=utf-8","https://www.nippon.com/ja/a",title,"2026-12-28",c))
        self.assertFalse(m.fits(c,"日本経済","原宿と東京の文化を楽しむ"))
        self.assertFalse(m.fits(c,"SoftBank","Farming in Europe"))


if __name__=="__main__":
    unittest.main()
