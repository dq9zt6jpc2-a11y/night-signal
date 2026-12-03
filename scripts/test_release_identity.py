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

    def test_writers_share_lock_but_reader_validation_does_not(self):
        live = (ROOT / ".github/workflows/cloud-review-publish.yml").read_text()
        archive = (ROOT / ".github/workflows/archive-correction.yml").read_text()
        self.assertIn("|| 'night-signal-release-writes'", live)
        self.assertIn("night-signal-validation-", live)
        self.assertIn("group: night-signal-release-writes", archive)
        self.assertIn("queue: max", live)
        self.assertIn("queue: max", archive)


if __name__ == "__main__":
    unittest.main()
