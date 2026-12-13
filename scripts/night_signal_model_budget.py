#!/usr/bin/env python3
"""Conservative, thread-safe Workers AI accounting. Provider Free plan is the hard billing boundary."""
import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timezone, timedelta
from pathlib import Path
from threading import Lock
from time import monotonic

# Micro-neurons per token; GLM-4.7-Flash, official Workers AI pricing (2026-11-18).
INPUT_RATE = 5500
OUTPUT_RATE = 36400
FREE_DAILY = 10_000 * 1_000_000
# Leave 5% for estimation uncertainty and other account activity. The free-plan
# server limit, not this local estimate, prevents paid overage.
LOCAL_DAILY = 9500 * 1_000_000
MAX_OUTPUT = 4096

class ResourceDeferred(ValueError):
    """No additional inference permitted in this run; retain every candidate."""

    def __init__(self, message, *, reason_code=""):
        super().__init__(message)
        self.reason_code = reason_code

def utc_day():
    return datetime.now(timezone.utc).date().isoformat()

def cost(prompt, completion):
    return prompt * INPUT_RATE + completion * OUTPUT_RATE

def output_limit(instructions, payload):
    """Allocate output by actual fact inventory and task type, not issue count."""
    import re
    # JSON and bilingual text need room for exact IDs, names and qualifiers.
    if 'Return {"title":' in instructions:
        return 384
    facts = len(re.findall(r"\[e\d+:f\d+\]", payload))
    # Targeted repairs carry fact IDs without bracket markers.
    if not facts:
        facts = len(re.findall(r'e\d+:f\d+', payload))
    if 'Return {"ids":[...]} only.' in instructions:
        return min(MAX_OUTPUT,max(256,128+18*facts))
    return min(MAX_OUTPUT, max(768, 640 + 105 * facts + len(payload.encode("utf-8")) // 14))

def atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2))
    tmp.replace(path)

class Budget:
    def __init__(self, path, prior=0, *, day=None, seconds=780, clock=monotonic, day_clock=utc_day):
        if type(prior) is not int or prior < 0:
            raise ValueError("invalid prior resource accounting")
        self.path, self.prior = path, prior
        self.day_clock, self.clock = day_clock, clock
        self.day = day or day_clock()
        self.deadline = clock() + seconds
        self.lock = Lock()
        self.used = 0
        self.reserved = {}
        self.counter = 0
        self.reported = 0
        self.prompt = self.completion = 0
        self.estimated = 0
        self.blocked = ""
        self.admission_denials = {}
        self.save()

    def save(self):
        atomic(self.path, {"contract":"night-signal-model-usage-v2","utc_day":self.day,
            "prior_micro_neurons":self.prior,"local_limit_micro_neurons":LOCAL_DAILY,
            "spent_micro_neurons":self.used,"inflight_micro_neurons":sum(self.reserved.values()),
            "charged_upper_estimate_micro_neurons":self.used + sum(self.reserved.values()),
            "calls_started":self.counter,"reported_calls":self.reported,
            "prompt_tokens":self.prompt,"completion_tokens":self.completion,
            "estimated_calls":self.estimated,"blocked_reason":self.blocked,
            "admission_denials": self.admission_denials})

    def reserve(self, instructions, payload, cap):
        # UTF-8 bytes plus message overhead are a conservative estimate, not a
        # claim about a proprietary tokenizer. Unknown usage keeps this estimate.
        estimate = cost(len(instructions.encode("utf-8")) + len(payload.encode("utf-8")) + 256, cap)
        with self.lock:
            reason = reason_code = ""
            utc_now = self.day_clock()
            clock_now = self.clock()
            in_flight = sum(self.reserved.values())
            remaining = LOCAL_DAILY - self.prior - self.used - in_flight
            if utc_now != self.day:
                reason, reason_code = "UTC quota reset during run", "quota_day_changed"
            elif clock_now + 100 > self.deadline:
                reason, reason_code = "inference time reserve exhausted", "inference_time_reserve"
            elif estimate > remaining:
                reason, reason_code = "local free-resource reserve exhausted", "local_free_resource_reserve"
            if reason:
                self.blocked = reason
                window = self.admission_denials.setdefault(reason_code, {"attempts":0,
                    "fits_without_inflight_attempts":0})
                window["attempts"] += 1
                if reason_code == "local_free_resource_reserve" and estimate <= remaining + in_flight:
                    window["fits_without_inflight_attempts"] += 1
                # This is a bounded scalar snapshot, not an event count or a
                # provider usage assertion. A settlement recheck is another attempt.
                window["last"] = {"required_micro_neurons":estimate,
                    "remaining_micro_neurons":remaining, "inflight_micro_neurons":in_flight,
                    "seconds_to_deadline":round(self.deadline - clock_now,3),
                    "observed_utc_day":utc_now}
                self.save()
                raise ResourceDeferred(reason, reason_code=reason_code)
            self.counter += 1
            ticket = self.counter
            self.reserved[ticket] = estimate
            self.save()  # persist before network request, including in-flight calls
            return ticket

    def finish(self, ticket, usage=None):
        with self.lock:
            estimate = self.reserved.pop(ticket)
            if isinstance(usage, dict) and all(type(usage.get(k)) is int and usage[k]>=0 for k in ("prompt_tokens","completion_tokens")):
                self.reported += 1
                self.prompt += usage["prompt_tokens"]
                self.completion += usage["completion_tokens"]
                self.used += cost(usage["prompt_tokens"],usage["completion_tokens"])
            else:
                self.estimated += 1
                self.used += estimate
            self.save()

