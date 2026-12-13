import copy
import unittest
from night_signal_claim_scope import CONTRACT, digest, validate


class ClaimScopeTest(unittest.TestCase):
    def setUp(self):
        self.f = {"e1:f1": "The publisher announced the new service.",
                  "e1:f2": "An earlier product is still available."}
        self.c = [{"kind":"headline", "text":"新サービスを発表", "fact_ids":["e1:f1"]},
                  {"kind":"point", "text":"同社が新サービスを発表した。", "fact_ids":["e1:f1"]}]
        self.r = {"contract":CONTRACT, "event_identity":"release:service",
                  "source_sha256":"a"*64, "fact_inventory_sha256":digest(self.f),
                  "fact_dispositions":{"e1:f1":"in_scope", "e1:f2":"different_event"},
                  "approved_claims":{digest(c):"supported" for c in self.c},
                  "required_claims":[digest(c) for c in self.c]}

    def run_gate(self, claims=None, facts=None, source="a"*64):
        return validate("release:service", source, self.c if claims is None else claims,
                        self.f if facts is None else facts, self.r)

    def test_good(self):
        self.assertEqual(self.run_gate(), {"independently_scoped_claims":2,"dispatch_authorized":False})

    def test_other_event_despite_same_source(self):
        other = {"kind":"point", "text":"旧製品は今も使える。", "fact_ids":["e1:f2"]}
        self.r["approved_claims"][digest(other)] = "supported"
        with self.assertRaisesRegex(ValueError, "outside"):
            self.run_gate(self.c+[other])

    def test_out_of_scope_with_good_citation_also(self):
        other = {**self.c[1], "fact_ids":["e1:f1","e1:f2"]}
        self.r["approved_claims"][digest(other)] = "supported"
        with self.assertRaisesRegex(ValueError, "outside"):
            self.run_gate([self.c[0],other])

    def test_false_paraphrase_with_valid_id(self):
        bad=copy.deepcopy(self.c)
        bad[1]["text"]="同社が新サービスを終了した。"
        with self.assertRaisesRegex(ValueError, "wording"):
            self.run_gate(bad)

    def test_source_and_fact_id_reuse(self):
        with self.assertRaisesRegex(ValueError, "exact source"):
            self.run_gate(source="b"*64)
        with self.assertRaisesRegex(ValueError, "exact source"):
            self.run_gate(facts={**self.f,"e1:f1":"Different text."})

    def test_omitted_headline_and_unknown_scope(self):
        with self.assertRaisesRegex(ValueError, "headline"):
            self.run_gate(self.c[1:])
        self.r["fact_dispositions"].pop("e1:f1")
        with self.assertRaisesRegex(ValueError, "outside"):
            self.run_gate()

    def test_required_support_cannot_disappear(self):
        with self.assertRaisesRegex(ValueError, "required claims"):
            self.run_gate(self.c[:1])
