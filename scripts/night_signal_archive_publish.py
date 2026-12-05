#!/usr/bin/env python3
"""Install an independently validated historical correction without moving latest.

The source commit and old review are immutable. Corrections remain accessible
after the rolling archive rotates. No model calls and no change to the latest
root, issue marker or current state. Reader verification is a separate step.
"""
from __future__ import annotations
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import html
import json
import re
import shutil
from urllib.parse import urlsplit
from pathlib import Path

import night_signal_archive_preflight as pre
import publication_audit as audit

LINK = '<p><a href="corrections/index.html">過去号の訂正版</a></p>'


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def link_archive(path):
    s = path.read_text(encoding="utf-8")
    if LINK not in s:
        if "</main>" not in s:
            raise ValueError("archive index has no insertion anchor")
        path.write_text(s.replace("</main>", LINK+"\n</main>",1),encoding="utf-8")


def correction_index(site):
    root = site/"corrections"
    dates = sorted((p.name for p in root.iterdir() if p.is_dir() and
                    re.fullmatch(r"20\d{2}-\d{2}-\d{2}",p.name) and (p/"index.html").is_file()),reverse=True)
    links = "\n".join(f'<li><a href="{d}/index.html">{d} 訂正版</a> — <a href="{d}/correction.html">訂正内訳</a></li>' for d in dates)
    (root/"index.html").write_text(
        '<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        '<title>NIGHT SIGNAL | 過去号の訂正版</title><body><main><h1>過去号の訂正版</h1>'
        '<p>発行時の原典・日付を保持し、訂正履歴として掲載します。定刻公開の実績は遡って変更しません。</p>'
        f'<ul>{links}</ul><p><a href="../archive.html">アーカイブ</a> <a href="../index.html">最新号</a></p>'
        '</main></body></html>\n',encoding="utf-8")


def preserve_same_day_corrections(repo, issue, staged, patch=None):
    """A cumulative archive patch must not resurrect a same-day correction.

    Recover the last committed current-issue review even after rolling state
    deletion. A separate reader receipt is still required for archive credit;
    this is a conservative non-regression gate, not publication proof.
    """
    path = f"state/{issue}/issue.json"
    commits = pre.run(repo, "git", "log", "--first-parent", "--diff-filter=AM",
                      "--format=%H", "--", path).splitlines()
    if not commits:
        raise ValueError("cannot identify last committed issue snapshot")
    commit = commits[0]
    previous = json.loads(pre.run(repo, "git", "show", f"{commit}:{path}"))
    old_review = json.loads(pre.run(repo, "git", "show", f"{commit}:state/{issue}/editor_review.json"))
    incoming = pre.load(staged/"issue.json")
    new_review = pre.load(staged/"editor_review.json")
    if previous["issue_date"] != issue or incoming["issue_date"] != issue:
        raise ValueError("historical continuity issue date mismatch")
    if previous["coverage_manifest"]["evidence_sha256"] != incoming.get("archive_source_supplements",{}).get(
            "base_evidence_sha256", incoming["coverage_manifest"]["evidence_sha256"]):
        raise ValueError("historical correction cannot silently replace an accepted late-evidence revision")
    def pending(obj):
        return {(r["request_id"],r["event_id"]) for r in obj.get("pending_editorial_events",[])}
    def cards(obj):
        return {json.dumps(c,ensure_ascii=False,sort_keys=True) for c in obj["cards"]}
    def decisions(obj):
        return {(r["request_id"],e["event_id"]):e for r in obj["responses"] for e in r["response"]["events"]}
    wanted, actual = decisions(old_review), decisions(new_review)
    # The exact original preflight has already proved every explicit
    # published-title removal and the unchanged sealed Evidence. Permit
    # these manual exceptions against a later accepted same-day version
    # only when the same event is still published and the exact title exists.
    explicit = {}
    if patch and patch.get("manual_published_defect_replay") is True:
        for r in patch["changes"]:
            key = (r["request_id"],r["event_id"])
            if r.get("previous_decision") != "publish" or wanted.get(key,{}).get("decision") != "publish":
                continue
            title = r.get("previous_title")
            title_count = sum(c["title"] == title for c in previous["cards"])
            pinned_static = r.get("prior_static_exclusion_commit")
            # A prior static render correction can remove a known bad card
            # without advancing its editorial ledger. Reconcile that already-
            # absent card only against the pinned last accepted issue snapshot
            # and the exact original review title already tested by preflight.
            static_already_removed = (
                pinned_static == commit and title_count == 0
                and [item.get("title") for item in wanted[key].get("items", [])] == [title]
            )
            exact_current_removal = title_count == 1 and pinned_static is None
            if (r.get("decision") not in ("wrong_entity_or_category","background_or_navigation","duplicate_previous_event","duplicate_current_issue_event","no_material_update") or
                not (exact_current_removal or static_already_removed) or
                any(c["title"] == title for c in incoming["cards"]) or
                actual.get(key,{}).get("decision") != r["decision"]):
                raise ValueError("archive manual correction does not bind the accepted published title and event")
            explicit[key] = title
    protected = dict(previous,cards=[c for c in previous["cards"] if c["title"] not in explicit.values()])
    if not pending(incoming) <= pending(previous) or not cards(protected) <= cards(incoming):
        raise ValueError("archive would regress the last accepted same-day edition")
    for key, row in wanted.items():
        if key not in explicit and row["decision"] != "pending_validation" and (key not in actual or actual[key] != row):
            raise ValueError("archive would undo a previously accepted or excluded same-day event")


