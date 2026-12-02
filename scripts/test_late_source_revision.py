#!/usr/bin/env python3
import copy
import unittest
from datetime import datetime
from unittest.mock import patch
import night_signal_recovery_revision as r

class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.issue = "2026-12-02"
        self.now = datetime.fromisoformat("2026-12-02T16:00:00+09:00")
        self.base = {"issue_date": self.issue, "checked_at_jst": "2026-12-02T13:40:00+09:00",
                     "categories": {"OpenAI": {"records": [{"url": "https://openai.com/old"}],
                                    "discovery_checks": [{"unresolved_body_urls": ["https://openai.com/new"]}],
                                    "source_checks": [{"slot_state": "observed_live"}]}}}
        self.record = {"category": "OpenAI", "url": "https://openai.com/new",
            "published_date": self.issue, "source_class": "official", "verification_method": "direct_fetch",
            "late_acquired_at_jst": self.now.isoformat(), "late_document_sha256": "b"*64}
        self.registry = {"categories": {"OpenAI": [{"url": "https://openai.com/news/", "source_class": "official"}]}}

    @patch.object(r.core, "actual_article_body", return_value=True)
    def test_append_only_and_reject_tampering(self, _):
        original = copy.deepcopy(self.base)
        revised = r.append_revision(self.base, [("OpenAI", self.record)], self.issue, self.now, "a"*64)
        self.assertEqual(original,self.base)
        with patch.object(r.core, "load_object", return_value=self.registry):
            self.assertEqual(r.verify_delta(self.base, revised, self.issue, "a"*64), [("OpenAI", self.record)])
            for kind in ("old_record","date","checks","hash","extra_category"):
                bad=copy.deepcopy(revised)
                if kind=="old_record": bad["categories"]["OpenAI"]["records"][0]["url"]="https://openai.com/fake"
                elif kind=="date": bad["checked_at_jst"]="2026-12-02T15:00:00+09:00"
                elif kind=="checks": bad["categories"]["OpenAI"]["discovery_checks"]=[]
                elif kind=="hash": bad["late_evidence_revision"]["base_evidence_sha256"]="c"*64
                else: bad["categories"]["wrong"]={"records":[]}
                with self.assertRaises(ValueError): r.verify_delta(self.base,bad,self.issue,"a"*64)
        with self.assertRaises(ValueError):
            r.append_revision(self.base,[("OpenAI", self.record),("OpenAI",self.record)],self.issue,self.now,"a"*64)
        with self.assertRaises(ValueError):
            r.append_revision(self.base,[("OpenAI",self.record)],self.issue,datetime.fromisoformat("2026-12-03T01:00:00+09:00"),"a"*64)

    def test_official_host(self):
        self.assertEqual(r.source_for("OpenAI","https://openai.com/new",self.registry)["source_class"],"official")
        for url in ("https://openai.com.evil.test/a","http://openai.com/a","https://openai.com@evil.test/a","https://openai.com:8080/"):
            with self.assertRaises(ValueError): r.source_for("OpenAI",url,self.registry)

    def test_shared_host_and_cross_publisher_redirect(self):
        registry={"categories":{"OpenAI":[{"url":"https://github.com/openai","source_class":"official"}]}}
        r.source_for("OpenAI","https://github.com/openai/repository",registry)
        with self.assertRaises(ValueError):
            r.source_for("OpenAI","https://github.com/other/repository",registry)
        redirect = r.SamePublisherRedirect("OpenAI", self.registry, "https://openai.com/a")
        with self.assertRaises(ValueError):
            redirect.redirect_request(None,None,302,"",{}, "https://other.example/a")

    def test_deferred_request_pins_sealed_input_and_binds_all_four(self):
        hashes = {name: str(i+1)*64 for i,name in enumerate(r.NAMES)}
        request = {"base_evidence_sha256": hashes["evidence.json"],
                   "base_sha256": {name: hashes[name] for name in r.NAMES[:2]},
                   "defer_until_first_reader_verification": True}
        self.assertEqual(r.bind_request_hashes(request, hashes), hashes)
        for field in ("evidence.json", "editor_packet.json"):
            moved = dict(hashes); moved[field] = "f"*64
            with self.assertRaises(ValueError): r.bind_request_hashes(request,moved)
        for flag in (False,"true",1):
            bad = dict(request, defer_until_first_reader_verification=flag)
            with self.assertRaises(ValueError): r.bind_request_hashes(bad,hashes)
        bad = dict(request, base_sha256=hashes)
        with self.assertRaises(ValueError): r.bind_request_hashes(bad,hashes)
        full = {"base_evidence_sha256":hashes["evidence.json"],"base_sha256":hashes}
        self.assertEqual(r.bind_request_hashes(full,hashes),hashes)

    def test_advances(self):
        old={"issue_date":self.issue,"coverage_manifest":{"evidence_sha256":"a"*64},
             "cards":[{"title":"old"}],"pending_editorial_events":[{"event_id":"old-pending"}]}
        new={"issue_date":self.issue,"coverage_manifest":{"evidence_sha256":"b"*64},"cards":[{"title":"old"},{"title":"new"}]}
        self.assertTrue(r.advances(old,new))
        for change in ("pending","dropped","date","hash"):
            bad=copy.deepcopy(new)
            if change=="pending": bad["pending_editorial_events"]=[{"event_id":"new"}]
            elif change=="dropped": bad["cards"].pop(0)
            elif change=="date": bad["issue_date"]="2026-12-01"
            else: bad["coverage_manifest"]=old["coverage_manifest"]
            self.assertFalse(r.advances(old,bad))

    def test_exact_event_reuse(self):
        event={"id":"g001","evidence":[{"id":"e001","body":"original"}]}
        def packet(id,ev): return {"requests":[{"request_id":id,"category":"OpenAI","payload":{"events":[ev]}}]}
        old=packet("old",event)
        response={"event_id":"g001","decision":"publish","items":[{"title":"valid"}]}
        review={"responses":[{"request_id":"old","response":{"events":[response]}}]}
        self.assertEqual(r.exact_reusable_events(old,review,packet("new",event)),{("new","g001"):response})
        changed=copy.deepcopy(event);changed["evidence"][0]["body"]="changed"
        self.assertEqual(r.exact_reusable_events(old,review,packet("new",changed)),{})
        review["responses"][0]["response"]["events"][0]["decision"]="pending_validation"
        self.assertEqual(r.exact_reusable_events(old,review,packet("new",event)),{})

if __name__ == "__main__": unittest.main()
