#!/usr/bin/env python3
"""Reconcile the older sampled history against the actual saved Git objects."""
from __future__ import annotations

from collections import Counter
import json
import subprocess
from pathlib import Path


def git(*args):
    return subprocess.check_output(["git", *args],text=True)


def main():
    root=Path("archive-recovery")
    baseline=json.loads((root/"backlog-2026-12-02.json").read_text())
    report=json.loads((root/"legacy-audit-2026-12-02.json").read_text())
    assert report["contract"]=="night-signal-legacy-history-audit-v1"
    original={(x["d"],x["ref"]) for x in baseline["older_review_audit"] if x.get("status")=="review_unavailable"}
    rows=report["dates"]
    assert len(rows)==len(original)==len({(r["date"],r["ref"]) for r in rows})
    assert {(r["date"],r["ref"]) for r in rows}==original
    counts=Counter(original_review_unavailable=len(original))
    for row in rows:
        day,ref=row["date"],row["ref"]
        paths=git("ls-tree","-r","--name-only",ref).splitlines()
        path=f"state/{day}/issue.json"
        status=row["legacy_status"]
        if path not in paths:
            assert status=="issue_state_missing"
            counts["legacy_issue_state_missing"]+=1
            continue
        j=json.loads(git("show",ref+":"+path))
        assert j["issue_date"]==day
        if "candidates" not in j or "decisions" not in j:
            assert status=="legacy_issue_without_candidate_decision_ledger"
            counts["legacy_issue_without_complete_candidate_ledger"]+=1
            continue
        assert status=="all_saved_candidates_adjudicated_under_legacy_contract"
        title=lambda x:x.get("candidate_title",x.get("title"))
        candidates=[title(c) for c in j["candidates"]]
        decisions=[title(d) for d in j["decisions"]]
        assert all(candidates) and len(set(candidates))==len(candidates)
        assert sorted(candidates)==sorted(decisions)
        assert all(d["adoption_decision"] in {"adopt","reject"} for d in j["decisions"])
        assert j["state"]=="publication_ready" and not j["blockers"]
        actual=[{"title":d["candidate_title"],"reason":d["reject_reason"]}
                for d in j["decisions"] if d.get("reject_reason_class")=="insufficient_evidence"]
        assert actual==row.get("insufficient_evidence_rejections",[])
        counts["legacy_decisions_exact_candidate_title_match"]+=1
        counts["legacy_candidates_with_adopt_or_reject"]+=len(candidates)
        counts["legacy_insufficient_evidence_rejections_requiring_materiality_audit"]+=len(actual)
    assert dict(counts)==report["counts"], (counts,report["counts"])
    print(json.dumps(dict(counts),ensure_ascii=False))
    print("LEGACY HISTORY AUDIT: reconciled saved decisions, NOT a claim of complete historical coverage")


if __name__=="__main__":
    main()
