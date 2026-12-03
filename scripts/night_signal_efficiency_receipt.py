#!/usr/bin/env python3
"""One machine-readable, non-secret efficiency receipt per inference run."""
import hashlib
import json
import sys
from pathlib import Path

def receipt(root, issue, run_id):
    root=Path(root)
    try:
        usage=json.loads((root/"model_usage.json").read_text())
    except (OSError,ValueError):
        return {"contract":"night-signal-efficiency-v1","issue_date":issue,"run_id":run_id,"measured":False,"reason":"usage_missing"}
    fields=("calls_started","reported_calls","estimated_calls","prompt_tokens","completion_tokens","spent_micro_neurons","inflight_micro_neurons","prior_micro_neurons","charged_upper_estimate_micro_neurons","blocked_reason")
    result={"contract":"night-signal-efficiency-v1","issue_date":issue,"run_id":run_id,**{k:usage.get(k) for k in fields}}
    result["measured"]=bool(usage.get("contract")=="night-signal-model-usage-v2" and usage.get("calls_started")==usage.get("reported_calls") and usage.get("estimated_calls")==0 and usage.get("inflight_micro_neurons")==0)
    result["validated_checkpoints"]=len(list((root/"responses").glob("*.json")))
    result["selection_checkpoints"]=len(list((root/"fact_selections").glob("*.json")))
    try:
        review=json.loads((root/"candidate_review.json").read_text())
        if review.get("issue_date")!=issue:
            raise ValueError("wrong review")
        events=[event for row in review["responses"] for event in row["response"]["events"]]
        result["candidate_events"]=len(events)
        result["pending_events"]=sum(event["decision"]=="pending_validation" for event in events)
        result["validated_review"]=True
    except (OSError,ValueError,KeyError,TypeError):
        result["validated_review"]=False
    try:
        measurement = json.loads((root / "review_measurement.json").read_text())
        result.update({key: measurement[key] for key in (
            "packet_sha256", "evidence_sha256", "review_elapsed_seconds", "mode")})
        if result["validated_review"] and review.get("evidence_sha256") == result["evidence_sha256"]:
            canonical = json.dumps(review["responses"], sort_keys=True, ensure_ascii=False, separators=(",", ":"))
            result["validated_decisions_sha256"] = hashlib.sha256(canonical.encode()).hexdigest()
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return result

if __name__=="__main__":
    args = sys.argv[1:]
    result = receipt(*args[:3])
    value = json.dumps(result, ensure_ascii=False, separators=(",", ":"))
    if len(args) == 4:
        Path(args[3]).write_text(value + "\n", encoding="utf-8")
    print("NIGHT_SIGNAL_EFFICIENCY " + value)
