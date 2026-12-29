import unittest
from night_signal_core import missing_measurements, measured_values


class Measurements(unittest.TestCase):
    def test_quantity_and_attribution(self):
        fact = dict(id="e1:f1", evidence_id="e1", text="Subscribers rose 89% year over year.")
        for text, source in [("加入者は増加", "e1"), ("89人増えた", "e1"),
                             ("89%増", "e2"), ("89ポイント上昇", "e1")]:
            point = (text, [source], ["e1:f1"], [])
            self.assertEqual(missing_measurements([fact], [point]), {"e1:f1"})
        good = ("加入者は前年比８９％増", ["e1"], ["e1:f1"], [])
        self.assertEqual(missing_measurements([fact], [good]), set())

    def test_scale(self):
        self.assertEqual(measured_values("1.2 GW"), measured_values("1,200メガワット"))
        self.assertEqual(measured_values("25 bps"), measured_values("0.25 percentage points"))
        self.assertNotEqual(measured_values("25%"), measured_values("25 bps"))
        self.assertFalse(measured_values("2026年 25 MWh 12ギガワット時"))

    def test_partial(self):
        fact = dict(id="e1:f1", evidence_id="e1", text="供給量は1GWから2GWへ")
        p = ("2GWへ増加", ["e1"], ["e1:f1"], [])
        self.assertEqual(missing_measurements([fact],[p]), {"e1:f1"})
        self.assertFalse(missing_measurements([fact],[p,("従来は1000MW", *p[1:])]))
