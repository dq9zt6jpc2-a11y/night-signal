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

# Published copy can only be repaired on a pinned manual review; original
# evidence is not mutated or silently dropped.
import hashlib
import json
from night_signal_operator_correction import corrected_review

day="2026-12-09"
pt=lambda text, refs, evid:dict(text=text,source_fact_ids=refs,evidence_ids=evid)
raw=json.dumps({'issue_date':day,'responses':[{'request_id':'r','response':{'events':[
    {'event_id':'g1','decision':'publish','items':[{'title':'base','summary_points':[pt('combined',['e1:f01','e1:f02'],['e1'])]}]},
    {'event_id':'g2','decision':'publish','items':[{'title':'neighbor','summary_points':[pt('keep',['e2:f01'],['e2'])]}]},
]}}]}).encode()
change={'request_id':'r','event_id':'g1','previous_decision':'publish','previous_title':'base',
        'decision':'publish','reason':'Separate source roles','replacement_title':'revised',
        'replacement_summary_points':[pt('first',['e1:f01'],['e1']),pt('second',['e1:f02'],['e1'])]}
manual={'contract':'night-signal-operator-correction-v1','issue_date':day,'provenance':'interactive-editorial-audit',
        'source_commit':'a'*40,'base_review_blob':hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest(),
        'changes':[change]}
out=corrected_review(raw,manual,day)['responses'][0]['response']['events']
assert out[1] == json.loads(raw)['responses'][0]['response']['events'][1]
assert out[0]['items'][0]['summary_points'] == change['replacement_summary_points']
for fallible in (
    {'replacement_summary_points':[pt('lost one',['e1:f01'],['e1'])]},
    {'replacement_summary_points':[pt('new',['e1:f01','e1:f03'],['e1'])]},
    {'replacement_summary_points':[pt('wrong source',['e1:f01','e1:f02'],['e2'])]},
    {'replacement_summary_points':[pt('str instead of ids','e1:f01',['e1'])]},
    {'decision':'duplicate_current_issue_event'},
    {'previous_title':'neighbor'},
):
    invalid=deepcopy(manual)
    invalid['changes'][0].update(fallible)
    try: corrected_review(raw,invalid,day)
    except ValueError: pass
    else: raise AssertionError(fallible)
for fields in ({'automated_pending_recovery':True},{'source_commit':None},{'base_review_blob':'0'*40}):
    try: corrected_review(raw,manual | fields,day)
    except ValueError: pass
    else: raise AssertionError(fields)
print("Pinned summary repair guard: 2 positive assertions and 9 rejected invalid inputs")

published_change=deepcopy(patch)
published_change["changes"]=[change | {"previous_title":"wrong","replacement_title":"revised"}]
draft=deepcopy(base)
draft["cards"][1]={"title":"revised","fact":"two, rephrased"}
verify_changes(base,draft,published_change)
for cards in (draft["cards"][:1],draft["cards"]+[{"title":"silent insertion"}]):
    altered=deepcopy(draft)
    altered["cards"]=cards
    try: verify_changes(base,altered,published_change)
    except ValueError: pass
    else: raise AssertionError("replacement missing or an unrelated extra card escaped")
print("Replacement existence and new-card set verified")
