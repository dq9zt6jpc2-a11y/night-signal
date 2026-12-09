import copy
import json
from pathlib import Path
import unittest
from night_signal_paired_eval import make_plan, evaluate, MODELS


class PairTest(unittest.TestCase):
    def setUp(self):
        self.fixture = json.loads(Path(__file__).with_name("night-signal-paired-fixtures.json").read_text())
        self.plan = make_plan(self.fixture)
        truth = {x["id"]: x["answer"] for x in self.fixture}
        self.measured = [
            {"id": p["id"], "model": p["model"], "input_sha256": p["input_sha256"],
             "output": copy.deepcopy(truth[p["id"]]), "finish_reason": "stop",
             "attempts": [{"input_tokens": 100, "output_tokens": 20, "elapsed_ms": 500}]}
            for p in self.plan["pairs"]
        ]

    def test_identical_cases_no_answer_leakage_and_rotated_order(self):
        jobs = self.plan["pairs"]
        self.assertEqual(len(jobs), 24)
        for a, b in zip(jobs[::2], jobs[1::2]):
            self.assertEqual(a["input_sha256"], b["input_sha256"])
            self.assertEqual(a["payload"], b["payload"])
        self.assertNotEqual(jobs[0]["model"], jobs[2]["model"])
        self.assertNotIn("answer", json.dumps(self.plan))

    def test_measured_attempts_are_counted_and_never_authorize_promotion(self):
        rec = self.measured[0]
        rec["attempts"].append({"input_tokens": 20, "output_tokens": 10, "elapsed_ms": 750})
        result = evaluate(self.fixture, self.measured)
        model = result["summary"][rec["model"]]
        self.assertEqual(model["attempts"], 13)
        self.assertEqual(model["reported_input_tokens"], 1220)
        self.assertEqual(model["p95_elapsed_ms"], 1250)
        self.assertEqual(result["same_input_pair_count"], 12)
        self.assertTrue(result["quantitative_comparison_available"])
        self.assertFalse(result["promotion_authorized"])

    def test_missing_missing_usage_is_not_free_and_unpaired_is_not_comparable(self):
        self.assertFalse(evaluate(self.fixture, self.measured[1:])["quantitative_comparison_available"])
        rec = self.measured[0]
        rec["attempts"][0]["input_tokens"] = None
        result = evaluate(self.fixture, self.measured)
        self.assertFalse(result["quantitative_comparison_available"])
        self.assertIsNone(result["summary"][rec["model"]]["neurons_per_exact_pass"])

    def test_critical_numbers_citations_and_truncation(self):
        rows = [r for r in self.measured if r["model"] == next(iter(MODELS))]
        next(r for r in rows if r["id"] == "I")["output"]["refs"] = ["I2"]
        next(r for r in rows if r["id"] == "E")["output"]["facts"] = ["40 MW operating"]
        next(r for r in rows if r["id"] == "A")["finish_reason"] = "length"
        self.assertEqual(evaluate(self.fixture, self.measured)["summary"][rows[0]["model"]]["all_exact_criteria_passed"],9)

    def test_input_identity_and_single_record_are_required(self):
        with self.assertRaises(ValueError):
            evaluate(self.fixture, self.measured + [self.measured[0]])
        self.measured[0]["input_sha256"] = "mismatch"
        with self.assertRaises(ValueError):
            evaluate(self.fixture, self.measured)


if __name__ == "__main__":
    unittest.main()
