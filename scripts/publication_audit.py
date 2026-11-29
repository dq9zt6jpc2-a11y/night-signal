#!/usr/bin/env python3
"""Verify that an eligible NIGHT SIGNAL committed issue is actually published.

Generation quality is rejected before commit by the publication driver. This
boundary checks only the external publication state: clean/pushed git state and
public URL/content alignment.
"""

from __future__ import annotations

import hashlib
import concurrent.futures
import json
import subprocess
import sys
import re
import urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import publication_timing as timing


ROOT = Path(__file__).resolve().parents[1]
PUBLIC_ROOT = "https://dq9zt6jpc2-a11y.github.io/night-signal/"
PUBLIC_CONTENT_ONLY_FLAG = "--public-content-only"
PUBLIC_DATE_ONLY_FLAG = "--public-date-only"
STATIC_CORRECTION_FLAG = "--static-correction"


def issue_date_from_args() -> str:
    args = [arg for arg in sys.argv[1:] if arg not in {PUBLIC_CONTENT_ONLY_FLAG, PUBLIC_DATE_ONLY_FLAG, STATIC_CORRECTION_FLAG}]
    if args:
        return args[0]
    return jst_today()


def jst_today() -> str:
    return datetime.now(ZoneInfo("Asia/Tokyo")).strftime("%Y-%m-%d")


def public_content_only() -> bool:
    return PUBLIC_CONTENT_ONLY_FLAG in sys.argv[1:]


def latest_available_issue_date() -> str | None:
    dates = []
    for path in ROOT.glob("night-brief-web-sample-*.html"):
        match = re.fullmatch(r"night-brief-web-sample-(\d{4}-\d{2}-\d{2})\.html", path.name)
        if not match:
            continue
        dates.append(match.group(1))
    return max(dates) if dates else None


def fail(message: str) -> None:
    print(f"PUBLICATION AUDIT FAILED: {message}", file=sys.stderr)
    raise SystemExit(1)


def run(args: list[str], *, check: bool = True) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(args, cwd=ROOT, text=True, capture_output=True)
    if check and result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        fail(f"{' '.join(args)} failed: {detail}")
    return result


def ensure_clean_worktree() -> None:
    status = run(["git", "status", "--porcelain"], check=True).stdout.strip()
    if status:
        fail("working tree has uncommitted changes; commit and push before publication success")


def ensure_pushed_to_origin() -> None:
    branch = run(["git", "rev-parse", "--abbrev-ref", "HEAD"], check=True).stdout.strip()
    if branch == "HEAD":
        local_head = run(["git", "rev-parse", "HEAD"], check=True).stdout.strip()
        remote = run(["git", "ls-remote", "origin", "refs/heads/main"], check=True).stdout.strip().split()
        if not remote:
            fail("cannot find remote branch origin/main")
        remote_head = remote[0]
        if remote_head != local_head:
            fail(f"remote origin/main is {remote_head[:12]}, local HEAD is {local_head[:12]}")
        return

    upstream = run(["git", "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"], check=True).stdout.strip()
    ahead_behind = run(["git", "rev-list", "--left-right", "--count", f"{upstream}...HEAD"], check=True).stdout.split()
    behind = int(ahead_behind[0])
    ahead = int(ahead_behind[1])
    if ahead:
        fail(f"local branch {branch} is ahead of {upstream} by {ahead} commit(s); push did not complete")
    if behind:
        fail(f"local branch {branch} is behind {upstream} by {behind} commit(s); pull/rebase before publishing")

    local_head = run(["git", "rev-parse", "HEAD"], check=True).stdout.strip()
    remote = run(["git", "ls-remote", "origin", f"refs/heads/{branch}"], check=True).stdout.strip().split()
    if not remote:
        fail(f"cannot find remote branch origin/{branch}")
    remote_head = remote[0]
    if remote_head != local_head:
        fail(f"remote origin/{branch} is {remote_head[:12]}, local HEAD is {local_head[:12]}")


def read_public(url: str) -> str:
    try:
        request = urllib.request.Request(url, headers={"User-Agent": "night-signal-publication-audit", "Cache-Control": "no-cache", "Pragma": "no-cache"})
        with urllib.request.urlopen(request, timeout=20) as response:
            return response.read().decode("utf-8", errors="replace")
    except Exception as exc:  # noqa: BLE001 - audit must surface network failures plainly.
        fail(f"cannot read public URL {url}: {exc}")


def read_local(path: Path) -> str:
    if not path.exists():
        fail(f"missing local file: {path.relative_to(ROOT)}")
    return path.read_text(encoding="utf-8")


def visible_text(html: str) -> str:
    html = re.sub(r"<script\b.*?</script>", "", html, flags=re.S | re.I)
    html = re.sub(r"<style\b.*?</style>", "", html, flags=re.S | re.I)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()


