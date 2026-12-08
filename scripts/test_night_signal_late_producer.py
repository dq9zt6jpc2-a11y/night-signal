from pathlib import Path
import unittest
from unittest.mock import patch

import night_signal_late_producer as auth

DATE = "2026-12-08"
REPO = "dq9zt6jpc2-a11y/night-signal"
RUN = "48000000000"
HEAD = "1" * 40


def valid_run():
    return {
        "id": int(RUN), "path": ".github/workflows/independent-editor-trial.yml",
        "event": "workflow_dispatch", "head_branch": "main", "head_sha": HEAD,
        "status": "completed", "conclusion": "success",
        "display_title": f"Independent editor trial {DATE}",
        "repository": {"full_name": REPO}, "head_repository": {"full_name": REPO},
    }


class LateProducerTests(unittest.TestCase):
    def test_exact_approved_run_and_date(self):
        self.assertEqual(auth.validate_run(valid_run(), DATE, RUN, REPO), HEAD)

    def test_rejects_failure_forks_races_and_conflicting_date(self):
        for field, changed in [
            ("id", int(RUN) + 1), ("path", ".github/workflows/another.yml"),
            ("event", "pull_request"), ("head_branch", "candidate"),
            ("head_repository", {"full_name": "other/night-signal"}),
            ("repository", {"full_name": "other/night-signal"}),
            ("status", "in_progress"), ("conclusion", "failure"),
            ("display_title", "Independent editor trial 2026-12-07"),
            ("head_sha", "main"),
        ]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                auth.validate_run(valid_run() | {field: changed}, DATE, RUN, REPO)

    def test_cli_cannot_accept_metadata_from_a_file_and_requires_main_ancestry(self):
        with patch("sys.argv", ["producer", DATE, RUN, REPO]), \
                patch.object(auth.subprocess, "check_output", return_value=__import__("json").dumps(valid_run()).encode()) as api, \
                patch.object(auth.subprocess, "run") as git, patch("builtins.print"):
            auth.main()
        api.assert_called_once_with(["gh", "api", f"repos/{REPO}/actions/runs/{RUN}"])
        git.assert_called_once_with(["git", "merge-base", "--is-ancestor", HEAD, "HEAD"], check=True)

    def test_workflow_only_reads_and_cannot_dispatch_or_publish(self):
        raw = (Path(__file__).resolve().parents[1] / ".github/workflows/late-first-handoff-preview.yml").read_text()
        for term in ("contents: read", "actions: read", "--restore-only", "--reader-dated-http-status",
                     "persist-credentials: false", "github.ref == 'refs/heads/main'"):
            self.assertIn(term, raw)
        for term in ("contents: write", "actions: write", "pages: write", "gh workflow run",
                     "git push", "deploy-pages", "id-token: write"):
            self.assertNotIn(term, raw)


if __name__ == "__main__":
    unittest.main()
