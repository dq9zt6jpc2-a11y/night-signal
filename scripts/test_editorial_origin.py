import unittest
import night_signal_core as core

DAY = "2026-12-31"

class Origin(unittest.TestCase):
    def test_channel_overrides_owner(self):
        for url in ("https://community.example.org/t/1", "https://example.org/forums/23",
                    "https://discuss.example.net/t/3", "https://forum.example.jp/topic"):
            r = dict(source_class="official", publisher_url=url)
            self.assertEqual(core.editorial_origin(r, DAY)["source_class"], "community_report")
            self.assertEqual(core.editorial_origin(r, "2026-12-30")["source_class"], "official")

    def test_title_and_mixed_sources(self):
        r = dict(label="Example Developer Community", source_class="official")
        news = dict(url="https://example.org/news/community-growth", source_class="official")
        self.assertFalse(core.field_report(news, DAY))
        title = core.attributed_title("変更", [r], DAY)
        self.assertEqual(title, "【投稿情報】変更")
        self.assertEqual(core.attributed_title(title, [r], DAY), title)
        self.assertEqual(core.attributed_title("変更", [news,r], DAY), "変更")

    def test_two_forums_are_not_official_confirmation(self):
        records = {k: dict(url=f"https://forum.{k}.org/t/1", source_class="official")
                   for k in ("a","b")}
        _, reasons = core.normalize_analysis_block({"evidence_ids": list(records)}, records, issue_date=DAY)
        self.assertIn("analysis_requires_trusted_source", reasons)
