"""Offline tests for extraction and claim boundaries."""
import unittest
from unittest.mock import patch
import night_signal_core as c


class Qualifications(unittest.TestCase):
    def test_scope(self):
        src = ["An export requires a license. Some operators are exempt from the rule."]
        self.assertIn("absolute_ban_unsupported", c.qualification_defects("輸出を全面禁止",src,headline=True))
        self.assertIn("missing_exception", c.qualification_defects("輸出は許可制",src))
        self.assertIn("license_reversed", c.qualification_defects("許可は不要",src))
        self.assertEqual(c.qualification_defects("全面禁止ではなく許可制で、一部事業者は適用除外。",src),[])

    def test_stage(self):
        self.assertIn("legislative_stage_advanced", c.qualification_defects("法案が成立した",["The bill passed the Senate."]))
        self.assertFalse(c.qualification_defects("上院可決、法案成立へ",["The bill passed the Senate."]))
        self.assertIn("approval_not_established", c.qualification_defects("取得は承認済み",["The acquisition is subject to regulatory approval."]))
        self.assertFalse(c.qualification_defects("当局の承認を条件に取得",["The acquisition is subject to regulatory approval."]))

    def test_attribution(self):
        source = ["The firm reportedly raised funds."]
        self.assertIn("attribution_missing", c.qualification_defects("資金を調達した",source))
        self.assertFalse(c.qualification_defects("資金を調達したと報じられた",source))
        self.assertFalse(c.qualification_defects("資金を調達した",source+["The firm confirmed the funding."]))

    def test_dedup_cannot_erase_exception(self):
        rows = [dict(id="e001:f01",text="新規の製造装置の輸出には許可が必要となる。"),
                dict(id="e001:f02",text="ただし既存の特定施設には適用されない。")]
        entry = [("e001",dict(title="製造装置の輸出条件が変わる",excerpt=""))]
        with patch.object(c,"editor_source_fact_inventory",return_value=rows), patch.object(
                c.state_contract,"materially_same_fact",return_value=True):
            self.assertEqual(len(c.editor_required_source_facts(entry,"2026-12-29")["e001"]),1)
            self.assertEqual(len(c.editor_required_source_facts(entry,"2026-12-30")["e001"]),2)
