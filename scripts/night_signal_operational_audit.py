#!/usr/bin/env python3
"""Audit the live cloud owner boundary and classify one bounded recovery.

This audit is intentionally read-only.  It distinguishes static repository
readiness, Web-owner liveness, review completion, deterministic publication,
and verified public content.  A caller may use ``recoverable=true`` to dispatch
the existing reviewed-publication workflow once; this module never recollects
Evidence or performs model work.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime
from zoneinfo import ZoneInfo
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
OWNER_STATUS_BRANCH = "night-signal-owner-status"
OWNER_STATUS_CONTRACT = "night-signal-cloud-owner-status-v1"
OWNER_STATUS_OUTCOMES = {
    "started",
    "feedback_success",
    "review_submitted",
    "evidence_missing",
    "review_retriggered",
    "correction_submitted",
    "recovery_exhausted",
}
DETERMINISTIC_FAILURE_STAGES = {
    "restore",
    "base_guard",
    "commit",
    "push",
    "pages",
    "pages_retry",
    "pages_watch",
    "verify",
}
EDITOR_CORRECTION_STAGES = {"apply", "gates"}
NETWORK_ERRORS = (
    "could not resolve host",
    "connection reset",
    "connection timed out",
    "error connecting to api.github.com",
    "check your internet connection",
    "temporary failure",
    "503 service unavailable",
)


def fail(message: str) -> None:
    print(f"NIGHT SIGNAL OPERATIONAL AUDIT FAILED: {message}", file=sys.stderr)
    raise SystemExit(1)


def valid_issue_date(issue_date: str) -> bool:
    return bool(re.fullmatch(r"20\d{2}-\d{2}-\d{2}", issue_date))


def bounded_attempt(value: Any) -> int:
    try:
        return 1 if int(value) >= 1 else 0
    except (TypeError, ValueError):
        return 0


def transient_network_error(value: str) -> bool:
    return any(marker in value.casefold() for marker in NETWORK_ERRORS)


def classify_state(
    *,
    publication_verified: bool,
    evidence_ready: bool,
    review: dict[str, Any] | None,
    feedback: dict[str, Any] | None,
    owner_heartbeats: dict[str, dict[str, Any]],
    correction: dict[str, Any] | None = None,
) -> dict[str, Any]:
    review_handoff = review.get("cloud_handoff", {}) if isinstance(review, dict) else {}
    review_attempt = bounded_attempt(
        review_handoff.get("recovery_attempt")
        if isinstance(review_handoff, dict)
        else 0
    )
    feedback_attempt = bounded_attempt(
        feedback.get("recovery_attempt") if isinstance(feedback, dict) else 0
    )
    recovery_attempt = max(review_attempt, feedback_attempt)
    correction_handoff = (
        correction.get("cloud_handoff", {}) if isinstance(correction, dict) else {}
    )
    correction_attempt = bounded_attempt(
        correction_handoff.get("correction_attempt")
        if isinstance(correction_handoff, dict)
        else 0
    )
    heartbeat_roles = sorted(owner_heartbeats)
    activation_proven = bool(heartbeat_roles) or bool(
        isinstance(review_handoff, dict)
        and review_handoff.get("execution_surface") == "chatgpt-web-scheduled-task"
    )
    independent_quality_failure = (
        isinstance(feedback, dict)
        and feedback.get("status") == "failed"
        and feedback.get("failed_stage") in EDITOR_CORRECTION_STAGES
        and str(feedback.get("independent_run_id", "")).isdigit()
    )
    base = {
        "independent_review_quality_failed": independent_quality_failure,
        "published": publication_verified,
        "evidence_ready": evidence_ready,
        "review_ready": isinstance(review, dict),
        "feedback_ready": isinstance(feedback, dict),
        "activation_proven_today": activation_proven,
        "owner_heartbeat_roles": heartbeat_roles,
        "owner_heartbeat_outcomes": {
            role: str(value.get("outcome", ""))
            for role, value in owner_heartbeats.items()
        },
        "owner_heartbeat_checked_at": {
            role: str(value.get("checked_at", ""))
            for role, value in owner_heartbeats.items()
        },
        "recovery_attempt": recovery_attempt,
        "correction_attempt": correction_attempt,
        "correction_ready": isinstance(correction, dict),
        "recoverable": False,
        "needs_editor_action": False,
        "additional_paid_api_requests": 0,
    }
    if publication_verified:
        return {**base, "stage": "published_verified", "reason": ""}
    if (isinstance(feedback, dict) and feedback.get("status") == "success"
            and feedback.get("release_verdict") == "not_reader_verified"):
        return {
            **base,
            "stage": "publication_not_reader_verified",
            "reason": "a workflow completed without reader proof; do not infer release or retry from a green run",
        }
    if independent_quality_failure and not isinstance(review, dict):
        return {
            **base,
            "stage": "review_correction_required",
            "reason": (
                f"independent review failed at {feedback['failed_stage']}; "
                "correct only the rejected events, do not rerun unchanged review"
            ),
            "needs_editor_action": True,
        }
    if not evidence_ready and not isinstance(review, dict):
        return {
            **base,
            "stage": "evidence_missing",
            "reason": "final Evidence handoff is missing; do not start model review",
        }
    if not isinstance(review, dict):
        if heartbeat_roles:
            outcomes = ", ".join(
                f"{role}={owner_heartbeats[role].get('outcome', '')}"
                for role in heartbeat_roles
            )
            return {
                **base,
                "stage": "review_missing_after_owner_heartbeat",
                "reason": (
                    "Web owner ran but did not produce a review; inspect its recorded "
                    f"outcome ({outcomes})"
                ),
                "needs_editor_action": True,
            }
        return {
            **base,
            "stage": "review_missing_owner_heartbeat_missing",
            "reason": (
                "no current Web-owner heartbeat or review; the Scheduled task may be "
                "unconfigured, paused, or missing GitHub permission"
            ),
            "needs_editor_action": True,
        }
    if not isinstance(feedback, dict):
        return {
            **base,
            "stage": "review_ready_publication_missing",
            "reason": "review exists but no publication feedback was recorded",
            "recoverable": recovery_attempt == 0,
        }
    failed_stage = str(feedback.get("failed_stage") or "")
    feedback_status = str(feedback.get("status") or "")
    if feedback_status == "success":
        return {
            **base,
            "stage": "publication_verification_mismatch",
            "reason": "workflow reported success but the final public audit does not pass",
            "recoverable": recovery_attempt == 0,
        }
    if failed_stage in EDITOR_CORRECTION_STAGES:
        if correction_attempt == 1:
            return {
                **base,
                "stage": "review_correction_exhausted",
                "reason": (
                    f"the one bounded correction already failed at {failed_stage}; "
                    "do not rewrite accepted review responses"
                ),
                "needs_editor_action": True,
            }
        return {
            **base,
            "stage": "review_correction_required",
            "reason": f"review validator failed at {failed_stage}; correct only rejected events",
            "needs_editor_action": True,
        }
    if failed_stage in DETERMINISTIC_FAILURE_STAGES:
        if recovery_attempt == 0:
            return {
                **base,
                "stage": "deterministic_recovery_required",
                "reason": f"reuse the same review after {failed_stage}",
                "recoverable": True,
            }
        return {
            **base,
            "stage": "deterministic_recovery_exhausted",
            "reason": f"the one bounded recovery already failed at {failed_stage}",
        }
    return {
        **base,
        "stage": "unclassified_publication_failure",
        "reason": f"publication feedback has an unsupported failed stage: {failed_stage or 'unknown'}",
    }


def run_gh(arguments: list[str], *, check: bool = True) -> subprocess.CompletedProcess[str]:
    result: subprocess.CompletedProcess[str] | None = None
    for attempt in range(2):
        result = subprocess.run(
            ["gh", *arguments],
            cwd=ROOT,
            text=True,
            capture_output=True,
        )
        if result.returncode == 0:
            return result
        error = f"{result.stdout}\n{result.stderr}"
        if attempt == 0 and transient_network_error(error):
            time.sleep(2)
            continue
        break
    assert result is not None
    if check:
        fail(f"gh {' '.join(arguments)}: {result.stderr.strip() or result.stdout.strip()}")
    return result


def remote_json(repository: str, branch: str, path: str) -> dict[str, Any] | None:
    endpoint = f"repos/{repository}/contents/{path}?ref={branch}"
    result = run_gh(["api", endpoint], check=False)
    if result.returncode != 0:
        error = f"{result.stdout}\n{result.stderr}".casefold()
        if "http 404" in error:
            # A contents 404 can also mean inaccessible or an incomplete handoff.
            # Verify the repository is readable and the exact branch is absent.
            refs = run_gh(["api", f"repos/{repository}/git/matching-refs/heads/{branch}"])
            try:
                rows = json.loads(refs.stdout)
                if not isinstance(rows, list):
                    raise ValueError("expected a list of branch refs")
                branch_exists = any(row["ref"] == f"refs/heads/{branch}" for row in rows)
            except (ValueError, KeyError, TypeError) as exc:
                fail(f"cannot verify absence of {branch}:{path}: {exc}")
            if not branch_exists:
                return None
            # Some existing refs contain optional files. Check the branch tree
            # with a separate successful read before declaring the path absent.
            tree = run_gh(["api", f"repos/{repository}/git/trees/{branch}?recursive=1"])
            try:
                payload = json.loads(tree.stdout)
                if payload["truncated"]:
                    fail(f"cannot verify absence in truncated tree: {branch}:{path}")
                if not any(entry["path"] == path for entry in payload["tree"]):
                    return None
            except (ValueError, KeyError, TypeError) as exc:
                fail(f"cannot verify absence of {branch}:{path}: {exc}")
        fail(f"cannot inspect {branch}:{path}: {result.stderr.strip() or result.stdout.strip()}")
    try:
        envelope = json.loads(result.stdout)
        raw = base64.b64decode(str(envelope["content"]).replace("\n", ""))
        value = json.loads(raw)
    except (KeyError, ValueError, json.JSONDecodeError) as exc:
        fail(f"invalid JSON envelope at {branch}:{path}: {exc}")
    if not isinstance(value, dict):
        fail(f"remote JSON root must be an object: {branch}:{path}")
    return value


def valid_owner_heartbeat(
    value: dict[str, Any] | None,
    *,
    issue_date: str,
    role: str,
) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None
    if (
        value.get("contract") != OWNER_STATUS_CONTRACT
        or value.get("issue_date") != issue_date
        or value.get("role") != role
        or not isinstance(value.get("checked_at"), str)
        or value.get("outcome") not in OWNER_STATUS_OUTCOMES
    ):
        return None
    try:
        checked_at = datetime.fromisoformat(str(value["checked_at"]).replace("Z", "+00:00"))
    except ValueError:
        return None
    if checked_at.tzinfo is None or checked_at.astimezone(ZoneInfo("Asia/Tokyo")).date().isoformat()!=issue_date:
        return None
    return value


def verified_reader_receipt(row, issue):
    """Require two content hashes, a matching root hash and a real zoned observation."""
    if not isinstance(row, dict) or row.get("issue_date") != issue:
        return False
    files = row.get("verified_files_sha256")
    if not isinstance(files, dict):
        return False
    root, dated = files.get("index.html"), files.get(f"{issue}/index.html")
    if not all(isinstance(v, str) and re.fullmatch(r"[0-9a-f]{64}", v) for v in (root, dated)):
        return False
    if row.get("root_sha256") != root:
        return False
    try:
        observed = datetime.fromisoformat(row["confirmed_at"])
        day = datetime.strptime(issue, "%Y-%m-%d").date()
        return observed.tzinfo is not None and observed.astimezone(ZoneInfo("Asia/Tokyo")).date() >= day
    except (KeyError, ValueError, TypeError):
        return False


def complete_reader_receipt(row, issue):
    return (verified_reader_receipt(row, issue) and row.get("edition_complete") is True
            and type(row.get("pending_editorial_events")) is int and row["pending_editorial_events"] == 0)


def ontime_reader_receipt(row, issue):
    """Do not trust booleans alone: compare actual observation to the configured deadline."""
    if not complete_reader_receipt(row, issue) or row.get("confirmed_complete_by_deadline") is not True or row.get("confirmed_by_deadline") is not True:
        return False
    from publication_timing import load_policy
    policy = load_policy()
    zone = ZoneInfo(policy.timezone)
    day = datetime.strptime(issue, "%Y-%m-%d").date()
    observed = datetime.fromisoformat(row["confirmed_at"])
    return observed <= datetime.combine(day, policy.publication_deadline, zone)


def reader_version(row, issue):
    """An early receipt is not interchangeable with another reader/editor revision."""
    if not verified_reader_receipt(row, issue):
        return None
    files = row["verified_files_sha256"]
    if any(not isinstance(k,str) or not isinstance(v,str) or not re.fullmatch(r"[0-9a-f]{64}",v)
           for k,v in files.items()):
        return None
    physical = tuple(sorted(files.items()))
    chain = row.get("edition_chain")
    if chain is None:
        # Only legacy-to-legacy physical equality; never upgrade it to a
        # proof for a modern bound edition or a Vision-complete result.
        return ("legacy_reader_files",physical)
    if (not isinstance(chain,dict) or chain.get("issue_date")!=issue
            or chain.get("artifact_state")!="bound"):
        return None
    names = {"evidence.json","editor_packet.json","editor_review.json","issue.json"}
    binding = chain.get("artifact_binding")
    hashes = binding.get("sha256") if isinstance(binding,dict) else None
    if (not isinstance(hashes,dict) or binding.get("issue_date")!=issue or set(hashes)!=names
            or any(not isinstance(v,str) or not re.fullmatch(r"[0-9a-f]{64}",v) for v in hashes.values())):
        return None
    return ("bound_edition",physical,tuple(sorted(hashes.items())))


def _earliest(rows, issue, predicate):
    candidates = [datetime.fromisoformat(row["confirmed_at"]) for row in rows if predicate(row,issue)]
    return min(candidates).isoformat() if candidates else None


def release_status(current, feedback):
    """Distinguish first observation, current exact-version timing and editorial status."""
    issue = current.get("issue_date") if isinstance(current,dict) else None
    if not isinstance(issue,str) or not verified_reader_receipt(current,issue):
        return {"edition_complete":False,"pending_editorial_events":None,
                "confirmed_complete_by_deadline":False,"editor_current_version_ontime":False,"first_reader_seen_at":None,
                "first_editor_resolved_reader_seen_at":None}
    complete = complete_reader_receipt(current,issue)
    feedback = feedback if isinstance(feedback,dict) else {}
    history = feedback.get("reader_verifications")
    rows = [current,feedback.get("first_reader_verification"),*(history if isinstance(history,list) else [])]
    legacy_deadline_met=any(ontime_reader_receipt(row,issue) for row in rows)
    current_observed=datetime.fromisoformat(current["confirmed_at"])
    rows=[row for row in rows if verified_reader_receipt(row,issue)
          and datetime.fromisoformat(row["confirmed_at"])<=current_observed]
    version = reader_version(current,issue)
    current_revision_ontime = version is not None and any(
        ontime_reader_receipt(row,issue) and reader_version(row,issue)==version
        for row in rows
    )
    return {"edition_complete":complete,"pending_editorial_events":current.get("pending_editorial_events"),
            # Preserve existing control semantics until the advisory contract
            # earns a separate, authorized production cutover.
            "confirmed_complete_by_deadline":complete and legacy_deadline_met,
            "editor_current_version_ontime":complete and current_revision_ontime,
            "first_reader_seen_at":_earliest(rows,issue,verified_reader_receipt),
            "first_editor_resolved_reader_seen_at":_earliest(rows,issue,complete_reader_receipt)}


def vision_acceptance(current, status, coverage_work=None):
    """Already-proven deficits and unmeasured dimensions are never a pass."""
    chain = current.get("edition_chain") if isinstance(current,dict) else None
    chain = chain if isinstance(chain,dict) else {}
    coverage = chain.get("coverage")
    coverage_state = coverage.get("state") if isinstance(coverage,dict) else None
    failed, unknown = [], []
    if status.get("pending_editorial_events") is None:
        unknown.append("candidate_reconciliation")
    elif status["pending_editorial_events"] != 0:
        failed.append("unresolved_editorial_events")
    if coverage_state=="known_gaps":
        categories=coverage.get("categories")
        if isinstance(categories,dict) and any(isinstance(row,dict)
                and type(row.get("missing_official_results")) is int and row["missing_official_results"]>0
                for row in categories.values()):
            failed.append("known_unreported_official_results")
        unknown.append("internal_theme_coverage")
    elif coverage_state!="no_internal_gaps_reported":
        unknown.append("internal_theme_coverage")
    if isinstance(coverage_work,dict) and coverage_work.get("status")=="bound":
        categories=coverage_work.get("categories")
        if isinstance(categories,dict) and any(isinstance(row,dict) and
                (row.get("unresolved_query_observations") or row.get("unresolved_collected_body_urls"))
                for row in categories.values()):
            unknown.append("open_collection_or_body_work")
    if chain.get("artifact_state")!="bound":
        unknown.append("exact_edition_binding")
    issue = chain.get("issue_date")
    if not isinstance(issue,str) or not reader_version(current,issue):
        unknown.append("same_version_reader_receipt")
    if status.get("editor_current_version_ontime") is not True:
        unknown.append("editor_resolved_same_version_by_deadline")
    # No matching production attestation yet covers all official sources,
    # actual reader card provenance, and meaning-level quality for this issue.
    # A scoped independent comparison or a green publisher is not that proof.
    unknown.extend(("independent_all_mandatory_themes_and_results","semantic_accuracy_and_event_dedup"))
    return {"schema":"night-signal-vision-acceptance-v1",
            "state":"failed" if failed else "unverified",
            "accepted":False,"failed":failed,"unverified":unknown}


def published_independent_run_id(current, feedback):
    """Resume only a producer bound to the review behind the verified page."""
    issue = current.get("issue_date") if isinstance(current, dict) else None
    if not isinstance(issue, str) or not verified_reader_receipt(current, issue):
        return ""
    chain = current.get("edition_chain")
    binding = chain.get("artifact_binding") if isinstance(chain, dict) else None
    hashes = binding.get("sha256") if isinstance(binding, dict) else None
    if not isinstance(hashes, dict):
        return ""
    evidence, review = hashes.get("evidence.json"), hashes.get("editor_review.json")
    if not all(isinstance(x, str) and re.fullmatch(r"[0-9a-f]{64}", x)
               for x in (evidence, review)):
        return ""
    feedback = feedback if isinstance(feedback, dict) else {}
    history = feedback.get("release_attempts")
    rows = [*(history if isinstance(history, list) else []), feedback]
    ids = {
        str(row.get("independent_run_id")) for row in rows
        if isinstance(row, dict) and row.get("status") == "success"
        and row.get("release_verdict") in {"reader_verified_complete", "reader_verified_incomplete"}
        and row.get("submitted_evidence_sha256") == evidence
        and row.get("submitted_review_sha256") == review
        and re.fullmatch(r"[0-9]+", str(row.get("independent_run_id", "")))
    }
    return ids.pop() if len(ids) == 1 else ""


def verified_coverage_work(root, issue_date, reader_receipt):
    """Return work to do, not a coverage score, for this reader-verified edition."""
    from night_signal_coverage_triage import triage
    if not verified_reader_receipt(reader_receipt, issue_date):
        return {"status": "unverified_reader"}
    base = root / "state" / issue_date
    # The independent publication audit emitted the exact state hashes while
    # it checked the reader files. Don't diagnose a later or previous edition.
    chain = reader_receipt.get("edition_chain") or {}
    binding = chain.get("artifact_binding") or {}
    try:
        from hashlib import sha256
        actual_hash = sha256((base / "issue.json").read_bytes()).hexdigest()
        if actual_hash != (binding.get("sha256") or {}).get("issue.json"):
            return {"status": "unbound_reader_edition"}
        report = triage(base, root / "config" / "night_signal_coverage.json")
        if (report["issue_sha256"] != actual_hash
                or report["pending_events"] != reader_receipt.get("pending_editorial_events")):
            return {"status": "ledger_differs_from_reader"}
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return {"status": "coverage_ledger_unavailable", "error_type": type(exc).__name__}
    rows = {}
    for category, row in report["rows"].items():
        rows[category] = {
            "candidate_events": row["candidate_events"],
            "published_details": row["published_details"],
            "unresolved_query_observations": len(row["unresolved_query_observations"]),
            "unresolved_collected_body_urls": len(row["unresolved_collected_body_urls"] or []),
            "editorial_pending": row["editorial_pending"],
            "pending_work": [{k: w[k] for k in ("request_id", "event_id", "next_action")}
                             for w in row["pending_work"]],
        }
    return {"status": "bound", "issue_sha256": actual_hash,
            "evidence_sha256": report["evidence_sha256"], "categories": rows,
            "independent_coverage": "unmeasured"}


def publication_audit(issue_date: str) -> tuple[bool, str, dict]:

    result = subprocess.run(
        [sys.executable, "scripts/publication_audit.py", issue_date],
        cwd=ROOT,
        text=True,
        capture_output=True,
    )
    output = "\n".join(value for value in (result.stdout.strip(), result.stderr.strip()) if value)
    receipt = {}
    for line in result.stdout.splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and row.get("issue_date") == issue_date and row.get("root_sha256"):
            receipt = row
    return result.returncode == 0, output[-4000:], receipt


def write_github_output(path: Path, result: dict[str, Any]) -> None:
    values = {
        "stage": result["stage"],
        "published": str(bool(result["published"])).lower(),
        "edition_complete": str(bool(result.get("edition_complete"))).lower(),
        "confirmed_complete_by_deadline": str(bool(result.get("confirmed_complete_by_deadline"))).lower(),
        "recoverable": str(bool(result["recoverable"])).lower(),
        "needs_editor_action": str(bool(result["needs_editor_action"])).lower(),
        "activation_proven_today": str(bool(result["activation_proven_today"])).lower(),
        "recovery_attempt": str(result["recovery_attempt"]),
        "correction_attempt": str(result["correction_attempt"]),
    }
    with path.open("a", encoding="utf-8") as handle:
        for key, value in values.items():
            handle.write(f"{key}={value}\n")


def audit(issue_date: str, repository: str) -> dict[str, Any]:
    publication_verified, publication_output, current_receipt = publication_audit(issue_date)
    owner_heartbeats: dict[str, dict[str, Any]] = {}
    last_owner_dates = {}
    last_owner_outcomes = {}
    for role in ("primary", "recovery"):
        record = remote_json(repository, OWNER_STATUS_BRANCH, f"cloud-owner/{role}.json")
        recorded_date = str((record or {}).get("issue_date", ""))
        if re.fullmatch(r"20\d{2}-\d{2}-\d{2}", recorded_date) and valid_owner_heartbeat(
            record, issue_date=recorded_date, role=role
        ):
            last_owner_dates[role] = recorded_date
            last_owner_outcomes[role] = record.get("outcome", "")
        heartbeat = valid_owner_heartbeat(record, issue_date=issue_date, role=role)
        if heartbeat is not None:
            owner_heartbeats[role] = heartbeat
    if publication_verified:
        result = classify_state(
            publication_verified=True,
            evidence_ready=False,
            review=None,
            feedback=None,
            owner_heartbeats=owner_heartbeats,
            correction=None,
        )
        feedback = remote_json(repository, f"night-signal-feedback-{issue_date}", f"cloud-feedback/{issue_date}/status.json")
        result.update(release_status(current_receipt, feedback))
        result["coverage_work"] = verified_coverage_work(ROOT, issue_date, current_receipt)
        result["vision_acceptance"] = vision_acceptance(current_receipt, result, result["coverage_work"])
        from night_signal_vision_certification import certify_day
        history = (feedback or {}).get("vision_reader_verifications")
        if not isinstance(history,list):
            history = (feedback or {}).get("reader_verifications")
        result["vision_certification"] = certify_day(issue_date,
            [current_receipt,(feedback or {}).get("first_reader_verification"),
             *(history if isinstance(history,list) else [])],
            evaluated_at=datetime.now(ZoneInfo("Asia/Tokyo")),scope_plan_sha=None)
        result["published_independent_run_id"] = published_independent_run_id(current_receipt, feedback)
        # An interactive correction is not an independent editor checkpoint.
        # Never reuse an old model artifact to undo a reader-verified correction.
        review_path = ROOT / "state" / issue_date / "editor_review.json"
        if review_path.is_file():
            try:
                result["operator_corrected"] = bool(json.loads(review_path.read_text()).get("operator_correction"))
            except (OSError, ValueError):
                result["operator_corrected"] = True
        if result.get("operator_corrected"):
            result["published_independent_run_id"] = ""
        result.update({"issue_date": issue_date, "repository": repository,
                       "publication_audit_tail": publication_output, "reader_receipt": current_receipt,
                       "edition_chain": current_receipt.get("edition_chain")})
        return result
    evidence = remote_json(
        repository,
        f"night-signal-evidence-{issue_date}",
        f"cloud-evidence/{issue_date}/manifest.json",
    )
    review = remote_json(
        repository,
        f"night-signal-review-{issue_date}",
        f"cloud-review/{issue_date}/editor_review.json",
    )
    feedback = remote_json(
        repository,
        f"night-signal-feedback-{issue_date}",
        f"cloud-feedback/{issue_date}/status.json",
    )
    correction = remote_json(
        repository,
        f"night-signal-review-{issue_date}",
        f"cloud-review/{issue_date}/editor_correction.json",
    )
    result = classify_state(
        publication_verified=publication_verified,
        evidence_ready=isinstance(evidence, dict),
        review=review,
        feedback=feedback,
        owner_heartbeats=owner_heartbeats,
        correction=correction,
    )
    result.update(
        {
            "issue_date": issue_date,
            "repository": repository,
            "publication_audit_tail": publication_output,
        }
    )
    result.update(release_status({}, None))
    result["vision_acceptance"] = vision_acceptance({}, result)
    from night_signal_vision_certification import certify_day
    result["vision_certification"] = certify_day(issue_date,[],
        evaluated_at=datetime.now(ZoneInfo("Asia/Tokyo")),scope_plan_sha=None)
    from night_signal_edition_chain import report as edition_chain_report
    result["edition_chain"] = (current_receipt.get("edition_chain")
                               or edition_chain_report(ROOT / "state" / issue_date, issue_date))
    # Independent reviews have no Web-owner review branch. Preserve their
    # actual publication failure rather than misclassifying them as no review.
    failure = feedback or {}
    result["headline_repair_run_id"] = (
        str(failure.get("workflow_run_id", ""))
        if failure.get("status") == "failed" and failure.get("failed_stage") == "gates"
        and "headings are not reader-facing:" in str(failure.get("validator_log_tail", ""))
        else ""
    )
    result["headline_repair_editor_id"] = str(failure.get("independent_run_id", "")) if result["headline_repair_run_id"] else ""
    repairable_failure = (
        result.get("independent_review_quality_failed")
        and failure.get("submitted_review_sha256")
        and failure.get("submitted_evidence_sha256")
        and (result["headline_repair_run_id"]
             or (failure.get("failed_stage") == "apply" and failure.get("rejected_requests")))
    )
    result["scoped_repair_run_id"] = str(failure.get("workflow_run_id", "")) if repairable_failure else ""
    result["scoped_repair_editor_id"] = str(failure.get("independent_run_id", "")) if repairable_failure else ""
    result["last_owner_issue_dates"] = last_owner_dates
    result["last_owner_outcomes"] = last_owner_outcomes
    return result


def self_test() -> None:
    late = {"issue_date": "2099-01-01", "root_sha256": "a"*64, "edition_complete": True,
            "verified_files_sha256": {"index.html":"a"*64,"2099-01-01/index.html":"b"*64},
            "pending_editorial_events": 0, "confirmed_by_deadline": False,
            "confirmed_complete_by_deadline": False, "confirmed_at":"2099-01-01T19:01:00+09:00"}
    early = {**late, "confirmed_by_deadline": True, "confirmed_complete_by_deadline": True,
             "confirmed_at":"2099-01-01T18:59:00+09:00"}
    partial = {**early, "edition_complete": False, "pending_editorial_events": 4}
    assert not ontime_reader_receipt({**early,"confirmed_at":late["confirmed_at"]}, "2099-01-01")
    assert not ontime_reader_receipt({**early,"confirmed_at":"2099-01-01T18:59:00"}, "2099-01-01")
    assert not ontime_reader_receipt({**early,"pending_editorial_events":1}, "2099-01-01")
    assert not ontime_reader_receipt({**early,"root_sha256":"c"*64}, "2099-01-01")
    assert not ontime_reader_receipt({**early,"verified_files_sha256":{"index.html":"a"*64}}, "2099-01-01")
    assert not ontime_reader_receipt({**early,"confirmed_at":"2098-12-31T18:59:00+09:00"}, "2099-01-01")
    assert not release_status(late, {"first_reader_verification": partial})["confirmed_complete_by_deadline"]
    assert release_status(late, {"first_reader_verification": early})["confirmed_complete_by_deadline"]
    assert not release_status(partial, {"first_reader_verification": early})["edition_complete"]
    assert not release_status(late, None)["confirmed_complete_by_deadline"]
    published_review = {**partial, "edition_chain": {"artifact_binding": {"sha256": {
        "evidence.json": "1" * 64, "editor_review.json": "2" * 64,
    }}}}
    verified_attempt = {"status": "success", "release_verdict": "reader_verified_incomplete",
                        "independent_run_id": "41", "submitted_evidence_sha256": "1" * 64,
                        "submitted_review_sha256": "2" * 64}
    unchanged_attempt = {**verified_attempt, "release_verdict": "not_reader_verified",
                         "independent_run_id": "42"}
    assert published_independent_run_id(published_review, {
        **unchanged_attempt, "release_attempts": [verified_attempt],
    }) == "41"
    assert not published_independent_run_id(published_review, unchanged_attempt)
    assert not published_independent_run_id(published_review, {
        **verified_attempt, "submitted_review_sha256": "3" * 64,
    })
    assert not published_independent_run_id(published_review, {
        **verified_attempt, "release_attempts": [{**verified_attempt, "independent_run_id": "43"}],
    })
    if not transient_network_error(
        "error connecting to api.github.com; check your internet connection"
    ):
        fail("GitHub CLI connection failures are not retried once")
    missing = classify_state(
        publication_verified=False,
        evidence_ready=True,
        review=None,
        feedback=None,
        owner_heartbeats={},
    )
    if missing["stage"] != "review_missing_owner_heartbeat_missing":
        fail("missing Web owner was not classified")
    not_published = classify_state(
        publication_verified=False, evidence_ready=True, review=None,
        feedback={"status": "success", "release_verdict": "not_reader_verified"},
        owner_heartbeats={},
    )
    if not_published["stage"] != "publication_not_reader_verified" or not_published["recoverable"]:
        fail("green workflow without reader proof created a retry or completion")
    started = classify_state(
        publication_verified=False,
        evidence_ready=True,
        review=None,
        feedback=None,
        owner_heartbeats={
            "primary": {
                "outcome": "started",
                "checked_at": "2099-01-01T17:50:00+09:00",
            }
        },
    )
    if started["stage"] != "review_missing_after_owner_heartbeat":
        fail("started Web owner heartbeat was not classified")
    ready = classify_state(
        publication_verified=False,
        evidence_ready=True,
        review={
            "cloud_handoff": {
                "execution_surface": "chatgpt-web-scheduled-task",
                "recovery_attempt": 0,
            }
        },
        feedback=None,
        owner_heartbeats={},
    )
    if ready["stage"] != "review_ready_publication_missing" or not ready["recoverable"]:
        fail("missing review trigger was not recoverable")
    exhausted = classify_state(
        publication_verified=False,
        evidence_ready=True,
        review={"cloud_handoff": {"recovery_attempt": 1}},
        feedback={"status": "failed", "failed_stage": "pages", "recovery_attempt": 1},
        owner_heartbeats={},
    )
    if exhausted["stage"] != "deterministic_recovery_exhausted" or exhausted["recoverable"]:
        fail("bounded recovery exhaustion was not enforced")
    correction = classify_state(
        publication_verified=False,
        evidence_ready=True,
        review={"cloud_handoff": {}},
        feedback={"status": "failed", "failed_stage": "apply"},
        owner_heartbeats={},
    )
    if correction["stage"] != "review_correction_required" or not correction["needs_editor_action"]:
        fail("review correction was mistaken for deterministic recovery")
    correction_exhausted = classify_state(
        publication_verified=False,
        evidence_ready=True,
        review={"cloud_handoff": {}},
        feedback={"status": "failed", "failed_stage": "apply"},
        owner_heartbeats={},
        correction={"cloud_handoff": {"correction_attempt": 1}},
    )
    if correction_exhausted["stage"] != "review_correction_exhausted":
        fail("bounded review correction exhaustion was not enforced")
    published = classify_state(
        publication_verified=True,
        evidence_ready=False,
        review=None,
        feedback=None,
        owner_heartbeats={},
    )
    if published["stage"] != "published_verified":
        fail("verified publication did not short-circuit")
    published_with_activation = classify_state(
        publication_verified=True,
        evidence_ready=False,
        review=None,
        feedback=None,
        owner_heartbeats={
            "primary": {
                "outcome": "review_submitted",
            }
        },
    )
    if not published_with_activation["activation_proven_today"]:
        fail("published state discarded current Web-owner activation proof")
    print("NIGHT SIGNAL OPERATIONAL AUDIT SELF-TEST PASSED")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("issue_date", nargs="?", default="")
    parser.add_argument(
        "--repository",
        default=os.getenv("GITHUB_REPOSITORY", "dq9zt6jpc2-a11y/night-signal"),
    )
    parser.add_argument("--github-output", type=Path)
    parser.add_argument("--report-only", action="store_true")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        self_test()
        return 0
    if not valid_issue_date(args.issue_date):
        fail("issue_date must use YYYY-MM-DD")
    result = audit(args.issue_date, args.repository)
    if args.github_output:
        write_github_output(args.github_output, result)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if not args.report_only and not result["published"]:
        fail(f"{result['stage']}: {result['reason']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
