#!/usr/bin/env python3
"""Restore or create one final Evidence artifact without duplicate dispatches."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import publication_timing


ROOT = Path(__file__).resolve().parents[1]
STATE_ROOT = ROOT / "state"
WORKFLOW = "unattended-collection.yml"
JST = ZoneInfo("Asia/Tokyo")
NETWORK_ERRORS = (
    "could not resolve host",
    "connection reset",
    "connection timed out",
    "error connecting to api.github.com",
    "temporary failure",
)


def fail(message: str) -> None:
    print(f"NIGHT SIGNAL ARTIFACT FAILED: {message}", file=__import__("sys").stderr)
    raise SystemExit(1)


def run_gh(arguments: list[str], *, capture: bool = True) -> subprocess.CompletedProcess[str]:
    result: subprocess.CompletedProcess[str] | None = None
    for attempt in range(2):
        result = subprocess.run(
            ["gh", *arguments],
            cwd=ROOT,
            text=True,
            capture_output=True,
        )
        if result.returncode == 0:
            if not capture:
                if result.stdout:
                    print(result.stdout, end="")
                if result.stderr:
                    print(result.stderr, end="", file=__import__("sys").stderr)
            return result
        error = f"{result.stdout}\n{result.stderr}".casefold()
        if attempt == 0 and any(marker in error for marker in NETWORK_ERRORS):
            continue
        break
    assert result is not None
    fail(f"gh {' '.join(arguments)}: {result.stderr.strip() or result.stdout.strip()}")


def list_runs() -> list[dict[str, Any]]:
    result = run_gh(
        [
            "run",
            "list",
            "--workflow",
            WORKFLOW,
            "--branch",
            "main",
            "--limit",
            "12",
            "--json",
            "databaseId,status,conclusion,createdAt,headSha,event",
        ]
    )
    value = json.loads(result.stdout)
    if not isinstance(value, list):
        fail("gh run list did not return an array")
    return [entry for entry in value if isinstance(entry, dict)]


def run_created_on_issue_date(run: dict[str, Any], issue_date: str) -> bool:
    try:
        created = datetime.fromisoformat(str(run["createdAt"]).replace("Z", "+00:00"))
    except (KeyError, ValueError):
        return False
    return created.astimezone(JST).date().isoformat() == issue_date


def current_runs(runs: list[dict[str, Any]], issue_date: str) -> list[dict[str, Any]]:
    return [run for run in runs if run_created_on_issue_date(run, issue_date)]


def active_run_id(runs: list[dict[str, Any]], issue_date: str) -> int | None:
    active = [
        run
        for run in current_runs(runs, issue_date)
        if run.get("status") in {"queued", "in_progress", "pending", "waiting"}
    ]
    if not active:
        return None
    return int(active[0]["databaseId"])


def successful_run_ids(runs: list[dict[str, Any]], issue_date: str) -> list[int]:
    return [
        int(run["databaseId"])
        for run in current_runs(runs, issue_date)
        if run.get("status") == "completed" and run.get("conclusion") == "success"
    ]


def artifact_inventory_run_ids(
    issue_date: str,
    artifacts: list[dict[str, Any]],
) -> list[int]:
    artifact_name = f"night-signal-state-{issue_date}"
    candidates: list[tuple[str, int]] = []
    for artifact in artifacts:
        if not isinstance(artifact, dict) or artifact.get("expired") is True:
            continue
        workflow_run = artifact.get("workflow_run")
        if not isinstance(workflow_run, dict):
            continue
        try:
            run_id = int(workflow_run.get("id", 0))
        except (TypeError, ValueError):
            continue
        if (
            run_id > 0
            and artifact.get("name") == artifact_name
            and workflow_run.get("head_branch") == "main"
        ):
            candidates.append((str(artifact.get("created_at", "")), run_id))
    return [run_id for _, run_id in sorted(candidates, reverse=True)]


def artifact_run_ids(issue_date: str) -> list[int]:
    repository = os.getenv("GITHUB_REPOSITORY", "").strip()
    if not repository:
        repository = run_gh(
            ["repo", "view", "--json", "nameWithOwner", "--jq", ".nameWithOwner"]
        ).stdout.strip()
    artifact_name = f"night-signal-state-{issue_date}"
    result = run_gh(
        [
            "api",
            f"repos/{repository}/actions/artifacts?per_page=100&name={artifact_name}",
        ]
    )
    try:
        value = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        fail(f"cannot parse Actions artifact inventory: {exc}")
    artifacts = value.get("artifacts") if isinstance(value, dict) else None
    if not isinstance(artifacts, list):
        fail("Actions artifact inventory has no artifacts array")
    return artifact_inventory_run_ids(
        issue_date,
        [item for item in artifacts if isinstance(item, dict)],
    )


def validate_download(directory: Path, issue_date: str) -> tuple[Path, Path, Path | None]:
    evidence_path = directory / "evidence.json"
    packet_path = directory / "editor_packet.json"
    eval_path = directory / "eval_report.json"
    try:
        evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
        packet = json.loads(packet_path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError) as exc:
        raise ValueError(str(exc)) from exc
    if evidence.get("issue_date") != issue_date or packet.get("issue_date") != issue_date:
        raise ValueError("artifact issue date does not match")
    checked = datetime.fromisoformat(str(evidence.get("checked_at_jst")))
    final_not_before = publication_timing.load_policy().final_collection_not_before
    if checked.tzinfo is None or checked.astimezone(JST).date().isoformat() != issue_date:
        raise ValueError("artifact collection date does not match issue date")
    if checked.astimezone(JST).time() < final_not_before:
        raise ValueError(
            "artifact is not final Evidence from "
            f"{final_not_before.strftime('%H:%M')} JST or later"
        )
    actual_hash = hashlib.sha256(evidence_path.read_bytes()).hexdigest()
    if packet.get("evidence_sha256") != actual_hash:
        raise ValueError("packet and Evidence hashes differ")
    if packet.get("contract") != "codex-plus-editor-v2":
        raise ValueError("artifact uses an unknown Plus review contract")
    return evidence_path, packet_path, eval_path if eval_path.exists() else None


def local_final_status(directory: Path, issue_date: str) -> int:
    """Return 0 for final Evidence, 2 for an early snapshot, 1 for invalid data."""
    try:
        evidence = json.loads((directory / "evidence.json").read_text(encoding="utf-8"))
        checked = datetime.fromisoformat(str(evidence.get("checked_at_jst")))
        if checked.tzinfo is None or checked.astimezone(JST).date().isoformat() != issue_date:
            raise ValueError("checked_at_jst does not match issue date")
        if checked.astimezone(JST).time() < publication_timing.load_policy().final_collection_not_before:
            print("Evidence is preliminary; final collection window has not started")
            return 2
        validate_download(directory, issue_date)
    except (FileNotFoundError, json.JSONDecodeError, ValueError) as exc:
        print(f"Invalid final Evidence: {exc}", file=__import__("sys").stderr)
        return 1
    print("Final Evidence and editor packet validated")
    return 0


def stage_editor_input(directory: Path, day: str, destination: Path, run_id: int) -> None:
    """Keep the producer seal. Derive a separate revision before first review only."""
    import night_signal_plus_editor as editor

    evidence, original, _ = validate_download(directory, day)
    saved = json.loads(original.read_text(encoding="utf-8"))
    target = destination / "editor_packet.json"
    # Collection republishes an immutable handoff, including its original
    # fragment filenames. Only downstream editorial consumers may rebind.
    if (os.environ.get("GITHUB_WORKFLOW") == "NIGHT SIGNAL Evidence Collection"
            or (STATE_ROOT / day / "issue.json").exists()
            or (destination / "issue.json").exists()):
        shutil.copy2(original, target)
        return
    requests = saved.get("requests")
    if not isinstance(requests, list) or not requests:
        raise ValueError("missing producer requests")
    keys = [r["request_id"] for r in requests]
    boundaries = [editor.request_boundary_signature(r) for r in requests]
    if not all(keys) or len(set(keys)) != len(keys) or len(set(boundaries)) != len(keys):
        raise ValueError("invalid producer request identities")
    current = editor.review_requests(day, editor.read_json(evidence), STATE_ROOT)
    if boundaries == [editor.request_boundary_signature(r) for r in current]:
        editor.bind_immutable_packet_requests(saved, current)
        shutil.copy2(original, target)
        return
    if not current or any((destination / name).exists() for name in
                          ("review.json", "review_receipt.json", "candidate_review.json")):
        raise ValueError("cannot revise empty or reviewed edition")
    # Both consumers use the normal producer and strict binder. Never edit a
    # request, reuse a decision by position or change the sealed Evidence.
    with tempfile.TemporaryDirectory(dir=destination) as tmp:
        revision = Path(tmp) / "editor_packet.json"
        editor.prepare_packet(day, evidence_path=evidence, state_root=STATE_ROOT,
                              output_path=revision)
        derived = editor.read_json(revision)
        if (derived["issue_date"] != day or derived["contract"] != saved["contract"]
                or derived["evidence_sha256"] != saved["evidence_sha256"]
                or hashlib.sha256(evidence.read_bytes()).hexdigest() != saved["evidence_sha256"]
                or derived["requests"] != [editor.public_request(r) for r in current]):
            raise ValueError("non-reproducible editorial revision")
        editor.bind_immutable_packet_requests(derived, current)
        old = hashlib.sha256(original.read_bytes()).hexdigest()
        new = hashlib.sha256(revision.read_bytes()).hexdigest()
        print(json.dumps(dict(producer=run_id, evidence=saved["evidence_sha256"],
                              original_packet=old, revised_packet=new,
                              removed_requests=len(set(keys)-{r["request_id"] for r in current}),
                              added_requests=len({r["request_id"] for r in current}-set(keys)))))
        shutil.copy2(original, destination / ("producer-" + old + ".json"))
        revision.replace(target)


def restore_run(run_id: int, issue_date: str, state_root: Path) -> bool:
    with tempfile.TemporaryDirectory(prefix="night-signal-artifact-") as temporary:
        directory = Path(temporary)
        arguments = [
            "run",
            "download",
            str(run_id),
            "--name",
            f"night-signal-state-{issue_date}",
            "--dir",
            str(directory),
        ]
        result: subprocess.CompletedProcess[str] | None = None
        for attempt in range(2):
            result = subprocess.run(
                ["gh", *arguments],
                cwd=ROOT,
                text=True,
                capture_output=True,
            )
            if result.returncode == 0:
                break
            error = f"{result.stdout}\n{result.stderr}".casefold()
            if attempt == 0 and any(marker in error for marker in NETWORK_ERRORS):
                continue
            break
        assert result is not None
        if result.returncode != 0:
            return False
        try:
            evidence_path, packet_path, eval_path = validate_download(
                directory,
                issue_date,
            )
        except ValueError:
            return False
        destination = state_root / issue_date
        destination.mkdir(parents=True, exist_ok=True)
        shutil.copy2(evidence_path, destination / "evidence.json")
        stage_editor_input(directory, issue_date, destination, run_id)
        if eval_path is not None:
            shutil.copy2(eval_path, destination / "eval_report.json")
    print(
        json.dumps(
            {"issue_date": issue_date, "run_id": run_id, "artifact_restored": True},
            ensure_ascii=False,
        )
    )
    return True


def wait_for_new_run(known_ids: set[int], issue_date: str) -> int:
    for _ in range(24):
        runs = current_runs(list_runs(), issue_date)
        new = [
            int(run["databaseId"])
            for run in runs
            if int(run["databaseId"]) not in known_ids
        ]
        if new:
            return new[0]
        time.sleep(5)
    fail("dispatched Evidence run did not appear within two minutes")


def ensure_artifact(
    issue_date: str,
    state_root: Path,
    *,
    restore_only: bool = False,
) -> dict[str, Any]:
    for run_id in artifact_run_ids(issue_date):
        if restore_run(run_id, issue_date, state_root):
            return {
                "issue_date": issue_date,
                "run_id": run_id,
                "dispatched": False,
                "restored_from_artifact_inventory": True,
            }
    runs = list_runs()
    active = active_run_id(runs, issue_date)
    if active is not None and not restore_only:
        run_gh(["run", "watch", str(active), "--exit-status"], capture=False)
        runs = list_runs()
    for run_id in successful_run_ids(runs, issue_date):
        if restore_run(run_id, issue_date, state_root):
            return {"issue_date": issue_date, "run_id": run_id, "dispatched": False}
    if restore_only:
        fail("no valid final Evidence artifact is available for restore-only recovery")
    known_ids = {
        int(run["databaseId"])
        for run in runs
        if isinstance(run.get("databaseId"), int)
    }
    run_gh(
        [
            "workflow",
            "run",
            WORKFLOW,
            "--ref",
            "main",
            "-f",
            f"issue_date={issue_date}",
        ],
        capture=False,
    )
    run_id = wait_for_new_run(known_ids, issue_date)
    run_gh(["run", "watch", str(run_id), "--exit-status"], capture=False)
    if not restore_run(run_id, issue_date, state_root):
        fail(f"run {run_id} completed without a valid final Evidence artifact")
    return {"issue_date": issue_date, "run_id": run_id, "dispatched": True}


def self_test() -> None:
    runs = [
        {
            "databaseId": 3,
            "status": "completed",
            "conclusion": "success",
            "createdAt": "2099-01-01T08:00:00Z",
        },
        {
            "databaseId": 2,
            "status": "in_progress",
            "conclusion": "",
            "createdAt": "2099-01-01T07:50:00Z",
        },
        {
            "databaseId": 1,
            "status": "completed",
            "conclusion": "success",
            "createdAt": "2098-12-31T08:00:00Z",
        },
    ]
    if active_run_id(runs, "2099-01-01") != 2:
        fail("active current-date run was not selected")
    if successful_run_ids(runs, "2099-01-01") != [3]:
        fail("successful current-date runs were not selected exactly")
    artifact_inventory = [
        {
            "id": 10,
            "name": "night-signal-state-2099-01-01",
            "expired": False,
            "created_at": "2099-01-01T10:00:00Z",
            "workflow_run": {"id": 3, "head_branch": "main"},
        },
        {
            "id": 11,
            "name": "night-signal-state-2099-01-01",
            "expired": True,
            "created_at": "2099-01-01T11:00:00Z",
            "workflow_run": {"id": 4, "head_branch": "main"},
        },
    ]
    if artifact_inventory_run_ids("2099-01-01", artifact_inventory) != [3]:
        fail("failed-run artifact recovery inventory is incorrect")
    with tempfile.TemporaryDirectory(prefix="night-signal-final-test-") as temporary:
        directory = Path(temporary)
        evidence_path = directory / "evidence.json"
        packet_path = directory / "editor_packet.json"
        evidence = {
            "issue_date": "2099-01-01",
            "checked_at_jst": "2099-01-01T08:37:00+09:00",
        }
        evidence_path.write_text(json.dumps(evidence), encoding="utf-8")
        packet = {
            "issue_date": "2099-01-01",
            "contract": "codex-plus-editor-v2",
            "evidence_sha256": hashlib.sha256(evidence_path.read_bytes()).hexdigest(),
        }
        packet_path.write_text(json.dumps(packet), encoding="utf-8")
        if local_final_status(directory, "2099-01-01") != 2:
            fail("early Evidence was incorrectly marked final")
        evidence["checked_at_jst"] = "2099-01-01T16:46:00+09:00"
        evidence_path.write_text(json.dumps(evidence), encoding="utf-8")
        packet["evidence_sha256"] = hashlib.sha256(evidence_path.read_bytes()).hexdigest()
        packet_path.write_text(json.dumps(packet), encoding="utf-8")
        if local_final_status(directory, "2099-01-01") != 0:
            fail("valid final Evidence was rejected")
        packet["contract"] = "codex-plus-editor-v1"
        packet_path.write_text(json.dumps(packet), encoding="utf-8")
        if local_final_status(directory, "2099-01-01") != 1:
            fail("incompatible packet contract was marked final")
    print("NIGHT SIGNAL ARTIFACT SELF-TEST PASSED")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("issue_date", nargs="?", default=datetime.now(JST).date().isoformat())
    parser.add_argument("--state-root", type=Path, default=STATE_ROOT)
    parser.add_argument("--restore-only", action="store_true")
    parser.add_argument("--check-local-final", action="store_true")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        self_test()
        return 0
    if args.check_local_final:
        return local_final_status(args.state_root / args.issue_date, args.issue_date)
    print(
        json.dumps(
            ensure_artifact(
                args.issue_date,
                args.state_root,
                restore_only=args.restore_only,
            ),
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
