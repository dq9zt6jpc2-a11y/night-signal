#!/usr/bin/env python3
"""Offline release-identity tests; never call GitHub or Pages."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
DATE = "2026-12-03"


class ReleaseIdentityTest(unittest.TestCase):
    def run_case(self, mode, phase="first"):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t)
            b = p / "bin"
            b.mkdir()
            helpers = {
                "git": "#!/bin/bash\nprintf '%040d\\n' 0\n",
                "sleep": "#!/bin/bash\nexit 0\n",
                "gh": '''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
p = Path(os.environ["TEST_DISPATCHES"])
mode = os.environ["TEST_MODE"]
phase = os.environ["TEST_PHASE"]
if sys.argv[1:3] == ["run", "list"]:
    if mode == "unreadable":
        sys.exit(3)
    title = "Publish NIGHT SIGNAL 2026-12-03 review-" + "0" * 40 + "-" + phase
    row = {"databaseId": 47, "displayTitle": title}
    rows = [row, {**row, "databaseId": 48}] if mode == "ambiguous" else [row] if mode == "existing" or p.exists() else []
    print(json.dumps(rows))
elif sys.argv[1:3] == ["workflow", "run"]:
    with p.open("a") as stream:
        stream.write(" ".join(sys.argv[1:])+"\\n")
    if mode == "lost_response":
        sys.exit(1)
else:
    sys.exit(4)
'''}
            for name, value in helpers.items():
                f = b / name
                f.write_text(value)
                f.chmod(0o755)
            log = p / "dispatches"
            env = dict(os.environ, PATH=str(b) + ":" + os.environ["PATH"],
                       TEST_MODE=mode, TEST_PHASE=phase, TEST_DISPATCHES=str(log))
            result = subprocess.run(["bash", str(ROOT / "scripts/dispatch_reviewed_pages.sh"), DATE, phase],
                                    cwd=p, env=env, capture_output=True, text=True, timeout=10)
            return result, (log.read_text().splitlines() if log.exists() else [])

    def test_new_and_uncertain_dispatch_each_submit_one_stable_key(self):
        for mode, phase in (("new", "first"), ("lost_response", "retry")):
            result, calls = self.run_case(mode, phase)
            self.assertEqual((result.returncode, result.stdout.strip()), (0, "47"), result.stderr)
            self.assertEqual(len(calls), 1)
            self.assertIn("request_id=review-" + "0"*40 + "-" + phase, calls[0])

    def test_prior_run_is_reused_across_callers(self):
        result, calls = self.run_case("existing")
        self.assertEqual((result.returncode, result.stdout.strip(), calls), (0, "47", []))

    def test_invalid_or_unknown_state_cannot_send(self):
        for mode in ("unreadable", "ambiguous"):
            result, calls = self.run_case(mode)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(calls, [])

    def run_pages_guard(self, result, prior_status="completed"):
        with tempfile.TemporaryDirectory() as tmp:
            bin_path = Path(tmp)
            gh = bin_path / "gh"
            gh.write_text("""#!/usr/bin/env python3
import json, os, sys
status = os.environ["PRIOR_STATUS"]
mode = os.environ["PRIOR_RESULT"]
head = "a" * 40
if sys.argv[1:4] == ["api", "-X", "GET"]:
    rows = [{"id": 21, "head_sha": head, "status": status, "run_attempt": 1},
            {"id": 20, "head_sha": head, "status": "in_progress", "run_attempt": 1}]
    print(json.dumps({"total_count": 101 if mode == "truncated" else len(rows), "workflow_runs": rows}))
elif sys.argv[1:3] == ["run", "view"]:
    steps = [{"name": "Deploy to GitHub Pages", "conclusion": "failure"},
             {"name": "Deploy manually with the GitHub Pages action", "conclusion": "skipped"}]
    print(json.dumps({"status": status, "conclusion": "success" if mode == "success" else "failure",
                      "headSha": head, "jobs": [{"steps": steps}]}))
elif sys.argv[1] == "api":
    print(mode)
else:
    sys.exit(2)
""")
            git = bin_path / "git"
            git.write_text("#!/usr/bin/env python3\nprint('b' * 40)\n")
            for file in (git, gh):
                file.chmod(0o755)
            env = dict(os.environ, PATH=f"{bin_path}:{os.environ['PATH']}",
                       ISSUE_DATE=DATE, EXPECTED_SITE_TREE="b" * 40,
                       GITHUB_RUN_ID="20", GITHUB_RUN_ATTEMPT="1", GITHUB_REPOSITORY="test/site",
                       PRIOR_RESULT=result, PRIOR_STATUS=prior_status)
            return subprocess.run(["bash", str(ROOT / "scripts/prepare_pages_attempt.sh")],
                                  env=env, text=True, capture_output=True, timeout=8)

    def test_pages_consumer_checks_all_same_tree_entrants_regardless_of_dispatch_order(self):
        for expected, result, status in (("verify", "success", "completed"),
                                         ("verify", "succeed", "completed"),
                                         ("deploy", "deployment_failed", "completed"),
                                         ("deploy", "unknown", "queued")):
            actual = self.run_pages_guard(result, status)
            self.assertEqual((actual.returncode, actual.stdout.strip()), (0, expected), actual.stderr)
        for result, status in (("deployment_queued", "completed"), ("truncated", "completed"),
                               ("unknown", "completed"), ("unknown", "in_progress")):
            actual = self.run_pages_guard(result, status)
            self.assertNotEqual(actual.returncode, 0)
            self.assertEqual(actual.stdout, "")

    def test_writers_share_lock_but_reader_validation_does_not(self):
        live = (ROOT / ".github/workflows/cloud-review-publish.yml").read_text()
        archive = (ROOT / ".github/workflows/archive-correction.yml").read_text()
        self.assertIn("|| 'night-signal-release-writes'", live)
        self.assertIn("night-signal-validation-", live)
        self.assertIn("group: night-signal-release-writes", archive)
        self.assertIn("queue: max", live)
        self.assertIn("queue: max", archive)
        self.assertIn("group: pages\n  queue: max", (ROOT / ".github/workflows/pages.yml").read_text())


if __name__ == "__main__":
    unittest.main()
