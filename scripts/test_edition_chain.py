"""Check frozen live inputs, stage evidence mutations, and the minimum reader projection."""

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import coverage_audit
import night_signal_edition_chain as chain
import night_signal_state as state

DATE = "2026-12-04"
BASE = "d531eeb8b17300da7ed3d74582dbd0c7b0920fef"
AFTER_STATIC_CORRECTION = "7f1719704ae3c794484cd04d9a2a471f1b3e803f"
ROOT = state.ROOT


class EditionChain(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.fixture = Path(cls.temp.name) / "base"
        cls.fixture.mkdir()
        for name in (*chain.ARTIFACT_NAMES, "plus_review_receipt.json"):
            (cls.fixture / name).write_bytes(subprocess.check_output(
                ["git", "show", f"{BASE}:state/{DATE}/{name}"], cwd=ROOT))

    def mutable(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        dest = Path(temp.name) / "edition"
        shutil.copytree(self.fixture, dest)
        return dest

    def test_frozen_provisional_and_bad_cross_revision_reuse(self):
        p = self.mutable()
        output = chain.report(p, DATE)
        self.assertEqual(output["artifact_state"], "legacy_unbound")
        self.assertEqual(output["pending_editorial_events"], 52)
        self.assertEqual(output["coverage"]["state"], "known_gaps")
        self.assertEqual(output["reader_state"], "not_verified")
        self.assertIsNone(output["vision_complete"])
        path = p / "plus_review_receipt.json"
        receipt = json.loads(path.read_bytes())
        receipt["artifact_binding"] = chain.binding(DATE, evidence=p/"evidence.json",
                                                   packet=p/"editor_packet.json",
                                                   review=p/"editor_review.json", issue=p/"issue.json")
        path.write_text(json.dumps(receipt))
        output = chain.report(p, DATE, verified_files={
            "index.html": "a"*64, f"{DATE}/index.html": "b"*64})
        self.assertEqual((output["artifact_state"], output["editorial_state"], output["reader_state"]),
                         ("bound", "pending", "verified"))
        review = p / "editor_review.json"
        original = review.read_bytes()
        review.write_bytes(original+b"\n")  # identical ids, different artifact bytes
        output = chain.report(p, DATE)
        self.assertEqual(output["artifact_reasons"], ["artifact_binding_mismatch"])
        self.assertIsNone(output["pending_editorial_events"])
        review.write_bytes(original)
        proof = p / "evidence.json"
        proof.write_bytes(proof.read_bytes()+b"\n")
        self.assertEqual(chain.report(p, DATE)["artifact_reasons"], ["evidence_hash_mismatch"])

    def test_real_static_correction_breaks_old_receipt_not_reader_fact(self):
        p = self.mutable()
        for name in ("issue.json", "editor_review.json", "plus_review_receipt.json"):
            (p/name).write_bytes(subprocess.check_output(
                ["git", "show", f"{AFTER_STATIC_CORRECTION}:state/{DATE}/{name}"], cwd=ROOT))
        self.assertEqual(len(json.loads((p/"issue.json").read_bytes())["cards"]), 83)
        self.assertEqual(json.loads((p/"plus_review_receipt.json").read_bytes())["published_cards"], 84)
        report = chain.report(p, DATE, verified_files={
            "index.html": "a"*64, f"{DATE}/index.html": "b"*64})
        self.assertEqual(report["artifact_reasons"], ["candidate_ledger_mismatch"])
        self.assertEqual(report["reader_state"], "verified")
        self.assertIsNone(report["pending_editorial_events"])

    def test_audit_cannot_hash_or_report_different_bytes_from_those_it_parsed(self):
        p = self.mutable()
        evidence_file = p / "evidence.json"
        original = evidence_file.read_bytes()
        actual_read = Path.read_bytes
        calls = []

        def replace_after_read(path):
            data = actual_read(path)
            if path == evidence_file:
                calls.append(path)
                path.write_bytes(data + b"\n")
            return data

        with patch.object(Path, "read_bytes", replace_after_read):
            output = chain.report(p, DATE)
        self.assertEqual(calls, [evidence_file])
        import hashlib
        self.assertEqual(output["artifact_binding"]["sha256"]["evidence.json"],
                         hashlib.sha256(original).hexdigest())
        self.assertEqual(chain.report(p, DATE)["artifact_reasons"], ["evidence_hash_mismatch"])

    def test_duplicate_json_members_are_invalid_not_a_last_value_wins_success(self):
        p = self.mutable()
        review = p / "editor_review.json"
        review.write_bytes(b'{"issue_date":"wrong",' + review.read_bytes().lstrip()[1:])
        self.assertEqual(chain.report(p, DATE)["artifact_reasons"], ["malformed_artifact"])

    def test_missing_coverage_is_never_empty_success(self):
        receipt = json.loads((self.fixture/"plus_review_receipt.json").read_bytes())
        proof = json.loads((self.fixture/"evidence.json").read_bytes())
        self.assertEqual(chain._coverage(receipt, proof)["state"], "known_gaps")
        receipt["category_audit"].pop()
        self.assertEqual(chain._coverage(receipt, proof)["state"], "unknown")
        self.assertEqual(chain.report(Path("/nonexistent/no-fixture-here"), DATE)["artifact_state"], "missing")

    def test_reader_projection_allows_grouping_but_never_dropped_details(self):
        issue = json.loads((self.fixture/"issue.json").read_bytes())
        issue["cards"] = issue["cards"][:2]
        originals = state.normalized_cards(issue)
        lead, sibling = originals
        synth_lead = {**lead, "_reader_related": [sibling["slug"]]}
        with patch.object(state, "current_display_cards", return_value=[synth_lead]):
            root = state.render_issue_html(issue, [lead], root=True)
            anchor = f'href="{DATE}/details/{lead["slug"]}">詳細へ</a>'
            root = root.replace(anchor, f'{anchor}<a href="{DATE}/details/{sibling["slug"]}">Related</a>')
            dated = root.replace(f'href="{DATE}/details/', 'href="details/')
            coverage_audit.validate_reader_projection(issue, root, dated)
            wrong_link = root.replace(f'{DATE}/details/{sibling["slug"]}', f'2026-12-03/details/{sibling["slug"]}')
            with self.assertRaises(SystemExit):
                coverage_audit.validate_reader_projection(issue, wrong_link, dated)
            wrong_title = dated.replace(lead["title"], "誤った見出し")
            with self.assertRaises(SystemExit):
                coverage_audit.validate_reader_projection(issue, root, wrong_title)


if __name__ == "__main__":
    unittest.main()
