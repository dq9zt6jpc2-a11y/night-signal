#!/usr/bin/env python3
"""Regression: the publisher dateline, not the discovery feed, owns time."""
import datetime as dt
import json
import subprocess
import unittest

import night_signal_core as c

TITLE = "米中首脳会談を前に、USTR代表「バイデン氏、韓国企業の中国での半導体増産を容認」と批判…対中輸出規制の維持を"
REC = {
    "title": TITLE, "source_class": "discovered_media", "observed": True,
    "published_date": "2027-01-01",
    "url": "https://example.com/article/358990?page=2",
    "excerpt": TITLE + "再確認 12/14(月) 11:59 share シェア 閉じる 米中の貿易休戦は来年1月までとなっている。"
    " 両国は2025年10月に合意した。 関連記事 新たな情報 1/1(金) 12:57",
}
REF = dt.date(2027, 1, 1)


class TemporalProvenance(unittest.TestCase):
    def test_aggregator_recrawl_not_publication(self):
        self.assertEqual(c.headline_dateline(TITLE, REC["excerpt"], REF), dt.date(2026, 12, 14))
        self.assertFalse(c.record_document_is_current(REC, REF.isoformat()))
        self.assertFalse(c.publication_evidence_record({"label": "アジア経済"}, REF.isoformat(), REC))

    def test_fresh_other_subject_and_date(self):
        title = "新工場の設備搬入を完了したと自動車メーカーが発表"
        record = {**REC, "title": title, "excerpt": title + " 1/1(金) 09:00 発表した。昨年の計画を実行した。"}
        self.assertTrue(c.record_document_is_current(record, REF.isoformat()))
        self.assertEqual(c.source_publication_day(record, REF), REF)

    def test_new_year_boundary(self):
        title = "企業が次世代製品の量産開始について新しい計画を発表"
        self.assertEqual(c.headline_dateline(title, title + " 12/31(木) 15:00", REF), dt.date(2026,12,31))
        self.assertEqual(c.headline_dateline(title, title + " 1/1(金) 15:00", REF), REF)

    def test_no_guess_from_related_dates_or_conflicting_weekday(self):
        title = "新工場の設備搬入を完了したと自動車メーカーが発表"
        self.assertIsNone(c.headline_dateline(title, title + "。 関連記事 12/14(月) 11:59", REF))
        self.assertIsNone(c.headline_dateline(title, title + " 12/14(火) 11:59", REF))
        self.assertIsNone(c.headline_dateline(title, title + " 12/14(月) 11:59 " + title + " 1/1(金) 12:00", REF))

    def test_relative_month_exact(self):
        source = [("期限は来年1月までとなっている。2025年10月に合意。", dt.date(2026,12,14))]
        self.assertTrue(c.relative_calendar_conflict("期限は2026年1月まで", source))
        self.assertFalse(c.relative_calendar_conflict("期限は2027年1月まで", source))
        self.assertFalse(c.relative_calendar_conflict("2025年10月に合意した", source))
        self.assertFalse(c.relative_calendar_conflict("2026年1月まで", [("翌年1月まで", dt.date(2026,12,14))]))
        self.assertTrue(c.relative_calendar_conflict("来年1月まで", source, REF))
        self.assertTrue(c.relative_calendar_conflict("期限は2026年7月10日", [("期限は2027年7月10日", REF)]))

    def test_fresh_extension_and_independent_old_history(self):
        source = [("旧契約は2025年10月に合意。期限は来年1月。", dt.date(2026,12,14)),
                  ("2027年1月10日から2027年7月10日まで延長する。", dt.date(2026,12,24))]
        self.assertFalse(c.relative_calendar_conflict("2027年7月10日まで延長", source))
        self.assertTrue(c.relative_calendar_conflict("2026年1月まで延長", source))

    def test_frozen_issue_not_reinterpreted(self):
        # Historical replay still uses the original validator contract.
        record = {**REC, "published_date": "2026-12-31"}
        self.assertTrue(c.record_document_is_current(record, "2026-12-31"))

    def test_live_frozen_evidence(self):
        raw = subprocess.run(["git","show","b00cf9e3f0cb47b53220058fd805639f352dce41:state/2026-12-31/evidence.json"],
                             capture_output=True, text=True, check=True).stdout
        def rows(data):
            if isinstance(data, dict):
                if "358990" in str(data.get("url","")) and data.get("excerpt"):
                    yield data
                for value in data.values():
                    yield from rows(value)
            elif isinstance(data,list):
                for value in data:
                    yield from rows(value)
        real = next(rows(json.loads(raw)))
        self.assertEqual(c.source_publication_day(real, REF), dt.date(2026,12,14))
        self.assertFalse(c.record_document_is_current({**real, "published_date": REF.isoformat()}, REF.isoformat()))

if __name__ == "__main__":
    unittest.main()
