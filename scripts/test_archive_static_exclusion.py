"""Replay the real December 4 static removal with a stale review ledger."""
import copy
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from night_signal_archive_publish import preserve_same_day_corrections
from night_signal_operator_correction import corrected_review

ROOT = Path(__file__).resolve().parents[1]
DAY = "2026-12-04"
ACCEPTED = "7f1719704ae3c794484cd04d9a2a471f1b3e803f"
SOURCE = "d531eeb8b17300da7ed3d74582dbd0c7b0920fef"
FIXTURE = ROOT/"archive-recovery"/"fixtures"/"2026-12-04-softbank-club-correction.json"


class PreserveStaticRemoval(unittest.TestCase):
    def test_accept_only_exact_reconciliation_and_preserve_every_other_card(self):
        patch = json.loads(FIXTURE.read_bytes())
        patch["source_commit"] = SOURCE
        review_path = f"state/{DAY}/editor_review.json"
        patch["base_review_blob"] = subprocess.check_output(
            ["git","rev-parse",f"{SOURCE}:{review_path}"],cwd=ROOT,text=True).strip()
        patch["changes"].append({
            "request_id":"softbank-01-8bec869122eb83a0","event_id":"g001",
            "previous_decision":"publish","decision":"no_material_update",
            "previous_title":"ソフトバンクG、OpenAIへの追加出資で累計646億ドルへ",
            "reason":"already excluded from the actual same-day edition",
            "prior_static_exclusion_commit":ACCEPTED,
        })
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            repo = root/"repo"
            stage = root/"stage"
            stage.mkdir()
            subprocess.run(["git","worktree","add","--detach",str(repo),ACCEPTED],
                           cwd=ROOT,check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            try:
                old = repo/"state"/DAY
                original = subprocess.check_output(["git","show",f"{SOURCE}:{review_path}"],cwd=ROOT)
                review = corrected_review(original, patch, DAY)
                issue = json.loads((old/"issue.json").read_bytes())
                removed = {r["previous_title"] for r in patch["changes"] if r["previous_decision"] == "publish"}
                issue["cards"] = [c for c in issue["cards"] if c["title"] not in removed]
                pending = {(r["request_id"],r["event_id"]) for r in patch["changes"] if r["previous_decision"] == "pending_validation"}
                issue["pending_editorial_events"] = [r for r in issue["pending_editorial_events"]
                                                      if (r["request_id"],r["event_id"]) not in pending]
                (stage/"editor_review.json").write_text(json.dumps(review))
                (stage/"issue.json").write_text(json.dumps(issue))
                preserve_same_day_corrections(repo,DAY,stage,patch)
                for wrong in (None,"a"*40):
                    invalid = copy.deepcopy(patch)
                    pin = next(r for r in invalid["changes"] if "prior_static_exclusion_commit" in r)
                    pin["prior_static_exclusion_commit"] = wrong
                    with self.assertRaisesRegex(ValueError,"manual correction"):
                        preserve_same_day_corrections(repo,DAY,stage,invalid)
                wrong_issue = copy.deepcopy(issue)
                wrong_issue["cards"].pop()
                (stage/"issue.json").write_text(json.dumps(wrong_issue))
                with self.assertRaisesRegex(ValueError,"regress"):
                    preserve_same_day_corrections(repo,DAY,stage,patch)
            finally:
                subprocess.run(["git","worktree","remove","--force",str(repo)], cwd=ROOT,check=True)


if __name__ == "__main__":
    unittest.main()
