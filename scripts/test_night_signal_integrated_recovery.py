#!/usr/bin/env python3
"""Cross-check the saved production edition across triage, capacity, and readback.

No positive fixture is written to the production tree and no action, network,
model, or publishing API is called. These tests are not a live release receipt.
"""
import json
import hashlib
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import publication_audit as audit
from night_signal_coverage_triage import triage
from night_signal_edition_chain import report
from night_signal_model_budget import Budget, LOCAL_DAILY, MAX_OUTPUT, ResourceDeferred
from test_night_signal_supplement_progress import gate_script
import subprocess
import os

ROOT = Path(__file__).resolve().parents[1]
DAY = "2026-12-09"
FIXTURE = Path(os.environ.get("NS_INTEGRATED_FIXTURE", ROOT))
STATE = FIXTURE / "state" / DAY
CONFIG = ROOT / "config/night_signal_coverage.json"
SAMPLE = ROOT / "docs/night-signal-independent-cases-2026-12-09.json"


class IntegratedRecovery(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.issue = json.loads((STATE / "issue.json").read_bytes())
        cls.triage = triage(STATE, CONFIG, SAMPLE)
        cls.work = { (x["request_id"], x["event_id"]): x
                    for row in cls.triage["rows"].values() for x in row["pending_work"]}

    def test_gaps_and_originals_from_same_saved_version(self):
        self.assertEqual((len(self.triage["rows"]), self.triage["candidate_events"], len(self.work)), (10,144,64))
        self.assertEqual(Counter(x["stage"] for x in self.work.values()),
                         {"resource_or_time":46,"source_recovery":14,"editorial_or_validation":4})
        self.assertEqual(self.triage["issue_sha256"], hashlib.sha256((STATE/"issue.json").read_bytes()).hexdigest())
        h = self.work["honda-01-79145b6e9141b07b","g002"]
        self.assertEqual(h["next_action"], "inspect_sealed_body_binding_before_any_fetch")
        self.assertIn("https://response.jp/article/2026/12/08/419921.html", h["unbound_sealed_body_urls"])

    def test_fourfold_repeated_handoff_cannot_become_four_times_the_work(self):
        # Bind a stress packet in a scratch directory; validity alone cannot
        # disguise duplicate request identities or authorize calls.
        with TemporaryDirectory() as tmp:
            fixture=Path(tmp)
            for name in ("evidence.json","issue.json","editor_review.json","eval_report.json"):
                (fixture/name).symlink_to(STATE/name)
            packet=json.loads((STATE/"editor_packet.json").read_bytes())
            packet["requests"] *= 4
            packet_blob=json.dumps(packet).encode()
            (fixture/"editor_packet.json").write_bytes(packet_blob)
            receipt=json.loads((STATE/"plus_review_receipt.json").read_bytes())
            receipt["artifact_binding"]["sha256"]["editor_packet.json"]=hashlib.sha256(packet_blob).hexdigest()
            (fixture/"plus_review_receipt.json").write_text(json.dumps(receipt))
            with self.assertRaisesRegex(ValueError,"duplicate packet event"):
                triage(fixture,CONFIG,SAMPLE)

    def test_actual_held_candidates_survive_unavailable_capacity(self):
        packet = json.loads((STATE / "editor_packet.json").read_bytes())
        flat = {(r["request_id"], e["id"]): r for r in packet["requests"] for e in r["payload"]["events"]}
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "usage.json"
            budget = Budget(path, prior=LOCAL_DAILY, day="2026-12-09", day_clock=lambda:"2026-12-09",
                            clock=lambda:0)
            # Exercise actual budget reservations with one original request per
            # blocked event. No model invocation occurs after a denied reservation.
            rejected = set()
            for key, row in self.work.items():
                if row["stage"] == "resource_or_time":
                    with self.assertRaises(ResourceDeferred) as caught:
                        budget.reserve("review", json.dumps(flat[key]["payload"]), MAX_OUTPUT)
                    self.assertEqual(caught.exception.reason_code, "local_free_resource_reserve")
                    rejected.add(key)
            self.assertEqual(len(rejected),46)
            self.assertEqual(json.loads(path.read_text())["calls_started"],0)
            self.assertEqual(set(self.work),{(r["request_id"],r["event_id"]) for r in self.issue["pending_editorial_events"]})

    def test_equal_frozen_edition_stops_before_render(self):
        with TemporaryDirectory() as tmp:
            p=Path(tmp)
            (p/"scripts").symlink_to(ROOT/"scripts", target_is_directory=True)
            target=p/"state"/DAY
            target.mkdir(parents=True)
            for f in (p/"previous-edition.json",target/"issue.json"):
                f.write_bytes((STATE/"issue.json").read_bytes())
            out=p/"output"
            subprocess.run(["bash","-e","-c",gate_script()],cwd=p,check=True,capture_output=True,
                           env=dict(os.environ, RUNNER_TEMP=tmp, ISSUE_DATE=DAY,
                                    GITHUB_OUTPUT=str(out), GITHUB_STEP_SUMMARY=str(p/"summary")))
            self.assertEqual(out.read_text().strip(),"decision=no_additive_progress")

    def test_workflow_verification_refuses_a_different_checkpoint(self):
        workflow=(ROOT/".github/workflows/cloud-review-publish.yml").read_text()
        step=workflow.split("        id: verify\n",1)[1].split("\n      - name:",1)[0]
        self.assertIn("steps.push.outputs.checkpoint",step)
        self.assertNotIn("checkout --detach origin/main",step)
        shell="\n".join(x[10:] for x in step.split("        run: |\n",1)[1].splitlines())
        checkpoint="a"*40
        with TemporaryDirectory() as tmp:
            p=Path(tmp)
            commands = p/"commands"
            commands.mkdir()
            git=commands/"git"
            git.write_text(
                '#!/bin/bash\ncase "$*" in "rev-parse HEAD") echo "$TEST_HEAD";; '
                '"checkout --detach "$TEST_HEAD"") echo "$TEST_HEAD" > "$RUNNER_TEMP/pin";; '
                '"rev-parse HEAD:site") echo ' + "c"*40 + ';; *) exit 7;; esac\n')
            git.chmod(0o755)
            audit=commands/"python3"
            audit.write_text('#!/bin/bash\n'
                'echo audited > "$RUNNER_TEMP/audit"\n'
                'test "$(cat "$RUNNER_TEMP/pin")" = "$TEST_ORIGIN"\n')
            audit.chmod(0o755)
            for local, remote, expected, accepted, audited in (
                (checkpoint,checkpoint,checkpoint,True,True),
                (checkpoint,"b"*40,checkpoint,False,True),
                ("b"*40,"b"*40,checkpoint,False,False),
                (checkpoint,checkpoint,"",False,False),
            ):
                for output in (p/"pin",p/"audit"):
                    output.unlink(missing_ok=True)
                result=subprocess.run(["bash","-e","-c",shell],capture_output=True,
                    env=dict(os.environ,PATH=str(commands)+os.pathsep+os.environ["PATH"],
                             TEST_HEAD=local,TEST_ORIGIN=remote,RELEASE_CHECKPOINT=expected,
                             ISSUE_DATE=DAY,RUNNER_TEMP=tmp))
                self.assertEqual(result.returncode==0,accepted,result.stdout)
                self.assertEqual((p/"audit").exists(),audited)

    def test_matching_staged_reader_version_is_not_full_and_split_version_rejected(self):
        def read_fixture(url):
            path = url.removeprefix(audit.PUBLIC_ROOT) or "index.html"
            return (FIXTURE/"site"/path).read_text()
        with patch.object(audit, "ROOT", FIXTURE), patch.object(audit, "read_public", side_effect=read_fixture):
            files=audit.ensure_public_url(DAY)
        view=report(STATE,DAY,verified_files=files)
        self.assertGreater(len(files),70)
        self.assertEqual((view["reader_state"],view["editorial_state"],view["pending_editorial_events"]),
                         ("verified","pending",64))
        self.assertIsNone(view["vision_complete"])
        def split_version(url):
            return read_fixture(url)+(" " if url.endswith(f"{DAY}/index.html") else "")
        with patch.object(audit,"ROOT",FIXTURE), patch.object(audit,"read_public",side_effect=split_version), self.assertRaises(SystemExit):
            audit.ensure_public_url(DAY)


if __name__ == "__main__":
    unittest.main()
