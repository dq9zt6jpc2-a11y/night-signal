import copy,json,unittest
from night_signal_correction_delta import validated_delta,digest,PROOF

def encode(x): return json.dumps(x,ensure_ascii=False,sort_keys=True).encode()

class Corrections(unittest.TestCase):
    def setUp(self):
        self.old={"issue_date":"2026-12-12","cards":[{"title":"Unrelated","detail":{"slug":"unrelated.html"}},
                    {"title":"Initial source","detail":{"slug":"target.html"}}],
                    "pending_editorial_events":[{"event_id":"pending"}],
                    "coverage_manifest":{"evidence_sha256":"a"*64,"collection":"unchanged"}}
        self.new=copy.deepcopy(self.old)
        self.new["cards"][1]["title"]="Corrected with primary source"
        self.new["coverage_manifest"]["evidence_sha256"]="b"*64
        self.proof={"issue_date":"2026-12-12","contract":PROOF,"base_sha256":digest(encode(self.old)),
                    "authoritative_source_sha256":"c"*64,"independent_identity_receipt_sha256":"d"*64,
                    "base_event_identity_sha256":"e"*64,"replacement_event_identity_sha256":"e"*64,
                    "detail_slug":"target.html","base_evidence_sha256":"a"*64,"replacement_evidence_sha256":"b"*64}

    def validate(self,new=None,proof=None):
        new=self.new if new is None else new
        return validated_delta(encode(self.old),encode(new),
            (self.proof|{"corrected_sha256":digest(encode(new))})| (proof or {}))

    def test_approved_exact_scope_is_only_a_draft(self):
        result=self.validate()
        self.assertEqual(result["other_cards_preserved"],1)
        self.assertFalse(result["dispatch_authorized"])

    def test_changed_other_card_changed_slug_added_card_or_pending_disappears(self):
        for change in ("unrelated","slug","append","pending"):
            edited=copy.deepcopy(self.new)
            if change=="unrelated": edited["cards"][0]["title"]="Changed"
            if change=="slug": edited["cards"][1]["detail"]["slug"]="other.html"
            if change=="append": edited["cards"].append(edited["cards"][1])
            if change=="pending": edited["pending_editorial_events"]=[]
            with self.assertRaises(ValueError): self.validate(edited)

    def test_stale_base_or_different_event_or_lost_origin_is_rejected(self):
        for diff in ({"base_sha256":"0"*64},{"replacement_event_identity_sha256":"1"*64},
                     {"authoritative_source_sha256":None},{"independent_identity_receipt_sha256":"unknown"},
                     {"replacement_evidence_sha256":"0"*64}):
            with self.assertRaises(ValueError): self.validate(proof=diff)

if __name__=="__main__": unittest.main()
