"""Install a dated-only stage into an isolated trusted writer checkout."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from night_signal_late_first_publication import MARKER, SCHEMA, digest, issue_day

LEDGER = "late-first-publications"


def tree_files(root: Path) -> dict[str, str]:
    if not root.is_dir() or root.is_symlink():
        raise ValueError("staged issue directory missing or indirect")
    files = {}
    for p in root.rglob("*"):
        if p.is_symlink() or not (p.is_dir() or p.is_file()):
            raise ValueError("indirect or special file in staged issue")
        if p.is_file():
            name = p.relative_to(root).as_posix()
            if name != "index.html" and not re.fullmatch(r"details/[A-Za-z0-9_.-]+\.(?:html|css)", name):
                raise ValueError("unexpected path in staged issue")
            files[name] = digest(p.read_bytes())
    return files


def is_retained_late_issue(repo: Path, path: Path) -> bool:
    """Recognize only the exact dated files a late installation committed."""
    ledger = repo / LEDGER / f"{path.name}.json"
    if not ledger.exists():
        return False
    proof = json.loads(ledger.read_text(encoding="utf-8"))
    if (not isinstance(proof, dict) or proof.get("schema") != SCHEMA
            or proof.get("issue_date") != path.name or proof.get("on_time") is not False
            or not isinstance(proof.get("files"), dict)
            or "index.html" not in proof["files"] or tree_files(path) != proof["files"]):
        raise ValueError(f"late archived bytes do not match ledger for {path.name}")
    return True



def install(repo: Path, staged: Path, issue: str) -> dict:
    issue_day(issue)
    receipt = json.loads((staged / "stage-receipt.json").read_text(encoding="utf-8"))
    latest = receipt["latest_date"]
    issue_day(latest)
    if (receipt.get("schema") != SCHEMA or receipt.get("issue_date") != issue or issue == latest
            or any(receipt.get(k) is not False for k in ("publication_authorized", "reader_verified", "on_time"))):
        raise ValueError("bad late-first stage identity")
    site = repo / "site"
    target = site / issue
    ledger = repo / LEDGER / f"{issue}.json"
    archive = site / "archive.html"
    archived = archive.read_bytes()
    new_archive = (staged / "site/archive.html").read_bytes()
    if (target.exists() or target.is_symlink() or ledger.exists() or ledger.is_symlink()
            or (repo / MARKER).read_text().strip() != latest
            or digest((site / "index.html").read_bytes()) != receipt["reader_root_sha256"]
            or digest((site / latest / "index.html").read_bytes()) != receipt["local_latest_sha256"]
            or digest(archived) != receipt["original_archive_sha256"]
            or digest(new_archive) != receipt["archive_sha256"]):
        raise ValueError("latest or archive base moved, or dated publication already installed")
    new_issue = staged / "site" / issue
    files = tree_files(new_issue)
    if (files != receipt["files"] or "index.html" not in files
            or not any(n.startswith("details/") and n.endswith(".html") for n in files)):
        raise ValueError("staged file manifest does not match")
    # The caller operates in a disposable locked checkout and commits these
    # exact paths atomically. No live release claim follows from installation.
    with tempfile.TemporaryDirectory(prefix=".late-first-", dir=site) as temp:
        scratch = Path(temp) / "issue"
        shutil.copytree(new_issue, scratch)
        if tree_files(scratch) != files:
            raise ValueError("stage changed while copying")
        if target.exists() or archive.read_bytes() != archived:
            raise ValueError("dated target or archive changed during install")
        scratch.rename(target)
    archive.write_bytes(new_archive)
    ledger.parent.mkdir(exist_ok=True)
    ledger.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return receipt


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("repo", "stage"): p.add_argument(name, type=Path)
    p.add_argument("issue")
    a = p.parse_args()
    subprocess.run(["git", "diff", "--quiet", "HEAD", "--"], cwd=a.repo, check=True)
    print(json.dumps(install(a.repo, a.stage, a.issue), ensure_ascii=False))


if __name__ == "__main__":
    main()
