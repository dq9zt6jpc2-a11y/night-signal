#!/usr/bin/env python3
"""Offline integration tests of bounded release recovery; never dispatch real workflows."""
import json
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "recover_release_checkpoint.sh"
TODAY = "2026-11-30"
TREE = "a" * 40

class RecoveryTest(unittest.TestCase):
    def run_case(self, *, published=False, complete=False, issue=TODAY,
                 committed=False, now="1800", releases=(), pages=(), editors=(),
                 free=True, api_failure=False, failure="", source_id="", today=TODAY, published_source="", verified_publication="", operator_corrected=False, pages_status="deployment_failed", independent_quality_failed=False, editor_jobs=(), capacity_marker=None, epoch=3700):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            binpath = path / "bin"
            binpath.mkdir()
            fake = {
                "date": '#!/bin/bash\ncase "$1" in +%F) echo "$MOCK_DATE";; +%H%M) echo "$MOCK_TIME";; +%s) echo "$MOCK_EPOCH";; -d) echo "$MOCK_YESTERDAY";; *) exit 1;; esac\n',
                "git": '#!/bin/bash\ncase "$1" in rev-parse) echo "$MOCK_TREE";; fetch) :;; *) exit 1;; esac\n',
                "gh": '''#!/usr/bin/env python3
import json, os, sys
a = sys.argv[1:]
if a[:2] == ["run","list"]:
    if os.environ["MOCK_API_FAILURE"] == "true": sys.exit(1)
    print(os.environ["MOCK_" + a[a.index("--workflow")+1]])
elif a[:2] == ["run","download"]:
    marker = os.environ["MOCK_CAPACITY_MARKER"]
    if marker == "null": sys.exit(1)
    from pathlib import Path
    (Path(a[a.index("--dir")+1]) / "supplement-backoff.json").write_text(marker)
elif a[:2] == ["run","view"]:
    print(json.dumps({"status":"completed","conclusion":"failure","headSha":"a"*40,"jobs":[{"steps":[{"name":"Deploy manually with the GitHub Pages action","conclusion":"skipped"},{"name":"Deploy to GitHub Pages","conclusion":"failure"}]}]}))
elif a[:1] == ["api"]:
    if "/jobs?" in a[1]:
        if os.environ["MOCK_EDITOR_JOBS"] == "transport": sys.exit(1)
        print(os.environ["MOCK_EDITOR_JOBS"])
    else:
        if os.environ["MOCK_PAGES_STATUS"] == "transport": sys.exit(1)
        print(os.environ["MOCK_PAGES_STATUS"])
elif a[:2] == ["workflow","run"]:
    with open(os.environ["MOCK_DISPATCH"],"a") as f: f.write(json.dumps(a)+"\\n")
else: sys.exit(2)
'''
            }
            for name, body in fake.items():
                exe = binpath / name
                exe.write_text(body)
                exe.chmod(0o755)
            if committed:
                (path / ".night-signal-issue-date").write_text(TODAY + "\n")
                state = path / "state" / TODAY
                site = path / "site" / TODAY
                state.mkdir(parents=True)
                site.mkdir(parents=True)
                for f in (state / "issue.json", state / "plus_review_receipt.json", site / "index.html"):
                    f.write_text("{}")
            audit = path / "audit.json"
            out = path / "out.txt"
            log = path / "dispatch.jsonl"
            audit.write_text(json.dumps({"issue_date": issue, "published": published, "edition_complete": complete, "scoped_repair_run_id": failure, "scoped_repair_editor_id": source_id, "published_independent_run_id": published_source, "verified_publication_run_id":verified_publication,"operator_corrected":operator_corrected,"independent_review_quality_failed":independent_quality_failed}))
            env = dict(os.environ, PATH=str(binpath)+os.pathsep+os.environ["PATH"],
                       MOCK_DATE=today, MOCK_YESTERDAY=TODAY if today == "2026-12-01" else "2026-11-29", MOCK_TIME=now, MOCK_TREE=TREE, MOCK_EPOCH=str(epoch), MOCK_CAPACITY_MARKER=json.dumps(capacity_marker),
                       MOCK_DISPATCH=str(log), MOCK_API_FAILURE=str(api_failure).lower(), MOCK_PAGES_STATUS=pages_status, GITHUB_REPOSITORY="test/repo",
                       FREE_AI_VERIFIED=str(free).lower(), AUTO_PUBLISH_ENABLED=str(free).lower(), CURRENT_VERIFIED_PUBLICATION_ID=verified_publication)
            env.update({"MOCK_cloud-review-publish.yml": json.dumps(releases),
                        "MOCK_pages.yml": json.dumps(pages),
                        "MOCK_independent-editor-trial.yml": json.dumps(editors),
                        "MOCK_EDITOR_JOBS": ("transport" if editor_jobs == "transport" else
                                             json.dumps({"total_count": len(editor_jobs), "jobs": editor_jobs}))})
            result = subprocess.run(["bash", str(SCRIPT), str(audit), str(out)], cwd=path,
                                    env=env, capture_output=True, text=True, timeout=15)
            calls = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
            handled = out.exists() and "handled=true" in out.read_text()
            if not api_failure:
                self.assertEqual(result.returncode, 0, result.stderr)
            else:
                self.assertNotEqual(result.returncode, 0)
            return calls, handled

    def probe(self):
        return {"displayTitle": "Independent editor watchdog probe " + TODAY,
                "databaseId": 123, "status": "completed", "conclusion": "success"}

    def test_exact_429_supplement_resumes_once_only_after_provider_cooldown(self):
        probe = self.probe()
        previous = {**probe, 'displayTitle': 'Independent editor supplement ' + TODAY, 'databaseId': 456}
        terminal = [{'name': 'publish_review', 'conclusion': 'success', 'steps': [
            {'name': 'Acknowledge a retained edition without dispatching', 'conclusion': 'success'}]}]
        marker = {'contract': 'night-signal-bound-supplement-backoff-v1', 'status': 429,
                  'run_id': '456', 'issue_date': TODAY, 'retry_at': 3700,
                  'base_issue_sha256': hashlib.sha256(b'{}').hexdigest()}
        options = dict(published=True, committed=True, editors=[probe, previous],
                       published_source='123', editor_jobs=terminal, capacity_marker=marker)
        self.assertEqual(self.run_case(**options, epoch=3699)[0], [])
        calls, handled = self.run_case(**options, epoch=3700)
        self.assertTrue(handled)
        self.assertEqual(calls, [['workflow', 'run', 'independent-editor-trial.yml', '--ref', 'main',
                                  '-f', 'issue_date='+TODAY, '-f', 'resume_run_id=456', '-f', 'supplement=true']])
        for key, value in [('run_id', '123'), ('status', 503), ('issue_date', '2026-11-29'),
                           ('base_issue_sha256', 'f' * 64), ('retry_at', '3700')]:
            with self.subTest(key=key):
                self.assertEqual(self.run_case(**{**options, 'capacity_marker': {**marker, key: value}})[0], [])
        self.assertEqual(self.run_case(**options, now='2045')[0], [])
        self.assertEqual(self.run_case(**options, now='0430', today='2026-12-01')[0], [])
        self.assertEqual(self.run_case(**options, epoch=3700, now='0429', today='2026-12-01')[0], calls)
        self.assertEqual(self.run_case(**{**options, 'editors': [probe, previous, {**previous, 'databaseId': 789}]}
                                      )[0], [])

    def test_dec03_known_independent_gate_failure_is_not_replayed(self):
        failed = {"displayTitle": "Publish reviewed NIGHT SIGNAL " + TODAY,
                  "databaseId": 456, "status": "completed", "conclusion": "failure"}
        calls, handled = self.run_case(releases=[failed], editors=[self.probe()],
                                       independent_quality_failed=True)
        self.assertTrue(handled)
        self.assertEqual(calls, [])

    def test_complete_and_old_issue_do_not_dispatch(self):
        self.assertEqual(self.run_case(published=True, complete=True)[0], [])
        self.assertEqual(self.run_case(issue="2026-11-29", committed=True)[0], [])

    def test_active_release_blocks_duplicate(self):
        self.assertEqual(self.run_case(committed=True, pages=[{"status": "in_progress"}]), ([], True))

    def test_committed_site_reuses_pages(self):
        calls, handled = self.run_case(committed=True)
        self.assertTrue(handled)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][2], "pages.yml")
        self.assertIn("expected_site_tree=" + TREE, calls[0])
        self.assertIn("deploy_edited_final_evidence=true", calls[0])

    def test_pages_retry_bounded(self):
        title = f"Publish NIGHT SIGNAL {TODAY} watchdog-{TODAY}-{TREE}"
        self.assertEqual(self.run_case(committed=True, pages=[{"displayTitle": title, "status": "completed"}]), ([], True))
        self.assertEqual(self.run_case(committed=True, now="2210"), ([], True))

    def test_completed_actions_failure_does_not_mean_pages_failure(self):
        prior={"databaseId":123,"status":"completed","conclusion":"failure","headSha":TREE,"displayTitle":"prior release"}
        for status in ("deployment_queued","deployment_in_progress","succeed","transport","unknown"):
            self.assertEqual(self.run_case(committed=True,pages=[prior],pages_status=status),([],True))
        calls,handled=self.run_case(committed=True,pages=[prior],pages_status="deployment_failed")
        self.assertTrue(handled);self.assertEqual(len(calls),1)

    def test_validated_review_reused(self):
        calls, handled = self.run_case(editors=[self.probe()])
        self.assertTrue(handled)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][2], "cloud-review-publish.yml")
        self.assertIn("independent_run_id=123", calls[0])

    def test_review_retry_bounded(self):
        runs = [{"displayTitle": "Publish reviewed NIGHT SIGNAL " + TODAY, "status": "completed"}] * 2
        self.assertEqual(self.run_case(editors=[self.probe()], releases=runs), ([], True))

    def test_partial_edition_only_supplements(self):
        calls, handled = self.run_case(published=True, editors=[self.probe()])
        self.assertTrue(handled)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][2], "independent-editor-trial.yml")
        self.assertIn("supplement=true", calls[0])
        self.assertIn("resume_run_id=123", calls[0])
        self.assertEqual(self.run_case(published=True, editors=[self.probe(), {"displayTitle": "Independent editor supplement " + TODAY, "status": "completed"}]), ([], True))

    def test_completed_supplement_recovered_once(self):
        supplement = {"displayTitle": "Independent editor supplement " + TODAY,
                      "databaseId": 456, "status": "completed", "conclusion": "success"}
        calls, handled = self.run_case(published=True, editors=[self.probe(), supplement])
        self.assertTrue(handled)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][2], "cloud-review-publish.yml")
        self.assertIn("independent_run_id=456", calls[0])
        self.assertIn("recovery_attempt=1", calls[0])
        recovered = {"displayTitle": "Publish reviewed NIGHT SIGNAL " + TODAY + " recovery independent 456",
                     "status": "completed", "conclusion": "success"}
        self.assertEqual(self.run_case(published=True, editors=[supplement], releases=[recovered]), ([], True))

    def test_nov30_abstract_headline_recovers_after_deadline(self):
        failed = {"displayTitle": "Publish reviewed NIGHT SIGNAL " + TODAY + " recovery independent 123",
                  "databaseId": 999, "status": "completed", "conclusion": "failure"}
        calls, handled = self.run_case(now="2321", releases=[failed], editors=[self.probe()], failure="999", source_id="123")
        self.assertTrue(handled)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][2], "independent-editor-trial.yml")
        self.assertIn("resume_run_id=123", calls[0])
        self.assertIn("quality_repair=true", calls[0])
        calls, handled = self.run_case(today="2026-12-01", now="0037", releases=[failed],
                                       editors=[self.probe()], failure="999", source_id="123")
        self.assertTrue(handled)
        self.assertIn("quality_repair=true", calls[0])
        self.assertEqual(self.run_case(today="2026-12-01", now="0500", releases=[failed],
                                       editors=[self.probe()], failure="999", source_id="123")[0], [])
        self.assertEqual(self.run_case(now="2321", releases=[failed], editors=[self.probe()],
                                       failure="999", free=False)[0], [])

    def test_quality_repair_is_bounded_and_lost_handoff_is_reused(self):
        repaired = {"displayTitle": "Independent editor quality repair " + TODAY + " 999",
                    "databaseId": 456, "status": "completed", "conclusion": "success"}
        calls, handled = self.run_case(now="2321", editors=[repaired], failure="999", source_id="123")
        self.assertTrue(handled)
        self.assertIn("independent_run_id=456", calls[0])
        self.assertEqual(calls[0][2], "cloud-review-publish.yml")
        used = {"displayTitle": "Publish reviewed NIGHT SIGNAL " + TODAY + " recovery independent 456",
                "status": "completed", "conclusion": "failure"}
        self.assertEqual(self.run_case(now="2321", editors=[repaired], releases=[used],
                                       failure="999", source_id="123"), ([], True))
        self.assertEqual(self.run_case(now="2321", editors=[{**repaired, "conclusion": "failure"}],
                                       failure="999", source_id="123"), ([], True))

    def test_overnight_incomplete_edition_resumes_published_artifact(self):
        repaired = {"displayTitle": "Independent editor quality repair " + TODAY + " 999",
                    "databaseId": 456, "status": "completed", "conclusion": "success"}
        calls, handled = self.run_case(published=True, committed=True, today="2026-12-01",
                                       now="0037", editors=[repaired], published_source="456")
        self.assertTrue(handled)
        self.assertEqual(len(calls), 1)
        self.assertIn("resume_run_id=456", calls[0])
        self.assertIn("supplement=true", calls[0])

    def test_progress_allows_bounded_additional_supplements(self):
        first = {"displayTitle": "Independent editor supplement " + TODAY,
                 "databaseId": 456, "status": "completed", "conclusion": "success"}
        second = {**first, "databaseId": 789}
        third = {**first, "databaseId": 999}
        for history, source in [([first], "456"), ([second, first], "789")]:
            calls, handled = self.run_case(published=True, committed=True, today="2026-12-01",
                                           now="0037", editors=history, published_source=source)
            self.assertTrue(handled)
            self.assertEqual(len(calls), 1)
            self.assertIn("resume_run_id=" + source, calls[0])
            self.assertIn("supplement=true", calls[0])
        for history, source in [([{**second, "conclusion": "failure"}, first], "456"),
                                ([{**first, "conclusion": "failure"}], "456")]:
            calls, _ = self.run_case(published=True, committed=True, today="2026-12-01",
                                     now="0037", editors=history, published_source=source)
            self.assertEqual(calls, [])
        # A fourth progress-bearing supplement is not blocked by a count cap.
        calls, _ = self.run_case(published=True, committed=True, now="1800",
                                 editors=[third, second, first], published_source="999")
        self.assertEqual(len(calls),1)
        self.assertIn("resume_run_id=999",calls[0])
        self.assertEqual(self.run_case(published=True,committed=True,now="2045",editors=[third,second,first],published_source="999")[0],[])

    def test_overnight_lost_newest_supplement_handoff(self):
        first = {"displayTitle": "Independent editor supplement " + TODAY,
                 "databaseId": 456, "status": "completed", "conclusion": "success"}
        second = {**first, "databaseId": 789}
        third = {**first, "databaseId": 999}
        for today, now in [(TODAY,"1800"),("2026-12-01","0037")]:
            for history, newest in [([first, second],"789"),([first,third,second],"999")]:
                args = dict(published=True, committed=True, today=today, now=now,
                            editors=history, published_source="456")
                calls, handled = self.run_case(**args)
                self.assertTrue(handled)
                self.assertEqual(len(calls), 1)
                self.assertEqual(calls[0][2], "cloud-review-publish.yml")
                self.assertIn("independent_run_id=" + newest, calls[0])
                self.assertIn("recovery_attempt=1", calls[0])
                recovered = {"displayTitle": "Publish reviewed NIGHT SIGNAL " + TODAY + " recovery independent " + newest,
                             "status": "completed", "conclusion": "failure"}
                self.assertEqual(self.run_case(**args,releases=[recovered]), ([],True))
                self.assertEqual(self.run_case(**args,free=False)[0], [])
        self.assertEqual(self.run_case(published=True, committed=True, today="2026-12-01",
                         now="0500", editors=[first,second], published_source="456")[0], [])

    def test_successful_noop_or_direct_dispatch_is_not_recovered_again(self):
        editor = {"displayTitle": "Independent editor supplement " + TODAY,
                  "databaseId": 789, "status": "completed", "conclusion": "success"}
        args = dict(published=True, committed=True, editors=[editor], published_source="456")
        for label in ("Acknowledge a retained edition without dispatching", "Dispatch validated publication directly"):
            jobs = [{"name": "publish_review", "conclusion": "success", "steps": [
                {"name": label, "conclusion": "success"}]}]
            with self.subTest(label=label):
                self.assertEqual(self.run_case(**args, editor_jobs=jobs), ([], True))
        self.assertEqual(self.run_case(**args, editor_jobs="transport"), ([], True))

    def test_verified_publisher_can_advance_without_scheduler_delay(self):
        running={"databaseId":777,"status":"in_progress"}
        args=dict(published=True,committed=True,now="1410",editors=[self.probe()],published_source="123",releases=[running])
        self.assertEqual(self.run_case(**args)[0],[])
        calls,_=self.run_case(**args,verified_publication="777")
        self.assertEqual(len(calls),1)
        self.assertIn("resume_run_id=123",calls[0])
        self.assertEqual(self.run_case(**{**args,"releases":[running,{"databaseId":778,"status":"in_progress"}]},verified_publication="777")[0],[])
        self.assertEqual(self.run_case(published=True,committed=True,editors=[self.probe()],operator_corrected=True)[0],[])

    def test_free_only_and_api_failure(self):
        self.assertEqual(self.run_case(editors=[self.probe()], free=False)[0], [])
        self.assertEqual(self.run_case(committed=True, api_failure=True)[0], [])

if __name__ == "__main__":
    unittest.main(verbosity=2)
