"""Regression based on the original Dec 9 Honda evidence, not a live edit."""
import json
import os
from pathlib import Path
import unittest
import night_signal_core as core


class HondaIntake(unittest.TestCase):
    def setUp(self):
        root=Path(os.environ.get("NS_INTEGRATED_FIXTURE",Path(__file__).resolve().parents[1]))
        data=json.loads((root/"state/2026-12-09/evidence.json").read_bytes())
        self.row=next(r for r in data["categories"]["Honda"]["records"]
                      if r.get("url")=="https://response.jp/article/2026/12/08/419921.html")
        self.category=core.configured_category_contracts()["Honda"]
        self.title=core.record_public_title(self.row)

    def test_original_bundle_rule_is_not_rewritten(self):
        self.assertTrue(core.record_is_low_importance_routine(self.category,self.title,self.row,"2026-12-09"))

    def test_future_policy_distinguishes_completed_announcement(self):
        self.assertFalse(core.record_is_low_importance_routine(self.category,self.title,self.row,
                         core.HONDA_ANNOUNCEMENT_SCOPE_FROM))

    def test_headline_only_limited_body_speculation_and_another_entity_are_not_exempt(self):
        for title,row in (
            (self.title,dict(self.row,excerpt=self.title)),
            (self.title,dict(self.row,body_transport_limit_reached=True)),
            (self.title.replace("発売へ","との見方、発売へ"),self.row),
        ):
            self.assertFalse(core.honda_body_reports_product_announcement(self.category,title,row))
        self.assertFalse(core.honda_body_reports_product_announcement(dict(label="F1"),self.title,self.row))

if __name__=="__main__":
    unittest.main()
