"""Fail closed for ambiguous, altered, or mislabelled late-source previews."""
import copy
from pathlib import Path
import tempfile
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from night_signal_late_draft import preview, source_record, verify_conasami_daily_rates, digest


class LateDraftTest(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 8, 23, tzinfo=ZoneInfo("Asia/Tokyo"))
        self.record = {"excerpt": (
            "Así el salario mínimo general pasa de 315.04 a 348.12 pesos diarios "
            "en la ZSMG y en la ZLFN de 440.87 a 462.91 pesos diarios."
        )}
        self.right = ("一般最低賃金は1日315.04ペソから348.12ペソに、"
                      "北部国境地域は5%増となり440.87ペソから462.91ペソになる。")
        self.card = {"detail": {"summary_basis": {"confirmed_facts": [self.right]}}}

    def test_typed_same_numbers_cannot_be_swapped_between_regions(self):
        verify_conasami_daily_rates(self.record, self.card)
        for text in (
            self.right.replace("348.12", "462.91", 1).replace("462.91ペソになる", "348.12ペソになる"),
            self.right.replace("1日", "月額"),
            self.right.replace("315.04", "399.04"),
            self.right.replace("北部国境地域", "一般地域"),
        ):
            bad = copy.deepcopy(self.card)
            bad["detail"]["summary_basis"]["confirmed_facts"] = [text]
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, "named source region"):
                verify_conasami_daily_rates(self.record, bad)

    def test_unregistered_or_altered_source_fails_before_parsing(self):
        raw = b"placeholder"
        spec = {
            "source_profile": "conasami_press",
            "source_url": "https://www.gob.mx/conasami/prensa/test",
            "source_sha256": digest(raw),
        }
        for url in (
            "https://www.gob.mx.evil.com/conasami/prensa/test",
            "https://www.gob.mx/conasami/prensa/test?next=https://example.org",
            "https://www.gob.mx/another-agency/prensa/test",
        ):
            with self.subTest(url=url), self.assertRaisesRegex(ValueError, "unregistered"):
                source_record({**spec, "source_url": url}, raw, "北米経済", self.now)
        with self.assertRaisesRegex(ValueError, "truncated or changed"):
            source_record(spec, raw * 1000, "北米経済", self.now)

    def test_no_overwrite_or_output_inside_original(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d) / "base"
            base.mkdir()
            original = base / "evidence.json"
            original.write_text("original")
            for output in (base, base / "preview", base.parent):
                with self.subTest(output=output), self.assertRaisesRegex(ValueError, "new directory"):
                    preview(base, None, None, None, output)
            self.assertEqual(original.read_text(), "original")


if __name__ == "__main__":
    unittest.main()
