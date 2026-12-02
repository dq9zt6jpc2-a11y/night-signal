#!/usr/bin/env python3
from copy import deepcopy
from night_signal_frozen_operator_replay import verify_changes

base={"issue_date":"2026-12-02","coverage_manifest":{"evidence_sha256":"abc"},"cards":[{"title":"valid","fact":"one"},{"title":"wrong","fact":"two"}],"pending_editorial_events":[{"request_id":"r","event_id":"a"},{"request_id":"r","event_id":"b"}]}
patch={"changes":[{"request_id":"r","event_id":"c","previous_decision":"publish","previous_title":"wrong","decision":"wrong_entity_or_category"},{"request_id":"r","event_id":"a","previous_decision":"pending_validation","decision":"no_material_update"}]}
result=deepcopy(base);result["cards"]=result["cards"][:1]; result["pending_editorial_events"]=result["pending_editorial_events"][1:]
verify_changes(base,result,patch)
for key in ("cards","pending_editorial_events","coverage_manifest"):
    flawed=deepcopy(result)
    flawed[key]=[] if key!="coverage_manifest" else {"evidence_sha256":"wrong"}
    try: verify_changes(base,flawed,patch)
    except ValueError: pass
    else: raise AssertionError("accepted unexpected change: "+key)
auto=deepcopy(patch); auto["automated_pending_recovery"]=True
try: verify_changes(base,result,auto)
except ValueError: pass
else: raise AssertionError("automated path altered an accepted card")
auto["changes"]=auto["changes"][1:]
safe=deepcopy(base);safe["pending_editorial_events"]=safe["pending_editorial_events"][1:]
verify_changes(base,safe,auto)
unsafe=deepcopy(safe);unsafe["cards"]=unsafe["cards"][:1]
try: verify_changes(base,unsafe,auto)
except ValueError: pass
else: raise AssertionError("automated path lost an accepted card")
print("Frozen operator replay integrity guard passed")
