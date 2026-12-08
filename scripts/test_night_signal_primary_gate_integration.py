import contextlib
import io
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

import quality_gate as gate

DATE = "2026-12-08"
SLUG = "qualified-card.html"


class PrimaryGateIntegration(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root = Path(td.name)
        self.site = self.root / "site"
        self.state = self.root / "state"
        self.registry = self.root / "config" / "night-signal-primary-tables"
        shutil.copytree(gate.ROOT / "config" / self.registry.name, self.registry)
        self.detail = self.site / DATE / "details" / SLUG
        self.detail.parent.mkdir(parents=True)
        self.detail.write_text("設備投資は前期比1.8%増")
        self.issue_path = self.state / DATE / "issue.json"
        self.issue_path.parent.mkdir(parents=True)
        self.issue = {"issue_date": DATE, "cards": [{"title": "日本の7〜9月期GDP", "category": "日本経済",
                      "summary": "設備投資は前期比1.8%増", "detail": {"slug": SLUG}}]}
        self.issue_path.write_text(json.dumps(self.issue))
        self.root_card = f'<article class="card"><a href="{DATE}/details/{SLUG}">記事</a></article>'
        self.dated_card = f'<article class="card"><a href="details/{SLUG}">記事</a></article>'
        patcher = patch.multiple(gate, ROOT=self.root, STATE_ROOT=self.state, SITE_ROOT=self.site)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_gate(self):
        gate.validate_required_primary_tables(DATE, self.root_card, self.dated_card)

    def rejects(self, problem):
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr), self.assertRaises(SystemExit):
            self.run_gate()
        self.assertIn(problem, stderr.getvalue())

    def test_correct_state_and_reader_detail_pass(self):
        self.run_gate()

    def test_wrong_state_fails_even_when_reader_detail_is_correct(self):
        self.issue["cards"][0]["summary"] = "設備投資は前期比2.2%増"
        self.issue_path.write_text(json.dumps(self.issue))
        self.rejects("draft 2.2, official 1.8")

    def test_wrong_render_fails_even_when_state_is_correct(self):
        self.detail.write_text("設備投資は前期比2.2%増")
        self.rejects("root: private_non_residential_investment")

    def test_wrong_root_excerpt_fails_even_with_correct_detail(self):
        self.root_card = self.root_card.replace("</article>", "<p>設備投資は前期比2.2%増</p></article>")
        self.rejects("draft 2.2, official 1.8")

    def test_missing_registry_or_capture_cannot_fallback(self):
        (self.registry / f"{DATE}-jp-gdp.txt").unlink()
        self.rejects(f"{DATE}-jp-gdp.txt")
        (self.registry / "required.json").unlink()
        self.rejects("required.json")

    def test_wrong_historical_html_cannot_substitute_for_the_dated_link(self):
        self.dated_card = self.dated_card.replace("details/", "../2026-12-07/details/")
        self.rejects("bound article missing in dated reader page")

    def test_unregistered_issue_preserves_legacy_path(self):
        gate.validate_required_primary_tables("2026-12-07", "", "")


if __name__ == "__main__":
    unittest.main()