def local_card_titles(issue_date: str) -> list[str]:
    html = read_local(ROOT / "site" / "index.html")
    titles = []
    for match in re.finditer(r"<h3>(.*?)</h3>", html, flags=re.S):
        title = visible_text(match.group(1))
        if title and title not in titles:
            titles.append(title)
    if not titles:
        fail(f"local site/index.html has no card titles for {issue_date}")
    return titles


def ensure_public_url(issue_date: str) -> dict[str, str]:
    root_html = read_public(PUBLIC_ROOT)
    dated_html = read_public(f"{PUBLIC_ROOT}{issue_date}/index.html")
    expected = f"NIGHT SIGNAL | {issue_date}"
    display = issue_date.replace("-", ".")
    if expected not in root_html or display not in root_html:
        fail(f"public root does not show {issue_date}")
    if expected not in dated_html:
        fail(f"public dated issue does not show {issue_date}")

    titles = local_card_titles(issue_date)
    missing_titles = [
        title for title in titles
        if title not in visible_text(root_html) or title not in visible_text(dated_html)
    ]
    if missing_titles:
        fail("public issue date is current but root or dated content is stale; missing local titles: " + "; ".join(missing_titles))


    if root_html != read_local(ROOT / "site" / "index.html"):
        fail(f"public root differs from the verified build: {issue_date}")
    local_issue = ROOT / "site" / issue_date
    local_index = (local_issue / "index.html").read_text(encoding="utf-8")
    if dated_html != local_index:
        fail(f"public dated issue differs from the verified build: {issue_date}")
    files = {
        "index.html": hashlib.sha256(root_html.encode()).hexdigest(),
        f"{issue_date}/index.html": hashlib.sha256(dated_html.encode()).hexdigest(),
    }
    details = sorted(set(re.findall(r'href="(details/[a-zA-Z0-9_.-]+\.html)"', local_index)))

    def verify_detail(detail: str) -> tuple[str, str]:
        expected_detail = (local_issue / detail).read_text(encoding="utf-8")
        if read_public(f"{PUBLIC_ROOT}{issue_date}/{detail}") != expected_detail:
            fail(f"public detail differs from the verified build: {detail}")
        return f"{issue_date}/{detail}", hashlib.sha256(expected_detail.encode()).hexdigest()

    # All linked detail pages remain mandatory; parallel reads reduce the
    # audit's wall-clock cost and exposure to serial CDN delays.
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        files.update(pool.map(verify_detail, details))
    return files


def main() -> int:
    issue_date = issue_date_from_args()
    if PUBLIC_DATE_ONLY_FLAG in sys.argv[1:]:
        if datetime.strptime(issue_date, "%Y-%m-%d").date().isoformat() != issue_date:
            fail(f"invalid issue date: {issue_date}")
        dated_html = read_public(f"{PUBLIC_ROOT}{issue_date}/index.html")
        if f"NIGHT SIGNAL | {issue_date}" not in dated_html:
            fail(f"public dated issue does not show {issue_date}")
        print(f"PUBLIC DATED ISSUE FOUND: {issue_date}")
        return 0
    eligible_dates = timing.eligible_latest_issue_dates()
    if issue_date not in eligible_dates and STATIC_CORRECTION_FLAG not in sys.argv[1:]:
        fail(
            "refusing ineligible publication audit: "
            f"{issue_date} not in {sorted(eligible_dates)}"
        )
    latest_issue = latest_available_issue_date()
    if latest_issue and issue_date != latest_issue:
        fail(f"{issue_date} is not the latest local issue; latest is {latest_issue}")
    if not public_content_only():
        ensure_clean_worktree()
        ensure_pushed_to_origin()
    verified_files = ensure_public_url(issue_date)
    zone = ZoneInfo("Asia/Tokyo")
    confirmed_at = datetime.now(zone)
    deadline = datetime.combine(
        datetime.strptime(issue_date, "%Y-%m-%d").date(),
        timing.load_policy().publication_deadline,
        tzinfo=zone,
    )
    issue = json.loads(read_local(ROOT / "state" / issue_date / "issue.json"))
    pending = len(issue.get("pending_editorial_events", []))
    print(json.dumps({
        "issue_date": issue_date,
        "pending_editorial_events": pending,
        "edition_complete": pending == 0,
        "confirmed_complete_by_deadline": pending == 0 and confirmed_at <= deadline,
        "confirmed_at": confirmed_at.isoformat(),
        "deadline": deadline.isoformat(),
        "confirmed_by_deadline": confirmed_at <= deadline,
        "root_sha256": verified_files["index.html"],
        "verified_files_sha256": verified_files,
    }))
    print(f"PUBLICATION AUDIT PASSED: {issue_date}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
