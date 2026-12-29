import unittest
import night_signal_core as c


class Relations(unittest.TestCase):
    def test_baseline(self):
        src = ["Capacity rose from 500 MW to 1 GW."]
        self.assertFalse(c.qualification_defects("500MWから1000MWに増加", src))
        self.assertIn("reversed_baseline", c.qualification_defects("1GWから500MWに減少", src))
        self.assertIn("missing_ordered_change", c.qualification_defects("1GWに増加", src))
        self.assertFalse(c.measurement_transitions("range of 3% to 5%"))

    def test_direction(self):
        self.assertIn("reversed_rate", c.qualification_defects("売上は4%増加", ["Revenue fell by 4%."]))
        self.assertFalse(c.qualification_defects("売上は4%減少", ["Revenue fell by 4%."]))

    def test_counterevidence(self):
        for original, good, bad in [
            ("The team failed to replicate the results.", "結果は再現できなかった", "結果を再現した"),
            ("The effect was not statistically significant.", "統計的に有意ではなかった", "明確な効果が出た"),
            ("Correlation does not imply causation.", "因果関係は未確認", "利用増が原因だ")]:
            self.assertFalse(c.qualification_defects(good, [original]))
            self.assertTrue(c.qualification_defects(bad, [original]))

    def test_sequence(self):
        self.assertIn("unsupported_causation", c.qualification_defects("停電が原因と判明", ["停電後に設備が停止した。"]))
        self.assertFalse(c.qualification_defects("停電が原因と判明", ["停止の原因は停電だった。"]))
