import unittest
from night_signal_prior_fact_audit import repeated_prior_facts, token_bank

URL = "https://wire.example/article"
DAY = "2030-02-01"
SOURCE = ("Wire", "Funding update", DAY)


def source_bank(eid, second="The next update is in May.", **kwargs):
    return token_bank({"evidence": [{
        "id": eid, "source": SOURCE[0], "title": SOURCE[1], "date": DAY,
        "evidence_depth": "body", "source_fact_overflow_count": 0, "article_fact_count": 2,
        "body": f"[{eid}:f01] The target decreased to 200. [{eid}:f02] {second}", **kwargs,
    }]}, {SOURCE: {URL}})


def snapshot(day, tokens, title="資金調達目標を縮小", event_id="g001"):
    return day, [(("request", event_id), "business", title, set(tokens))]


class PriorFactAuditTest(unittest.TestCase):
    def test_matches_different_ids_and_wording(self):
        prior = source_bank("e001")
        today = source_bank("e003")
        result = repeated_prior_facts(snapshot("2030-02-03", [today["e003:f01"]]),
                                      snapshot("2030-02-02", [prior["e001:f01"]], "目標を引き下げ"))
        self.assertEqual(1, len(result))
        self.assertEqual("verify_no_material_update", result[0]["status"])

    def test_does_not_flag_updated_revision_or_additional_fact(self):
        p = source_bank("e001")
        revised = source_bank("e001", second="The next update is in June.")
        old = snapshot("2030-02-02", [p["e001:f01"]])
        self.assertEqual([], repeated_prior_facts(snapshot("2030-02-03", [revised["e001:f01"]]), old))
        self.assertEqual([], repeated_prior_facts(snapshot("2030-02-03", p.values()), old))

    def test_prior_multi_source_card_and_subset_of_unchanged_facts(self):
        prior = source_bank("e001")
        today = source_bank("e003")
        other = ("https://other.example/announcement", DAY, "other-revision", "other-fact")
        historical = snapshot("2030-02-02", [*prior.values(), other])
        result = repeated_prior_facts(snapshot("2030-02-03", [today["e003:f01"]]), historical)
        self.assertEqual(1, len(result))
        self.assertEqual(1, result[0]["source_facts_reused"])
        # A new source, new fact, or changed revision is not a replay.
        self.assertEqual([], repeated_prior_facts(snapshot("2030-02-03", [today["e003:f01"], other]), historical))
        self.assertEqual([], repeated_prior_facts(snapshot("2030-02-03", [source_bank("e004", second="New outcome.")["e004:f01"]]), historical))
        self.assertEqual([], repeated_prior_facts(snapshot("2030-02-03", today.values()), snapshot("2030-02-02", [prior["e001:f01"], other])))

    def test_headline_and_partial_evidence_are_ineligible(self):
        self.assertEqual({}, source_bank("e001", evidence_depth="headline"))
        self.assertEqual({}, source_bank("e001", source_fact_overflow_count=1))
        self.assertEqual({}, source_bank("e001", article_fact_count=3))

    def test_ambiguous_prior_does_not_match(self):
        bank = source_bank("e001")
        old = snapshot("2030-02-02", [bank["e001:f01"]])
        old[1].append((("second", "g002"), *old[1][0][1:]))
        self.assertEqual([], repeated_prior_facts(snapshot("2030-02-03", [bank["e001:f01"]]), old))


if __name__ == "__main__":
    unittest.main()
