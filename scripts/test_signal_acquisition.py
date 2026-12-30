"""Offline source acquisition invariants."""
import unittest
from unittest.mock import patch
import night_signal_core as core
import night_signal_evidence as evidence


class Recovery(unittest.TestCase):
    def test_roster_identity(self):
        check = core.roster_name_collision
        for title in ("駅伝区間エントリー、本田＆増子が往路へ", "本田風智、期限付き移籍", "球団を退団、引退の本田＆日高氏"):
            self.assertTrue(check("Honda", "2026-12-31", title, ""))
            self.assertFalse(check("Honda", "2026-12-30", title, ""))
            self.assertFalse(check("Honda", "2026-12-31", title, "本田技研工業が協賛"))
            self.assertFalse(check("F1", "2026-12-31", title, ""))

    def test_named_subject_in_recovery(self):
        category = {"identity_terms": ["OpenAI", "本田", "Arm"]}
        with patch.object(core, "event_probe_query", return_value="new agreement"):
            def search(title, date="2026-12-30"):
                return core.recovery_search_terms(category, date, title)
            self.assertEqual(search("OpenAI agreement"), "OpenAI new agreement")
            self.assertEqual(search("OpenAI agreement", "2026-12-29"), "new agreement")
            self.assertEqual(search("本田風智の移籍"), "new agreement")
            self.assertEqual(search("Army agreement"), "new agreement")

    def test_same_lead_one_probe_all_topics(self):
        rows = [dict(url="https://example.org/"+t, watch_topic_ids=[t],
                     title="Honda Aston Martin engine development and FIA regulations")
                for t in ("fia_regulation_development", "honda_aston_pu")]
        checks = [dict(material_urls=[r["url"] for r in rows])]
        for alternate in (False, True):
            def build(previous):
                return core.candidate_source_recovery_specs(
                    {"label":"F1"}, "2026-12-29", rows, previous, alternate=alternate)
            spec, = build(checks)
            self.assertEqual(spec["watch_topic_ids"], ["fia_regulation_development", "honda_aston_pu"])
            self.assertEqual(spec["source_recovery_original_urls"], checks[0]["material_urls"])
            self.assertEqual(build(checks + [spec]), [])

    def test_widget_only(self):
        widget = "Combined views 1.5M 3 Sources , first seen 4d ago "
        self.assertEqual(core.clean_extracted_body_v2(widget*2+"728 likes。"), "")
        prose = "Combined views reached 1.5M after 4 days."
        self.assertEqual(core.clean_extracted_body_v2(widget+prose), prose)

    def test_alias_order(self):
        body = dict(url="b", original_discovery_url="a", title="verified")
        stub = dict(url="a", title="empty")
        with patch.object(core, "actual_article_body", lambda r: r is body), patch.object(
                core, "record_evidence_depth", lambda title,r: "body" if r is body else "none"):
            for rows in ([body,stub],[stub,body]):
                check = dict(slot_state="searched", material_urls=["a","b","c"],
                             relevant_result_count=3, material_candidate_count=3, evidence_summary="")
                core.finalize_discovery_checks([check],rows,issue_date="2026-12-29")
                self.assertEqual(check["resolved_candidate_count"],2)
                self.assertEqual(check["unresolved_body_urls"],["c"])
                self.assertEqual(check["slot_state"],"searched_unresolved")
                self.assertEqual(evidence.resolution_debt(check), ["c"])
                with self.assertRaises(evidence.EvidenceContractError):
                    evidence.resolution_debt(dict(check, unresolved_body_urls=[]))

    def test_pending_is_per_original_not_per_query(self):
        checks = [dict(material_urls=["a","b"], watch_topic_ids=["first"]),
                  dict(unresolved_body_urls=["b"], watch_topic_ids=["second"])]
        self.assertEqual(core.pending_source_index(checks, {"a":{}, "other":{}}),
                         {"b":{"first","second"}})
        self.assertEqual(core.pending_source_index(checks, {"a":{}, "b":{}}), {})

    def test_shared_mapping_restricted_to_recovery(self):
        check = dict(query_id="source-recovery:abc",
                     source_recovery_original_urls=["https://example.org/news"])
        self.assertTrue(evidence.recovery_mapping(check, ["a","b"]))
        self.assertFalse(evidence.recovery_mapping(check, ["a","a"]))
        self.assertFalse(evidence.recovery_mapping(dict(check,query_id="ordinary"), ["a","b"]))
        self.assertFalse(evidence.recovery_mapping(dict(check,source_recovery_original_urls=[]), ["a","b"]))


    def test_cross_language_fallback_is_bounded(self):
        category = dict(label="F1", watch_topics=[
            dict(id="honda_aston_pu", terms=["power unit", "技術"])])
        records = [dict(url="https://example.org/"+str(i), title="ホンダ新型エンジン"+suffix,
                        watch_topic_ids=["honda_aston_pu"]) for i,suffix in enumerate(["開発","公開"])]
        checks = [dict(material_urls=[r["url"] for r in records])]
        day = "2026-12-29"
        specs = core.candidate_source_recovery_specs(category, day, records, checks)
        self.assertEqual(len(specs), 2)
        spec, = [s for s in specs if s.get("official_topic_probe")]
        with patch.object(core,"request_bytes",return_value=(b"<rss><channel/></rss>",None,None)) as fetch:
            rows, result = core.fetch_discovery_spec(category,day,spec)
        self.assertEqual(fetch.call_count,2)
        self.assertEqual(rows,[])
        self.assertIn('"power unit"',result["query"])
        self.assertEqual(result["original_query"],spec["query"])
        self.assertEqual(result["allowed_hosts"],spec["allowed_hosts"])
        late = dict(next(r for r in records if r["url"] in spec["source_recovery_original_urls"]),
                    url="https://example.org/late")
        self.assertFalse(core.candidate_source_recovery_specs(category,day,[late],
                         [result,dict(material_urls=[late["url"]])]))
        self.assertEqual(result["related_late_urls"],[late["url"]])
        self.assertNotIn(late["url"],result["source_recovery_original_urls"])


if __name__ == "__main__":
    unittest.main()
