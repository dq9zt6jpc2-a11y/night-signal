import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import night_signal_late_install as late
with patch.object(sys, "argv", ["sync_site.py", "2026-12-12"]):
    import sync_site

TARGET = "2026-12-08"
LATEST = "2026-12-12"


class InstallerTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.repo = Path(work.name) / "repo"
        self.staged = Path(work.name) / "stage"
        self.site = self.repo / "site"
        self.f = self.staged / "site" / TARGET
        (self.site / LATEST).mkdir(parents=True)
        (self.f / "details").mkdir(parents=True)
        self.root = b"latest root"
        self.latest = b"latest detail index"
        (self.repo / late.MARKER).write_text(LATEST+"\n")
        (self.site / "index.html").write_bytes(self.root)
        (self.site / LATEST / "index.html").write_bytes(self.latest)
        (self.site / "archive.html").write_bytes(b"old archive")
        (self.staged / "site/archive.html").write_bytes(b"dated link archived")
        (self.f / "index.html").write_bytes(b"dated index")
        (self.f / "details/event.html").write_bytes(b"event")
        self.rec = {"schema": late.SCHEMA, "issue_date": TARGET, "latest_date": LATEST,
                    "reader_root_sha256": late.digest(self.root),
                    "local_latest_sha256": late.digest(self.latest),
                    "original_archive_sha256": late.digest(b"old archive"),
                    "archive_sha256": late.digest(b"dated link archived"),
                    "files": late.tree_files(self.f), "reader_verified": False,
                    "publication_authorized": False, "on_time": False}
        (self.staged/"stage-receipt.json").write_text(json.dumps(self.rec))

    def test_install_and_future_rotation_do_not_touch_latest(self):
        out = late.install(self.repo, self.staged, TARGET)
        self.assertEqual(out, self.rec)
        self.assertEqual((self.site / "index.html").read_bytes(), self.root)
        self.assertEqual((self.site / LATEST / "index.html").read_bytes(), self.latest)
        self.assertEqual((self.repo / late.MARKER).read_text(), LATEST+"\n")
        for d in ["2026-12-06","2026-12-07","2026-12-09","2026-12-10","2026-12-11"]:
            (self.site / d).mkdir()
            (self.site / d / "index.html").write_text(d)
        with patch.object(sync_site, "ROOT", self.repo), patch.object(sync_site, "SITE_ROOT", self.site):
            sync_site.prune_old_issues()
            sync_site.write_archive_index()
        self.assertTrue((self.site / TARGET / "details/event.html").exists())
        self.assertTrue((self.site / "2026-12-09/index.html").exists())
        self.assertFalse((self.site / "2026-12-07").exists())
        self.assertIn("遅延公開", (self.site / "archive.html").read_text())
        self.assertFalse(json.loads((self.repo / late.LEDGER / f"{TARGET}.json").read_text())["reader_verified"])

    def test_skip_existing_date_and_reject_stale_or_tampered(self):
        for rel, new in (("repo/site/archive.html", b"concurrent archive"),
                         ("repo/site/index.html", b"new live root"),
                         (f"stage/site/{TARGET}/details/event.html", b"changed evidence")):
            p = self.repo.parent / rel
            old = p.read_bytes()
            p.write_bytes(new)
            try:
                with self.assertRaises(ValueError):
                    late.install(self.repo, self.staged, TARGET)
                self.assertFalse((self.site / TARGET).exists())
            finally:
                p.write_bytes(old)
        late.install(self.repo, self.staged, TARGET)
        with self.assertRaises(ValueError):
            late.install(self.repo, self.staged, TARGET)

    def test_tampered_permanent_edition_is_neither_rewritten_nor_pruned(self):
        late.install(self.repo, self.staged, TARGET)
        page = self.site / TARGET / "index.html"
        page.write_bytes(b"unexpected change")
        with patch.object(sync_site, "ROOT", self.repo), patch.object(sync_site, "SITE_ROOT", self.site):
            with self.assertRaisesRegex(ValueError, "do not match ledger"):
                sync_site.prune_old_issues()
        self.assertEqual(page.read_bytes(), b"unexpected change")

    def test_workflow_is_manual_opt_in_and_same_tree(self):
        path = Path(__file__).resolve().parents[1] / ".github/workflows/late-first-delivery.yml"
        s = path.read_text()
        for term in ("workflow_dispatch:", "confirm_publish:", "default: false",
                     "group: night-signal-release-writes", "if: inputs.confirm_publish",
                     "expected_site_tree=$LATE_SITE_TREE", "--verify-staged", "late-first-reader-proof",
                     "git diff --cached --exit-code -- .night-signal-issue-date site/index.html"):
            self.assertIn(term, s)
        self.assertNotIn("schedule:", s)
        self.assertEqual(s.count("gh workflow run pages.yml"), 1)
        self.assertNotIn("git push --force", s)


if __name__ == "__main__":
    unittest.main()
