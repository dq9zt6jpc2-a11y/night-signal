"""Reader depth tests. No external requests or model calls."""
import unittest
from unittest.mock import patch
import night_signal_core as c


class ReaderDepth(unittest.TestCase):
    def test_fragment(self):
        self.assertTrue(c.fragment_only("同社は新しい… 残り 529 文字／全文 579 文字"))
        self.assertTrue(c.fragment_only("Alpha AI Beta Labs Gamma Robotics。"))
        self.assertFalse(c.fragment_only("宇都宮は93対74で勝利した。"))
        self.assertFalse(c.fragment_only("受付は12月30日まで。残り 529 文字／全文 579 文字"))

    def test_recovery_routes_fragment(self):
        row = dict(excerpt="会談は… 残り 40 文字／全文 70 文字", url="https://example.org")
        with patch.object(c, "enrichment_target_urls",return_value=set()):
            old, = c.enrich_discovered_records({}, "2026-12-29", [row])
            new, = c.enrich_discovered_records({}, "2026-12-30", [row])
        self.assertNotIn("reader_depth_gap",old)
        self.assertEqual(new["reader_depth_gap"],"fragment_only")
        self.assertFalse(c.actual_article_body(new))

    def test_grounded_context(self):
        title = "家庭向け蓄電池の補助金制度を変更"
        source = "家庭向け蓄電池の補助金制度で、賃貸住宅でも申請できるようになった。"
        facts = [dict(evidence_id="e1",id="e1:f2",text=source)]
        first = ("補助制度が変わった。",["e1"],["e1:f1"],[])
        self.assertEqual(c.reader_missing_context(title,facts,[first]),"e1:f2")
        self.assertIsNone(c.reader_missing_context(title,facts,[(first[0],["e2"],["e2:f1"],[])]))
        self.assertIsNone(c.reader_missing_context(title,facts,[first,(source,["e1"],["e1:f2"],[])]))
        self.assertIsNone(c.reader_missing_context("試合結果",facts,[first]))

    def test_short_is_not_a_defect(self):
        title = "消費量が24.8％増"
        self.assertTrue(c.headline_measurement_gap(title, ["身近な存在になった。"]))
        self.assertFalse(c.headline_measurement_gap(title, ["消費量は前年比24.8%増えた。"]))
        self.assertFalse(c.headline_measurement_gap("試合結果", ["宇都宮が93対74で勝利。"]))
