import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError

import night_signal_core as core
import night_signal_diagnostics as diag
import night_signal_independent_editor as worker
from night_signal_model_budget import ResourceDeferred


class IncidentDiagnostics(unittest.TestCase):
    def test_body_observations_do_not_change_fetch_or_validation(self):
        url = "https://example.org/new"
        title = "OpenAI announces new product for enterprise customers"
        record = {"url": url, "publisher_url": "https://example.org",
                  "title": title, "published_date": "2099-01-01",
                  "article_body_policy": "search-snippet-v1"}
        failures = [HTTPError(url, 403, "raw message must not leak", {}, None),
                    URLError(TimeoutError("deadline"))]
        notes = []
        with patch.object(core, "request_bytes", side_effect=failures) as request:
            self.assertIsNone(core.article_record_from_candidate(
                "OpenAI", record, title, url, title, "", note=notes.append))
        self.assertEqual(request.call_count, 2)
        self.assertEqual(notes, ["direct.attempted", "direct.http_403",
                                 "reader.attempted", "reader.timeout"])
        notes = []
        with patch.object(core, "request_bytes") as request:
            self.assertIsNone(core.article_record_from_candidate(
                "OpenAI", record, title, url, title, "", note=notes.append,
                start_deadline=core.monotonic()-1))
        request.assert_not_called()
        self.assertEqual(notes, ["direct.deadline_before_attempt"])

    def test_exact_join_and_no_result_is_not_a_missing_attempt(self):
        url = "https://example.org/private?token=never-store"
        checks = [
            {"query_id": "source-recovery:123", "source_recovery_original_urls": [url],
             "slot_state": "searched", "relevant_result_count": 0},
            {"query_id": "alternate-source:123", "source_recovery_original_urls": [url],
             "slot_state": "search_unavailable",
             "evidence_summary": "TimeoutError: source-recovery start budget exhausted; candidate remains unresolved"},
        ]
        rows = core.source_observation_rows({}, [], checks, {url: {"direct.http_403": 1}})
        key = diag.source_key(url)
        self.assertEqual(rows[key]["body_state"], "not_verified")
        self.assertEqual(rows[key]["followup"], {
            "official": "no_matching_result", "alternate": "deadline_before_search",
        })
        report = diag.collection_report("2099-01-01", "clock", "a"*64, {"OpenAI": rows})
        self.assertEqual(report["unresolved_sources_by_observation"], {"direct.http_403": 1})
        editor = {"schema": "night-signal-event-source-diagnostic-v1", "issue_date": "2099-01-01",
                  "packet_sha256": "b"*64, "evidence_sha256": "a"*64, "sample": False,
                  "events": {"openai-01": {"g001": [
                      {"evidence_id": "e001", "evidence_depth": "headline", "source_keys": [key]},
                      {"evidence_id": "e002", "evidence_depth": "body", "source_keys": ["not-seen"]},
                  ]}}}
        joined = diag.join(report, editor)
        items = joined["events"]["openai-01"]["g001"]
        self.assertEqual(items[0]["observations_by_source_key"][key]["OpenAI"]["observations"],
                         {"direct.http_403": 1})
        self.assertEqual(items[1]["observations_by_source_key"], {})
        self.assertNotIn("never-store", json.dumps(joined))
        for wrong in ({"issue_date": "2099-01-02"}, {"evidence_sha256": "c"*64}):
            with self.assertRaises(ValueError):
                diag.join(report, {**editor, **wrong})

    def test_old_and_typed_deferrals_are_kept_distinct(self):
        with tempfile.TemporaryDirectory() as tmp:
            trial = Path(tmp)
            cases = [
                ("source_recovery_required: no usable body in sealed Evidence; do not repeat inference",
                 "source_body_missing"),
                ("local free-resource reserve exhausted", "local_free_resource_reserve"),
                ("inference time reserve exhausted", "inference_time_reserve"),
                ("UTC quota reset during run", "quota_day_changed"),
                ("Provider rate-limited this run; saved checkpoints retained", "provider_rate_limited"),
            ]
            tasks = [("request", {"id": str(i), "evidence": []}, '{"payload":{"category":"OpenAI"}}')
                     for i in range(len(cases))]
            calls = []
            def precheck(task):
                index = int(task[1]["id"])
                if index == 0:
                    raise ResourceDeferred(cases[index][0], reason_code=cases[index][1])
            def run_one(task):
                index = int(task[1]["id"])
                calls.append(index)
                # Replay the old, untyped representation too.
                raise ResourceDeferred(cases[index][0])
            result = worker.review_all_candidates(tasks, run_one, trial, allow_pending=True, precheck=precheck)
            self.assertEqual(sorted(calls), [1, 2, 3, 4])
            self.assertEqual(len(result), len(cases))
            failures = json.loads((trial / "event_failure_diagnostics.json").read_text())
            found = {row["event_id"]: row["class"] for row in failures}
            self.assertEqual(found, {str(i): code for i, (_, code) in enumerate(cases)})
            self.assertEqual({row["response"]["events"][0]["decision"] for row in result},
                             {"pending_validation"})

    def test_editor_codes_and_artifact_failure_are_bounded(self):
        row = {"request_id": "r", "event_id": "g", "error_class": "RecoverableReviewError",
               "reason": '[{"reasons":["unsupported_summary_point","private_word"],"title":"source text"}]'}
        self.assertEqual(diag.editor_failure(row), {
            "request_id": "r", "event_id": "g", "class": "review_validation",
            "validation_codes": ["unsupported_summary_point"],
        })
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            diag.write(root / "test.json", {"key": "value"})
            self.assertEqual(json.loads((root / "test.json").read_text()), {"key": "value"})
            # Failed optional sidecar write must not interrupt the actual pipeline.
            diag.write(root / "test.json" / "child.json", {})


if __name__ == "__main__":
    unittest.main()
