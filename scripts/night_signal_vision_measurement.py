"""Collect release evidence without recollection, inference or publication."""
import argparse
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

from night_signal_archive_backlog_audit import reconcile
from night_signal_independent_coverage import from_sealed as independent_index_audit
from night_signal_operational_audit import remote_json
from night_signal_review_artifact import artifact_run_ids
from publication_timing import ROOT


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def download(repo, run_id, workflow, artifact_name, filename):
    if not re.fullmatch(r"[1-9][0-9]*", str(run_id)):
        return None
    try:
        run = json.loads(subprocess.check_output(
            ["gh", "api", f"repos/{repo}/actions/runs/{run_id}"], stderr=subprocess.DEVNULL, timeout=12))
        if (run.get("path") != f".github/workflows/{workflow}" or run.get("head_branch") != "main"
                or (run.get("head_repository") or {}).get("full_name") != repo
                or run.get("status") != "completed" or type(run.get("run_attempt")) is not int):
            return None
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["gh", "run", "download", str(run_id), "--repo", repo,
                            "--name", artifact_name(run["run_attempt"]), "--dir", tmp],
                           check=True, capture_output=True, timeout=18)
            return load(Path(tmp) / filename)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def collection_measurement(repo, issue, digest):
    if not digest:
        return None
    try:
        candidates = artifact_run_ids(issue)
    except SystemExit:
        return None
    # Scheduled audit has no effect on the live publication or collection.
    for run_id in dict.fromkeys(candidates[:2]):
        row = download(repo, run_id, "unattended-collection.yml",
                       lambda n: f"night-signal-source-diagnostics-{issue}-{run_id}-{n}",
                       "collection_efficiency.json")
        if row and row.get("issue_date") == issue and row.get("evidence_sha256") == digest:
            return {**row, "run_id": str(run_id)}
    return None


def exact_review_metrics(repo, issue, digest, run_id):
    row = download(repo, run_id, "independent-editor-trial.yml",
                   lambda n: f"independent-editor-diagnostics-{run_id}-{n}",
                   "efficiency_receipt.json")
    if (row and row.get("issue_date") == issue and row.get("evidence_sha256") == digest
            and row.get("run_id") == run_id):
        return row
    return None


def comparison(old, new):
    identity_fields = ("issue_date", "packet_sha256", "evidence_sha256",
                       "validated_decisions_sha256")
    metrics = ("prompt_tokens", "completion_tokens", "calls_started", "review_elapsed_seconds")
    if any(old.get(key) != new.get(key) or not old.get(key) for key in identity_fields):
        return {"status": "unproven", "reason": "different_or_missing_workload_or_validated_decisions"}
    if any(row.get("validated_review") is not True or row.get("measured") is not True
           or row.get("mode") != "full" or row.get("pending_events") != 0 for row in (old, new)):
        return {"status": "unproven", "reason": "unmeasured_incomplete_or_noncomparable_execution"}
    if (not old.get("run_id") or old.get("run_id") == new.get("run_id")
            or any(type(row.get(key)) not in (int, float) or row[key] < 0
                   for row in (old, new) for key in metrics)):
        return {"status": "unproven", "reason": "missing_or_invalid_measurement"}
    return {"status": "measured", "before": {k: old[k] for k in metrics},
            "after": {k: new[k] for k in metrics}, "delta": {k: new[k] - old[k] for k in metrics}}



OPENAI_SCOPES = frozenset({"gpt", "work", "codex"})
SHA256 = re.compile(r"[a-f0-9]{64}")

