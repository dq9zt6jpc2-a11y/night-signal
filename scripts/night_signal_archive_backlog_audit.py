#!/usr/bin/env python3
"""Read-only reconciliation of the fixed historical backlog with reader receipts.

An installed build without a reader receipt, a stale receipt, or a missing old
review is never counted as a resolution. This is not a coverage or SLA audit.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from datetime import date, datetime
from pathlib import Path

BASELINE = Path("archive-recovery/backlog-2026-12-02.json")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def event_keys(rows, req, ev):
    keys = {(r[req], r[ev]) for r in rows}
    if len(keys) != len(rows) or any(not all(isinstance(v, str) and v for v in k) for k in keys):
        raise ValueError("duplicate or invalid candidate identity")
    return keys


def reconcile(root, baseline=BASELINE):
    root = Path(root)
    manifest = read(root / baseline)
    if manifest.get("contract") != "night-signal-archive-recovery-backlog-v1":
        raise ValueError("unexpected backlog contract")
    results = []
    seen = set()
    for row in manifest["dates"]:
        issue = row["date"]
        if date.fromisoformat(issue).isoformat() != issue or issue in seen:
            raise ValueError("duplicate or invalid date")
        seen.add(issue)
        original = event_keys(row["pending"], "request", "event")
        remaining = original.copy()
        status = "baseline_pending" if original else "baseline_no_pending"
        error = None
        dest = root / "archive-recovery/corrected" / issue
        if dest.exists():
            try:
                p = dest / "issue.json"
                corrected = read(p)
                pre = read(dest / "preflight.json")
                receipt = read(dest / "reader-verification.json")
                keys = event_keys(corrected.get("pending_editorial_events", []), "request_id", "event_id")
                if not keys < original:
                    raise ValueError("corrected pending identities not strict subset of original")
                digest = hashlib.sha256(p.read_bytes()).hexdigest()
                if not (
                    corrected["issue_date"] == pre["issue_date"] == receipt["issue_date"] == issue
                    and pre["source_commit"] == row["original_review_commit"]
                    and pre["previous_pending"] == len(original)
                    and pre["remaining_pending"] == len(keys)
                    and pre["corrected_cards"] == len(corrected["cards"])
                    and pre["archive_render_verified"] is True
                    and receipt["reader_publication_verified"] is True
                    and receipt["issue_sha256"] == digest
                    and date.fromisoformat(receipt["latest_issue"]) > date.fromisoformat(issue)
                    and datetime.fromisoformat(receipt["verified_at_jst"]).utcoffset() is not None
                    and int(receipt["workflow_run_id"]) > 0
                    and int(receipt["pages_run_id"]) > 0
                ):
                    raise ValueError("missing or inconsistent exact reader evidence")
                files = receipt["verified_files"]
                prefix = f"corrections/{issue}/"
                site = root / "site" / "corrections" / issue
                expected = {p.relative_to(root / "site").as_posix() for p in site.rglob("*")
                            if p.is_file() and p.suffix in {".html", ".css"}}
                if (len(files) != len(set(files)) or receipt["verified_pages"] != len(files)
                    or {prefix + "index.html", prefix + "correction.html"} - expected
                    or expected != {f for f in files if f.startswith(prefix)}):
                    raise ValueError("reader receipt does not cover persistent article pages")
                remaining = keys
                status = "reader_verified"
            except (OSError, ValueError, KeyError, TypeError) as exc:
                status = "unverified_correction"
                error = str(exc)
        resolved = original - remaining
        results.append({"date": issue, "baseline_pending": len(original),
                        "reader_verified_resolved": len(resolved),
                        "remaining_without_reader_proof": len(remaining),
                        "status": status, "error": error,
                        "remaining_ids": [{"request_id": r, "event_id": e} for r,e in sorted(remaining)]})
    total = sum(x["baseline_pending"] for x in results)
    if total != manifest["pending_count"]:
        raise ValueError("original backlog total mismatch")
    older = manifest["older_review_audit"]
    older_unknown = [r["d"] for r in older if not isinstance(r.get("counts"), dict)]
    older_pending = [{"date": r["d"], "pending_validation": int(r["counts"].get("pending_validation", 0))}
                     for r in older if isinstance(r.get("counts"), dict) and r["counts"].get("pending_validation", 0)]
    unresolved = sum(r["remaining_without_reader_proof"] for r in results)
    return {"contract": "night-signal-archive-backlog-status-v1",
            "scope": str(baseline), "baseline_pending": total,
            "reader_verified_resolved": total - unresolved,
            "remaining_without_reader_proof": unresolved,
            "older_review_unavailable": older_unknown, "older_review_pending": older_pending,
            "all_known_backlog_reader_verified": unresolved == 0 and not older_pending,
            "all_audited_history_complete": unresolved == 0 and not older_pending and not older_unknown,
            "dates": results}


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("repo", type=Path, nargs="?", default=Path("."))
    p.add_argument("--require-complete", action="store_true")
    p.add_argument("--baseline", type=Path, default=BASELINE)
    args = p.parse_args()
    report = reconcile(args.repo, args.baseline)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.require_complete and not report["all_audited_history_complete"]:
        raise SystemExit(1)
