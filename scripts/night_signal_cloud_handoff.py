#!/usr/bin/env python3
"""Publish one immutable compact review packet on an isolated Git branch."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
STATE_ROOT = ROOT / "state"
PACKET_CONTRACT = "codex-plus-editor-v2"
BRANCH_PREFIX = "night-signal-evidence-"
MAX_PACKET_BYTES = 20_000_000
MAX_PART_BYTES = 90_000  # Historical byte layout, including the sealed Dec 7 packet.
# Web readers may receive a truncated presentation even when the Git blob is
# intact. Bound each serialized request envelope with substantial headroom.
WEB_READ_PART_BYTES = 24_000
WEB_READ_PARTS_FROM = "2026-12-08"


def fail(message: str) -> None:
    print(f"NIGHT SIGNAL CLOUD HANDOFF FAILED: {message}", file=sys.stderr)
    raise SystemExit(1)


def run_git(
    arguments: list[str],
    *,
    check: bool = True,
    input_text: str | None = None,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        ["git", *arguments],
        cwd=ROOT,
        text=True,
        input=input_text,
        capture_output=True,
        env={**os.environ, **(env or {})},
    )
    if check and result.returncode != 0:
        fail(
            f"git {' '.join(arguments)}: "
            f"{result.stderr.strip() or result.stdout.strip()}"
        )
    return result


def branch_name(issue_date: str) -> str:
    if not re.fullmatch(r"20\d{2}-\d{2}-\d{2}", issue_date):
        fail("issue date must use YYYY-MM-DD")
    return f"{BRANCH_PREFIX}{issue_date}"


def handoff_path(issue_date: str) -> str:
    branch_name(issue_date)
    return f"cloud-evidence/{issue_date}/manifest.json"


def read_packet(path: Path, issue_date: str) -> tuple[dict[str, Any], bytes]:
    try:
        raw = path.read_bytes()
    except OSError as exc:
        fail(f"cannot read review packet: {exc}")
    if not raw or (issue_date < "2026-12-02" and len(raw) > MAX_PACKET_BYTES):
        fail("empty packet or legacy packet exceeds its original limit")
    try:
        value = json.loads(raw)
    except json.JSONDecodeError as exc:
        fail(f"review packet is invalid JSON: {exc}")
    if not isinstance(value, dict):
        fail("review packet root must be an object")
    if value.get("contract") != PACKET_CONTRACT:
        fail(f"review packet contract must be {PACKET_CONTRACT}")
    if value.get("issue_date") != issue_date:
        fail("review packet issue date does not match")
    evidence_hash = value.get("evidence_sha256")
    if not isinstance(evidence_hash, str) or not re.fullmatch(
        r"[0-9a-f]{64}", evidence_hash
    ):
        fail("review packet has no valid Evidence SHA-256")
    requests = value.get("requests")
    if not isinstance(requests, list) or not requests:
        fail("review packet must contain at least one request")
    request_ids: set[str] = set()
    candidate_events = 0
    for request in requests:
        if not isinstance(request, dict):
            fail("each packet request must be an object")
        request_id = request.get("request_id")
        payload = request.get("payload")
        if not isinstance(request_id, str) or not request_id:
            fail("each packet request needs a request_id")
        if request_id in request_ids:
            fail("packet contains a duplicate request_id")
        request_ids.add(request_id)
        if not isinstance(payload, dict) or not isinstance(payload.get("events"), list):
            fail(f"packet request {request_id} has no events array")
        candidate_events += len(payload["events"])
    metrics = value.get("metrics")
    if not isinstance(metrics, dict):
        fail("review packet metrics are missing")
    if metrics.get("requests") != len(requests):
        fail("review packet request metric does not match its content")
    if metrics.get("candidate_events") != candidate_events:
        fail("review packet event metric does not match its content")
    return value, raw


def compact_json(value: dict[str, Any]) -> bytes:
    return (
        json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n"
    ).encode("utf-8")


def fragment_request(request, packet, part_limit):
    """Bound individual connector blobs, not the amount of retained evidence."""
    source=compact_json(request).decode("utf-8")
    offset=0
    chunks=[]
    while offset<len(source):
        # JSON escaping and multibyte characters are counted on the actual
        # serialized transport envelope, not estimated by character count.
        low,high=1,min(len(source)-offset,part_limit)
        best=0
        while low<=high:
            mid=(low+high)//2
            probe={"contract":PACKET_CONTRACT,"issue_date":packet["issue_date"],
                   "evidence_sha256":packet["evidence_sha256"],"request_id":request["request_id"],
                   "fragment_index":len(chunks),"fragment":source[offset:offset+mid]}
            if len(compact_json(probe))<=part_limit:
                best=mid
                low=mid+1
            else:
                high=mid-1
        if not best:
            fail("request identity exceeds transport envelope capacity")
        chunks.append({"contract":PACKET_CONTRACT,"issue_date":packet["issue_date"],
                       "evidence_sha256":packet["evidence_sha256"],"request_id":request["request_id"],
                       "fragment_index":len(chunks),"fragment":source[offset:offset+best]})
        offset+=best
    return chunks


def reconstruct_handoff(manifest,files):
    """Verify every part and reconstruct the original logical request sequence."""
    requests=[]
    pending=[]
    identifier=None
    for part in manifest["parts"]:
        data=files[part["path"]]
        if len(data)!=part["bytes"] or hashlib.sha256(data).hexdigest()!=part["sha256"]:
            raise ValueError("handoff part digest mismatch")
        obj=json.loads(data)
        if obj.get("contract")!=manifest["contract"] or obj.get("issue_date")!=manifest["issue_date"] or obj.get("evidence_sha256")!=manifest["evidence_sha256"]:
            raise ValueError("handoff part identity mismatch")
        if part.get("encoding")=="json-text-fragments-v1":
            if identifier is None:
                identifier=part["request_id"]
            if obj["request_id"]!=identifier or part["request_id"]!=identifier or obj["fragment_index"]!=len(pending):
                raise ValueError("fragment identity or order mismatch")
            pending.append(obj["fragment"])
            if len(pending)==part["fragment_count"]:
                request=json.loads("".join(pending))
                if request["request_id"]!=identifier:
                    raise ValueError("reconstructed request identity mismatch")
                requests.append(request)
                pending=[]
                identifier=None
        else:
            if pending:
                raise ValueError("fragment sequence interrupted")
            requests.extend(obj["requests"])
    if pending or len(requests)!=manifest["metrics"]["requests"] or len({r["request_id"] for r in requests})!=len(requests):
        raise ValueError("incomplete or repeated logical requests")
    return requests


def handoff_files(packet: dict[str, Any], raw: bytes) -> dict[str, bytes]:
    issue_date = str(packet["issue_date"])
    prefix = f"cloud-evidence/{issue_date}"
    part_limit = WEB_READ_PART_BYTES if issue_date >= WEB_READ_PARTS_FROM else MAX_PART_BYTES
    parts: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    for request in packet["requests"]:
        candidate = [*current, request]
        part_value = {
            "contract": PACKET_CONTRACT,
            "issue_date": issue_date,
            "evidence_sha256": packet["evidence_sha256"],
            "requests": candidate,
        }
        if len(compact_json(part_value)) <= part_limit:
            current = candidate
            continue
        if current:
            parts.append(current)
            current=[]
        single={**part_value,"requests":[request]}
        if len(compact_json(single))>part_limit:
            if issue_date < "2026-12-02":
                fail("one review request exceeds the cloud handoff part limit")
            parts.append([request])
        else:
            current=[request]
    if current:
        parts.append(current)
    files: dict[str, bytes] = {}
    part_entries: list[dict[str, Any]] = []
    for index, requests in enumerate(parts, start=1):
        path = f"{prefix}/requests/{index:03d}.json"
        content = compact_json(
            {
                "contract": PACKET_CONTRACT,
                "issue_date": issue_date,
                "evidence_sha256": packet["evidence_sha256"],
                "requests": requests,
            }
        )
        if len(content)>part_limit:
            if issue_date<"2026-12-02" or len(requests)!=1:
                fail("invalid oversized request group")
            chunks=fragment_request(requests[0], packet, part_limit)
            for n,chunk in enumerate(chunks):
                fragment_path=f"{prefix}/requests/{index:03d}-{n:04d}.json"
                data=compact_json(chunk)
                files[fragment_path]=data
                part_entries.append({"path":fragment_path,"sha256":hashlib.sha256(data).hexdigest(),"bytes":len(data),
                    "requests":int(n==0),"encoding":"json-text-fragments-v1","request_id":chunk["request_id"],"fragment_count":len(chunks)})
            continue
        files[path] = content
        part_entries.append(
            {
                "path": path,
                "sha256": hashlib.sha256(content).hexdigest(),
                "bytes": len(content),
                "requests": len(requests),
            }
        )
    manifest = {
        "contract": PACKET_CONTRACT,
        "issue_date": issue_date,
        "evidence_sha256": packet["evidence_sha256"],
        "editor_contract_sha256": packet.get("editor_contract_sha256"),
        "packet_sha256": hashlib.sha256(raw).hexdigest(),
        "policy": packet.get("policy"),
        "metrics": packet.get("metrics"),
        "parts": part_entries,
    }
    if reconstruct_handoff(manifest,files)!=packet["requests"]:
        fail("handoff reconstruction changed request content")
    files[handoff_path(issue_date)] = compact_json(manifest)
    return files


def remote_files(issue_date: str, expected_paths: list[str]) -> dict[str, bytes] | None:
    branch = branch_name(issue_date)
    ref = f"refs/remotes/origin/{branch}"
    exists = run_git(
        ["ls-remote", "--exit-code", "--heads", "origin", f"refs/heads/{branch}"],
        check=False,
    )
    if exists.returncode == 2:
        return None
    if exists.returncode != 0:
        fail(f"could not inspect remote handoff branch: {exists.stderr.strip()}")
    run_git(
        [
            "fetch",
            "--no-tags",
            "origin",
            f"refs/heads/{branch}:{ref}",
        ]
    )
    values: dict[str, bytes] = {}
    for path in expected_paths:
        result = run_git(["show", f"{ref}:{path}"], check=False)
        if result.returncode != 0:
            fail(f"existing handoff branch does not contain {path}")
        values[path] = result.stdout.encode("utf-8")
    return values


def commit_packet(issue_date: str, packet_path: Path) -> dict[str, Any]:
    packet, raw = read_packet(packet_path, issue_date)
    branch = branch_name(issue_date)
    path = handoff_path(issue_date)
    files = handoff_files(packet, raw)
    existing = remote_files(issue_date, sorted(files))
    if existing is not None:
        if existing != files:
            fail("immutable handoff branch already exists with different content")
        return {
            "issue_date": issue_date,
            "branch": branch,
            "path": path,
            "packet_sha256": hashlib.sha256(raw).hexdigest(),
            "parts": len(files) - 1,
            "created": False,
            "remote_verified": True,
        }

    head = run_git(["rev-parse", "HEAD"]).stdout.strip()
    with tempfile.TemporaryDirectory(prefix="night-signal-handoff-") as temporary:
        index = str(Path(temporary) / "index")
        environment = {"GIT_INDEX_FILE": index}
        run_git(["read-tree", "HEAD"], env=environment)
        for destination, content in sorted(files.items()):
            blob = run_git(
                ["hash-object", "-w", "--stdin"],
                input_text=content.decode("utf-8"),
            ).stdout.strip()
            run_git(
                [
                    "update-index",
                    "--add",
                    "--cacheinfo",
                    "100644",
                    blob,
                    destination,
                ],
                env=environment,
            )
        tree = run_git(["write-tree"], env=environment).stdout.strip()
    commit_environment = {
        "GIT_AUTHOR_NAME": "github-actions[bot]",
        "GIT_AUTHOR_EMAIL": "41898282+github-actions[bot]@users.noreply.github.com",
        "GIT_COMMITTER_NAME": "github-actions[bot]",
        "GIT_COMMITTER_EMAIL": "41898282+github-actions[bot]@users.noreply.github.com",
    }
    commit = run_git(
        ["commit-tree", tree, "-p", head],
        input_text=f"Prepare NIGHT SIGNAL review packet for {issue_date}\n",
        env=commit_environment,
    ).stdout.strip()
    pushed = run_git(
        ["push", "origin", f"{commit}:refs/heads/{branch}"],
        check=False,
    )
    if pushed.returncode != 0:
        raced = remote_files(issue_date, sorted(files))
        if raced != files:
            fail(
                "handoff branch push failed and no byte-identical race winner exists: "
                f"{pushed.stderr.strip()}"
            )
        created = False
    else:
        created = True
    confirmed = remote_files(issue_date, sorted(files))
    if confirmed != files:
        fail("handoff push completed without a byte-identical remote manifest")
    return {
        "issue_date": issue_date,
        "branch": branch,
        "path": path,
        "packet_sha256": hashlib.sha256(raw).hexdigest(),
        "parts": len(files) - 1,
        "created": created,
        "remote_verified": True,
    }


def self_test() -> None:
    issue_date = "2099-01-02"
    with tempfile.TemporaryDirectory() as temporary_directory:
        packet_path = Path(temporary_directory) / "editor_packet.json"
        packet = {
            "contract": PACKET_CONTRACT,
            "issue_date": issue_date,
            "evidence_sha256": "a" * 64,
            "requests": [
                {
                    "request_id": "request-1",
                    "payload": {"events": [{"id": "event-1"}]},
                }
            ],
            "metrics": {"requests": 1, "candidate_events": 1},
        }
        packet_path.write_text(json.dumps(packet), encoding="utf-8")
        parsed, raw = read_packet(packet_path, issue_date)
        files = handoff_files(parsed, raw)
        manifest = json.loads(files[handoff_path(issue_date)])
        if len(manifest["parts"]) != 1:
            fail("small review packet was not emitted as one part")
        part_path = manifest["parts"][0]["path"]
        if hashlib.sha256(files[part_path]).hexdigest() != manifest["parts"][0]["sha256"]:
            fail("handoff part digest is inconsistent")
        if branch_name(issue_date) != "night-signal-evidence-2099-01-02":
            fail("Evidence handoff branch is not deterministic")
        large_packet = {
            **packet,
            "requests": [
                {
                    "request_id": f"request-{index}",
                    "payload": {
                        "events": [
                            {
                                "id": f"event-{index}",
                                "evidence": [{"body": "x" * 30_000}],
                            }
                        ]
                    },
                }
                for index in range(1, 6)
            ],
            "metrics": {"requests": 5, "candidate_events": 5},
        }
        large_path = Path(temporary_directory) / "large-editor-packet.json"
        large_path.write_text(json.dumps(large_packet), encoding="utf-8")
        large_parsed, large_raw = read_packet(large_path, issue_date)
        large_files = handoff_files(large_parsed, large_raw)
        large_manifest = json.loads(large_files[handoff_path(issue_date)])
        if len(large_manifest["parts"]) < 2 or any(
            int(part["bytes"]) > WEB_READ_PART_BYTES
            for part in large_manifest["parts"]
        ):
            fail("large review packet was not split into bounded parts")
        # Both sides of the roll-forward boundary use the same reader
        # contract. The existing date-keyed immutable snapshot is not repacked.
        old_day = "2026-12-07"
        old = {**large_packet, "issue_date": old_day}
        old_files = handoff_files(old, compact_json(old))
        old_manifest = json.loads(old_files[handoff_path(old_day)])
        assert any(p["bytes"] > WEB_READ_PART_BYTES for p in old_manifest["parts"])
        assert all(p["bytes"] <= MAX_PART_BYTES for p in old_manifest["parts"])
        assert reconstruct_handoff(old_manifest, old_files) == old["requests"]
        assert reconstruct_handoff(large_manifest, large_files) == large_parsed["requests"]
        assert hashlib.sha256(large_raw).hexdigest() == large_manifest["packet_sha256"]
        giant={**packet,"requests":[packet["requests"][0],{"request_id":"huge","payload":{"events":[{"id":"g002","evidence":[{"body":"日本語\\\"\n"*180000+"END-MATERIAL-FACT"}]}]}},large_packet["requests"][0]],"metrics":{"requests":3,"candidate_events":3}}
        # Distinct IDs are required even for a fixture.
        giant["requests"][2]={**giant["requests"][2],"request_id":"small-after"}
        giant_files=handoff_files(giant,compact_json(giant))
        giant_manifest=json.loads(giant_files[handoff_path(issue_date)])
        assert all(p["bytes"] <= WEB_READ_PART_BYTES for p in giant_manifest["parts"])
        assert reconstruct_handoff(giant_manifest,giant_files)==giant["requests"]
        assert len([p for p in giant_manifest["parts"] if p.get("encoding")])>2
        bad=dict(giant_files)
        first=next(p["path"] for p in giant_manifest["parts"] if p.get("encoding"))
        bad[first]+=b" "
        try:
            reconstruct_handoff(giant_manifest,bad)
        except ValueError:
            pass
        else:
            raise AssertionError("corrupt fragment accepted")
        packet["metrics"]["candidate_events"] = 2
        packet_path.write_text(json.dumps(packet), encoding="utf-8")
        try:
            read_packet(packet_path, issue_date)
        except SystemExit:
            pass
        else:
            fail("packet with false event metrics was accepted")
    print("NIGHT SIGNAL CLOUD HANDOFF SELF-TEST PASSED")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("issue_date", nargs="?", default="")
    parser.add_argument("--packet", type=Path)
    parser.add_argument("--publish", action="store_true")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        self_test()
        return 0
    if not args.issue_date:
        fail("issue_date is required")
    packet_path = args.packet or STATE_ROOT / args.issue_date / "editor_packet.json"
    if not args.publish:
        packet, raw = read_packet(packet_path, args.issue_date)
        files = handoff_files(packet, raw)
        print(
            json.dumps(
                {
                    "issue_date": args.issue_date,
                    "branch": branch_name(args.issue_date),
                    "path": handoff_path(args.issue_date),
                    "requests": len(packet["requests"]),
                    "packet_bytes": len(raw),
                    "packet_sha256": hashlib.sha256(raw).hexdigest(),
                    "parts": len(files) - 1,
                },
                ensure_ascii=False,
            )
        )
        return 0
    print(json.dumps(commit_packet(args.issue_date, packet_path), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
