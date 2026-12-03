"""Collect release evidence without recollection, inference or publication."""
import argparse
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

from night_signal_archive_backlog_audit import reconcile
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
        "edition_complete": audit.get("edition_complete") is True,
        "confirmed_complete_by_deadline": audit.get("confirmed_complete_by_deadline") is True,
        "reader_receipt": audit.get("reader_receipt"),
        "pending_editorial_events": audit.get("pending_editorial_events"),
        "collection": collection_measurement(repo, issue, digest),
        "independent_editor": exact_review_metrics(repo, issue, digest, editor_id) if digest else None,
        "historical_backlog": backlog,
        "independent_material_coverage": "separate_external_audit_required",
        "paired_token_comparison": "requires_matched_measured_receipts",
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    modes = cli.add_mutually_exclusive_group(required=True)
    modes.add_argument("--audit", type=Path)
    modes.add_argument("--compare", type=Path, nargs=2)
    args = cli.parse_args()
    result = (comparison(*(load(path) for path in args.compare)) if args.compare
              else daily(ROOT, load(args.audit), os.environ["GITHUB_REPOSITORY"]))
    print(json.dumps(result, ensure_ascii=False, indent=2))
