"""Verify the early publisher gate, without model calls or a deployment."""
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github/workflows/cloud-review-publish.yml"
GATE = "Stop a validated same-Evidence supplement that adds no publishable progress"


def gate_script():
    step = WORKFLOW.read_text().split(f"      - name: {GATE}\n", 1)[1].split("\n      - name: ", 1)[0]
    return "\n".join(line[10:] for line in step.split("        run: |\n", 1)[1].splitlines())


class SupplementProgressTest(unittest.TestCase):
    def setUp(self):
        self.day = "2026-12-09"
        self.old = {
            "issue_date": self.day, "coverage_manifest": {"evidence_sha256": "a" * 64},
            "pending_editorial_events": [{"request_id": "req", "event_id": "g1"}],
            "cards": [{"id": "old", "source": "original"}],
        }

    def run_gate(self, old, new):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "scripts").symlink_to(ROOT / "scripts", target_is_directory=True)
            state = root / "state" / self.day
            state.mkdir(parents=True)
            for p, value in ((root / "previous-edition.json", old), (state / "issue.json", new)):
                if value is not None:
                    p.write_text(value if isinstance(value, str) else json.dumps(value))
            output, summary = root / "out", root / "summary"
            result = subprocess.run(["bash", "-e", "-c", gate_script()], cwd=root, text=True,
                                    capture_output=True, check=False,
                                    env=dict(os.environ, RUNNER_TEMP=tmp, ISSUE_DATE=self.day,
                                             GITHUB_OUTPUT=str(output), GITHUB_STEP_SUMMARY=str(summary)))
            return result.returncode, output.read_text().strip() if output.exists() else ""

    def test_no_improvement_does_not_render(self):
        self.assertEqual(self.run_gate(self.old, self.old), (0, "decision=no_additive_progress"))

    def test_real_progress_still_requires_render_and_final_guards(self):
        new = deepcopy(self.old)
        new["pending_editorial_events"] = []
        new["cards"].append({"id": "new"})
        self.assertEqual(self.run_gate(self.old, new), (0, "decision=advances"))
        workflow = WORKFLOW.read_text()
        self.assertLess(workflow.index("id: apply"), workflow.index("id: supplement_progress"))
        self.assertLess(workflow.index("id: supplement_progress"), workflow.index("id: gates"))
        self.assertIn("env.LATE_EVIDENCE_REVISION != 'true'", workflow.split("id: supplement_progress", 1)[1].split("run: |", 1)[0])
        self.assertIn("env.VALIDATION_ONLY != 'true'", workflow.split("id: supplement_progress", 1)[1].split("run: |", 1)[0])
        for step in ("gates", "base_guard"):
            condition = workflow.split(f"id: {step}\n", 1)[1].splitlines()[0]
            self.assertIn("steps.supplement_progress.outputs.decision != 'no_additive_progress'", condition)
        self.assertIn('git rev-parse origin/main', workflow.split("id: base_guard", 1)[1])
        self.assertIn("id: verify", workflow)

    def test_no_discard_of_existing_article_or_unrelated_pending(self):
        new = deepcopy(self.old)
        new["pending_editorial_events"] = []
        new["cards"] = []
        self.assertEqual(self.run_gate(self.old, new), (0, "decision=no_additive_progress"))
        new["cards"] = self.old["cards"]
        new["pending_editorial_events"] = [{"request_id": "req", "event_id": "g2"}]
        self.assertEqual(self.run_gate(self.old, new), (0, "decision=no_additive_progress"))

    def test_missing_previous_leaves_first_publication_unchanged(self):
        self.assertEqual(self.run_gate(None, self.old), (0, ""))

    def test_invalid_artifact_is_not_a_noop_or_a_success(self):
        self.assertEqual(self.run_gate(self.old, "{"), (2, ""))


if __name__ == "__main__":
    unittest.main()
