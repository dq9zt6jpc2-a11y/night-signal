#!/usr/bin/env python3
"""Verify historical capture provenance and full deterministic replay result."""
import hashlib
import json
import subprocess
import sys
from pathlib import Path
import night_signal_archive_preflight as pre
import night_signal_archive_publish as publish

root=Path(__file__).resolve().parents[1]
out=Path(sys.argv[1]).resolve()
issue="2026-11-28"
base="2545c6028154f0f9cf0147d42332a7f0113e40cf"
# The exact sealed evidence and all collection checks survive unchanged.
original=json.loads(subprocess.check_output(["git","show",f"{base}:state/{issue}/evidence.json"],cwd=root))
new=pre.load(out/"evidence.json")
metadata=new.pop("archive_source_supplements")
primary=new["categories"]["日本経済"]["records"].pop()
assert new==original
assert len(metadata["receipts"])==1 and primary["late_document_sha256"]==metadata["receipts"][0]["raw_sha256"]
assert primary["published_date"]=="2026-11-27"
assert primary["late_acquired_at_jst"].startswith("2026-12-02")
capture=root/"archive-recovery/source-captures/2026-11-28/tokyo-cpi"
assert hashlib.sha256((capture/"capture.json").read_bytes()).hexdigest()==metadata["receipts"][0]["capture_sha256"]
assert hashlib.sha256((capture/"source.txt").read_bytes()).hexdigest()==pre.load(capture/"capture.json")["extracted_sha256"]
actual=pre.load(out/"issue.json")
previous=json.loads(subprocess.check_output(["git","show","ba035087701a8ba96e91c9dbb0bfdc5d2ac95b72:archive-recovery/corrected/2026-11-28/issue.json"],cwd=root))
assert pre.unchanged_articles(previous,actual)=={"previous_pending":12,"remaining_pending":11,"previous_cards":30,"corrected_cards":31}
publish.preserve_same_day_corrections(root,issue,out)
assert pre.load(out/"preflight.json")["archive_render_verified"]
assert not pre.load(out/"preflight.json")["reader_publication_verified"]
print("full historical replay, original source collection retained, one pending candidate resolved in isolated render")
