import copy
import unittest

from night_signal_claim_scope import CONTRACT, digest
from night_signal_correction_delta import digest as byte_digest
from night_signal_correction_preflight import check
import test_night_signal_correction_delta as fixture_data

encode = fixture_data.encode


class Preflight(unittest.TestCase):
    def setUp(self):
        fixture = fixture_data.Corrections()
        fixture.setUp()
        self.old, self.new, self.proof = fixture.old, fixture.new, fixture.proof
        self.raw = b"Official correction"
        self.proof["authoritative_source_sha256"] = byte_digest(self.raw)
        self.facts = {"f1":self.raw.decode()}
        self.claims = [{"kind":"headline","text":self.new["cards"][1]["title"],"fact_ids":["f1"]}]
        self.receipt = {"contract":CONTRACT,
                        "event_identity":self.proof["base_event_identity_sha256"],
                        "source_sha256":byte_digest(self.raw),
                        "rendered_card_sha256":digest(self.new["cards"][1]),
                        "fact_inventory_sha256":digest(self.facts),
                        "fact_dispositions":{"f1":"in_scope"},
                        "approved_claims":{digest(self.claims[0]):"supported"},
                        "required_claims":[digest(self.claims[0])]}
        self.pin = digest(self.receipt)

    def preflight(self):
        self.proof["corrected_sha256"] = byte_digest(encode(self.new))
        return check(encode(self.old),encode(self.new),self.proof,self.raw,
                     self.facts,self.claims,self.receipt,trusted_scope_sha256=self.pin)

    def test_bound_correction_validation_does_not_dispatch(self):
        self.assertEqual(self.preflight()["independently_scoped_claims"],1)
        self.assertFalse(self.preflight()["dispatch_authorized"])

    def test_editor_cannot_replace_independent_scope_receipt(self):
        self.receipt["fact_dispositions"]["f2"]="in_scope"
        with self.assertRaisesRegex(ValueError,"pinned receipt"):
            self.preflight()

    def test_unreviewed_detail_and_source_cannot_be_swapped_in(self):
        card = copy.deepcopy(self.new["cards"][1])
        self.new["cards"][1]["detail"]["summary"]="Other news"
        with self.assertRaisesRegex(ValueError,"reviewed card"):
            self.preflight()
        self.new["cards"][1] = card
        self.raw = b"Another release"
        with self.assertRaisesRegex(ValueError,"source pinned"):
            self.preflight()
