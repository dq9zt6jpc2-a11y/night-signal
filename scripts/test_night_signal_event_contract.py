import hashlib
import json
import subprocess
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import night_signal_editor as editor
from night_signal_event_contract import EventKey, Fact, Origin, BoundFact, Observation, reconciliation, verified_adapter_key, compare_attested_claims

ROOT = Path(__file__).resolve().parents[1]
FROZEN = "41a9986fc5077719c05fca454e1f00ad1f02ffe3"

def bind(source, body, quote):
    start = body.index(quote)
    return Origin(source, hashlib.sha256(body.encode()).hexdigest(), start, start+len(quote), quote)


class EventContractTest(unittest.TestCase):
    def setUp(self):
        self.event = EventKey("permit-office", "site-17", "permit-office", "authorize",
                              "site-17", "approved", announced="2026-12-12",
                              counterparty="developer-80")
        self.bodies = {"x":"郡は用地17を承認した。設備5台。",
                       "y":"The county approved Site 17 with five units.",
                       "z":"The county approved Site 17 with six units."}
        def observation(ref, category, v, cite):
            return Observation(ref,category,self.event,(BoundFact(Fact("units",v,unit="count"),
                                        (bind(ref,self.bodies[ref],cite),)),))
        self.x = observation("x","companies","5","設備5台")
        self.y = observation("y","government","5.0","five units")
        self.z = observation("z","government","6","six units")

    def test_attested_cross_category_language_duplicate_keeps_all_sources(self):
        r = reconciliation([self.y,self.x], self.bodies)
        self.assertEqual(r, reconciliation([self.x,self.y], self.bodies))
        row = r["events"][0]
        self.assertEqual((row["categories"],row["state"]),(["companies","government"],"same_attested_facts"))
        self.assertEqual([o["source_id"] for o in row["facts"][0]["origins"]],["x","y"])

    def test_numeric_or_currency_or_unit_conflict_keeps_both(self):
        for fact in (Fact("units","6",unit="count"),Fact("units","5",unit="thousand"),
                     Fact("units","5",currency="USD")):
            alternative = replace(self.z,facts=(replace(self.z.facts[0],fact=fact),))
            row = reconciliation([self.x,alternative],self.bodies)["events"][0]
            self.assertEqual(row["state"],"conflict_keep_separate")
            self.assertEqual(len(row["facts"]),2)

    def test_actor_counterparty_action_stage_and_dates_are_identity_not_cosmetics(self):
        for diff in ({"actor":"developer-80"}, {"counterparty":"developer-81"},
                     {"action":"deny"}, {"stage":"operational"}, {"effective":"2027-01-01"},
                     {"object":"site-18"}, {"case":"site-18"}, {"announced":"2026-12-13"}):
            with self.subTest(diff=diff):
                a=replace(self.y,key=replace(self.event,**diff))
                result=reconciliation([self.x,a],self.bodies)
                self.assertEqual(len(result["events"]),2)
        self.assertEqual(replace(self.event,stage="construction").history_key,self.event.history_key)

    def test_split_one_document_and_preserve_real_delta(self):
        delta = BoundFact(Fact("duration","5",unit="months"),(bind("x",self.bodies["x"],"承認"),))
        updated = replace(self.y, facts=(*self.y.facts,delta))
        distinct = replace(self.x,ref="x/second",key=replace(self.event,case="separate-application"))
        result = reconciliation([self.x,updated,distinct],self.bodies)
        self.assertEqual(len(result["events"]),2)
        row = next(r for r in result["events"] if r["event_id"]==self.event.event_id)
        self.assertEqual(row["state"],"new_information_preserved")
        self.assertEqual(len(row["facts"]),2)

    def test_unchanged_fact_reference_is_not_enough_after_original_body_changes(self):
        wrong = {**self.bodies,"x":self.bodies["x"]+"改訂"}
        self.assertEqual(reconciliation([self.x,self.y],wrong)["unbound_refs"],["x"])
        bad = replace(self.x.facts[0].origins[0],start=1)
        self.assertEqual(reconciliation([replace(self.x,facts=(BoundFact(self.x.facts[0].fact,(bad,)),))],
                                        self.bodies)["unbound_refs"],["x"])

    def test_equal_figures_with_different_comparison_bases_are_distinct_facts(self):
        a = replace(self.x.facts[0],fact=Fact("inflation","3",unit="percent",comparison_basis="year-on-year"))
        b = replace(self.y.facts[0],fact=Fact("inflation","3",unit="percent",comparison_basis="month-on-month"))
        row=reconciliation([replace(self.x,facts=(a,)),replace(self.y,facts=(b,))],self.bodies)["events"][0]
        self.assertEqual(row["state"],"new_information_preserved")
        self.assertEqual(len(row["facts"]),2)

    def test_authoritative_role_or_stage_reversal_is_not_same_claim(self):
        for changed, field in (({"actor":"developer-80","counterparty":"permit-office"},"actor"),
                               ({"action":"deny"},"action"), ({"stage":"completed"},"stage")):
            with self.subTest(diff=changed):
                asserted=replace(self.y,key=replace(self.event,**changed))
                result=compare_attested_claims(asserted,self.x,self.bodies)
                self.assertEqual(result["state"],"contradiction")
                self.assertIn({"field":field,"kind":"contradicts_authority"},result["differences"])
        self.assertEqual(compare_attested_claims(self.y,self.x,self.bodies)["state"],"same_typed_claims")

    def test_no_authoritative_basis_is_unverified_not_approved_or_contradicted(self):
        other=replace(self.y,key=replace(self.event,case="not-the-same-permit"))
        self.assertEqual(compare_attested_claims(other,self.x,self.bodies)["state"],"unverified")
        different_basis=replace(self.y.facts[0],fact=Fact("units","5",unit="count",comparison_basis="annual"))
        self.assertEqual(compare_attested_claims(replace(self.y,facts=(different_basis,)),self.x,self.bodies)["state"],
                         "unverified")
        self.assertEqual(compare_attested_claims(self.z,self.x,self.bodies)["state"],"contradiction")

    def test_real_archived_bilingual_decision_uses_same_typed_key(self):
        raw=subprocess.check_output(["git","show",f"{FROZEN}:state/2026-12-12/evidence.json"],cwd=ROOT)
        records=json.loads(raw)["categories"]["Honda"]["records"]
        c={"label":"Honda"}
        known=editor.honda_bilingual_appointment_keys(c,records)
        jp="https://global.honda/jp/news/2026/c261210b.html"
        en="https://global.honda/en/newsroom/news/2026/c261210beng.html"
        self.assertEqual(verified_adapter_key(known[jp]),verified_adapter_key(known[en]))
        self.assertEqual(verified_adapter_key(known[jp]).effective,"2027-04-01")
        hydrated=[r for r in records if r.get("url") in {jp,en}]
        with patch.object(editor.core,"editor_evidence_records",return_value=list(enumerate(hydrated))),              patch.object(editor.core,"sources_from_records",return_value=[{}]):
            groups=editor.publication_candidate_groups(c,"2026-12-13",hydrated)
        self.assertEqual([{r["url"] for r in g} for g in groups],[{jp,en}])

    def test_issuer_adapters_keep_metrics_and_release_dates_separate(self):
        old=verified_adapter_key("bls-cpi:2026-11:2026-12-10")
        self.assertNotEqual(old,verified_adapter_key("bls-cpi:2026-11:2026-12-11"))
        self.assertNotEqual(old,verified_adapter_key("bls-cpi:2026-10:2026-12-10"))
        with self.assertRaises(ValueError):
            verified_adapter_key("topic-cpi-us-latest")

if __name__=="__main__":
    unittest.main()
