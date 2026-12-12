from collections import Counter
from copy import deepcopy
import json
import re
import unittest

import night_signal_recovery_revision as revision
import night_signal_v3_ledger as ledger


from test_night_signal_v3_ledger import frozen_file


def relayout(packet):
    p = deepcopy(packet)
    for i, request in enumerate(p["requests"]):
        request["request_id"] = f"repacked-{i}"
        for event in request["payload"]["events"]:
            event["id"] = f"g{int(event['id'][1:])+1000:04}"
            for source in event["evidence"]:
                old = source["id"]
                new = f"e{int(old[1:])+1000:04}"
                source["id"] = new
                source["body"] = re.sub(r"\[" + old + r":(f\d+)\]",
                                        lambda m: "["+new+":"+m[1]+"]", source["body"])
                if "required_fact_ids" in source:
                    source["required_fact_ids"] = [
                        new + v[len(old):] for v in source["required_fact_ids"]]
    return p


class RevisionReuse(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.packet = json.loads(frozen_file("2026-12-12", "editor_packet.json"))
        cls.review = json.loads(frozen_file("2026-12-12", "editor_review.json"))

    def test_historical_relayout_retains_only_supported_positives(self):
        candidate = relayout(self.packet)
        actual = revision.exact_reusable_events(self.packet, self.review, candidate)
        old = Counter(x["decision"] for r in self.review["responses"] for x in r["response"]["events"])
        self.assertEqual(old["pending_validation"], 21)
        self.assertEqual(len(actual), old["publish"])
        self.assertEqual(len(actual), 69)
        for r in candidate["requests"]:
            for event in r["payload"]["events"]:
                ref = (r["request_id"], event["id"])
                if ref not in actual:
                    continue
                sources, facts = ledger.facts_of(event)
                self.assertEqual(actual[ref]["event_id"], event["id"])
                self.assertEqual(ledger.point_errors(actual[ref], sources, facts), [])

    def test_changed_body_remains_live_other_work_preserved(self):
        candidate = relayout(self.packet)
        before = revision.exact_reusable_events(self.packet, self.review, candidate)
        for r in candidate["requests"]:
            event = next((e for e in r["payload"]["events"]
                          if (r["request_id"], e["id"]) in before), None)
            if event:
                event["evidence"][0]["body"] += " Same source now describes implementation."
                ref = (r["request_id"], event["id"])
                break
        else:
            self.fail("fixture missing a positive")
        self.assertEqual(revision.exact_reusable_events(self.packet, self.review, candidate),
                         {k:v for k,v in before.items() if k != ref})

    def test_changed_history_policy_and_ambiguous_events_not_reused(self):
        candidate = relayout(self.packet)
        candidate["policy"]["never_hide_conflicts"] = True
        self.assertEqual(revision.exact_reusable_events(self.packet, self.review, candidate), {})
        candidate = relayout(self.packet)
        before = revision.exact_reusable_events(self.packet, self.review, candidate)
        for r in candidate["requests"]:
            event = next((e for e in r["payload"]["events"]
                          if (r["request_id"], e["id"]) in before), None)
            if event:
                ref = (r["request_id"], event["id"])
                duplicate = deepcopy(event)
                duplicate["id"] = "g4001"
                r["payload"]["events"].append(duplicate)
                self.assertEqual(revision.exact_reusable_events(self.packet, self.review, candidate),
                                 {k:v for k,v in before.items() if k != ref})
                r["payload"]["events"].pop()
                event["previous_updates"].append({"title":"Prior accepted related announcement"})
                self.assertEqual(revision.exact_reusable_events(self.packet, self.review, candidate),
                                 {k:v for k,v in before.items() if k != ref})
                return
        self.fail("fixture missing a positive")


if __name__ == "__main__":
    unittest.main()
