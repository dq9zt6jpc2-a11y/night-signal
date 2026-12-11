"""Regression tests for the saved-review recovery boundary."""
import copy
import json
import sys
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

import night_signal_independent_editor as app


class IsolationTest(unittest.TestCase):
    def setUp(self):
        def card(event_id):
            return {"event_id": event_id, "decision": "publish", "items": [{"title": "same"}]}
        self.review = {"responses": [
            {"request_id": "r", "response": {"events": [card("g004"), card("g002"), card("g003")]}},
            {"request_id": "other", "response": {"events": [card("g002")]}},
        ]}
        self.reject = {"request_id": "r", "event_response": {"missing_event_ids": []},
                       "missing_event_ids": ["g002"], "rejected_items": [
                           {"event_id": "g002", "reasons": ["duplicate_title", "duplicate_cluster"]}]}

    def isolate(self):
        return app.with_isolated_duplicate_conflicts(self.review, [self.reject])

    def test_same_title_is_pending_not_old_and_preserves_siblings(self):
        original = copy.deepcopy(self.review)
        output = self.isolate()
        self.assertEqual(self.review, original)
        for i in (0, 2):
            self.assertEqual(output["responses"][0]["response"]["events"][i],
                             original["responses"][0]["response"]["events"][i])
        self.assertEqual(output["responses"][1], original["responses"][1])
        event = output["responses"][0]["response"]["events"][1]
        self.assertEqual(("g002", "pending_validation", []),
                         (event["event_id"], event["decision"], event["items"]))

    def test_prior_detail_copy_isolated_without_hiding_a_material_update(self):
        prev = "2026-12-10"
        today = "2026-12-11"
        def card(date, facts):
            return {"title": "市内工場の設備投資", "source_published_date": prev,
                    "detail": {"slug": f"fixture-{date}.html",
                               "sources": [{"url": "https://example.com/release"}],
                               "summary_basis": {"confirmed_facts": facts}}}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            previous_path = root / prev / "issue.json"
            previous_path.parent.mkdir()
            app.editor.write_json_atomic(previous_path, {
                "issue_date": prev,
                "cards": [card(prev, ["市内に、40億円を投資。", "対象企業はカameron社。"])]
            })
            keys = {f"fixture-{today}.html": {"r:g002"}}
            current = card(today, ["市内に40億円を投資", "対象企業はCameron社"])
            def detect(candidate, bound=keys):
                return app.editor.previous_issue_detail_conflicts(today, [candidate], bound, root)
            original = copy.deepcopy(self.review)
            conflicts = detect(current)
            self.assertEqual([x["reason"] for x in conflicts], ["suspected_previous_issue_detail_copy"])
            adjusted = app.with_isolated_reader_conflicts(self.review, conflicts)
            self.assertEqual(self.review, original)
            self.assertEqual(adjusted["responses"][0]["response"]["events"][1]["decision"], "pending_validation")
            self.assertEqual(adjusted["responses"][1], original["responses"][1])
            self.assertIsNone(app.with_isolated_reader_conflicts(self.review, detect(current, {})))
            self.assertEqual(detect(card(today, ["市内に41億円を投資", "対象企業はCameron社"])), [])
            self.assertEqual(detect(card(today, ["市内に40億円を投資しない", "対象企業はCameron社"])), [])
            updated = copy.deepcopy(current)
            updated["source_published_date"] = today
            self.assertEqual(detect(updated), [])
            updated = copy.deepcopy(current)
            updated["detail"]["sources"][0]["url"] += "-new"
            self.assertEqual(detect(updated), [])

    def test_ambiguous_fact_or_coverage_failure_is_not_rewritten(self):
        original = copy.deepcopy(self.reject)
        for key, value in (
            ("missing_event_ids", ["g002", "g009"]),
            ("event_response", {"cross_event_evidence_ids": ["e1"]}),
            ("missing_source_fact_ids_by_event", {"g002": ["e1:f1"]}),
            ("unpublishable_items", ["unsupported"]),
        ):
            with self.subTest(key=key):
                self.reject = {**original, key: value}
                self.assertIsNone(self.isolate())
        self.reject = copy.deepcopy(original)
        self.reject["rejected_items"][0]["reasons"].append("unsupported_title")
        self.assertIsNone(self.isolate())

    def test_not_reclassified_without_a_rejection(self):
        self.assertIsNone(app.with_isolated_duplicate_conflicts(self.review, []))

    def test_accepted_review_uses_original_path_without_rewrite(self):
        with patch.object(app.editor, "apply_review", return_value={"pending_events": 0}) as gate:
            receipt, path = app.apply_retained_review(
                "2026-12-08", evidence_path=None, review_path="original", state_root=None, isolate_duplicates=True)
        self.assertEqual(({"pending_events": 0}, "original"), (receipt, path))
        gate.assert_called_once()

    def test_existing_no_material_update_not_replaced(self):
        event = self.review["responses"][0]["response"]["events"][1]
        event.update(decision="no_material_update", items=[])
        self.assertIsNone(self.isolate())

    def test_reader_conflict_keeps_event_keys_and_excludes_verified_group(self):
        a = {"title": "same", "detail": {"slug": "a"}}
        b = {"title": "same", "detail": {"slug": "b"}}
        origins = {"a": {"r1:g1"}, "b": {"r2:g2"}}
        with patch.object(app.editor, "group_reader_events", return_value=([a, b], [])):
            result = app.editor.cross_request_reader_conflicts("2026-12-08", [a, b], origins)
            self.assertEqual([["r1:g1"], ["r2:g2"]], [c["event_keys"] for c in result[0]["occurrences"]])
        with patch.object(app.editor, "group_reader_events", return_value=([a], [])):
            self.assertEqual([], app.editor.cross_request_reader_conflicts("2026-12-08", [a, b], origins))

    def test_cross_request_collision_keeps_only_named_events_pending(self):
        def card(e):
            return {"event_id":e, "decision":"publish", "items":[{"title":"same"}]}
        review={"responses": [
            {"request_id":"r1", "response":{"events":[card("g1"),card("g9")]}},
            {"request_id":"r2", "response":{"events":[card("g2")]}}
        ]}
        conflict=[{"reason":"unresolved_duplicate_reader_headline","occurrences":[
            {"detail_slug":"a","event_keys":["r1:g1"],"isolatable":True},
            {"detail_slug":"b","event_keys":["r2:g2"],"isolatable":True},
        ]}]
        result=app.with_isolated_reader_conflicts(review,conflict)
        self.assertEqual("pending_validation", result["responses"][0]["response"]["events"][0]["decision"])
        self.assertEqual("pending_validation", result["responses"][1]["response"]["events"][0]["decision"])
        self.assertEqual(card("g9"), result["responses"][0]["response"]["events"][1])
        conflict[0]["occurrences"][1]["isolatable"]=False
        self.assertIsNone(app.with_isolated_reader_conflicts(review,conflict))

    def test_other_documented_card_prevents_automatic_isolation(self):
        a = {"title": "same", "detail": {"slug": "a"}}
        b = {"title": "same", "detail": {"slug": "b"}}
        x = {"title": "different", "detail": {"slug": "x"}}
        with patch.object(app.editor, "group_reader_events", return_value=([a,b,x], [])):
            conflict,=app.editor.cross_request_reader_conflicts(
                "2026-12-08",[a,b,x],{"a":{"r1:g1"},"b":{"r2:g2"},"x":{"r1:g1"}})
        self.assertFalse(conflict["occurrences"][0]["isolatable"])
        self.assertTrue(conflict["occurrences"][1]["isolatable"])

    def test_dec11_same_request_distinct_events_are_isolated_without_losing_siblings(self):
        # Exact conflict identifiers from runs 48713471430 and 48714946859.
        # Synthetic review payload: not a substitute for replaying the real artifact.
        rid = "spacex-05-5576c4baaba9a620"
        def card(e):
            return {"event_id": e, "decision": "publish", "items": [{"title": "same"}]}
        review = {"responses": [
            {"request_id": rid, "response": {"events": [card("g013"), card("g014"), card("g015")]}},
            {"request_id": "other", "response": {"events": [card("g013")]}},
        ]}
        before = copy.deepcopy(review)
        conflict = [{"reason": "unresolved_duplicate_reader_headline", "occurrences": [
            {"detail_slug": "auto-63b237807ed0-2026-12-11.html", "event_keys": [rid+":g015"], "isolatable": True},
            {"detail_slug": "auto-63b237807ed0-36d7411da217ee15-2026-12-11.html", "event_keys": [rid+":g013"], "isolatable": True},
        ]}]
        result = app.with_isolated_reader_conflicts(review, conflict)
        self.assertEqual(review, before)
        events = result["responses"][0]["response"]["events"]
        self.assertEqual([e["event_id"] for e in events], ["g013", "g014", "g015"])
        self.assertEqual([e["decision"] for e in events], ["pending_validation", "publish", "pending_validation"])
        self.assertEqual(events[0]["items"], [])
        self.assertEqual(events[2]["items"], [])
        self.assertEqual(events[1], before["responses"][0]["response"]["events"][1])
        self.assertEqual(result["responses"][1], before["responses"][1])
        # Ambiguous or repeated event identities must still fail closed.
        for field, value in (
            ("event_keys", [rid+":g015"]),
            ("event_keys", [rid+":g013", rid+":g014"]),
            ("detail_slug", conflict[0]["occurrences"][0]["detail_slug"]),
            ("isolatable", False),
        ):
            with self.subTest(field=field, value=value):
                invalid = copy.deepcopy(conflict)
                invalid[0]["occurrences"][1][field] = value
                self.assertIsNone(app.with_isolated_reader_conflicts(review, invalid))


