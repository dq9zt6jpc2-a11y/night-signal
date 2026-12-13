import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from night_signal_edition_chain import report
from night_signal_cloud_feedback import retain_reader_verifications
from night_signal_operational_audit import release_status, vision_acceptance

ISSUE="2026-12-12"
REPO=Path(__file__).resolve().parents[1]
FROZEN="41a9986fc5077719c05fca454e1f00ad1f02ffe3"

def receipt(at, *, root="a", dated="b", detail="c", review="d", pending=0, bound=True):
    source={"issue_date":ISSUE,"root_sha256":root*64,
            "verified_files_sha256":{"index.html":root*64,f"{ISSUE}/index.html":dated*64,f"{ISSUE}/details/one.html":detail*64},
            "confirmed_at":ISSUE+"T"+at+"+09:00","confirmed_by_deadline":at<="19:00:00",
            "confirmed_complete_by_deadline":at<="19:00:00" and pending==0,
            "edition_complete":pending==0,"pending_editorial_events":pending}
    if bound:
        source["edition_chain"]={"issue_date":ISSUE,"artifact_state":"bound",
            "artifact_binding":{"issue_date":ISSUE,"sha256":{"evidence.json":"e"*64,
                "editor_packet.json":"f"*64,"editor_review.json":review*64,"issue.json":"1"*64}},
            "coverage":{"state":"no_internal_gaps_reported"},
            "candidate_inventory":{"sha256":"8"*64}}
    return source


class AcceptanceTest(unittest.TestCase):
    def test_cannot_borrow_time_from_another_version(self):
        early=receipt("18:55:00")
        for changed in ({"root":"1"},{"dated":"1"},{"detail":"1"},{"review":"1"},{"bound":False}):
            late=receipt("19:05:00",**changed)
            result=release_status(late,{"first_reader_verification":early})
            self.assertFalse(result["editor_current_version_ontime"])
            self.assertEqual(result["first_editor_resolved_reader_seen_at"],early["confirmed_at"])

    def test_existing_same_exact_version_keeps_actual_early_observation(self):
        earlier=receipt("18:55:00")
        later=receipt("19:05:00")
        self.assertTrue(release_status(later,{"reader_verifications":[earlier]})["editor_current_version_ontime"])

    def test_provisional_first_is_distinct_from_first_resolved(self):
        early=receipt("14:30:00",pending=21)
        late=receipt("19:05:00")
        result=release_status(late,{"first_reader_verification":early})
        self.assertEqual(result["first_reader_seen_at"],early["confirmed_at"])
        self.assertEqual(result["first_editor_resolved_reader_seen_at"],late["confirmed_at"])
        self.assertFalse(result["editor_current_version_ontime"])

    def test_unverified_or_future_feedback_cannot_supply_ontime_credit(self):
        current=receipt("18:45:00")
        current["confirmed_complete_by_deadline"]=False
        future=receipt("18:55:00")
        bad=receipt("18:35:00")
        bad["edition_chain"]["artifact_binding"]["sha256"].pop("issue.json")
        self.assertFalse(release_status(current,{"reader_verifications":[future,bad]})["editor_current_version_ontime"])

    def test_pending_zero_and_internal_gaps_is_not_final_complete(self):
        current=receipt("18:00:00")
        current["edition_chain"]["coverage"]={"state":"known_gaps","categories":{"A":{"missing_official_results":1}}}
        outcome=vision_acceptance(current,release_status(current,None))
        self.assertEqual(outcome["state"],"failed")
        self.assertIn("known_unreported_official_results",outcome["failed"])
        self.assertFalse(outcome["accepted"])

    def test_pending_zero_and_no_internal_gaps_still_requires_independent_proof(self):
        current=receipt("18:00:00")
        outcome=vision_acceptance(current,release_status(current,None))
        self.assertEqual(outcome["state"],"unverified")
        self.assertIn("independent_all_mandatory_themes_and_results",outcome["unverified"])
        self.assertFalse(outcome["accepted"])

    def test_feedback_keeps_distinct_revisions_even_when_rendered_bytes_match(self):
        early=receipt("18:55:00")
        late=receipt("19:05:00",review="7")
        payload={"first_reader_verification":late}
        retain_reader_verifications(payload,{"first_reader_verification":early})
        self.assertEqual(payload["reader_verifications"],[early])
        self.assertEqual(payload["vision_reader_verifications"],[early,late])
        self.assertFalse(release_status(late,payload)["editor_current_version_ontime"])
        self.assertTrue(release_status(late,payload)["confirmed_complete_by_deadline"])

    def test_frozen_december_12_has_pending_and_cannot_pass_vision(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)
            for name in ("evidence.json","editor_packet.json","editor_review.json","issue.json","plus_review_receipt.json"):
                (base/name).write_bytes(subprocess.check_output(
                    ["git","show",f"{FROZEN}:state/{ISSUE}/{name}"],cwd=REPO))
            r=receipt("19:05:00",pending=21)
            r["edition_chain"]=report(base,ISSUE,verified_files=r["verified_files_sha256"])
            outcome=vision_acceptance(r,release_status(r,None))
            self.assertEqual(r["edition_chain"]["artifact_state"],"bound")
            self.assertEqual(r["edition_chain"]["artifact_binding"]["sha256"]["issue.json"],
                             hashlib.sha256((base/"issue.json").read_bytes()).hexdigest())
            self.assertIn("unresolved_editorial_events",outcome["failed"])
            self.assertFalse(outcome["accepted"])

