#!/usr/bin/env python3
"""Manual, bounded trial only. Never publishes, deploys, or changes settings."""
import argparse
import json
import os
from pathlib import Path
import re
import time
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener, HTTPRedirectHandler

from night_signal_paired_eval import MODELS, make_plan

FIXTURE = "984563614bc7193c53da6b987973b52eae54b9ec85a827558da7d9f179336fd2"
DAILY_SAFE = 9_500_000_000
TRIAL_MAX = 400_000_000
ENDPOINT = "https://api.cloudflare.com/client/v4/accounts/{}/ai/v1/chat/completions"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def utc_day():
    return datetime.now(timezone.utc).date().isoformat()


def authorize(fixtures, prior, env, day):
    plan = make_plan(fixtures)
    if plan["fixture_sha256"] != FIXTURE:
        raise ValueError("only the immutable, fictional GLM/Granite fixtures are allowed")
    if env.get("NIGHT_SIGNAL_WORKERS_AI_FREE_VERIFIED") != "true" or env.get("NIGHT_SIGNAL_EVAL_EXCLUSIVE_WINDOW") != "true":
        raise ValueError("verified free account and no concurrent quota users required")
    if prior.get("utc_day") != day or type(prior.get("prior_micro_neurons")) is not int:
        raise ValueError("fresh same-UTC-day reconciled usage is required")
    used = prior["prior_micro_neurons"]
    if not 0 <= used <= DAILY_SAFE - TRIAL_MAX:
        raise ValueError("insufficient free reserve for this trial")
    account = env.get("CLOUDFLARE_ACCOUNT_ID", "")
    token = env.get("NIGHT_SIGNAL_WORKERS_AI_TOKEN", "")
    if not re.fullmatch(r"[0-9a-f]{32}", account) or not token:
        raise ValueError("scoped authenticated runner is unavailable")
    return plan, account, token


def bound(job):
    # Match the existing conservative byte-based accounting with extra template margin.
    body = job["payload"]
    tokens = sum(len(row["content"].encode()) for row in body["messages"]) + 512
    ip, op = MODELS[job["model"]]
    return tokens * ip + body["max_tokens"] * op


def normalize(job, raw, elapsed):
    choices = raw.get("choices") if isinstance(raw, dict) else None
    choice = choices[0] if isinstance(choices, list) and choices and isinstance(choices[0], dict) else {}
    usage = raw.get("usage", {}) if isinstance(raw, dict) else {}
    usage = usage if isinstance(usage, dict) else {}
    p, c = usage.get("prompt_tokens"), usage.get("completion_tokens")
    try:
        output = json.loads(choice.get("message", {}).get("content", ""))
    except (TypeError, ValueError, AttributeError):
        output = None
    return {"id": job["id"], "model": job["model"], "input_sha256": job["input_sha256"],
            "output": output, "finish_reason": choice.get("finish_reason", "error"),
            "attempts": [{"input_tokens": p, "output_tokens": c, "elapsed_ms": elapsed}]}


def run(fixtures, prior, env, output, *, opener=None, day_clock=utc_day, timer=time.monotonic):
    day = day_clock()
    plan, account, token = authorize(fixtures, prior, env, day)
    # A whole-pair preflight, so the second model is never selectively dropped to fit.
    if sum(bound(j) for j in plan["pairs"]) > TRIAL_MAX:
        raise ValueError("conservative reserve does not cover all paired calls")
    opener = opener or build_opener(NoRedirect())
    spent = 0
    started = timer()
    with output.open("x", encoding="utf-8") as ledger:
        for job in plan["pairs"]:
            if day_clock() != day or timer() - started > 600 or spent + bound(job) > TRIAL_MAX:
                break
            # An interrupted request is unknown, never a silent zero; don't rerun this ledger.
            ledger.write(json.dumps({"state":"reserved", "id":job["id"], "model":job["model"],
                                     "input_sha256":job["input_sha256"], "bound_micro_neurons":bound(job)}) + "\n")
            ledger.flush()
            os.fsync(ledger.fileno())
            payload = dict(job["payload"], model=job["model"], stream=False)
            request = Request(ENDPOINT.format(account), method="POST",
                              data=json.dumps(payload, ensure_ascii=False).encode(),
                              headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
            t = timer()
            error = None
            try:
                with opener.open(request, timeout=40) as res:
                    raw = json.loads(res.read())
            except HTTPError as exc:
                raw, error = {}, f"HTTP {exc.code}"
            except (URLError, TimeoutError, ValueError, OSError) as exc:
                raw, error = {}, type(exc).__name__
            record = normalize(job, raw, round((timer() - t) * 1000))
            attempt = record["attempts"][0]
            p, c = attempt["input_tokens"], attempt["output_tokens"]
            known = all(type(v) is int and v >= 0 for v in (p, c))
            ip, op = MODELS[job["model"]]
            charged = p * ip + c * op if known else bound(job)
            spent += charged
            ledger.write(json.dumps({"state":"result", "record":record, "error":error,
                                     "reserved_or_measured_micro_neurons":charged}, ensure_ascii=False) + "\n")
            ledger.flush()
            os.fsync(ledger.fileno())
            if error or not known or charged > bound(job):
                break
    return spent


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("fixture", type=Path)
    p.add_argument("prior_usage", type=Path)
    p.add_argument("ledger", type=Path)
    p.add_argument("--execute", action="store_true")
    args = p.parse_args()
    fixtures = json.loads(args.fixture.read_text())
    if args.execute:
        prior = json.loads(args.prior_usage.read_text())
        print(json.dumps({"reserved_or_measured_micro_neurons": run(fixtures, prior, os.environ, args.ledger)}))
    else:
        plan = make_plan(fixtures)
        print(json.dumps({"offline":True,"fixture_sha256":plan["fixture_sha256"],
                          "cases":len(plan["pairs"]) // 2,
                          "upper_micro_neurons": sum(bound(j) for j in plan["pairs"])}))


if __name__ == "__main__":
    main()