def preserve_corrected_archive(dest, staged, patch, *, supplements=()):
    """Allow a cumulative replay to remove another exact published defect, never undoing prior decisions."""
    before, after = pre.load(dest/"issue.json"), pre.load(staged/"issue.json")

    def decision_index(review):
        entries = [(row["request_id"], event["event_id"], event)
                   for row in review["responses"] for event in row["response"]["events"]]
        index = {(rid, eid): event for rid, eid, event in entries}
        if len(entries) != len(index):
            raise ValueError("duplicate decisions in corrected archive review")
        return index

    old = decision_index(pre.load(dest/"editor_review.json"))
    new = decision_index(pre.load(staged/"editor_review.json"))
    try:
        pre.unchanged_articles(before, after)
    except ValueError:
        # Only the alternate removal path can relax the pending-progress rule.
        explicit = [row for row in patch["changes"] if row.get("previous_decision") == "publish"]
        if not explicit or supplements:
            raise
    else:
        if any(event["decision"] != "pending_validation" and new.get(key) != event
               for key, event in old.items()):
            raise ValueError("correction would alter a prior archive decision")
        return

    pre.validate_published_defects(patch, explicit)
    if old.keys() != new.keys():
        raise ValueError("corrected archive review inventory changed")
    if before.get("archive_source_supplements") != after.get("archive_source_supplements"):
        raise ValueError("published-only correction changed existing supplements")
    by_id = {(row["request_id"], row["event_id"]): row for row in explicit}
    additions = []
    for key in old:
        if old[key] == new[key]:
            continue  # Includes already recorded cumulative exclusions; never counts as progress.
        row = by_id.get(key)
        if (row is None or old[key].get("decision") != "publish" or
                [item.get("title") for item in old[key].get("items", [])] != [row["previous_title"]] or
                new[key] != {"event_id": key[1], "decision": row["decision"], "items": []}):
            raise ValueError("published-only correction would alter a prior archive decision")
        additions.append(row)
    pre.published_only_change(before, after, dict(patch, changes=additions))


