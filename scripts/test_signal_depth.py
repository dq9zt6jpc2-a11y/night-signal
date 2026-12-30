import unittest
from unittest.mock import patch
import night_signal_core as c


class Depth(unittest.TestCase):
    def test_teaser_and_supplement(self):
        thin = dict(title="Example company launches a new product", watch_topic_ids=["release"])
        full = dict(thin, expanded=True)
        def inventory(ref, record, date):
            return [{"text":"one fact"}] * (2 if record.get("expanded") else 1)
        with patch.object(c, "editor_source_fact_inventory", inventory):
            self.assertEqual(c.shallow_topic_leads([thin],"2026-12-30"),{"release":thin["title"]})
            self.assertFalse(c.shallow_topic_leads([thin,full],"2026-12-30"))
            self.assertFalse(c.shallow_topic_leads([full,thin],"2026-12-30"))
            self.assertFalse(c.shallow_topic_leads([thin],"2026-12-29"))

    def test_wrong_story(self):
        self.assertEqual(c.unsupported_named_codes("XXXXのデータを追加",["Account sign-in"]),{"XXXX"})
        self.assertFalse(c.unsupported_named_codes("XXXXのデータを追加",["XXXX release"]))