def openai_usage(manifest, incoming):
    """Compare actual gross token use, without treating a missing export as zero.

    The manifest is independently assembled from start/end scope receipts (even
    a scope known to be idle needs an explicit empty entry). The incoming
    export must be measured, cover every expected operation, and bind to the
    same frozen edition. Retries have distinct IDs. Cache is a subset of input.
    """
    unknown = {"status": "unmeasured", "prompt_tokens": None, "completion_tokens": None}
    if not isinstance(manifest, dict) or not isinstance(incoming, dict):
        return unknown
    binding = ("issue_date","packet_sha256","evidence_sha256","validated_decisions_sha256")
    if (not re.fullmatch(r"20\d{2}-\d{2}-\d{2}", str(manifest.get("issue_date")))
            or any(not SHA256.fullmatch(str(manifest.get(k))) for k in binding[1:])
            or any(manifest.get(k) != incoming.get(k) for k in binding)):
        return unknown
    scopes = manifest.get("closed_scopes")
    if not isinstance(scopes, dict) or set(scopes) != OPENAI_SCOPES:
        return unknown
    by_key = set()
    for scope, operations in scopes.items():
        if not isinstance(operations,list) or any(not isinstance(v,str) or not v for v in operations):
            return unknown
        if len(set(operations)) != len(operations):
            return unknown
        by_key |= {(scope,operation) for operation in operations}
    # Work may call Codex: a provider request may have exactly one canonical ID
    # across all surfaces. Duplicate accounting is rejected, not double-counted.
    if len({v for _,v in by_key}) != len(by_key):
        return unknown
    rows = incoming.get("operations")
    if not isinstance(rows, list):
        return unknown
    seen = set()
    totals = dict(prompt_tokens=0,completion_tokens=0,cached_prompt_tokens=0)
    for op in rows:
        if (not isinstance(op,dict) or op.get("provider")!="openai" or op.get("measured") is not True
                or not isinstance(op.get("surface"),str) or not isinstance(op.get("operation_id"),str)):
            return unknown
        key = (op["surface"],op["operation_id"])
        if key not in by_key or key in seen:
            return unknown
        if any(type(op.get(k)) is not int or op[k] < 0 for k in totals):
            return unknown
        if op["cached_prompt_tokens"] > op["prompt_tokens"]:
            return unknown
        seen.add(key)
        for k in totals:
            totals[k] += op[k]
    if seen != by_key:
        return unknown
    return {"status":"measured", **totals,
            "gross_tokens":totals["prompt_tokens"]+totals["completion_tokens"],
            "operations":len(seen)}

def openai_usage_comparison(old_manifest, old_export, new_manifest, new_export):
    old, new = openai_usage(old_manifest,old_export),openai_usage(new_manifest,new_export)
    dimensions = ("issue_date","packet_sha256","evidence_sha256","validated_decisions_sha256")
    if (old["status"] != "measured" or new["status"] != "measured"
            or any(old_manifest.get(k)!=new_manifest.get(k) for k in dimensions)
            or not old_manifest.get("run_id") or not new_manifest.get("run_id")
            or old_manifest["run_id"] == new_manifest["run_id"]
            or old_manifest["run_id"] != old_export.get("run_id")
            or new_manifest["run_id"] != new_export.get("run_id")):
        return {"status":"unproven","before":old,"after":new}
    return {"status":"measured","before":old,"after":new,"delta_gross_tokens":new["gross_tokens"]-old["gross_tokens"]}


def coverage_exposure(root, issue):
    """Historical search gaps are not missed articles or reader receipts."""
    from datetime import date, timedelta
    days, recurring = {}, {}
    for age in range(7):
        key = (date.fromisoformat(issue) - timedelta(days=age)).isoformat()
        try:
            doc = load(root / "state" / key / "eval_report.json")
            queries = doc["metrics"]["unresolved_queries"]
            diagnostics = doc["source_diagnostics"]
            if (doc["issue_date"] != key or not isinstance(queries, list)
                    or not isinstance(diagnostics, dict) or not diagnostics
                    or len(diagnostics) != doc["metrics"]["categories"]):
                raise ValueError
            gaps = set()
            for label, row in diagnostics.items():
                topics = row["weak_material_topics"]
                if not isinstance(topics, list) or not all(isinstance(t, str) and t for t in topics):
                    raise ValueError
                gaps.update((label, t) for t in topics)
        except (OSError, ValueError, KeyError, TypeError):
            days[key] = {"status": "unverified"}
            continue
        days[key] = {"status": "review_required" if queries or gaps else "no_recorded_gap",
                     "unresolved_queries": len(queries), "weak_topics": len(gaps)}
        for gap in gaps:
            recurring.setdefault(gap, []).append(key)
    return {"certifies_coverage": False, "days": days,
            "repeated_weak_topics": [
                {"category": label, "topic": topic, "dates": dates}
                for (label, topic), dates in sorted(recurring.items(), key=lambda x: (-len(x[1]), x[0]))
                if len(dates) > 1]}