class SpecAcceptance(unittest.TestCase):
    def certify(self,rows,attestations=()):
        from night_signal_vision_certification import certify_day
        from datetime import datetime
        return certify_day(ISSUE,rows,evaluated_at=datetime.fromisoformat(ISSUE+"T21:00:00+09:00"),
                           scope_plan_sha="5"*64,trusted_attestations=attestations)

    def proof(self,row,*,release_count=1,**changes):
        from night_signal_vision_certification import COUNTS,SCHEMA,version_id
        counts={k:0 for k in COUNTS}
        counts.update(changes)
        return {"schema":SCHEMA,"issue_date":ISSUE,"reader_version_sha256":version_id(row,ISSUE),
                "candidate_inventory_sha256":"8"*64,"scope_plan_sha256":"5"*64,"proof_sha256":"6"*64,
                "proof_observed_at":row["confirmed_at"],"audited_at":ISSUE+"T19:20:00+09:00",
                "independent_scope":"verified" if release_count else "verified_no_release",
                "important_changes_expected":release_count,"counts":counts}

    def test_T01_zero_pending_without_independent_proof_is_unknown(self):
        a=receipt("18:59:00")
        self.assertTrue(release_status(a,None)["edition_complete"])
        self.assertEqual(self.certify([a])["active_content"],"UNKNOWN")
        self.assertEqual(self.certify([a])["deadline_status"],"UNKNOWN")

    def test_T02_known_early_omission_and_late_complete_does_not_make_deadline(self):
        a,b=receipt("18:59:00"),receipt("19:01:00",review="7")
        out=self.certify([a,b],[self.proof(a,important_omissions=1),self.proof(b)])
        self.assertEqual([r["content"] for r in out["versions"]],["FAIL","PASS"])
        self.assertEqual(out["deadline_status"],"FAIL")
        self.assertEqual(out["first_certified_reader_seen_at"],b["confirmed_at"])

    def test_T03_true_early_pass_survives_later_optional_addition(self):
        a,b=receipt("18:59:00"),receipt("19:01:00",review="7")
        out=self.certify([a,b],[self.proof(a),self.proof(b)])
        self.assertEqual(out["deadline_status"],"PASS")
        self.assertEqual(out["first_certified_reader_seen_at"],a["confirmed_at"])
        self.assertEqual(out["versions"][-1]["reader_first_seen_at"],b["confirmed_at"])

    def test_T04_same_count_other_candidates_other_audit_wrong_detail_and_missing_primary(self):
        a=receipt("18:59:00")
        proof=self.proof(a)
        cases=((a,proof|{"candidate_inventory_sha256":"9"*64}),
               (a,self.proof(receipt("18:59:00",review="7"))),
               (receipt("18:59:00",detail="7"),proof),
               (a,self.proof(a,missing_primary_source_traces=1)))
        for row,attestation in cases:
            with self.subTest(attestation=attestation):
                self.assertNotEqual(self.certify([row],[attestation])["active_content"],"PASS")

    def test_T05_unavailable_verified_empty_and_revocation_have_distinct_results(self):
        a=receipt("18:59:00")
        missing=self.proof(a)|{"independent_scope":"unavailable"}
        self.assertEqual(self.certify([a],[missing])["active_content"],"UNKNOWN")
        missing_route=self.proof(a,mandatory_routes_unchecked=1)
        a["edition_chain"]["coverage"]={"state":"known_gaps","categories":{"A":{"unchecked_topics":1}}}
        self.assertEqual(self.certify([a],[missing_route])["active_content"],"UNKNOWN")
        empty=self.proof(a,release_count=0)
        self.assertTrue(self.certify([a],[empty])["versions"][0]["scope_confirmed"])
        correction=self.proof(a,release_count=0,material_misstatements=1)|{"audited_at":ISSUE+"T20:30:00+09:00","proof_sha256":"7"*64}
        out=self.certify([a],[empty,correction])
        self.assertEqual(out["active_content"],"FAIL")
        self.assertTrue(out["versions"][0]["revoked"])
        self.assertEqual(len(out["versions"][0]["proofs"]),2)
        self.assertIsNone(out["first_certified_reader_seen_at"])

if __name__=="__main__":
    unittest.main()
