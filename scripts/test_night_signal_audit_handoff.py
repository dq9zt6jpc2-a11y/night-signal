import copy
import hashlib
import io
import zipfile
import unittest

from night_signal_audit_handoff import make_draft, canonical_bytes, WORKFLOW, RECEIPT_NAME, RECEIPT_BOUND
from night_signal_independent_coverage import instant
from night_signal_prepublication_recovery import CATEGORY, INDEX, SCHEMA
from night_signal_recovery_revision import bind_request_hashes

ISSUE="2026-12-12"
REPO="dq9zt6jpc2-a11y/night-signal"
URL="https://openai.com/index/introducing-gpt-6-3-astra/"


class AuditHandoff(unittest.TestCase):
    def setUp(self):
        self.evidence={"issue_date":ISSUE,"categories":{CATEGORY:{"records":[]}}}
        self.raw=canonical_bytes(self.evidence)
        self.hashes={"evidence.json":hashlib.sha256(self.raw).hexdigest(),"editor_packet.json":"a"*64,
                     "editor_review.json":"b"*64,"issue.json":"c"*64}
        self.run={"id":55,"run_attempt":1,"path":WORKFLOW,"head_branch":"main","head_sha":"1"*40,
                  "head_repository":{"full_name":REPO},"repository":{"full_name":REPO},
                  "status":"completed","conclusion":"success","event":"schedule"}
        self.artifact={"name":f"night-signal-prepublication-recovery-{ISSUE}-55-1","id":99,"workflow_run":{"id":55,"head_sha":"1"*40},
                       "size_in_bytes":2100,"expired":False,"digest":"sha256:"+"6"*64}
        self.row={"url":URL,"title":"Introducing GPT 6.3 Astra","official_source_published_at":"2026-12-11T19:00:00Z",
                  "official_published_at":"2026-12-12T04:00:00+09:00","state":"body_verified_existing_intake_date_unproven",
                  "document_sha256":"d"*64,"body_sha256":"e"*64,"original_acquisition":"release_url_absent"}
        self.receipt={"schema":SCHEMA,"issue_date":ISSUE,"index_url":INDEX,"status":"read_only_recovery_receipt",
                      "publication_or_inference_started":False,"recovery_applied":False,"index_sha256":"2"*64,
                      "observed_at":ISSUE+"T13:28:00+09:00","initial_seal":ISSUE+"T13:23:00+09:00",
                      "start_exclusive":"2026-12-11T13:26:00+09:00","rows":[self.row],
                      "bindings":{"evidence_sha256":self.hashes["evidence.json"],"packet_sha256":self.hashes["editor_packet.json"]}}
        self.reader={"issue_date":ISSUE,"confirmed_at":ISSUE+"T14:31:00+09:00","root_sha256":"3"*64,
                     "verified_files_sha256":{"index.html":"3"*64,f"{ISSUE}/index.html":"4"*64},
                     "edition_chain":{"artifact_state":"bound","artifact_binding":{"issue_date":ISSUE,"sha256":self.hashes}}}

    def draft(self,**kw):
        receipt=kw.pop("receipt",self.receipt)
        members=kw.pop("members",[(RECEIPT_NAME,canonical_bytes(receipt))])
        out=io.BytesIO()
        with zipfile.ZipFile(out,"w",zipfile.ZIP_DEFLATED) as archive:
            for name, data in members:
                archive.writestr(name,data)
        source=out.getvalue()
        artifact=kw.pop("artifact",self.artifact)
        digest=kw.pop("digest",hashlib.sha256(source).hexdigest())
        params={"repo":REPO,"issue":ISSUE,"now":instant(ISSUE+"T14:40:00+09:00"),
                "run":self.run,"artifact":artifact|{"digest":"sha256:"+digest,"size_in_bytes":len(source)},
                "reader":self.reader,"evidence_bytes":self.raw,"base_hashes":self.hashes,"previously_reserved":[],
                "main_ancestors":{"1"*40},"archive":source}
        return make_draft(**(params|kw))

    def test_matches_existing_request_interface_with_no_dispatch(self):
        got=self.draft()
        self.assertTrue(got["eligible"])
        self.assertFalse(got["dispatch_authorized"])
        self.assertEqual(got["candidate_and_reader_event_identity"],"not_validated")
        self.assertEqual(bind_request_hashes(got["request"],self.hashes),self.hashes)
        self.assertEqual(got["request"]["documents"][0]["published_date"],"2026-12-11")
        self.assertEqual(got["request"]["documents"][0]["publisher_listing_date_proof"]["document_sha256"],"d"*64)

    def test_old_or_other_artifact_is_not_a_trusted_trigger(self):
        for overrides in ({"run":self.run|{"head_branch":"review"}},{"main_ancestors":set()},{"digest":"7"*64},
                          {"artifact":self.artifact|{"workflow_run":{"id":54,"head_sha":"1"*40}}},
                          {"artifact":self.artifact|{"workflow_run":{"id":55,"head_sha":"9"*40}}},
                          {"artifact":self.artifact|{"name":self.artifact["name"].replace("-55-1","-55-2")}},
                          {"run":self.run|{"head_repository":{"full_name":"other/fork"}}}):
            self.assertEqual(self.draft(**overrides)["reason"],"untrusted_or_mismatched_audit_artifact")

    def test_a_new_or_wrong_edition_is_not_a_recovery_target(self):
        self.assertEqual(self.draft(base_hashes=self.hashes|{"editor_packet.json":"f"*64})["reason"],"seal_has_changed")
        conflict=copy.deepcopy(self.reader)
        conflict["edition_chain"]["artifact_binding"]["sha256"]["issue.json"]="f"*64
        self.assertEqual(self.draft(reader=conflict)["reason"],"reader_base_is_not_the_bound_edition")
        self.assertEqual(self.draft(evidence_bytes=b"{}")["reason"],"evidence_bytes_do_not_bind_the_current_edition")

    def test_idempotency_is_on_exact_base_and_documents_not_run_retry(self):
        old=self.draft()
        retry=self.run|{"run_attempt":2}
        retry_artifact=self.artifact|{"name":self.artifact["name"].replace("-55-1","-55-2")}
        again=self.draft(run=retry,artifact=retry_artifact)
        self.assertEqual(old["request_id"],again["request_id"])
        blocked=self.draft(run=retry,artifact=retry_artifact,previously_reserved=[old["request_id"]])
        self.assertEqual(blocked["reason"],"exact_request_already_reserved")
        self.assertFalse(blocked["eligible"])

    def test_uncertain_deadline_and_duplicate_never_become_a_request(self):
        self.assertEqual(self.draft(now=instant(ISSUE+"T18:30:00+09:00"))["reason"],"outside_existing_revision_window")
        c=self.receipt|{"rows":[self.row,self.row|{"document_sha256":"f"*64}]}
        self.assertEqual(self.draft(receipt=c)["reason"],"duplicate_or_conflicting_qualified_source")
        c=self.receipt|{"rows":[self.row|{"state":"publication_time_unknown"}]}
        self.assertEqual(self.draft(receipt=c)["reason"],"no_new_qualified_source_or_bound_exceeded")

if __name__=="__main__":
    unittest.main()
