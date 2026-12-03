"""Exercise the direct deployment script without calling any live API."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class PagesReceipt(unittest.TestCase):
    def run_case(self, status):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            binpath = path / "bin"
            binpath.mkdir()
            fake = {
                "curl": '#!/bin/bash\nprintf "%s" \'{"value":"mock-token"}\'\n',
                "sleep": "#!/bin/bash\nexit 0\n",
                "gh": """#!/bin/bash
if [[ "$*" == *"--method POST"* ]]; then
  cat >/dev/null
  echo post >> "$RUNNER_TEMP/calls"
  echo '{"id":"mock-deployment","page_url":"https://example.com/"}'
else
  echo "$MOCK_STATUS"
fi
""",
            }
            for name, body in fake.items():
                f = binpath / name
                f.write_text(body)
                f.chmod(0o755)
            env = {**os.environ, "PATH": str(binpath)+os.pathsep+os.environ["PATH"],
                   "RUNNER_TEMP":tmp,"GITHUB_REPOSITORY":"test/repo","EXPECTED_SITE_TREE":"a"*40,
                   "STATIC_REDEPLOY":"false","REVIEWED_DEPLOY":"true","ARTIFACT_ID":"42",
                   "GITHUB_SHA":"b"*40,"GITHUB_RUN_ID":"123","GITHUB_OUTPUT":str(path/"out"),
                   "ACTIONS_ID_TOKEN_REQUEST_TOKEN":"unused","ACTIONS_ID_TOKEN_REQUEST_URL":"unused",
                   "MOCK_STATUS":status}
            result = subprocess.run(["bash", str(ROOT/"scripts/deploy_verified_pages.sh")],
                                    env=env, capture_output=True, text=True, timeout=15)
            raw=(path/"pages-deployment-receipt.json").read_text()
            self.assertNotIn("mock-token", raw)
            d=json.loads(raw)
            self.assertEqual(d["deployment_id"], "mock-deployment")
            self.assertEqual(d["commit"], "b"*40)
            self.assertEqual(d["site_tree"], "a"*40)
            self.assertEqual(d["artifact_id"], "42")
            self.assertEqual(d["workflow_run_id"], "123")
            self.assertEqual(d["status"], status)
            self.assertEqual((path/"calls").read_text().splitlines(), ["post"])
            return result.returncode

    def test_queue_is_not_success_or_resubmission(self):
        self.assertNotEqual(self.run_case("deployment_queued"),0)

    def test_terminal_statuses(self):
        self.assertEqual(self.run_case("succeed"),0)
        self.assertNotEqual(self.run_case("deployment_failed"),0)


if __name__ == "__main__":
    unittest.main()
