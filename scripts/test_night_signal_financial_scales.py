import unittest

from night_signal_core import normalized_financial_amounts, numeric_claims, summary_claims_supported_by_source_facts


class FinancialScales(unittest.TestCase):
    def test_round_valuation_in_english_and_japanese(self):
        facts = [{"text": "First external round raised more than $10bn and the valuation exceeded $140bn."}]
        self.assertTrue(summary_claims_supported_by_source_facts(
            "初の外部調達は100億米ドル超で、企業評価額は1,400億米ドルを超えた。", facts))
        for incorrect in ("140億米ドル", "1兆4,000億米ドル", "1,400億円"):
            with self.subTest(incorrect=incorrect):
                self.assertFalse(summary_claims_supported_by_source_facts(
                    f"初の外部調達は100億米ドル超で、企業評価額は{incorrect}を超えた。", facts))

    def test_historical_yuan_conversion_uses_qualified_dollar_unit(self):
        facts = [{"text": "China allocated 250 billion yuan (about 37.27 billion U.S. dollars)."}]
        self.assertTrue(summary_claims_supported_by_source_facts(
            "中国は2,500億元（約372.7億米ドル）を割り当てた。", facts))
        self.assertFalse(summary_claims_supported_by_source_facts(
            "中国は2,500億元（約37.27億米ドル）を割り当てた。", facts))

    def test_short_official_fee_is_retained_not_reinterpreted(self):
        import json
        import subprocess
        import night_signal_core as core
        original = json.loads(subprocess.check_output([
            "git", "show", "2a838ecebd3df5367766cc0c9a0cbc8e0c2debf6:state/2026-12-10/evidence.json"]))
        record = next(r for r in original["categories"]["OpenAI"]["records"]
                      if "india-trial-renewals-and-continuation-offers" in r.get("url", ""))
        short = "通常料金は月額 ₹399 です。"
        def facts(one, day):
            return [f["text"] for f in core.editor_source_fact_inventory("e001", one, day)]
        before, after = facts(record, "2026-12-10"), facts(record, "2026-12-11")
        self.assertNotIn(short, before)
        self.assertIn(short, after)
        self.assertEqual([v for v in after if v != short], before)
        impostor = dict(record, url="https://example.net/article", publisher_url=record["url"])
        self.assertFalse(core.short_official_tariff(impostor, short, "2026-12-11"))
        self.assertNotIn(short, facts(impostor, "2026-12-11"))
        self.assertFalse(core.short_official_tariff(record, "今すぐ月額399円で購読", "2026-12-11"))
        self.assertFalse(core.short_official_tariff(record, "通常料金は月額399です。", "2026-12-11"))
        self.assertFalse(core.short_official_tariff(record, "通常料金は月額399円？", "2026-12-11"))

    def test_scale_requires_explicit_currency(self):
        self.assertEqual(normalized_financial_amounts("€2.5bn; £350mn; $1tn")[0],
                         [("EUR", 2.5e9), ("GBP", 350e6), ("USD", 1e12)])
        self.assertEqual(normalized_financial_amounts("5bn tokens; $4bnext")[0],
                         [("USD", 4.0)])
        self.assertNotIn(5e9, numeric_claims("5bn tokens"))
        self.assertIn(2.5e9, numeric_claims("€2.5bn"))


if __name__ == "__main__":
    unittest.main()
