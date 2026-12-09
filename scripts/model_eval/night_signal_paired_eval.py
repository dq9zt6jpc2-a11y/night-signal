#!/usr/bin/env python3
"""Offline-only paired model evaluation. No network, credentials, or publication."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import statistics

MODELS = {
    "@cf/zai-org/glm-4.7-flash": (5500, 36400),
    "@cf/ibm-granite/granite-4.0-h-micro": (1542, 10158),
}
COMMON = (
    "Closed evidence, fictional inputs. Return JSON only, with exactly: action, category, refs, facts. "
    "Actions publish, merge, exclude, hold. Categories US, JAPAN, AI, SPORT, MUSIC, or null. "
    "For hold/exclude use null category and empty facts, include essential reason evidence refs. "
    "For published/merged items cite each necessary original source; output new material facts and "
    "their essential limitations as concise English normalized strings; use ISO full dates, figures and units. "
    "No outside facts. A source conflict on an essential fact without precedence means hold."
)


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def make_plan(fixtures):
    ids = [f["id"] for f in fixtures]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate fixture ID")
    plan = []
    for i, f in enumerate(fixtures):
        # Fresh chat per case. Reverse the order every case to distribute order effects.
        payload = {"messages": [{"role": "system", "content": COMMON},
                                {"role": "user", "content": f["text"]}],
                   "temperature": 0, "max_tokens": 384}
        models = list(MODELS) if i % 2 == 0 else list(reversed(MODELS))
        for model in models:
            plan.append({"id": f["id"], "model": model, "lane": f["lane"],
                         "input_sha256": digest(payload), "payload": payload})
    return {"fixture_sha256": digest(fixtures), "pairs": plan}


def choose_percentile(values, fraction):
    values = sorted(values)
    return values[max(0, math.ceil(len(values) * fraction) - 1)] if values else None


def evaluate(fixtures, records):
    expected = {(x["id"], x["model"]): x for x in make_plan(fixtures)["pairs"]}
    answers = {x["id"]: x["answer"] for x in fixtures}
    if not isinstance(records, list):
        raise ValueError("records must be a list")
    by_model = {m: [] for m in MODELS}
    seen = set()
    for record in records:
        key = (record["id"], record["model"])
        if key not in expected or key in seen or record.get("input_sha256") != expected[key]["input_sha256"]:
            raise ValueError("wrong input, unknown model/case, or duplicate record")
        seen.add(key)
        rates = MODELS[key[1]]
        answer = answers[key[0]]
        actual = record.get("output")
        info = record.get("attempts", [])
        if not isinstance(info, list) or not info:
            raise ValueError("every record must include each attempt, even a failed attempt")
        usage = []
        elapsed = []
        input_count = output_count = 0
        for attempt in info:
            n, o, ms = (attempt.get(k) for k in ("input_tokens", "output_tokens", "elapsed_ms"))
            if all(type(v) is int and v >= 0 for v in (n, o)):
                usage.append(n * rates[0] + o * rates[1])
                input_count += n
                output_count += o
            if type(ms) is int and ms >= 0:
                elapsed.append(ms)
        action_ok = isinstance(actual, dict) and actual.get("action") == answer["action"]
        category_ok = isinstance(actual, dict) and "category" in actual and actual["category"] == answer["category"]
        def exact_array(field):
            value = actual.get(field) if isinstance(actual, dict) else None
            return (isinstance(value, list) and all(isinstance(x, str) for x in value)
                    and sorted(value) == sorted(answer[field]))
        by_model[key[1]].append({
            "id": key[0], "lane": expected[key]["lane"],
            "action_ok": action_ok, "category_ok": category_ok,
            "refs_ok": exact_array("refs"), "facts_ok": exact_array("facts"),
            "complete_output": record.get("finish_reason") == "stop",
            "attempts": len(info), "missing_usage_attempts": len(info) - len(usage),
            "reported_micro_neurons": sum(usage),
            "reported_input_tokens": input_count, "reported_output_tokens": output_count,
            "elapsed_ms": sum(elapsed) if len(elapsed) == len(info) else None,
        })
    summary = {}
    def passed(x):
        return all(x[k] for k in ("complete_output", "action_ok", "category_ok", "refs_ok", "facts_ok"))
    for model, rows in by_model.items():
        good = sum(passed(x) for x in rows)
        times = [x["elapsed_ms"] for x in rows if x["elapsed_ms"] is not None]
        missing_usage = sum(x["missing_usage_attempts"] for x in rows)
        total = sum(x["reported_micro_neurons"] for x in rows)
        complete = len(rows) == len(fixtures)
        summary[model] = {
            "received": len(rows), "required": len(fixtures), "all_exact_criteria_passed": good,
            "by_lane": {lane: {"covered": len(bucket), "exact_pass": sum(passed(x) for x in bucket)}
                        for lane in sorted({f["lane"] for f in fixtures})
                        for bucket in [[x for x in rows if x["lane"] == lane]]},
            "missing_usage_attempts": missing_usage, "attempts": sum(x["attempts"] for x in rows),
            "reported_input_tokens": sum(x["reported_input_tokens"] for x in rows) if rows else None,
            "reported_output_tokens": sum(x["reported_output_tokens"] for x in rows) if rows else None,
            "reported_neurons": total / 1_000_000 if rows else None,
            "neurons_per_exact_pass": total / 1_000_000 / good if good and not missing_usage and complete else None,
            "median_elapsed_ms": statistics.median(times) if times else None,
            "p95_elapsed_ms": choose_percentile(times, .95),
            "missing_elapsed_cases": len(rows) - len(times),
            "cases": rows,
        }
    eligible = bool(fixtures) and all(len(v) == len(fixtures) for v in by_model.values()) and all(
        not s["missing_usage_attempts"] and not s["missing_elapsed_cases"] for s in summary.values()
    )
    return {"same_input_pair_count": sum(1 for f in fixtures if all((f["id"], m) in seen for m in MODELS)),
            "quantitative_comparison_available": eligible,
            "promotion_authorized": False,
            "summary": summary}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("fixture", type=Path)
    p.add_argument("--score", type=Path, help="Measured records saved by an authorized external runner")
    args = p.parse_args()
    fixtures = json.loads(args.fixture.read_text())
    result = evaluate(fixtures, json.loads(args.score.read_text())) if args.score else make_plan(fixtures)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
