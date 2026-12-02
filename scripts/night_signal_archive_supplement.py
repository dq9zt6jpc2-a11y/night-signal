#!/usr/bin/env python3
"""Apply a separately captured primary source to one still-pending frozen event.

Executed inside the original worktree with its original editor/validator.
Never rewrite the frozen source records, packet, review decisions or dates.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path
from collections import Counter
import unicodedata

ROOT=Path.cwd()
sys.path.insert(0,str(ROOT/"scripts"))
import night_signal_core as core
import night_signal_editor as editor
import night_signal_evidence as evidence
import night_signal_plus_editor as plus
import night_signal_state as state


def read(path): return json.loads(Path(path).read_text(encoding="utf-8"))
def digest(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def norm(text): return re.sub(r"\s+","",unicodedata.normalize("NFKC",text))


def bounded(text,start,end):
    if not start or not end or text.count(start)!=1 or text.count(end)!=1:
        raise ValueError("exact body anchors absent or ambiguous")
    a,b=text.index(start),text.index(end)
    if a>=b: raise ValueError("body bounds reversed")
    return text[a:b]


def apply(issue, spec_path, capture_dir, source_request_path):
    spec, capture, source_request = read(spec_path),read(capture_dir/"capture.json"),read(source_request_path)
    proof=read(capture_dir/"workflow-proof.json")
    raw=(capture_dir/"source.txt").read_text(encoding="utf-8")
    key=(spec["request_id"],spec["event_id"])
    if spec.get("contract")!="night-signal-archive-supplement-v1" or spec["issue_date"]!=issue:
        raise ValueError("wrong supplement contract")
    if (proof["workflow_conclusion"]!="success" or not all(isinstance(proof[k],int) and proof[k]>0 for k in ("workflow_run_id","artifact_id"))
        or not all(re.fullmatch(r"[a-f0-9]{64}",v) for v in (proof["artifact_sha256"],capture["raw_sha256"],capture["extracted_sha256"]))
        or spec["capture_sha256"]!=digest(capture_dir/"capture.json") or digest(capture_dir/"source.txt")!=capture["extracted_sha256"]):
        raise ValueError("capture proof missing or stale")
    for k in ("issue_date","source_commit","base_sha256","request_id","event_id","category","url","published_date"):
        if source_request[k]!=capture[k]: raise ValueError("captured source does not match immutable request")
    if (capture["issue_date"]!=issue or (capture["request_id"],capture["event_id"])!=key
        or capture["source_class"] not in ("official","official_dataset")
        or capture.get("production_changed") is not False or capture.get("reader_publication_verified") is not False):
        raise ValueError("capture not an original pending-source proof")
    section=bounded(norm(raw),norm(source_request["section_start"]),norm(source_request["section_end"]))
    if section!=capture["section"] or not all(norm(a) in section for a in source_request["event_anchors"]):
        raise ValueError("source text no longer matches section")
    base=ROOT/"state"/issue
    issue_path=base/"issue.json"; old=read(issue_path); packet=read(base/"editor_packet.json")
    current=read(base/"evidence.json"); review=read(base/"editor_review.json")
    existing=current.get("archive_source_supplements",{})
    original_hash=existing.get("base_evidence_sha256",digest(base/"evidence.json"))
    if (original_hash!=capture["base_sha256"]["evidence.json"] or digest(base/"editor_packet.json")!=capture["base_sha256"]["editor_packet.json"]
        or packet["evidence_sha256"]!=original_hash):
        raise ValueError("supplement is not bound to original sealed evidence")
    pending=[r for r in old.get("pending_editorial_events",[]) if (r["request_id"],r["event_id"])==key]
    if len(pending)!=1 or pending[0]["category"]!=capture["category"]:
        raise ValueError("target is not still pending")
    targets=[e for r in packet["requests"] for e in r["payload"]["events"] if (r["request_id"],e["id"])==key]
    if len(targets)!=1: raise ValueError("missing frozen target")
    category=capture["category"]
    topics=spec["watch_topic_ids"]
    if not topics or not set(topics)<= {t for e in targets[0]["evidence"] for t in e["watch_topic_ids"]}:
        raise ValueError("supplement changes target watch topic")
    # Retain readable source text and explicit publisher/date. The editorial
    # title is validated against the entire body; original PDF heading is in it.
    body=bounded(section,norm(source_request["section_start"]),norm(spec["primary_body_end"])).replace("○"," ").strip()
    primary={"category":category,"url":capture["url"],"publisher_url":spec["publisher_url"],"label":spec["publisher_label"],
             "source_class":capture["source_class"],"observed":True,"title":spec["derived_source_title"],
             "published_date":capture["published_date"],"excerpt":body,"evidence":body,"verification_method":"direct_fetch",
             "watch_topic_ids":topics,"late_acquired_at_jst":capture["acquired_at_jst"],"late_document_sha256":capture["raw_sha256"]}
    records=[primary]
    # The existing media record remains byte-for-byte in Evidence. Its exact
    # article-only substring is used in this isolated review, never as a
    # changed original record. This removes the proven footer, not facts.
    for entry in spec.get("sealed_body_views",[]):
        candidates=[r for r in current["categories"][category]["records"]
                    if r.get("url")==entry["url"] and r.get("title")==entry["original_title"]]
        if len(candidates)!=1 or not any(e["title"]==entry["original_title"] for e in targets[0]["evidence"]):
            raise ValueError("sealed source view is not the original event")
        r=dict(candidates[0]); body=bounded(r["excerpt"],entry["body_start"],entry["body_end"])
        r.update(excerpt=body,evidence=body)
        records.append(r)
    cat=next(x for x in core.category_contracts() if x["label"]==category)
    history=editor.previous_category_updates(ROOT/"state",issue,category)
    groups=editor.publication_candidate_groups(cat,issue,records,previous_updates=history)
    chunks=editor.publication_record_chunks(cat,issue,records,event_groups=groups)
    if len(chunks)!=1: raise ValueError("historical source does not form one new event")
    payload=core.category_prompt(cat,issue,chunks[0])
    if len(payload["events"])!=1: raise ValueError("historical source event boundary changed")
    request={"request_id":"supplement-"+key[0]+"-"+key[1],"category":category,"payload":payload,
             "_records":chunks[0],"_category_contract":cat}
    cards=plus.merge_within_event_boundaries(plus.cards_from_response(spec["review"],request,issue))
    if len(cards)!=1 or cards[0]["source_published_date"]!=capture["published_date"]:
        raise ValueError("supplement must produce one source-validated card")
    cited={s["url"] for s in cards[0]["detail"]["sources"]}
    if primary["url"] not in cited or cited!={r["url"] for r in records}:
        raise ValueError("supplement card does not cite every reviewed source")
    if any(c["title"]==cards[0]["title"] or c["detail"]["slug"]==cards[0]["detail"]["slug"] or
           primary["url"] in {s["url"] for s in c["detail"]["sources"]} for c in old["cards"]):
        raise ValueError("supplement duplicates accepted publication")
    # Preserve all collected records/checks. Only append the late captured
    # source to a separately saved revised Evidence.
    current["categories"][category]["records"].append(primary)
    receipt={"request_id":key[0],"event_id":key[1],"source_url":primary["url"],
             "acquired_at_jst":capture["acquired_at_jst"],"raw_sha256":capture["raw_sha256"],
             "capture_sha256":spec["capture_sha256"],"capture_workflow_run_id":proof["workflow_run_id"],
             "capture_artifact_id":proof["artifact_id"],"review_packet":payload,
             "editorial_review":spec["review"]}
    current["archive_source_supplements"]={"base_evidence_sha256":original_hash,"receipts":existing.get("receipts",[])+[receipt]}
    evidence.write_bundle(base/"evidence.json",current)
    old["coverage_manifest"]["evidence_sha256"]=digest(base/"evidence.json")
    old["cards"].extend(cards)
    old["pending_editorial_events"]=[r for r in old["pending_editorial_events"] if (r["request_id"],r["event_id"])!=key]
    if old["pending_editorial_events"]:
        counts=Counter(r["category"] for r in old["pending_editorial_events"])
        old["hero_copy"]="眠りにつく前に、世界の輪郭を整える。次の朝に見落としたくない変化だけを、出典と日付を残して読む。 速報版。原典照合を通過した記事を掲載しています。編集確認中 "+"、".join(f"{c} {n}件" for c,n in counts.items())+"。"
    else:
        old.pop("pending_editorial_events");old.pop("hero_copy",None)
    old["archive_source_supplements"]={"base_evidence_sha256":original_hash,"receipts":[{k:v for k,v in r.items() if k not in ("review_packet","editorial_review")} for r in current["archive_source_supplements"]["receipts"]]}
    state.validate_issue_state(old,issue_path,current)
    plus.write_json_atomic(issue_path,old)
    editor_receipt=read(base/"plus_review_receipt.json")
    editor_receipt.update(evidence_sha256=digest(base/"evidence.json"),published_cards=len(old["cards"]),pending_events=len(old.get("pending_editorial_events",[])))
    editor_receipt["archive_source_supplements"]=old["archive_source_supplements"]
    plus.write_json_atomic(base/"plus_review_receipt.json",editor_receipt)
    plus.write_json_atomic(base/"archive_source_supplement_receipt.json",current["archive_source_supplements"])


if __name__=="__main__":
    apply(sys.argv[1],Path(sys.argv[2]),Path(sys.argv[3]),Path(sys.argv[4]))