def pending_breakdown(path, issue, digest):
    """Only classify the bound edition's own pending records. Never infer zero."""
    try:
        doc = json.loads(path.read_bytes())
        manifest = doc["coverage_manifest"]
        rows = doc["pending_editorial_events"]
        if (not digest or doc["issue_date"] != issue or manifest["date"] != issue
                or manifest["evidence_sha256"] != digest or not isinstance(rows, list)):
            raise ValueError
        seen, groups = set(), {}
        for row in rows:
            category, reason = row["category"], row["reason"]
            key = (row["request_id"], row["event_id"])
            if not all(isinstance(s, str) and s.strip() for s in (*key, category, reason)) or key in seen:
                raise ValueError
            seen.add(key)
            group = groups.setdefault(category, {"source_recovery": 0, "other_pending": 0})
            group["source_recovery" if reason.startswith("source_recovery_required:")
                  else "other_pending"] += 1
        return {"status": "pending" if rows else "none_recorded", "total": len(rows),
                "by_category": groups}
    except (OSError, TypeError, ValueError, KeyError):
        return {"status": "unverified", "total": None}


def daily(root, audit, repo):
    issue = audit["issue_date"]
    if not re.fullmatch(r"20\d{2}-\d{2}-\d{2}", issue):
        raise ValueError("invalid audit issue")
    try:
        issue_doc = load(root / "state" / issue / "issue.json")
        digest = issue_doc.get("coverage_manifest", {}).get("evidence_sha256")
    except FileNotFoundError:
        # A failed edition can still have a sealed, measurable collection.
        handoff = remote_json(repo, f"night-signal-evidence-{issue}", f"cloud-evidence/{issue}/manifest.json")
        digest = (handoff or {}).get("evidence_sha256")
    editor_id = audit.get("published_independent_run_id") or audit.get("scoped_repair_editor_id")
    backlog = {}
    for path in sorted((root / "archive-recovery").glob("backlog-*.json")):
        report = reconcile(root, path)
        backlog[path.name] = {key: report[key] for key in (
            "baseline_pending", "reader_verified_resolved", "remaining_without_reader_proof",
            "older_review_unavailable", "older_review_pending")}
    return {
        "issue_date": issue,
        "stage": audit.get("stage"),
        "coverage_exposure": coverage_exposure(root, issue),
        "pending_by_origin": pending_breakdown(root / "state" / issue / "issue.json", issue, digest),
        "edition_complete": audit.get("edition_complete") is True,
        "editor_resolved": audit.get("edition_complete") is True,
        "first_reader_seen_at": audit.get("first_reader_seen_at"),
        "first_editor_resolved_reader_seen_at": audit.get("first_editor_resolved_reader_seen_at"),
        "vision_acceptance": audit.get("vision_acceptance"),
        "vision_certification": audit.get("vision_certification"),
        "confirmed_complete_by_deadline": audit.get("confirmed_complete_by_deadline") is True,
        "reader_receipt": audit.get("reader_receipt"),
        "pending_editorial_events": audit.get("pending_editorial_events"),
        "collection": collection_measurement(repo, issue, digest),
        "independent_editor": exact_review_metrics(repo, issue, digest, editor_id) if digest else None,
        "historical_backlog": backlog,
        "independent_material_coverage": "separate_external_audit_required",
        "independent_official_index": independent_index_audit(root, issue, digest),
        "paired_token_comparison": "requires_matched_measured_receipts",
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    modes = cli.add_mutually_exclusive_group(required=True)
    modes.add_argument("--audit", type=Path)
    modes.add_argument("--compare", type=Path, nargs=2)
    modes.add_argument("--compare-openai", type=Path, nargs=4, metavar=("OLD_MANIFEST","OLD_EXPORT","NEW_MANIFEST","NEW_EXPORT"))
    args = cli.parse_args()
    if args.compare_openai:
        result = openai_usage_comparison(*(load(path) for path in args.compare_openai))
    elif args.compare:
        result = comparison(*(load(path) for path in args.compare))
    else:
        result = daily(ROOT, load(args.audit), os.environ["GITHUB_REPOSITORY"])
        try:
            from night_signal_theme_review import review
            doc = load(ROOT / "state" / result["issue_date"] / "issue.json")
            if doc["issue_date"] != result["issue_date"]:
                raise ValueError("date mismatch")
            result["theme_review"] = review(doc)
        except Exception as exc:
            result["theme_review"] = {"certifies_coverage": False, "error": type(exc).__name__}

    print(json.dumps(result, ensure_ascii=False, indent=2))
