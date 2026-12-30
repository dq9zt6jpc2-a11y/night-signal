"""Measurement receipts must never turn unlike runs into an efficiency claim."""
import unittest

from night_signal_vision_measurement import comparison


class ComparisonTest(unittest.TestCase):
    def test_matches_only_measured_complete_and_identical_validated_work(self):
        baseline = {"issue_date": "2026-12-04", "packet_sha256": "p", "evidence_sha256": "e",
                    "validated_decisions_sha256": "d", "run_id": "1", "mode": "full",
                    "validated_review": True, "pending_events": 0, "measured": True, "prompt_tokens": 100,
                    "completion_tokens": 20, "calls_started": 4, "review_elapsed_seconds": 10}
        updated = {**baseline, "run_id": "2", "prompt_tokens": 90}
        self.assertEqual(comparison(baseline, updated)["delta"]["prompt_tokens"], -10)
        for field, value in (("measured", False), ("pending_events", 1), ("mode", "continuation"),
                             ("packet_sha256", "other"), ("validated_decisions_sha256", "other"),
                             ("run_id", "1"), ("prompt_tokens", None)):
            with self.subTest(field=field):
                self.assertEqual(comparison(baseline, {**updated, field: value})["status"], "unproven")


class CoverageTest(unittest.TestCase):
    def test_missing_and_repeated(self):
        from night_signal_vision_measurement import coverage_exposure
        from pathlib import Path
        import json, tempfile
        with tempfile.TemporaryDirectory() as work:
            for day in ("2026-12-26", "2026-12-29"):
                path = Path(work) / "state" / day
                path.mkdir(parents=True)
                (path / "eval_report.json").write_text(json.dumps({
                    "issue_date": day, "passed": True,
                    "metrics": {"categories": 1, "unresolved_queries": ["q"]},
                    "source_diagnostics": {"a": {"weak_material_topics": ["t", "t"]}}}))
            r = coverage_exposure(Path(work), day)
            self.assertFalse(r["certifies_coverage"])
            self.assertEqual(r["days"]["2026-12-27"], {"status": "unverified"})
            self.assertEqual(r["days"][day]["status"], "review_required")
            self.assertEqual(r["repeated_weak_topics"][0]["dates"], [day, "2026-12-26"])

    def test_one_bounded_alternative(self):
        from unittest.mock import patch
        import night_signal_core as c
        kind = "specialist_media"
        spec = dict(provider="bing_rss", fallback_provider="google_news_rss",
                    query_id="depth:specialist_media:power:bing", target_source_class=kind,
                    watch_topic_ids=["power"], allowed_hosts=["a.org"], query="site:a.org power")
        retry = c.discovery_fallback_spec(spec)
        def choose(s, day="2026-12-30"):
            return c.diversify_empty_depth(s, retry, {"label": "sample"}, day)
        with patch.object(c, "discovery_publishers_for_topic", return_value=[
                {"url": "https://" + h, "source_class": kind} for h in ("a.org","b.org","c.org")]):
            self.assertIs(choose(spec, "2026-12-29"), retry)
            self.assertIs(choose(dict(spec, target_source_class="official")), retry)
            result = choose(spec)
            self.assertEqual(result["query"], "site:" + result["allowed_hosts"][0] + " power")
            self.assertNotEqual(result["allowed_hosts"], spec["allowed_hosts"])
            self.assertNotEqual(result["query"], choose(spec, "2026-12-31")["query"])
            self.assertIsNone(c.discovery_fallback_spec(result))


if __name__ == "__main__":
    unittest.main()