def prior_usage(repo, run_id, day, attempt, call=subprocess.check_output):
    """Read serialized previous runs' independent usage artifacts, once per invocation.
    Missing usage after an actual generation step is unknown, never zero.
    """
    if attempt != "1":
        raise ResourceDeferred("rerun has ambiguous prior usage; start a fresh checkpoint continuation")
    start = (datetime.fromisoformat(day) - timedelta(days=1)).date().isoformat()
    def gh(args):
        return call(["gh", *args], text=True)
    runs = json.loads(gh(["run","list","--repo",repo,"--workflow","independent-editor-trial.yml",
        "--created",">="+start+"T00:00:00Z","--limit","100","--json","databaseId,status,createdAt,updatedAt"]))
    if not isinstance(runs,list) or len(runs)>=100:
        raise ResourceDeferred("prior usage run history incomplete")
    total = 0
    for run in runs:
        identifier = str(run["databaseId"])
        if identifier == str(run_id) or str(run["updatedAt"])[:10] < day:
            continue
        # Workflow concurrency prevents a queued/pending successor from spending.
        if run["status"] in {"queued", "pending", "requested", "waiting"}:
            continue
        if run["status"] != "completed":
            raise ResourceDeferred("another editor run is not complete")
        details = json.loads(gh(["run","view",identifier,"--repo",repo,"--json","jobs"]))
        jobs=details.get("jobs")
        if not isinstance(jobs,list) or not jobs:
            raise ResourceDeferred("prior run jobs unavailable")
        steps = [s for j in jobs for s in j.get("steps",[]) if s.get("name")=="Generate and validate the independent review"]
        if steps and all(s.get("conclusion")=="skipped" for s in steps):
            continue
        if not steps:
            # An absent step list is not proof of zero usage unless the actual
            # trial job itself was skipped or never began.
            trials=[j for j in jobs if j.get("name")=="trial"]
            if trials and all(j.get("conclusion")=="skipped" for j in trials):
                continue
            raise ResourceDeferred("prior inference step unavailable: "+identifier)
        with tempfile.TemporaryDirectory() as directory:
            try:
                gh(["run","download",identifier,"--repo",repo,"--name","independent-editor-usage","--dir",directory])
                value=json.loads((Path(directory)/"model_usage.json").read_text())
            except (OSError,ValueError,subprocess.CalledProcessError) as exc:
                raise ResourceDeferred("prior inference usage unavailable: "+identifier) from exc
        if value.get("contract")!="night-signal-model-usage-v2" or value.get("utc_day") not in {start,day}:
            raise ResourceDeferred("invalid prior usage ledger: "+identifier)
        n=value.get("charged_upper_estimate_micro_neurons")
        if type(n) is not int or n<0:
            raise ResourceDeferred("invalid prior usage amount: "+identifier)
        # Conservatively attribute the whole run if it could cross UTC midnight.
        total += n
    return total

if __name__ == "__main__":
    # Used by GitHub Actions, before the generator creates its trial directory.
    day=utc_day()
    result=prior_usage(os.environ["GITHUB_REPOSITORY"],os.environ["GITHUB_RUN_ID"],day,os.environ.get("GITHUB_RUN_ATTEMPT","1"))
    if utc_day()!=day:
        raise ResourceDeferred("UTC day changed during accounting; retry after reset")
    print(json.dumps({"utc_day":day,"prior_micro_neurons":result}))
