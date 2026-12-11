#!/usr/bin/env python3
import copy
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
import night_signal_archive_source_capture as c

ROOT=Path(__file__).resolve().parents[1]
REQ=json.loads((ROOT/"archive-source-requests/2026-11-28/tokyo-cpi.json").read_text())
DOC=("総務省統計局\n統計メールニュース No.1921(2026.11.27)\n"
     "■消費者物価指数（東京都区部:2026年11月中旬速報値）\n"
     "○総合指数は103.8と、１年前に比べ2.8%の上昇。\n"
     "○生鮮食品を除く総合指数は103.9と、１年前に比べ2.9%の上昇。\n"
     "○生鮮食品及びエネルギーを除く総合指数は103.6と、１年前に比べ2.5%の上昇。\n"
     "https://www.stat.go.jp/data/cpi/sokuhou/tsuki/index-z.html\n"
     "□労働力調査、家計調査\n")
NOW=datetime.fromisoformat("2026-12-02T23:00:00+09:00")

class CaptureTests(unittest.TestCase):
    def test_exact_base_and_late_date(self):
        self.assertEqual(c.frozen_request(ROOT,REQ),REQ["base_sha256"])
        for key,value in [("event_id","g999"),("base_sha256",{}),("event_anchors",["違う事件","3.9%"])]:
            with self.assertRaises(ValueError):
                c.frozen_request(ROOT,dict(REQ,**{key:value}))
        with self.assertRaises(ValueError):
            c.document_date("https://example.test/2026-11-27")
        with self.assertRaises(ValueError):
            c.document_date(DOC+"2026年11月28日公表")
        with self.assertRaises(ValueError):
            c.extract_pdf(b"<html>Access denied</html>")

    @patch.object(c.recovery,"direct_source_bytes",return_value=(b"%PDF-synthetic","application/pdf",REQ["url"]))
    @patch.object(c,"extract_pdf",return_value=DOC)
    def test_late_receipt_and_reject_mismatch(self,*_):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            result=c.capture(ROOT,REQ,root/"good",now=NOW)
            self.assertEqual(result["published_date"],"2026-11-27")
            self.assertEqual(result["acquired_at_jst"],NOW.isoformat())
            self.assertFalse(result["production_changed"])
            self.assertFalse(result["reader_publication_verified"])
            self.assertIn("103.9",result["section"])
            self.assertEqual((root/"good/source.txt").read_text(),DOC)
            for key,value in [("published_date","2026-11-28"),("section_end","missing")]:
                with self.assertRaises(ValueError):
                    c.capture(ROOT,dict(REQ,**{key:value}),root/"bad",now=NOW)
            with self.assertRaises(ValueError):
                c.capture(ROOT,REQ,root/"wrong-date",now=datetime.fromisoformat("2026-11-28T18:00:00+09:00"))



class BankOfJapanNoticeDateTest(unittest.TestCase):
    def test_date_line_not_a_future_release_date_or_inferred_from_filename(self):
        url = "https://www.boj.or.jp/statistics/outline/notice_2026/not261211a.pdf"
        text = ("貸出約定平均金利の推移における一部系列の更新取止めについて\n\n"
                "２０２６ 年 １２ 月 １１ 日\n日本銀行金融機構局\n\n"
                "2027 年 5 月 25 日公表分をもって更新を取り止めます。\n"
                "2027 年 5 月 26 日公表分をもって更新を終了します。\n")
        self.assertEqual(c.pdf_publication_date(text, url).isoformat(), "2026-12-11")
        for wrong_text, wrong_url in (
            (text.replace("日本銀行金融機構局", "金融機構局"), url),
            (text.replace("２０２６ 年 １２ 月 １１ 日", "発行日不明"), url),
            (text, url.replace("www.boj.or.jp", "example.org")),
            (text, url.replace("/statistics/outline/", "/unregistered/")),
        ):
            with self.subTest(url=wrong_url), self.assertRaises(ValueError):
                c.pdf_publication_date(wrong_text, wrong_url)


if __name__=="__main__": unittest.main()
