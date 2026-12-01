#!/usr/bin/env python3
import json
import tempfile
from datetime import datetime,time
from pathlib import Path
from zoneinfo import ZoneInfo
from night_signal_editor_recovery_decision import assess
from publication_timing import load_policy
from night_signal_efficiency_receipt import receipt
from night_signal_operational_audit import valid_owner_heartbeat,OWNER_STATUS_CONTRACT

def main():
    zone=ZoneInfo("Asia/Tokyo")
    base={"issue_date":"2026-12-02","evidence_ready":True,"needs_editor_action":True,"stage":"review_missing_after_owner_heartbeat",
          "owner_heartbeat_outcomes":{"primary":"started"},"owner_heartbeat_checked_at":{"primary":"2026-12-02T16:00:00+09:00"}}
    def at(hour,minute,report=base):
        return assess(report,datetime(2026,12,2,hour,minute,tzinfo=zone),load_policy(),[time(16)],20)["reason"]
    assert at(16,17)=="active_owner_bounded_lease"
    assert at(16,21)=="eligible_for_independent_editor"
    assert at(16,17,{**base,"owner_heartbeat_checked_at":{"primary":"2026-12-03T16:00:00+09:00"}})=="eligible_for_independent_editor"
    assert not valid_owner_heartbeat({"contract":OWNER_STATUS_CONTRACT,"issue_date":"2026-12-02","role":"primary","checked_at":"2026-12-01T16:00:00+09:00","outcome":"started"},issue_date="2026-12-02",role="primary")
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        assert not receipt(root,"2026-12-02","1")["measured"]
        usage={"contract":"night-signal-model-usage-v2","calls_started":3,"reported_calls":2,"estimated_calls":1,"prompt_tokens":120,"completion_tokens":12,"inflight_micro_neurons":0}
        (root/"model_usage.json").write_text(json.dumps(usage))
        assert not receipt(root,"2026-12-02","1")["measured"]
        usage.update(reported_calls=3,estimated_calls=0)
        (root/"model_usage.json").write_text(json.dumps(usage))
        assert receipt(root,"2026-12-02","1")["measured"]
        assert not receipt(root,"2026-12-02","1")["validated_review"]
    print("VISION GUARD AND ACCOUNTING REGRESSION PASSED")
if __name__=="__main__": main()
