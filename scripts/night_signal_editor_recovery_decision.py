#!/usr/bin/env python3
"""Report whether independent editing can fit inside today's publication window."""

import json
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from publication_timing import CONFIG_PATH, load_policy


def assess(report, now, policy, owner_slots, trial_minutes, recovery_cutoff=time(22, 30)):
    zone = ZoneInfo(policy.timezone)
    now = now.astimezone(zone)
    issue = date.fromisoformat(report["issue_date"])
    deadline = datetime.combine(issue, policy.publication_deadline, zone)
    owner_grace = timedelta(minutes=policy.workflow_overhead_budget_minutes)
    if report.get("stage") == "review_missing_owner_heartbeat_missing":
        # Once the first owner has missed its heartbeat, let the independent
        # editor use the existing early watchdog and preserve time for a retry.
        handoff_slot = min(owner_slots)
    else:
        handoff_slot = max(owner_slots)
    ready_after = datetime.combine(issue, handoff_slot, zone) + owner_grace
    # If neither owner recorded even yesterday, waiting for a second clock
    # trigger after the Evidence collector finishes can lose the whole window.
    last_dates = report.get("last_owner_issue_dates", {})
    yesterday = (issue - timedelta(days=1)).isoformat()
    # A missing/stale owner must not hold sealed Evidence until a later
    # scheduled heartbeat. The primary has priority when it has a fresh,
    # active heartbeat, but not after explicitly reporting evidence_missing.
    # No unverified provider or paid route is enabled by this decision.
    last_outcomes = report.get("last_owner_outcomes", {})
    current_outcomes = report.get("owner_heartbeat_outcomes", {})
    primary_unproven = (
        last_dates.get("primary", "") < yesterday
        or last_outcomes.get("primary") in {"evidence_missing", "recovery_exhausted"}
    )
    if (
        report.get("stage") == "review_missing_owner_heartbeat_missing"
        and primary_unproven
    ) or (
        report.get("stage") == "review_missing_after_owner_heartbeat"
        and current_outcomes.get("primary") == "evidence_missing"
        and not any(value == "started" for value in current_outcomes.values())
    ):
        ready_after = datetime.combine(issue, policy.final_collection_not_before, zone)
    # Evidence is already sealed. Reserve time for Pages, orchestration, and safety.
    downstream = policy.pages_timeout_minutes + policy.workflow_overhead_budget_minutes + policy.deadline_safety_margin_minutes
    latest_single = deadline - timedelta(minutes=downstream + trial_minutes)
    latest_with_retry = latest_single - timedelta(minutes=trial_minutes)

    active_owner=False
    for role,outcome in current_outcomes.items():
        if outcome!="started":
            continue
        try:
            checked=datetime.fromisoformat(report.get("owner_heartbeat_checked_at",{}).get(role,""))
            if checked.tzinfo is not None and timedelta(0)<=now-checked<timedelta(minutes=20):
                active_owner=True
        except (TypeError,ValueError):
            pass

    if issue != now.date():
        reason = "different_issue_day"
    elif report.get("published") or report.get("review_ready") or report.get("correction_ready"):
        reason = "existing_publication_or_review"
    elif report.get("evidence_ready") is not True:
        reason = "final_evidence_missing"
    elif report.get("needs_editor_action") is not True:
        reason = "no_editor_action_requested"
    elif active_owner:
        reason = "active_owner_bounded_lease"
    elif now < ready_after:
        reason = "waiting_for_web_recovery_window"
    elif now > latest_single and now + timedelta(minutes=2 * trial_minutes + downstream) <= datetime.combine(issue, recovery_cutoff, zone):
        reason = "eligible_for_late_recovery"
    elif now > latest_single:
        reason = "insufficient_deadline_budget"
    else:
        reason = "eligible_for_independent_editor"
    return {
        "issue_date": issue.isoformat(),
        "checked_at": now.isoformat(),
        "reason": reason,
        "earliest_handoff": ready_after.isoformat(),
        "latest_single_trial": latest_single.isoformat(),
        "latest_trial_with_retry": latest_with_retry.isoformat(),
        "retry_fits": reason == "eligible_for_independent_editor" and now <= latest_with_retry,
        "deadline_missed": now > deadline and report.get("confirmed_complete_by_deadline") is not True,
        "dispatched": False,
    }


if __name__ == "__main__":
    report = json.loads(Path(sys.argv[1]).read_text())
    config = json.loads(CONFIG_PATH.read_text())
    slots = [time.fromisoformat(slot) for slot in config["editor_owner_heartbeats_jst"]]
    result = assess(report, datetime.now(ZoneInfo(config["timezone"])), load_policy(), slots,
                    config["independent_editor_trial_budget_minutes"], time.fromisoformat(config["late_recovery_cutoff_jst"]))
    print(json.dumps(result))
