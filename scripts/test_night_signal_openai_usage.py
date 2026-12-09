import copy
import unittest
from night_signal_vision_measurement import openai_usage, openai_usage_comparison

class OpenAIUsageTest(unittest.TestCase):
    def setUp(self):
        self.identity=dict(issue_date="2026-12-09",packet_sha256="a"*64,evidence_sha256="b"*64,
                           validated_decisions_sha256="c"*64,run_id="old")
        self.m=dict(self.identity,closed_scopes={"gpt":["1","retry1"],"work":[],"codex":["3"]})
        self.ops=[dict(provider="openai",measured=True,surface=s,operation_id=i,prompt_tokens=100,
                       completion_tokens=30,cached_prompt_tokens=40)
                  for s,i in (("gpt","1"),("gpt","retry1"),("codex","3"))]
        self.e=dict(self.identity,operations=self.ops)

    def test_retries_count_and_cache_is_not_added_again(self):
        self.assertEqual(openai_usage(self.m,self.e),dict(status="measured",prompt_tokens=300,
            completion_tokens=90,cached_prompt_tokens=120,gross_tokens=390,operations=3))

    def test_missing_retry_or_export_is_unknown(self):
        self.assertIsNone(openai_usage(self.m,None)["prompt_tokens"])
        self.assertEqual(openai_usage(self.m,dict(self.e,operations=self.ops[:-2]))["status"],"unmeasured")

    def test_wrong_provider_duplicate_estimated_and_unclosed_scope_are_unknown(self):
        for alter in ({"provider":"cloudflare"},{"measured":False},{"prompt_tokens":False},{"cached_prompt_tokens":101}):
            r=copy.deepcopy(self.e);r["operations"][0].update(alter)
            self.assertEqual(openai_usage(self.m,r)["status"],"unmeasured")
        self.assertEqual(openai_usage(self.m,dict(self.e,operations=self.ops+self.ops[:1]))["status"],"unmeasured")
        m=copy.deepcopy(self.m);del m["closed_scopes"]["work"]
        self.assertEqual(openai_usage(m,self.e)["status"],"unmeasured")

    def test_comparison_requires_equal_decisions_and_distinct_exported_runs(self):
        altered=copy.deepcopy(self.ops);altered[0]["completion_tokens"]=20
        n=dict(self.m,run_id="new")
        e=dict(self.e,run_id="new",operations=altered)
        self.assertEqual(openai_usage_comparison(self.m,self.e,n,e)["delta_gross_tokens"],-10)
        self.assertEqual(openai_usage_comparison(self.m,self.e,self.m,self.e)["status"],"unproven")
        self.assertEqual(openai_usage_comparison(self.m,self.e,n|{"validated_decisions_sha256":"d"*64},e)["status"],"unproven")

if __name__=="__main__":
    unittest.main()
