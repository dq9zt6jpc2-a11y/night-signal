#!/usr/bin/env python3
"""Offline integration tests of bounded release recovery; never dispatch real workflows."""
import json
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
                 free=True, api_failure=False):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            binpath = path / "bin"
            binpath.mkdir()
            fake = {
                "date": '#!/bin/bash\ncase "$1" in +%F) echo "$MOCK_DATE";; +%H%M) echo "$MOCK_TIME";; *) exit 1;; esac\n',
                "git": '#!/bin/bash\ncase "$1" in rev-parse) echo "$MOCK_TREE";; fetch) :;; *) exit 1;; esac\n',
                "gh": '''#!/usr/bin/env python3
import json, os, sys
a = sys.argv[1:]
if a[:2] == ["run","list"]:
    if os.environ["MOCK_API_FAILURE"] == "true": sys.exit(1)
    print(os.environ["MOCK_" + a[a.index("--workflow")+1]])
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
            audit.write_text(json.dumps({"issue_date": issue, "published": published, "edition_complete": complete}))
            env = dict(os.environ, PATH=str(binpath)+os.pathsep+os.environ["PATH"],
                       MOCK_DATE=TODAY, MOCK_TIME=now, MOCK_TREE=TREE,
                       MOCK_DISPATCH=str(log), MOCK_API_FAILURE=str(api_failure).lower(),
                       FREE_AI_VERIFIED=str(free).lower(), AUTO_PUBLISH_ENABLED=str(free).lower())
            env.update({"MOCK_cloud-review-publish.yml": json.dumps(releases),
                        "MOCK_pages.yml": json.dumps(pages),
                        "MOCK_independent-editor-trial.yml": json.dumps(editors)})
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

    def test_free_only_and_api_failure(self):
        self.assertEqual(self.run_case(editors=[self.probe()], free=False)[0], [])
        self.assertEqual(self.run_case(committed=True, api_failure=True)[0], [])

if __name__ == "__main__":
    unittest.main(verbosity=2)
