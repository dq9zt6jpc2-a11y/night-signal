from unittest import TestCase
from unittest.mock import patch
import night_signal_core as core


class CoverageRecovery(TestCase):
    def test_recovery(self):
        cat = dict(label="Example", identity_terms=["Example"],
                   watch_topics=[dict(id="growth",terms=["capacity"])])
        checks = [dict(material_urls=["u"],watch_topic_ids=["growth"])] * 3
        rows = [dict(url="u",title="Form 4 Other Inc: EXAMPLE CORP. (10% owner)")]
        with patch.object(core,"configured_official_depth_sources",return_value={
                "Example":{"growth":[{"url":"https://example.org/news"}]}}):
            def plan(day="2026-12-15", extra=()):
                return core.coverage_tail_specs(cat,day,rows,checks+list(extra))
            self.assertFalse(plan("2026-12-14"))
            result=plan()
            self.assertEqual(len(result),1)
            self.assertEqual(result[0]["allowed_hosts"],["sec.gov"])
            self.assertIn('"Other Inc"',result[0]["query"])
            self.assertFalse(plan(extra=result))
            rows[0]["title"]="Example Store"
            self.assertIn("capacity",plan()[0]["query"])
            self.assertEqual(plan()[0]["allowed_hosts"],["example.org"])
            with patch.object(core,"body_resolution_index",return_value={"u":rows[0]}):
                self.assertFalse(plan())
            self.assertEqual(checks[0]["material_urls"],["u"])
