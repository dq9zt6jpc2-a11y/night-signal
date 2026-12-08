from collections import Counter
from datetime import datetime
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import night_signal_late_first_publication as late

TARGET = "2026-12-08"
LATEST = "2026-12-07"  # earlier marker intentionally exercises dated-only staging
NOW = datetime.fromisoformat("2026-12-09T07:00:00+09:00")
REVIEW = "a" * 64
ISSUE = "b" * 64


def fixture_report():
    return {
        "issue_date": TARGET, "artifact_state": "bound",
        "artifact_binding": {"sha256": {"editor_review.json": REVIEW, "issue.json": ISSUE}},
        "pending_editorial_events": 0, "coverage": {"state": "no_internal_gaps_reported"},
    }


class StageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.repo = self.path / "repo"
        self.edition = self.path / "edition"
        self.out = self.path / "staged"
        self.root = f"<title>NIGHT SIGNAL | {LATEST}</title>root".encode()
        self.dated = f"<title>NIGHT SIGNAL | {LATEST}</title>dated".encode()
        self.archive = f'  <ul>\n<li><a href="{LATEST}/index.html">最新号</a></li>\n</ul>\n'.encode()
        for d in ("scripts", "config", "details", f"site/{LATEST}"):
            (self.repo / d).mkdir(parents=True, exist_ok=True)
        (self.repo / late.MARKER).write_text(LATEST + "\n")
        (self.repo / "site/index.html").write_bytes(self.root)
        (self.repo / f"site/{LATEST}/index.html").write_bytes(self.dated)
        (self.repo / "site/archive.html").write_bytes(self.archive)
        self.edition.mkdir()
        for f in (*late.ARTIFACT_NAMES, "plus_review_receipt.json"):
            (self.edition / f).write_text("{}")
        self.calls = Counter()

    def fake_gate(self, work, script, *argv):
        self.calls[script] += 1
        if script == "sync_site.py":
            dated = work / "site" / TARGET
            (dated / "details").mkdir(parents=True)
            (dated / "index.html").write_text(f'<title>NIGHT SIGNAL | {TARGET}</title><body><a href="details/x.html">X</a></body>')
            (dated / "details/x.html").write_bytes(b"<body>one detail</body>")
            (work / "site/index.html").write_bytes(b"do not copy to live root")
        if script == "night_signal_eval.py":
            (work / "state" / TARGET / "eval.json").write_text('{"passed": true}')

    def invoke(self, **overrides):
        kw = {"repo": self.repo, "edition": self.edition, "issue": TARGET, "output": self.out,
              "review_sha": REVIEW, "issue_sha": ISSUE, "reader_root": self.root,
              "reader_target_missing": True, "now": NOW}
        return late.stage(**(kw | overrides))

    def test_dated_only_and_explicitly_not_a_publish_receipt(self):
        with patch.object(late, "report", side_effect=lambda *_: fixture_report()), patch.object(late, "run_gate", self.fake_gate):
            result = self.invoke()
        self.assertEqual({p.name for p in (self.out / "site").iterdir()}, {TARGET, "archive.html"})
        self.assertIn("遅延公開", (self.out / "site" / TARGET / "index.html").read_text())
        self.assertIn(f'{TARGET}/index.html'.encode(), (self.out / "site/archive.html").read_bytes())
        self.assertEqual((self.repo / late.MARKER).read_text(), LATEST + "\n")
        self.assertEqual((self.repo / "site/index.html").read_bytes(), self.root)
        self.assertEqual((self.repo / "site" / LATEST / "index.html").read_bytes(), self.dated)
        self.assertEqual((self.repo / "site/archive.html").read_bytes(), self.archive)
        self.assertEqual([result[k] for k in ("publication_authorized", "reader_verified", "on_time")],
                         [False, False, False])
        self.assertEqual(set(self.calls.values()), {1})
        self.assertEqual(len(self.calls), 6)
        self.assertEqual(json.loads((self.out / "stage-receipt.json").read_text()), result)
        self.assertIn("details/x.html", result["files"])

    def test_readback_uses_full_exact_manifest_and_rejects_stale_item(self):
        with patch.object(late, "report", side_effect=lambda *_: fixture_report()), patch.object(late, "run_gate", self.fake_gate):
            stage = self.invoke()
        site = self.out / "site"
        observed = {"index.html": self.root, f"{LATEST}/index.html": self.dated}
        observed |= {f: (site / f).read_bytes() for f in
                     ["archive.html", f"{TARGET}/index.html", f"{TARGET}/details/x.html"]}
        checked = late.verify_reader(stage, observed.get)
        self.assertEqual(checked["sha256"].keys(), observed.keys())
        self.assertTrue(checked["reader_verified"])
        self.assertFalse(checked["on_time"])
        observed[f"{TARGET}/details/x.html"] = b"cache lag"
        with self.assertRaisesRegex(ValueError, "details/x.html"):
            late.verify_reader(stage, observed.get)
        observed["index.html"] = b"incorrectly promoted old issue"
        with self.assertRaisesRegex(ValueError, "index.html"):
            late.verify_reader(stage, observed.get)

    def test_production_checks_fail_closed_before_render(self):
        cases = (
            (fixture_report() | {"pending_editorial_events": 19}, {}, "zero pending"),
            (fixture_report() | {"pending_editorial_events": False}, {}, "zero pending"),
            (fixture_report() | {"coverage": {"state": "known_gaps"}}, {}, "coverage"),
            (fixture_report() | {"artifact_state": "legacy_unbound"}, {}, "binding"),
            (fixture_report(), {"issue_sha": "c" * 64}, "binding"),
            (fixture_report(), {"reader_root": b"a different live edition"}, "live latest"),
            (fixture_report(), {"reader_target_missing": False}, "missing dated"),
            (fixture_report(), {"now": datetime.fromisoformat("2026-12-09T05:59:59+09:00")}, "outside"),
        )
        for rep, overrides, err in cases:
            with self.subTest(overrides=overrides, err=err), patch.object(late, "report", return_value=rep):
                with self.assertRaisesRegex(ValueError, err):
                    self.invoke(**overrides)
            self.assertFalse(self.out.exists())

    def test_existing_dated_directory_is_not_a_first_publication(self):
        (self.repo / "site" / TARGET).mkdir()
        with patch.object(late, "report", return_value=fixture_report()):
            with self.assertRaisesRegex(ValueError, "existing or current"):
                self.invoke()
        self.assertFalse(self.out.exists())

    def test_concurrent_archive_edit_is_not_overwritten(self):
        def change(work, script, *args):
            self.fake_gate(work, script, *args)
            if script == "night_signal_eval.py":
                (self.repo / "site/archive.html").write_text("concurrent valid edit")
        with patch.object(late, "report", return_value=fixture_report()), patch.object(late, "run_gate", change):
            with self.assertRaisesRegex(ValueError, "baseline changed"):
                self.invoke()
        self.assertFalse(self.out.exists())
        self.assertEqual((self.repo / "site/archive.html").read_text(), "concurrent valid edit")


if __name__ == "__main__":
    unittest.main()
