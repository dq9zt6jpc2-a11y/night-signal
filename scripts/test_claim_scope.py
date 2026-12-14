import unittest
from night_signal_reader_claim_binding_v1 import claim_defect, transaction_key

class ReaderTest(unittest.TestCase):
    def test_entity(self):
        card = dict(category="Honda", title="本田花子選手と契約",summary="本田花子選手を支援")
        self.assertTrue(claim_defect(card,[]))
        self.assertFalse(claim_defect(dict(card,title="ホンダ、本田花子選手と契約"),[]))

    def test_market(self):
        card = dict(title="ベトナム向け二輪累計生産5億台",detail=dict(sources=[dict(url="u")]))
        for excerpt in ["ベトナムに投資 二輪累計生産5億台記念式典","ベトナム向け累計生産15億台",
                        "ベトナム向け累計販売5億台","日本向け累計生産5億台"]:
            self.assertTrue(claim_defect(card,[dict(url="u",excerpt=excerpt)]))
        self.assertFalse(claim_defect(card,[dict(url="u",excerpt="ベトナム国内の二輪累計生産台数が５億台")]))

    def test_pair(self):
        card = dict(title="AlphaとBetaの合併交渉が決裂",summary="AlphaとBetaの合併交渉が決裂した",
                    change_class="new_event",source_published_date="2026-12-15")
        key=transaction_key(card)
        self.assertTrue(key)
        self.assertEqual(key,transaction_key(dict(card,title="BetaとAlphaの合併協議が破談")))
        for name in ("再開","決裂か","決裂を否定","決裂との報道","成立"):
            self.assertFalse(transaction_key(dict(card,title="AlphaとBetaの合併交渉が"+name)))
        self.assertNotEqual(key,transaction_key(dict(card,source_published_date="2026-12-16")))