class RetainedRequestCacheTest(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.state = Path(root.name)
        self.prior = self.state / "2026-12-07" / "issue.json"
        self.prior.parent.mkdir()
        self.prior.write_text('{"cards":[]}')
        self.cache = app.editor.RetainedRequestCache()

    def load(self, sha="hash"):
        return self.cache.requests("2026-12-08", {}, sha, self.state)

    def test_same_inputs_build_once_and_validators_cannot_mutate_cache(self):
        with patch.object(app.editor, "review_requests", return_value=[{"payload":{"events":[1]}}]) as build:
            self.load()[0]["payload"]["events"].clear()
            self.assertEqual(self.load(), [{"payload":{"events":[1]}}])
            build.assert_called_once()

    def test_history_change_and_evidence_change_each_fail_closed(self):
        for mutation in ("evidence", "history", "new-prior"):
            with self.subTest(mutation=mutation):
                self.cache = app.editor.RetainedRequestCache()
                with patch.object(app.editor, "review_requests", return_value=[]) as build:
                    self.load()
                    if mutation == "history":
                        self.prior.write_text('{"cards":[1]}')
                    elif mutation == "new-prior":
                        earlier = self.state / "2026-12-06" / "issue.json"
                        earlier.parent.mkdir()
                        earlier.write_text('{"cards":[]}')
                    with self.assertRaises(SystemExit):
                        self.load("different" if mutation == "evidence" else "hash")
                    build.assert_called_once()

    def test_history_changed_while_building_not_cached(self):
        def rewrite(*args):
            self.prior.write_text('{"cards":[1]}')
            return []
        with patch.object(app.editor, "review_requests", side_effect=rewrite):
            with self.assertRaises(SystemExit):
                self.load()

    def test_warm_binding_is_exact_and_validators_cannot_mutate_it(self):
        packet = {"requests": [{"request_id": "one"}]}
        def read(packet=packet):
            return self.cache.bind(packet, "2026-12-08", {}, "hash", self.state)
        with patch.object(app.editor, "review_requests", return_value=[{}]) as build, \
             patch.object(app.editor, "bind_immutable_packet_requests",
                          return_value=[{"payload": {"events": [1]}}]) as bind:
            read()[0]["payload"]["events"].clear()
            self.assertEqual(read()[0]["payload"]["events"], [1])
            with self.assertRaises(SystemExit):
                read({"requests": [{"request_id": "two"}]})
            build.assert_called_once()
            bind.assert_called_once()

    def test_resume_finalization_rejects_changed_draft_history_and_input_digest(self):
        resume = self.state / "resume"
        resume.mkdir()
        edition, key, raw = "2026-12-08", "exact-editor-input", b'{"responses":[]}'
        source = resume / app.FINALIZATION_INPUT
        source.write_bytes(raw)
        app.editor.write_json_atomic(resume / app.FINALIZATION_BINDING,
            app.finalization_binding(edition, key, self.state, raw))
        self.assertEqual(app.restore_finalization_input(resume, edition, key, self.state), raw)
        self.assertIsNone(app.restore_finalization_input(resume, edition, "changed", self.state))
        source.write_bytes(raw + b" ")
        self.assertIsNone(app.restore_finalization_input(resume, edition, key, self.state))
        source.write_bytes(raw)
        self.prior.write_text('{"cards":[1]}')
        self.assertIsNone(app.restore_finalization_input(resume, edition, key, self.state))


class SavedFinalizationRetryTest(unittest.TestCase):
    def test_bound_collision_eligible_and_mutations_fail_closed(self):
        import hashlib
        import json
        with tempfile.TemporaryDirectory() as d:
            resume = Path(d)
            edition = "2026-12-11"
            state = resume / "state"
            issue = state / edition
            issue.mkdir(parents=True)
            digest = "a" * 64
            review = {"issue_date": edition, "evidence_sha256": digest, "responses": [
                {"request_id": "r", "response": {"events": [
                    {"event_id": eid, "decision": "publish", "items": [{"title": "same"}]}
                    for eid in ("g013", "g015")]}}]}
            packet = {"issue_date": edition, "evidence_sha256": digest, "requests": []}
            conflicts = {"issue_date": edition, "evidence_sha256": digest, "conflicts": [
                {"reason": "unresolved_duplicate_reader_headline", "occurrences": [
                    {"detail_slug": "a", "event_keys": ["r:g013"], "isolatable": True},
                    {"detail_slug": "b", "event_keys": ["r:g015"], "isolatable": True}]}]}
            raw = json.dumps(review).encode()
            (resume / app.FINALIZATION_INPUT).write_bytes(raw)
            app.editor.write_json_atomic(resume / app.FINALIZATION_BINDING,
                app.finalization_binding(edition, "b" * 64, state, raw))
            app.editor.write_json_atomic(issue / "editor_packet.json", packet)
            app.editor.write_json_atomic(issue / "reader_conflicts.json", conflicts)
            receipt = {"contract": "night-signal-efficiency-v1", "issue_date": edition,
                       "evidence_sha256": digest, "run_id": "123", "validated_review": False,
                       "mode": "continuation", "calls_started": 0,
                       "packet_sha256": hashlib.sha256((issue / "editor_packet.json").read_bytes()).hexdigest()}
            app.editor.write_json_atomic(resume / "efficiency_receipt.json", receipt)
            ready = lambda: app.saved_reader_conflict_retry_ready(resume, edition, "123", state)
            self.assertTrue(ready())
            for field, value in (("calls_started", 1), ("run_id", "124"),
                                 ("validated_review", True), ("packet_sha256", "wrong")):
                with self.subTest(field=field):
                    app.editor.write_json_atomic(resume / "efficiency_receipt.json", {**receipt, field: value})
                    self.assertFalse(ready())
            app.editor.write_json_atomic(resume / "efficiency_receipt.json", receipt)
            (resume / app.FINALIZATION_INPUT).write_bytes(raw + b" ")
            self.assertFalse(ready())
            (resume / app.FINALIZATION_INPUT).write_bytes(raw)
            (resume / "candidate_review.json").write_text("{}")
            self.assertFalse(ready())

    def test_cli_finalization_needs_neither_provider_credentials_nor_usage_history(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            packet, evidence = root / "packet", root / "evidence"
            packet.write_text("{}")
            evidence.write_text("{}")
            trial = root / "trial"
            args = [str(packet), str(evidence), str(trial), "--resume", str(root / "resume")]
            with patch.dict(app.os.environ, {}, clear=True), patch.object(sys, "argv", ["editor", *args]):
                with self.assertRaises(SystemExit) as rejected:
                    app.main()
                self.assertEqual(rejected.exception.code, 2)
                self.assertFalse(trial.exists())
            def revalidate(_packet, _evidence, _trial, infer, **kwargs):
                self.assertTrue(kwargs["finalization_only"])
                with self.assertRaisesRegex(RuntimeError, "inference prohibited"):
                    infer("attempt")
                return {"validated": True}
            with patch.dict(app.os.environ, {}, clear=True), patch.object(sys, "argv",
                    ["editor", *args, "--finalization-only", "--prior-usage", str(root / "unreadable")]), patch.object(
                    app, "cloudflare_inference", side_effect=AssertionError("provider was constructed")), patch.object(
                    app, "run_review", side_effect=revalidate) as validator:
                self.assertEqual(app.main(), 0)
                validator.assert_called_once()
            use = json.loads((trial / "model_usage.json").read_text())
            self.assertEqual(use["calls_started"], 0)
            self.assertEqual(use["charged_upper_estimate_micro_neurons"], 0)
            self.assertIsNone(use["prior_micro_neurons"])

    def test_finalization_only_never_reads_missing_inputs_or_falls_back(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            with self.assertRaisesRegex(ValueError, "finalization-only requires"):
                app.run_review(root / "packet", root / "evidence", root / "trial",
                               lambda *_: self.fail("inference called"), resume=root, finalization_only=True)


if __name__ == "__main__":
    unittest.main()