def install(repo, request_path, work):
    repo, request_path, work = repo.resolve(), request_path.resolve(), work.resolve()
    req = pre.load(request_path)
    issue = req["issue_date"]
    latest = (repo/".night-signal-issue-date").read_text().strip()
    if (req.get("contract")!="night-signal-archive-correction-v1" or
            not re.fullmatch(r"20\d{2}-\d{2}-\d{2}",issue) or issue>=latest or
            request_path != repo/"archive-corrections"/issue/"request.json"):
        raise ValueError("correction must target an explicitly requested older issue, never latest")
    source_commit=req["source_commit"]
    work.mkdir(parents=True,exist_ok=False)
    patch=work/"patch.json"
    patch.write_text(json.dumps(req["patch"],ensure_ascii=False)+"\n",encoding="utf-8")
    staged=work/"preflight"
    pre.preflight(repo,source_commit,issue,patch,staged,render=True,supplements=req.get("supplements",[]))
    receipt=pre.load(staged/"preflight.json")
    if not receipt.get("archive_render_verified"):
        raise ValueError("archive render was not gated")
    preserve_same_day_corrections(repo, issue, staged, req["patch"])
    dest=repo/"archive-recovery"/"corrected"/issue
    if dest.exists():
        if req.get("expected_previous_issue_sha256")!=sha(dest/"issue.json"):
            raise ValueError("archive correction base moved")
        preserve_corrected_archive(dest, staged, req["patch"], supplements=req.get("supplements", []))
    elif req.get("expected_previous_issue_sha256") is not None:
        raise ValueError("unexpected previous correction hash")
    site=repo/"site"
    root_sha=sha(site/"index.html")
    marker_sha=sha(repo/".night-signal-issue-date")
    latest_sha=sha(site/latest/"index.html")
    # Publish a persistent correction copy. Preserve old received-date URLs
    # if the issue is still in the ordinary rolling archive.
    persistent=site/"corrections"/issue
    if persistent.exists():
        shutil.rmtree(persistent)
    persistent.parent.mkdir(parents=True,exist_ok=True)
    shutil.copytree(staged/"site",persistent)
    index=persistent/"index.html"
    s=index.read_text(encoding="utf-8").replace('href="../archive.html"','href="../../archive.html"').replace('href="../index.html"','href="../../index.html"')
    index.write_text(s,encoding="utf-8")
    retained=site/issue
    if retained.exists():
        shutil.rmtree(retained)
        shutil.copytree(staged/"site",retained)
    # Publish a visible correction receipt; even excluded noise is an
    # editorial correction, not a retroactive claim of on-time completeness.
    changes = req["patch"]["changes"]
    rows = "".join("<li>"+html.escape(r["request_id"]+"/"+r["event_id"]+": "+r["decision"]+" — "+r["reason"])+"</li>" for r in changes)
    if req.get("supplements"):
        supplemental=pre.load(staged/"archive_source_supplement_receipt.json")
        for row in supplemental["receipts"]:
            rows += "<li>"+html.escape(row["request_id"]+"/"+row["event_id"]+": original source recovered later — "+row["source_url"]+"; acquired "+row["acquired_at_jst"])+"</li>"
    correction = ('<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<title>NIGHT SIGNAL | {issue} 訂正内訳</title><main><h1>{issue} 訂正内訳</h1>'
        f'<p>未完了候補：{receipt["previous_pending"]}件 → {receipt["remaining_pending"]}件。記事数：{receipt["previous_cards"]}件 → {receipt["corrected_cards"]}件。</p>'
        '<p>発行時の原典と検証済み記事を保持して訂正しました。元の公開時刻は変更しません。未完了候補が残る場合、全件訂正完了ではありません。</p>'
        f'<ol>{rows}</ol><p><a href="index.html">訂正版へ戻る</a></p></main></html>\n')
    for directory in [persistent,retained] if retained.exists() else [persistent]:
        (directory/"correction.html").write_text(correction,encoding="utf-8")
        page=directory/"index.html"
        page_text=page.read_text(encoding="utf-8")
        if "</main>" not in page_text:
            raise ValueError("dated issue lacks correction notice anchor")
        page.write_text(page_text.replace("</main>",'<p><a href="correction.html">この号の訂正内訳</a></p>\n</main>',1),encoding="utf-8")
    dest.mkdir(parents=True,exist_ok=True)
    (dest/"reader-verification.json").unlink(missing_ok=True)
    for name in ("issue.json","editor_review.json","plus_review_receipt.json","eval_report.json","preflight.json"):
        shutil.copy2(staged/name,dest/name)
    if req.get("supplements"):
        for name in ("evidence.json","archive_source_supplement_receipt.json"):
            shutil.copy2(staged/name,dest/name)
    correction_index(site)
    link_archive(site/"archive.html")
    for directory in [persistent,retained] if retained.exists() else [persistent]:
        for page in directory.rglob("*.html"):
            for match in re.finditer(r'(?:href|src)="([^"]+)"',page.read_text(encoding="utf-8")):
                target=urlsplit(html.unescape(match.group(1)))
                if target.scheme or target.netloc or not target.path:
                    continue
                path=(page.parent/target.path).resolve()
                if not path.is_relative_to(site.resolve()) or not path.is_file():
                    raise ValueError("broken correction page link: "+str(page)+" -> "+target.path)
    if root_sha!=sha(site/"index.html") or marker_sha!=sha(repo/".night-signal-issue-date") or latest_sha!=sha(site/latest/"index.html"):
        raise ValueError("historical correction changed the latest issue")
    return {"issue_date":issue,"latest_issue":latest,"pending_before":receipt["previous_pending"],"pending_after":receipt["remaining_pending"],"retained_dated_page":retained.exists()}


def verify(repo, issue):
    site=repo/"site"
    root=site/"corrections"/issue
    urls=[]
    for base in [root,site/issue]:
        if not base.is_dir(): continue
        for p in sorted(p for p in base.rglob("*") if p.is_file() and p.suffix in {".html",".css"}):
            relative=p.relative_to(site).as_posix()
            urls.append(relative)
    def verify_one(relative):
        actual=audit.read_public(audit.PUBLIC_ROOT+relative)
        if actual != (site/relative).read_text(encoding="utf-8"):
            raise ValueError("reader page differs: "+relative)
    with ThreadPoolExecutor(max_workers=6) as executor:
        list(executor.map(verify_one,urls))
    if not urls or audit.read_public(audit.PUBLIC_ROOT+"corrections/index.html")!=(site/"corrections/index.html").read_text(encoding="utf-8"):
        raise ValueError("archive correction index not reader-verified")
    if audit.read_public(audit.PUBLIC_ROOT+"archive.html")!=(site/"archive.html").read_text(encoding="utf-8"):
        raise ValueError("archive navigation not reader-verified")
    result={"issue_date":issue,"reader_publication_verified":True,"verified_pages":len(urls),"verified_files":urls}
    print(json.dumps(result,ensure_ascii=False))
    return result


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="action",required=True)
    a=sub.add_parser("install"); a.add_argument("repo",type=Path);a.add_argument("request",type=Path);a.add_argument("work",type=Path)
    a=sub.add_parser("verify");a.add_argument("repo",type=Path);a.add_argument("issue")
    args=p.parse_args()
    if args.action=="install": print(json.dumps(install(args.repo,args.request,args.work),ensure_ascii=False))
    else: verify(args.repo,args.issue)
