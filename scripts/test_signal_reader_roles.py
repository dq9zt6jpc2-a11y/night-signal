"""Offline tests for explanations removed while citations survive."""
import unittest
import night_signal_core as core


class ExplanationTests(unittest.TestCase):
    def check_gap(self, source, explanation):
        title = "研究所が新計画を発表"
        facts = [dict(id="e001:f01", evidence_id="e001", text=source)]
        point = ("研究所が新計画を発表した。", ["e001"], ["e001:f01"], [])
        full = (point[0] + explanation, *point[1:])
        self.assertEqual(core.missing_reader_roles(title, facts, [full]), set())
        self.assertEqual(core.missing_reader_roles(title, facts, [point]), {"e001:f01"})

    def test_rationale(self):
        self.check_gap("The plan could damage relations with local businesses.",
                       "地元企業との関係に悪影響が出ると説明した。")

    def test_phasing(self):
        self.check_gap("The laboratory will open in three phases over the next year.",
                       "来年にかけて段階的に開設する。")

    def test_duties(self):
        self.check_gap("The new director is responsible for managing laboratory staff.",
                       "新所長は人員を管理する役割を担う。")

    def test_stakes(self):
        self.check_gap("The research contest offers a cash prize for the first solution.",
                       "最初の解答には懸賞金が出る。")

    def test_comparisons(self):
        for change in ("2026年から2027年に延期した。", "売上比率が29％から20％に低下した。"):
            self.check_gap("研究所が新計画を発表し、" + change, change)

    def test_qualifications_are_visible(self):
        for source, incomplete in [
            ("調査では第三者に影響を及ぼした証拠は見つかっていない。", "調査では第三者に影響を及ぼした。"),
            ("規制で輸出を制限するが、既存の契約は適用除外となる。", "規制で輸出を制限する。"),
            ("通信網の拡張により利用できる地域が増えるが、一部では利用できない。", "通信網の拡張により利用できる地域が増える。"),
            ("住宅の補助金を拡大し、賃貸でも申請できるようになった。", "住宅の補助金を拡大し、"),
            ("住宅の補助金を拡大し、賃貸でも申請できるようになった。", "輸出に影響する。"),
        ]:
            self.assertFalse(core.reader_context_supported(incomplete, source, True))
            self.assertTrue(core.reader_context_supported(source, source, True))

    def test_no_unrelated_context(self):
        point = ("新計画が発表された。", ["e001"], ["e001:f01"], [])
        for eid, ref, text in [
            ("e001", "f01", "新計画と別の市場（EUR/USD）は前年の5％から3％に低下した。"),
            ("e001", "f01", "懸念国への輸出条件が変更された。"),
            ("e001", "f01", "外部サイト【写真】賞金総額を公表した選手"),
            ("e002", "f01", "新計画は段階的に実施される。"),
            ("e001", "f09", "新計画に伴い違約金が発生した。"),
        ]:
            facts = [dict(id=eid + ":" + ref, evidence_id=eid, text=text)]
            self.assertFalse(core.missing_reader_roles("新計画", facts, [point]), text)


if __name__ == "__main__":
    unittest.main()
