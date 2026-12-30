"""Offline checks for evidence resolution across topics."""
import unittest
import night_signal_core as core


class Resolution(unittest.TestCase):
    peer = dict(observed=True, source_class="discovered_media",
                title="SpaceX targets July 16 for Starship Flight 13",
                excerpt="SpaceX set July 16 as the target and plans to deploy 20 Starlink V3 satellites during the test.",
                url="https://example.org/article", original_discovery_url="https://example.org/discovery")

    def test_detailed_headline(self):
        r = dict(self.peer, title="SpaceXが「スターリンクの月面版」を計画、605基の衛星打ち上げ認可申請",
                 article_body_policy="search-snippet-v1")
        self.assertEqual(core.record_evidence_depth(r["title"], r), "headline")
        self.assertFalse(core.material_candidate_has_resolved_peer(r, [r, r.copy()]))
        check = dict(slot_state="searched", material_urls=[r["url"]],
                     relevant_result_count=1, material_candidate_count=1, evidence_summary="")
        core.finalize_discovery_checks([check], [r], issue_date="2026-12-30")
        self.assertEqual(check["resolved_candidate_count"], 0)

    def test_peers(self):
        for extra in [dict(article_body_policy="search-snippet-v1"),
                      dict(body_transport_limit_reached=True), dict(observed=False)]:
            weak = dict(self.peer, **extra)
            self.assertFalse(core.material_candidate_has_resolved_peer(weak, [weak, weak.copy()]))
            self.assertTrue(core.material_candidate_has_resolved_peer(weak, [weak, self.peer]))

    def test_counter(self):
        snippet = dict(self.peer, article_body_policy="search-snippet-v1")
        for records, expected in [([snippet], 0), ([self.peer, snippet], 1)]:
            check = dict(slot_state="searched", material_urls=[self.peer["original_discovery_url"]],
                         relevant_result_count=1, material_candidate_count=1, evidence_summary="")
            core.finalize_discovery_checks([check], records, issue_date="2026-12-30")
            self.assertEqual(check["resolved_candidate_count"], expected)
            self.assertEqual(check["unresolved_body_candidate_count"], 1-expected)
            self.assertEqual(check["slot_state"], "searched_resolved" if expected else "searched_unresolved")


class RecoveryFallback(unittest.TestCase):
    def test_bounded(self):
        category = dict(label="Example", identity_terms=["Example"])
        spec = dict(source_recovery_target_title="【選手】2026-27シーズン 契約情報（2026年12月30日時点）",
                    query="(2026 27 12) when:3d", source_recovery_excluded_hosts=["example.org"],
                    provider="google_news_rss", fallback_provider="bing_rss")
        alternate = core.recovery_fallback(spec, category, "2026-12-31")
        self.assertEqual(alternate["query"], "(Example 選手 契約情報) when:3d")
        self.assertEqual(alternate["source_recovery_target_title"],spec["source_recovery_target_title"])
        self.assertEqual(alternate["source_recovery_excluded_hosts"],["example.org"])
        self.assertIsNone(core.recovery_fallback(alternate, category, "2026-12-31"))
        for day, source in [("2026-12-30",spec), ("2026-12-31",dict(spec,allowed_hosts=["a.org"])),
                            ("2026-12-31",dict(spec,source_recovery_target_title="Example 2026"))]:
            self.assertEqual(core.recovery_fallback(source,category,day),core.discovery_fallback_spec(source))

class Chain(unittest.TestCase):
    def test_alias_reuse(self):
        row = dict(Resolution.peer,article_body_policy=core.ARTICLE_BODY_POLICY_V2,
                   published_date="2026-12-30",discovery_query_ids=["first"])
        records = {row["original_discovery_url"]:row}
        duplicate = dict(row,discovery_query_ids=["next"],article_body_policy="search-snippet-v1")
        core.merge_discovery_results(records, [(0,[duplicate],{})])
        self.assertEqual(len(records),1)
        self.assertEqual(row["discovery_query_ids"],["first","next"])
        for change in [dict(published_date="2026-12-31"),dict(title="A different event")]:
            separate={row["original_discovery_url"]:row}
            core.merge_discovery_results(separate,[(0,[dict(duplicate,**change)],{})])
            self.assertEqual(len(separate),2)

    def test_accounting(self):
        from night_signal_plus_editor import verify_event_accounting
        requests=[dict(request_id="r",payload=dict(events=[dict(id="a"),dict(id="b")]))]
        responses={"r":dict(events=[dict(event_id="a",decision="publish"),
                                    dict(event_id="b",decision="pending_validation")])}
        def check(key, routes):
            ledger=dict(groups=[dict(members=[dict(events=[key])])])
            return verify_event_accounting(requests,responses,ledger,routes)
        routes={"source":[["r","b"]]}
        self.assertEqual(check("r:a",routes),(2,1,1))
        for key,bad in [("r:b",routes),("r:a",{}),("r:a",dict(routes,other=[["r","b"]]))]:
            with self.assertRaises(ValueError):
                check(key,bad)

class Coverage(unittest.TestCase):
    def test_incomplete_never_means_no_news(self):
        from night_signal_plus_editor import topic_discovery_audit
        cat = {"watch_topics":[{"id":"a"}]}
        def result(*states):
            return topic_discovery_audit(cat, [dict(query_id="topic:a:test",slot_state=s)
                                               for s in states])[0]
        self.assertEqual(result()["status"], "not_checked")
        self.assertEqual(result("searched_no_results")["status"], "checked_not_proof_of_completeness")
        self.assertEqual(result("search_unavailable","searched_resolved")["status"],"search_unavailable")
        self.assertEqual(result("searched","searched_no_results")["status"],"unknown_result")
        self.assertEqual(result("search_unavailable","searched_unresolved")["failed_queries"],1)
        checks=[dict(watch_topic_ids=["a"],slot_state="searched_resolved",unresolved_body_candidate_count=1)]
        self.assertEqual(topic_discovery_audit(cat,checks)[0]["status"],"unresolved")
        self.assertEqual(topic_discovery_audit(cat,checks,strict=False)[0]["status"],"checked_not_proof_of_completeness")
