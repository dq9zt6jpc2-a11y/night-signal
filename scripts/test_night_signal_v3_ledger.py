import contextlib
import io
import json
import subprocess
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from night_signal_v3_ledger import main, scan, point_errors, facts_of, body_manifest
from night_signal_candidate_inventory import inventory
from night_signal_edition_chain import report as edition_report


REPO = Path(__file__).resolve().parents[1]
FROZEN = "41a9986fc5077719c05fca454e1f00ad1f02ffe3"


def frozen_file(day, filename):
    return subprocess.check_output(
        ["git", "show", f"{FROZEN}:state/{day}/{filename}"], cwd=REPO)



class V3Ledger(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        for day in range(9, 13):
            name = f"2026-12-{day:02}"
            folder = cls.root / name
            folder.mkdir()
            for filename in ("evidence.json", "editor_packet.json", "editor_review.json", "issue.json"):
                (folder / filename).write_bytes(frozen_file(name, filename))

    def test_actual_frozen_editions(self):
        for day, candidates, pending in [(9, 144, 64), (10, 134, 95), (11, 147, 73), (12, 113, 21)]:
            with self.subTest(day=day):
                result = scan(self.root / f"2026-12-{day:02}")
                self.assertEqual(len(result["candidates"]), candidates)
                self.assertEqual(len(result["review_resume_refs"]), pending)
                self.assertEqual(result["render_input"]["pending"], pending)
                self.assertEqual(len(result["exact_work_groups"]), 0)
                self.assertEqual(result["openai_token_usage"]["status"], "unmeasured")
                self.assertEqual(result["independent_coverage"]["status"], "unmeasured")
                self.assertEqual(result["reader_delivery"]["status"], "unverified")
                self.assertFalse(result["complete"])

    def test_real_collection_and_reader_preparation_share_exact_candidate_set(self):
        label = "2026-12-12"
        folder = self.root / label
        (folder / "plus_review_receipt.json").write_bytes(frozen_file(label, "plus_review_receipt.json"))
        collect = scan(folder, include_editor=False)
        release = edition_report(folder, label)
        self.assertEqual(release["artifact_state"], "bound")
        self.assertEqual(release["candidate_inventory"], collect["candidate_inventory"])
        self.assertEqual(release["candidate_inventory"]["candidates"], 113)
        self.assertEqual(release["artifact_binding"]["sha256"]["editor_packet.json"],
                         collect["bind"]["packet_sha256"])
        self.assertEqual(release["pending_editorial_events"], 21)
        self.assertEqual(release["reader_state"], "not_verified")

    def test_candidate_identity_rejects_duplicates_and_detects_same_count_substitution(self):
        packet = {"requests": [{"category": "A", "request_id": "r",
                               "payload": {"events": [{"id": "x"}, {"id": "y"}]}}]}
        baseline = inventory(packet)
        events = packet["requests"][0]["payload"]["events"]
        events.reverse()
        self.assertEqual(inventory(packet), baseline)
        events[0]["id"] = "z"
        self.assertEqual(inventory(packet)["candidates"], baseline["candidates"])
        self.assertNotEqual(inventory(packet)["sha256"], baseline["sha256"])
        events[0]["id"] = "x"
        with self.assertRaisesRegex(ValueError, "duplicate"):
            inventory(packet)

    def test_scheduled_compact_receipt_omits_item_level_data(self):
        out = io.StringIO()
        with patch("sys.argv", ["v3", str(self.root / "2026-12-12"), "--collection-only", "--compact"]):
            with contextlib.redirect_stdout(out):
                main()
        result = json.loads(out.getvalue())
        self.assertNotIn("source_versions", result)
        self.assertNotIn("candidates", result)
        self.assertEqual(result["candidates_count"], 113)
        self.assertEqual(result["candidate_inventory"]["candidates"], 113)
        self.assertFalse(result["complete"])

    def test_independent_official_release_missing_despite_observed_news_index(self):
        releases = {"issue_date": "2026-12-12", "releases": [
            {"category":"OpenAI", "url":"https://openai.com/index/introducing-gpt-6-3-astra/"}
        ]}
        result = scan(self.root / "2026-12-12", include_editor=False, expectations=releases)
        diagnostics = result["coverage"]["OpenAI"]["registered_source_checks"]
        self.assertGreater(diagnostics["observed_live"], 0)
        audit = result["independent_coverage"]
        self.assertEqual(audit["status"], "cross_checked_not_exhaustive")
        self.assertEqual(audit["releases"][0]["acquisition"], "url_absent_from_category")
        self.assertFalse(result["complete"])

    def test_cli_pre_edit_keeps_every_candidate(self):
        out = io.StringIO()
        with patch("sys.argv", ["v3", str(self.root / "2026-12-12"), "--collection-only"]):
            with contextlib.redirect_stdout(out):
                main()
        result = json.loads(out.getvalue())
        self.assertIsNone(result["bind"]["review_sha256"])
        self.assertEqual(len(result["review_resume_refs"]), 113)
        self.assertEqual(result["quality"]["semantic_entailment"], "unverified")

    def test_mutating_sealed_input_is_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "2026-12-12"
            path.mkdir()
            for filename in ("evidence.json", "editor_packet.json"):
                raw = (self.root / path.name / filename).read_bytes()
                (path / filename).write_bytes(raw + (b"\n" if filename == "evidence.json" else b""))
            with self.assertRaisesRegex(ValueError, "does not bind"):
                scan(path)

    def test_unbound_fact_cannot_become_a_published_fact(self):
        src, facts = facts_of({"evidence": [
            {"id":"e001","body":"[e001:f01] Regulator announced a proposal."},
            {"id":"e002","body":"[e002:f01] Issuer published earnings."},
        ]})
        item = {"information_complete": True, "summary_points": [
            {"text":"The issuer published earnings.", "source_fact_ids":["e002:f01"], "evidence_ids":["e001"]}
        ]}
        self.assertEqual(point_errors({"decision":"publish","items":[item]}, src, facts),
                         ["unbound_fact_reference"])
        item["summary_points"][0]["evidence_ids"] = ["e002"]
        self.assertEqual(point_errors({"decision":"publish","items":[item]}, src, facts), [])

    def test_keep_changed_url_version_and_category_lineage(self):
        rec = {"url":"https://example.com/release","excerpt":"announced","observed":True}
        evidence = {"categories":{"A":{"records":[rec, {**rec,"excerpt":"implemented"}]},
                                  "B":{"records":[rec]}}}
        versions, _ = body_manifest(evidence)
        self.assertEqual(len(versions), 2)
        self.assertIn(["A", "B"], [version["categories"] for version in versions])
        self.assertIn(["A"], [version["categories"] for version in versions])


if __name__ == "__main__":
    unittest.main()
