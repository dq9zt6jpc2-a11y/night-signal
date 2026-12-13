#!/usr/bin/env python3
import json
import tempfile
import unittest
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from night_signal_model_budget import Budget, ResourceDeferred, LOCAL_DAILY, cost, output_limit, prior_usage
import night_signal_independent_editor as e

class ResourceTest(unittest.TestCase):
    def test_concurrent_and_missing_usage(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"model_usage.json"
            b=Budget(p,LOCAL_DAILY-cost(1000,1000))
            def reserve():
                try: return b.reserve("a"*500,"",1000)
                except ResourceDeferred: return None
            with ThreadPoolExecutor(max_workers=4) as pool:
                tickets=list(pool.map(lambda _:reserve(),range(4)))
            self.assertEqual(sum(x is not None for x in tickets),1)
            b.finish(next(x for x in tickets if x is not None))
            j=json.loads(p.read_text())
            self.assertEqual(j["estimated_calls"],1)
            self.assertGreater(j["spent_micro_neurons"],0)
            self.assertEqual(j["inflight_micro_neurons"],0)
    def test_actual_usage_and_timeout(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"model_usage.json"
            ticks=[0]
            b=Budget(p,clock=lambda:ticks[0],seconds=200)
            t=b.reserve("short","data",768)
            self.assertGreater(json.loads(p.read_text())["inflight_micro_neurons"],0)
            b.finish(t,{"prompt_tokens":50,"completion_tokens":10})
            self.assertEqual(b.used,cost(50,10))
            ticks[0]=101
            with self.assertRaises(ResourceDeferred): b.reserve("a","b",768)
    def test_denial_distinguishes_settlement_from_actual_local_shortfall(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"model_usage.json"
            b=Budget(p,LOCAL_DAILY-20_000_000,clock=lambda:0,day_clock=lambda:"2026-12-12")
            ticket=b.reserve("a","b",384)
            with self.assertRaisesRegex(ResourceDeferred,"local free"):
                b.reserve("a","b",384)
            window=json.loads(p.read_text())["admission_denials"]["local_free_resource_reserve"]
            self.assertEqual((window["attempts"],window["fits_without_inflight_attempts"]),(1,1))
            self.assertEqual(window["last"]["required_micro_neurons"],cost(258,384))
            b.finish(ticket,{"prompt_tokens":1,"completion_tokens":1})
            with self.assertRaisesRegex(ResourceDeferred,"local free"):
                b.reserve("a","b",768)
            window=json.loads(p.read_text())["admission_denials"]["local_free_resource_reserve"]
            self.assertEqual((window["attempts"],window["fits_without_inflight_attempts"]),(2,1))
            self.assertEqual(window["last"]["remaining_micro_neurons"],20_000_000-cost(1,1))
            self.assertEqual(window["last"]["inflight_micro_neurons"],0)
            self.assertEqual(window["last"]["seconds_to_deadline"],780)
            self.assertIsInstance(b.reserve("a","b",384),int)

    def test_policy_matches_accounting(self):
        from night_signal_model_budget import FREE_DAILY
        cfg=json.loads((e.ROOT/"config/night_signal_ai.json").read_text())["resource_management"]
        self.assertEqual(cfg["free_daily_neurons"]*1000000,FREE_DAILY)
        self.assertEqual(cfg["local_daily_reserve_neurons"]*1000000,LOCAL_DAILY)
        self.assertTrue(cfg["account_free_plan_required"])
        self.assertIsNone(cfg["candidate_count_cap"])
        self.assertIsNone(cfg["request_count_cap"])
        self.assertIsNone(cfg["whole_issue_input_byte_cap"])
    def test_output_allocation(self):
        self.assertLess(output_limit('Return {"title":...}',"short"), output_limit("normal","[e001:f01] fact"))
        self.assertGreater(output_limit("normal","[e001:f01] fact "*30),output_limit("normal","[e001:f01] fact"))
    def test_over_96_no_candidate_drop(self):
        with tempfile.TemporaryDirectory() as tmp:
            tasks=[(f"r{i//2}",{"id":str(i),"evidence":[]},json.dumps({"payload":{"category":"cat"}})) for i in range(160)]
            seen=[]
            def review(task):
                seen.append(task[1]["id"])
                if int(task[1]["id"])%5==0: raise ResourceDeferred("simulated reserve")
                return {"request_id":task[0],"response":{"events":[{"event_id":task[1]["id"],"decision":"no_material_update","items":[]}]}}
            result=e.review_all_candidates(tasks,review,Path(tmp),allow_pending=True)
            self.assertEqual(len(result),160)
            self.assertEqual(len(set(seen)),160)
            self.assertEqual(sum(x["response"]["events"][0]["decision"]=="pending_validation" for x in result),32)
    def test_batch_isolation_and_coverage(self):
        def task(i,category="cat",prior=False):
            event={"id":str(i),"previous_updates":[{}] if prior else [],"evidence":[{"id":"e001","title":"ordinary","evidence_depth":"body","body":"[e001:f01] evidence "+str(i),"required_fact_ids":["e001:f01"]}]}
            return ("req"+str(i),event,json.dumps({"policy":{"rule":1},"payload":{"category":category,"events":[event]}}))
        tasks=[task(i) for i in range(9)]+[task(9,prior=True)]
        batches=e.plan_batches(tasks,list(range(len(tasks))),True)
        self.assertEqual(sorted(i for b in batches for i in b),list(range(10)))
        self.assertTrue(any(len(b)>1 for b in batches))
        # History belongs to the local event, even in a batch.
        self.assertTrue(any(9 in b for b in batches))
        self.assertTrue(tasks[9][1]["previous_updates"])
        def infer(prompt,payload):
            data=json.loads(payload)
            self.assertEqual(len(data["candidates"]),2)
            self.assertIn("ONLY that candidate",prompt)
            self.assertEqual(data["candidates"][0]["payload"]["events"][0]["id"],"1")
            self.assertEqual(data["candidates"][1]["payload"]["events"][0]["id"],"2")
            return {"results":{"0":{"request_id":"req1","event_id":"1","decision":"no_material_update","items":[]},"1":{"request_id":"req2","event_id":"wrong","decision":"wrong_entity_or_category","items":[]},"2":{"decision":"wrong_entity_or_category","items":[]}}}
        result=e.batch_drafts([tasks[1],tasks[2]],infer,"shared")
        self.assertEqual(list(result),[0])
    def test_resume_batches_only_unresolved_fresh_candidates(self):
        tasks=[]
        for i in range(12):
            event={"id":str(i),"previous_updates":[],"evidence":[{"id":"e001","title":"ordinary","evidence_depth":"body","body":"[e001:f01] evidence","required_fact_ids":["e001:f01"]}]}
            tasks.append(("r"+str(i),event,json.dumps({"policy":{},"payload":{"category":"cat","events":[event]}})))
        batched=[]
        reviewed=[]
        def entry(task):
            return {"request_id":task[0],"response":{"events":[{"event_id":task[1]["id"],"decision":"no_material_update","items":[]}]}}
        def check(task):
            i=int(task[1]["id"])
            if i<4: return entry(task)
            if i==4: raise ResourceDeferred("source_recovery_required")
            return None
        def prefetch(group):
            batched.extend(int(t[1]["id"]) for t in group)
            return {i:{"decision":"no_material_update","items":[]} for i in range(len(group))}
        def review(task,prefetched=None):
            i=int(task[1]["id"])
            reviewed.append(i)
            if i==5: self.assertIsNone(prefetched)
            return entry(task)
        with tempfile.TemporaryDirectory() as tmp:
            rows=e.review_all_candidates(tasks,review,Path(tmp),allow_pending=True,prefetch=prefetch,precheck=check,prefetch_eligible=lambda task:task[1]["id"]!="5")
        self.assertEqual(len(rows),12)
        self.assertEqual(sorted(reviewed),list(range(5,12)))
        self.assertTrue(batched)
        self.assertTrue(set(batched)<=set(range(6,12)))
        self.assertEqual(sum(x["response"]["events"][0]["decision"]=="pending_validation" for x in rows),1)

    def test_full_inventory_and_source_breadth(self):
        c=e.editor.core
        event_date="2026-12-02"
        record={"title":"OpenAI announces deployment conditions","excerpt":" ".join("OpenAI requires a distinct deployment condition number %d for enterprise region %d."%(n,n) for n in range(1,41))}
        # Check the actual extracted inventory rather than assume all
        # sentences survive semantic deduplication.
        from unittest.mock import patch
        facts=["OpenAI deployment region %d has a distinct condition."%n for n in range(40)]
        with patch.object(c,"editor_article_facts",return_value=facts):
            self.assertEqual(len(c.editor_source_fact_inventory("e001",record,event_date)),40)
            self.assertEqual(len(c.editor_source_fact_inventory("e001",record,"2026-12-01")),16)
        rows=[{**record,"title":"OpenAI deployment "+str(n),"url":"https://example.com/"+str(n)} for n in range(5)]
        self.assertEqual(len(e.editor.editor.representative_event_records({},event_date,rows)),5)
        row={"id":"e001","body":" ".join("[e001:f%02d] %s"%(n+1,fact) for n,fact in enumerate(facts)),"required_fact_ids":["e001:f40"]}
        event={"id":"g001","evidence":[row],"previous_updates":[]}
        windows=e.split_fact_windows(event,250)
        ids=[ref for w in windows for ref in __import__("re").findall(r"\[(e\d+:f\d+)\]",w["evidence"][0]["body"])]
        self.assertEqual(ids,["e001:f%02d"%(n+1) for n in range(40)])
        self.assertEqual([ref for w in windows for ref in w["evidence"][0]["required_fact_ids"]],["e001:f40"])
        def infer(prompt,payload):
            obj=json.loads(payload)
            body=obj["payload"]["events"][0]["evidence"][0]["body"]
            return {"ids":__import__("re").findall(r"\[(e\d+:f\d+)\]",body)}
        msg=json.dumps({"policy":{},"payload":{"events":[event]}})
        reduced=json.loads(e.select_large_event(infer,msg,event))
        self.assertEqual(reduced["payload"]["events"][0]["evidence"][0]["body"],row["body"])
        with tempfile.TemporaryDirectory() as tmp:
            cache=Path(tmp)
            e.select_large_event(infer,msg,event,cache=cache)
            def no_infer(*args): raise AssertionError("repeated accepted selection")
            self.assertEqual(e.select_large_event(no_infer,msg,event,cache=cache),e.select_large_event(infer,msg,event))
        raw=("OpenAI official deployment report. "+"Deployment scope and evidence. "*700+" Final material condition applies on 2027-03-01.").encode()
        self.assertNotIn("Final material condition",c.page_text(raw,"text/plain")[1])
        self.assertIn("Final material condition",c.page_text(raw,"text/plain",full=True)[1])
    def test_batched_selection_integrity(self):
        rows = [{"id": x, "body": f"[{x}:f01] First. [{x}:f02] Second.",
                 "required_fact_ids": [x+":f02"]} for x in ("e001","e002","e003","e004","e005")]
        event = {"id":"g001","evidence":rows}
        msg = json.dumps({"policy":{}, "payload":{"events":[event]}})
        calls = []
        def select(_, raw):
            batch = json.loads(raw)["payload"]["events"][0]["evidence"]
            calls.append(len(batch))
            return {"ids":[r["id"]+":f01" for r in batch]}
        with tempfile.TemporaryDirectory() as tmp:
            for _ in range(2):
                result = e.select_large_event(select,msg,event,cache=Path(tmp))
                self.assertEqual(json.loads(result)["payload"]["events"][0],event)
            self.assertEqual(calls,[4,1])
        result = e.select_large_event(lambda *_: {"ids":["e001:f01"]},msg,event)
        self.assertEqual(json.loads(result)["payload"]["events"][0],event)
        large = [dict(r,body=r["body"]+"名"*4000) for r in rows]
        self.assertEqual(len(list(e.selection_batches(json.loads(msg), dict(event,evidence=large),None))),5)

    def test_malformed_selector_preserves_uncertain_facts(self):
        row={"id":"e001","body":"[e001:f01] One. [e001:f02] Two.", "required_fact_ids":["e001:f01"]}
        evt={"id":"g001","evidence":[row],"previous_updates":[]}
        msg=json.dumps({"policy":{},"payload":{"events":[evt]}})
        with tempfile.TemporaryDirectory() as tmp:
            cache=Path(tmp)
            for invalid in ({"ids":["e999:f99"]},{"ids":"invalid"},{}):
                actual=json.loads(e.select_large_event(lambda *_:invalid,msg,evt,cache=cache))
                self.assertEqual(actual["payload"]["events"][0]["evidence"][0]["body"],row["body"])
                self.assertEqual(list(cache.iterdir()),[])

    def test_dec2_verified_policy_compaction(self):
        import subprocess
        packet=json.loads(subprocess.check_output(["git","show","59f60c59dded18559666d566c8a274ca53b5d353:state/2026-12-02/editor_packet.json"],cwd=e.ROOT))
        policy=packet["policy"]
        compact=e.inference_policy(policy)
        self.assertEqual(compact["allowed_topic_value_classes"],policy["allowed_topic_value_classes"])
        self.assertLess(len(json.dumps(compact)),len(json.dumps(policy)))
        changed=dict(policy,review_every_event=False)
        self.assertEqual(e.inference_policy(changed),changed)
        # No event/record/fact or novelty context is removed by compact policy.
        messages=[(req["request_id"],event,json.dumps({"policy":compact,"payload":{**req["payload"],"events":[event]}},ensure_ascii=False))
                  for req in packet["requests"] for event in req["payload"]["events"]]
        groups=e.plan_batches(messages,e.category_rounds(messages),True)
        self.assertEqual(sorted(i for g in groups for i in g),list(range(105)))
        for req,evt,msg in messages:
            self.assertEqual(json.loads(msg)["payload"]["events"],[evt])
    def test_day_rollover(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=["2026-12-01"]
            b=Budget(Path(tmp)/"model_usage.json",day_clock=lambda:d[0])
            d[0]="2026-12-02"
            with self.assertRaises(ResourceDeferred): b.reserve("a","b",768)
    def test_budget_deferral_not_retried(self):
        calls=[]
        def call(extra):
            calls.append(extra)
            raise ResourceDeferred("no resource")
        with self.assertRaises(ResourceDeferred): e.bounded_editor_attempt(call,lambda:True)
        self.assertEqual(len(calls),1)
    def test_prior_unknown_blocks(self):
        def gh(args,text):
            if args[1:3]==["run","list"]: return json.dumps([{"databaseId":1,"status":"completed","updatedAt":"2026-12-01T10:00:00Z"}])
            if args[1:3]==["run","view"]: return json.dumps({"jobs":[{"steps":[{"name":"Generate and validate the independent review","conclusion":"failure"}]}]})
            raise OSError("missing")
        with self.assertRaises(ResourceDeferred): prior_usage("repo","2","2026-12-01","1",gh)
        with self.assertRaises(ResourceDeferred): prior_usage("repo","2","2026-12-01","2",gh)
if __name__=="__main__": unittest.main(verbosity=2)
