"""Advisory content/timing certification. Never controls release or ingestion."""
from datetime import datetime
from hashlib import sha256
import json
import re
from zoneinfo import ZoneInfo

SCHEMA="night-signal-independent-vision-audit-v1"
DIGEST=re.compile(r"[0-9a-f]{64}")
COUNTS=(
    "mandatory_routes_unchecked","important_omissions","material_misstatements",
    "duplicate_events","incorrect_merges","unexplained_candidates",
    "invalid_detail_links","missing_primary_source_traces",
)


def iso(value):
    try:
        stamp=datetime.fromisoformat(value)
        if stamp.utcoffset() is not None:
            return stamp
    except (TypeError,ValueError):
        pass
    return None


def hashed(value):
    return isinstance(value,str) and DIGEST.fullmatch(value) is not None


def version_id(receipt, issue):
    from night_signal_operational_audit import reader_version
    identity=reader_version(receipt,issue)
    if not identity or identity[0]!="bound_edition":
        return None
    chain=receipt["edition_chain"]
    candidate=chain.get("candidate_inventory")
    if not isinstance(candidate,dict) or not hashed(candidate.get("sha256")):
        return None
    return sha256(json.dumps([identity,candidate["sha256"]],separators=(",",":"),ensure_ascii=False).encode()).hexdigest()


def certify_day(issue, receipts, *, evaluated_at, scope_plan_sha, trusted_attestations=()):
    """Caller may inject only independently verified attestations from trusted runs.

    Ordinary production has no all-scope attestor yet; it passes no attestations
    and never claims a Vision PASS from an internal self-check.
    """
    from night_signal_operational_audit import verified_reader_receipt
    from publication_timing import load_policy

    policy=load_policy()
    deadline=datetime.combine(datetime.fromisoformat(issue).date(),policy.publication_deadline,ZoneInfo(policy.timezone))
    rows=sorted((row for row in receipts if verified_reader_receipt(row,issue)
                 and iso(row.get("confirmed_at")) <= evaluated_at),
                key=lambda r:iso(r["confirmed_at"]))
    by_version={}
    for row in rows:
        version=version_id(row,issue)
        if version is not None:
            by_version.setdefault(version,[]).append(row)

    records=[]
    for version, observations in by_version.items():
        first=observations[0]
        stamp=iso(first["confirmed_at"])
        chain=first["edition_chain"]
        inv=chain.get("candidate_inventory")
        candidate_sha=inv.get("sha256") if isinstance(inv,dict) else None
        decisive=[]
        for evidence in trusted_attestations:
            if (not isinstance(evidence,dict) or evidence.get("schema")!=SCHEMA
                    or evidence.get("issue_date")!=issue or evidence.get("reader_version_sha256")!=version
                    or not hashed(candidate_sha) or evidence.get("candidate_inventory_sha256")!=candidate_sha
                    or not hashed(scope_plan_sha) or evidence.get("scope_plan_sha256")!=scope_plan_sha
                    or not hashed(evidence.get("proof_sha256"))):
                continue
            audit_at=iso(evidence.get("audited_at"))
            proof_at=iso(evidence.get("proof_observed_at"))
            if not (audit_at and proof_at and proof_at<=audit_at<=evaluated_at):
                continue
            counts=evidence.get("counts")
            if not isinstance(counts,dict):
                continue
            known=[k for k in COUNTS if k!="mandatory_routes_unchecked"
                   and type(counts.get(k)) is int and counts[k]>0]
            if known:
                decisive.append((audit_at,"FAIL",known,None,evidence["proof_sha256"]))
                continue
            if any(type(counts.get(k)) is not int or counts[k]!=0 for k in COUNTS):
                continue
            expected=evidence.get("important_changes_expected")
            scope=evidence.get("independent_scope")
            if (type(expected) is not int or expected<0 or scope not in {"verified","verified_no_release"}
                    or (expected==0)!=(scope=="verified_no_release")):
                continue
            qualifying=next((iso(r["confirmed_at"]) for r in observations
                             if type(r.get("pending_editorial_events")) is int
                             and r["pending_editorial_events"]==0 and proof_at<=iso(r["confirmed_at"])),None)
            if qualifying is not None:
                decisive.append((audit_at,"PASS",[],qualifying,evidence["proof_sha256"]))
        internal=chain.get("coverage")
        issues=[]
        if type(first.get("pending_editorial_events")) is int and first["pending_editorial_events"]>0:
            issues.append("unresolved_editorial_events")
        categories=internal.get("categories") if isinstance(internal,dict) else None
        if isinstance(categories,dict) and any(isinstance(row,dict)
                and type(row.get("missing_official_results")) is int and row["missing_official_results"]>0
                for row in categories.values()):
            issues.append("known_unreported_official_results")
        failures=[d for d in decisive if d[1]=="FAIL"]
        passes=[d for d in decisive if d[1]=="PASS"]
        choice=min(passes,key=lambda d:d[3]) if passes else None
        state="FAIL" if issues or failures else ("PASS" if choice else "UNKNOWN")
        audit_times=sorted({d[0].isoformat() for d in decisive})
        records.append({"version_sha256":version,"content":state,"reader_first_seen_at":stamp.isoformat(),
                        "certified_reader_seen_at":choice[3].isoformat() if state=="PASS" else None,
                        "scope_confirmed":state=="PASS","audit_times":audit_times,
                        "revoked":bool(failures and passes),
                        "proofs":[{"sha256":d[4],"state":d[1],"audited_at":d[0].isoformat()}
                                  for d in sorted(decisive,key=lambda x:(x[0],x[4]))],
                        "reasons":sorted(set(issues+[k for d in failures for k in d[2]]))
                                  or (["independent_proof_missing_or_unbound"] if state=="UNKNOWN" else [])})
    matches=[iso(row["certified_reader_seen_at"]) for row in records if row["content"]=="PASS"]
    earliest=min(matches) if matches else None
    # A confirmed later version is insufficient to declare an *early* unknown
    # version failed. Keep uncertainty unless all early observed editions are
    # accounted for, or a fully certified early version actually exists.
    unknown_early=any(row["content"]=="UNKNOWN" and iso(row["reader_first_seen_at"])<=deadline for row in records)
    unknown_early |= any(iso(row["confirmed_at"])<=deadline and version_id(row,issue) is None for row in rows)
    day_timing=("PASS" if earliest and earliest<=deadline else "FAIL"
                if earliest and not unknown_early else "UNKNOWN")
    active=version_id(rows[-1],issue) if rows else None
    active_record=next((r for r in records if r["version_sha256"]==active),None)
    return {"schema":"night-signal-vision-day-v1","issue_date":issue,
            "first_reader_seen_at":rows[0]["confirmed_at"] if rows else None,
            "first_pending_reader_seen_at":next((r["confirmed_at"] for r in rows
                if type(r.get("pending_editorial_events")) is int and r["pending_editorial_events"]>0),None),
            "first_certified_reader_seen_at":earliest.isoformat() if earliest else None,
            "deadline_status":day_timing,"active_version":active,
            "active_content":active_record["content"] if active_record else "UNKNOWN",
            "versions":records}
