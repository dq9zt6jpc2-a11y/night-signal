import copy
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from run_cloudflare_pairs import DAILY_SAFE, TRIAL_MAX, authorize, bound, run

DAY = "2026-12-09"
ENV = {"NIGHT_SIGNAL_WORKERS_AI_FREE_VERIFIED":"true",
       "NIGHT_SIGNAL_EVAL_EXCLUSIVE_WINDOW":"true", "CLOUDFLARE_ACCOUNT_ID":"a"*32,
       "NIGHT_SIGNAL_WORKERS_AI_TOKEN":"fixture-only"}
PRIOR = {"utc_day":DAY,"prior_micro_neurons":0}


class MockOpener:
    def __init__(self, has_usage=True):
        self.payloads = []
        self.has_usage = has_usage
    def open(self, request, timeout):
        self.payloads.append(json.loads(request.data))
        usage = {"prompt_tokens":100,"completion_tokens":20} if self.has_usage else {}
        return io.BytesIO(json.dumps({"choices":[{"message":{"content":"{}"},"finish_reason":"stop"}],
                                     "usage":usage}).encode())


class RunnerTest(unittest.TestCase):
    def setUp(self):
        self.fixture = json.loads(Path(__file__).with_name("night-signal-paired-fixtures.json").read_text())
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = Path(self.tmp.name) / "ledger.jsonl"

    def test_paid_unknown_and_no_exclusive_window_are_denied(self):
        for k in ("NIGHT_SIGNAL_WORKERS_AI_FREE_VERIFIED","NIGHT_SIGNAL_EVAL_EXCLUSIVE_WINDOW","NIGHT_SIGNAL_WORKERS_AI_TOKEN"):
            env = dict(ENV)
            env.pop(k)
            opener = MockOpener()
            with self.assertRaises(ValueError):
                run(self.fixture, PRIOR, env, self.out, opener=opener, day_clock=lambda:DAY)
            self.assertEqual(opener.payloads, [])
            self.assertFalse(self.out.exists())

    def test_stale_or_exhausted_budget_and_changed_payload_are_denied(self):
        for prior in (dict(PRIOR, utc_day="2026-12-08"),dict(PRIOR,prior_micro_neurons=DAILY_SAFE-TRIAL_MAX+1)):
            with self.assertRaises(ValueError):
                authorize(self.fixture, prior, ENV, DAY)
        foreign = copy.deepcopy(self.fixture)
        foreign[0]["text"] += "unauthorized fixture"
        with self.assertRaises(ValueError):
            authorize(foreign, PRIOR, ENV, DAY)

    def test_full_pair_cost_fits_and_payloads_are_identical(self):
        plan, _, _ = authorize(self.fixture, PRIOR, ENV, DAY)
        self.assertLess(sum(map(bound, plan["pairs"])),TRIAL_MAX)
        opener = MockOpener()
        run(self.fixture, PRIOR, ENV, self.out, opener=opener, day_clock=lambda:DAY)
        self.assertEqual(len(opener.payloads),24)
        for a,b in zip(opener.payloads[::2],opener.payloads[1::2]):
            self.assertNotEqual(a.pop("model"),b.pop("model"))
            self.assertEqual(a,b)
        self.assertEqual(len(self.out.read_text().splitlines()),48)
        self.assertNotIn("fixture-only",self.out.read_text())

    def test_usage_missing_stops_and_no_overwrite(self):
        opener = MockOpener(False)
        run(self.fixture, PRIOR, ENV, self.out, opener=opener, day_clock=lambda:DAY)
        self.assertEqual(len(opener.payloads), 1)
        row = json.loads(self.out.read_text().splitlines()[1])
        self.assertIsNone(row["record"]["attempts"][0]["input_tokens"])
        self.assertGreater(row["reserved_or_measured_micro_neurons"],0)
        with self.assertRaises(FileExistsError):
            run(self.fixture, PRIOR, ENV, self.out, opener=opener, day_clock=lambda:DAY)


if __name__ == "__main__":
    unittest.main()
