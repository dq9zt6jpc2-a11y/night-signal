import copy
import json
from pathlib import Path
import os
import tempfile
import unittest

from night_signal_coverage_triage import list_checks, stage_of, triage, unbound_body_candidates


class TriageTest(unittest.TestCase):
    def setUp(self):
        self.sample = {"events":[{"event_key":"event", "category":"OpenAI",
          "primary_urls":["https://example.org/primary"],"state":"matched","reader_cards":["a","b"]}]}
        self.cards = {"a":{"category":"OpenAI"},"b":{"category":"OpenAI"}}

    def test_sources_and_two_reader_cards_are_explicit(self):
        result=list_checks(["OpenAI"],self.cards,self.sample)
        self.assertTrue(result[0]["duplicate_confirmed_by_reviewer"])
        self.assertEqual(result[0]["reader_cards"],["a","b"])

    def test_record_with_same_source_can_have_distinct_event(self):
        e=self.sample["events"][0]
        other=copy.deepcopy(e)
        e["reader_cards"]=["a"]
        other.update(event_key="different-action",reader_cards=["b"])
        self.sample["events"].append(other)
        self.assertTrue(all(not x["duplicate_confirmed_by_reviewer"]
            for x in list_checks(["OpenAI"],self.cards,self.sample)))

    def test_unverified_title_similarity_is_not_evidence(self):
        self.assertEqual(list_checks(["OpenAI"],self.cards,None),[])
        self.sample["events"][0]["reader_cards"]=["a","title-similar-but-not-approved"]
        with self.assertRaises(ValueError):
            list_checks(["OpenAI"],self.cards,self.sample)

    def test_missing_and_held_are_not_published(self):
        for status in ("not_seen_in_candidate_set","source_unavailable","held","excluded","ambiguous"):
            self.sample["events"][0].update(state=status,reader_cards=[])
            result=list_checks(["OpenAI"],self.cards,self.sample)
            self.assertEqual(result[0]["status"],status)
            self.assertFalse(result[0]["duplicate_confirmed_by_reviewer"])

    def test_disjoint_pending_routes(self):
        self.assertEqual(stage_of("source_recovery_required: no usable body in sealed Evidence"),"source_recovery")
        self.assertEqual(stage_of("local free-resource reserve exhausted"),"resource_or_time")
        self.assertEqual(stage_of("output exceeded the completion limit"),"editorial_or_validation")
        self.assertEqual(stage_of("upstream reason never observed"),"undetermined")
        self.assertEqual(stage_of("reader_duplicate_conflict: requires original"), "reader_duplicate")

    def test_sealed_body_requires_same_day_and_alternate_id(self):
        event={"evidence":[{"title":"Example A (wire)", "source":"Yahoo!ニュース",
                             "date":"2026-12-09", "evidence_depth":"headline"}]}
        seed={"title":"Example A (wire) - Yahoo!ニュース","label":"Yahoo!ニュース",
              "observed":True,"published_date":"2026-12-09","discovery_query_ids":["alternate-source:1"]}
        body={"title":"Example A","label":"wire","observed":True,"published_date":"2026-12-09",
              "discovery_query_ids":["alternate-source:1"],"excerpt":"full reported body",
              "article_body_policy":"clean-body-v2","url":"https://example.net/a"}
        self.assertEqual(unbound_body_candidates(event,[seed,body]),["https://example.net/a"])
        for delta in ({"published_date":"2026-12-10"},{"discovery_query_ids":["alternate-source:2"]},
                      {"title":"Example B (wire)"},{"body_transport_limit_reached":True}):
            self.assertEqual(unbound_body_candidates(event,[seed,body|delta]),[])

    def test_pinned_edition(self):
        path = Path(os.environ.get("NS_COVERAGE_FIXTURE_DIR", Path(__file__).resolve().parent))
        if not (path/"issue.json").exists():
            self.skipTest("needs the exact sealed read-only input set")
        result=triage(path,path/"config.json",path/"independent_2026_12_09.json")
        self.assertEqual((len(result["rows"]),result["candidate_events"],result["pending_events"]),(10,144,64))
        self.assertEqual(sum(len(c["unresolved_query_observations"]) for c in result["rows"].values()),31)
        for lane,count in {"source_recovery":14,"resource_or_time":46,"editorial_or_validation":4}.items():
            self.assertEqual(sum(c["editorial_pending"].get(lane,0) for c in result["rows"].values()),count)
        work=[w for row in result["rows"].values() for w in row["pending_work"]]
        self.assertEqual(len({(w["request_id"],w["event_id"]) for w in work}),64)
        self.assertEqual(sum(w["stage"]=="source_recovery" for w in work),14)
        honda=next(w for w in result["rows"]["Honda"]["pending_work"] if w["event_id"]=="g002")
        self.assertEqual(honda["next_action"],"inspect_sealed_body_binding_before_any_fetch")
        self.assertIn("https://response.jp/article/2026/12/08/419921.html",honda["unbound_sealed_body_urls"])
        self.assertEqual(sum(w["next_action"].startswith("wait_for_verified_capacity") for w in work),46)
        self.assertEqual(sum(w["next_action"].startswith("repair_this_event") for w in work),4)
        self.assertEqual(result["independent_reviewed_case_count"],3)
        self.assertTrue(all(c["independent_recall"]=="unmeasured" for c in result["rows"].values()))
        self.assertEqual(sum(len(e["reader_cards"]) for c in result["rows"].values()
            for e in c["independent_reviewed_events"] if e["duplicate_confirmed_by_reviewer"]),4)

    def test_tampered_bound_file_rejected(self):
        path = Path(os.environ.get("NS_COVERAGE_FIXTURE_DIR", Path(__file__).resolve().parent))
        if not (path/"issue.json").exists():
            self.skipTest("needs the exact sealed read-only input set")
        with tempfile.TemporaryDirectory() as d:
            tmp=Path(d)
            for n in ("evidence","editor_packet","editor_review","issue","plus_review_receipt","eval_report"):
                (tmp/(n+".json")).write_bytes((path/(n+".json")).read_bytes())
            for name in ("issue.json","evidence.json"):
                old=(tmp/name).read_bytes()
                (tmp/name).write_bytes(old+b" ")
                with self.assertRaisesRegex(ValueError,"wrong edition or altered "+name):
                    triage(tmp,path/"config.json")
                (tmp/name).write_bytes(old)


if __name__ == "__main__":
    unittest.main()
