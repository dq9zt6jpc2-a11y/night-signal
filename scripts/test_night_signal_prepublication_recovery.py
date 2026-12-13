import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from night_signal_prepublication_recovery import plan, instant, qualified_body

DAY="2026-12-12"
PRIOR="2026-12-11"
NOW=instant(DAY+"T13:28:00+09:00")
A="/index/release-one/"
B="/index/release-two/"
C="/index/release-three/"

def article(path, stamp, title="One"):
    return (
        '<div class="group relative border-b border-primary-12 other"><div>'
        '<div><time datetime="' + stamp + '"></time></div>'
        '<a href="' + path + '" aria-label="' + title + ' - Product - Dec 11, 2026">'
        '<div>Title</div></a></div></div>'
    )

def listing(*rows):
    return ("<!doctype html><div>"+ "".join(rows) +"</div>").encode()


class PrepublicationRecoveryTest(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.state=Path(t.name)
        self.sealed=self.state/DAY
        self.sealed.mkdir()
        (self.state/PRIOR).mkdir()
        (self.state/PRIOR/"evidence.json").write_text(json.dumps(
            {"issue_date":PRIOR,"checked_at_jst":PRIOR+"T13:26:28+09:00"}))
        self.write([])

    def write(self, records):
        p=self.sealed/"evidence.json"
        p.write_text(json.dumps({"issue_date":DAY,"checked_at_jst":DAY+"T13:23:01+09:00",
                                 "categories":{"OpenAI":{"records":records}}}))
        (self.sealed/"editor_packet.json").write_text(json.dumps(
            {"issue_date":DAY,"evidence_sha256":hashlib.sha256(p.read_bytes()).hexdigest()}))

    def evaluate(self, body, now=NOW):
        return plan(self.state,self.sealed,DAY,now=now,fetch_index=lambda _ :body,fetch_body=lambda _: None)

    @patch("night_signal_prepublication_recovery.qualified_body",return_value={"document_date":None})
    def test_material_capture_without_article_date_is_not_publishable(self,capture):
        result=self.evaluate(listing(article(A,"2026-12-11T19:00:00Z")))
        self.assertEqual(result["rows"][0]["state"],"body_verified_existing_intake_date_unproven")
        self.assertEqual(result["rows"][0]["original_acquisition"],"release_url_absent")
        self.assertFalse(result["publication_or_inference_started"])
        self.assertEqual(capture.call_count,1)

    @patch("night_signal_prepublication_recovery.qualified_body",return_value={"document_date":PRIOR})
    def test_confirmed_same_version_candidate_is_ready_but_not_applied(self,_):
        result=self.evaluate(listing(article(A,"2026-12-11T19:00:00Z")))
        self.assertEqual(result["rows"][0]["state"],"body_verified_ready_for_existing_intake")
        self.assertFalse(result["recovery_applied"])
        for name in ("evidence_sha256","packet_sha256"):
            self.assertEqual(len(result["bindings"][name]),64)

    def test_conflict_unknown_and_after_deadline_never_acquire(self):
        with patch("night_signal_prepublication_recovery.qualified_body") as capture:
            result=self.evaluate(listing(article(A,DAY),article(B,DAY+"T19:01:00+09:00"),
                 article(C,"2026-12-11T19:00:00Z"),article(C,"2026-12-11T20:00:00Z")))
        self.assertEqual({r["state"] for r in result["rows"]},
                         {"publication_time_unknown","release_after_deadline","publication_time_or_identity_conflict"})
        capture.assert_not_called()

    @patch("night_signal_prepublication_recovery.qualified_body",
           side_effect=HTTPError("https://openai.com",429,"rate limited",None,None))
    def test_body_failure_and_budget_exhaustion_preserve_all_rows(self,capture):
        r=self.evaluate(listing(*(article(p,"2026-12-11T19:00:00Z") for p in (A,B,C))))
        self.assertEqual(r["source_fetches"],2)
        self.assertEqual(capture.call_count,2)
        self.assertEqual([x["state"] for x in r["rows"]],
                         ["original_body_unavailable_or_unverified"]*2+["capture_limit_preserved_pending"])

    def test_packet_drift_never_calls_independent_network(self):
        p=self.sealed/"evidence.json"
        p.write_bytes(p.read_bytes()+b"\n")
        r=plan(self.state,self.sealed,DAY,now=NOW,fetch_index=lambda _:self.fail("no network on drift"))
        self.assertEqual(r["status"],"unbound_or_missing_seals")

    def test_already_collected_official_body_is_not_fetched_again(self):
        self.write([{"url":"https://openai.com"+A,"observed":True,"title":"One"}])
        with patch("night_signal_prepublication_recovery.core.record_evidence_depth",return_value="body"):
            r=self.evaluate(listing(article(A,"2026-12-11T19:00:00Z")))
        self.assertEqual(r["source_fetches"],0)
        self.assertEqual(r["rows"][0]["state"],"already_has_material_body")

    def test_no_recovery_capture_at_internal_cutoff(self):
        r=self.evaluate(listing(article(A,"2026-12-11T19:00:00Z")),now=instant(DAY+"T18:30:00+09:00"))
        self.assertEqual(r["rows"][0]["state"],"recovery_window_closed")
        self.assertEqual(r["source_fetches"],0)

    @patch("night_signal_prepublication_recovery.core.page_text",return_value=("Other title | OpenAI","Body"))
    def test_different_body_title_blocks_binding(self,_):
        with self.assertRaisesRegex(ValueError,"different titles"):
            qualified_body("https://openai.com"+A,"One",lambda u:(b"<html>Body</html>","text/html",u))

if __name__=="__main__":
    unittest.main()
