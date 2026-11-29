#!/usr/bin/env python3
"""Own NIGHT SIGNAL publication timing and deadline decisions."""

from __future__ import annotations

import argparse
import json
import os
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo


ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "config" / "night_signal_operations.json"
EVIDENCE_COLLECTION_WORKFLOW = "NIGHT SIGNAL Evidence Collection"


def parse_clock(value: str) -> time:
    return datetime.strptime(value, "%H:%M").time()


def minutes(value: time) -> int:
    return value.hour * 60 + value.minute


@dataclass(frozen=True)
class TimingPolicy:
    timezone: str
    publication_deadline: time
    collection_window_anchor: time
    build_timeout_minutes: int
    pages_timeout_minutes: int
    workflow_overhead_budget_minutes: int
    deadline_safety_margin_minutes: int
    observed_schedule_delay_minutes: int
    schedule_delay_contingency_minutes: int
    schedule_heartbeats_jst: tuple[time, ...]

    @property
    def runtime_budget_minutes(self) -> int:
        return (
            self.build_timeout_minutes
            + self.pages_timeout_minutes
            + self.workflow_overhead_budget_minutes
        )

    @property
    def final_collection_not_before(self) -> time:
        value = (
            minutes(self.collection_window_anchor)
            - self.runtime_budget_minutes
            - self.deadline_safety_margin_minutes
        )
        if value < 0:
            raise ValueError("publication timing budget crosses the previous day")
        return time(hour=value // 60, minute=value % 60)

    @property
    def latest_full_collection_start(self) -> time:
        value = minutes(self.collection_window_anchor) - self.runtime_budget_minutes
        if value < 0:
            raise ValueError("publication runtime budget crosses the previous day")
        return time(hour=value // 60, minute=value % 60)

    @property
    def schedule_delay_absorption_minutes(self) -> int:
        return (
            self.observed_schedule_delay_minutes
            + self.schedule_delay_contingency_minutes
        )


def positive_int(value: Any, name: str) -> int:
    if not isinstance(value, int) or value <= 0:
        raise ValueError(f"{name} must be a positive integer")
    return value


def load_policy(path: Path = CONFIG_PATH) -> TimingPolicy:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("night_signal_operations must be an object")
    heartbeat_values = value.get("schedule_heartbeats_jst")
    if not isinstance(heartbeat_values, list) or not heartbeat_values:
        raise ValueError("schedule_heartbeats_jst must be a non-empty list")
    policy = TimingPolicy(
        timezone=str(value.get("timezone", "")),
        publication_deadline=parse_clock(str(value.get("publication_deadline", ""))),
        collection_window_anchor=parse_clock(str(value.get("collection_window_anchor", ""))),
        build_timeout_minutes=positive_int(
            value.get("build_timeout_minutes"), "build_timeout_minutes"
        ),
        pages_timeout_minutes=positive_int(
            value.get("pages_timeout_minutes"), "pages_timeout_minutes"
        ),
        workflow_overhead_budget_minutes=positive_int(
            value.get("workflow_overhead_budget_minutes"),
            "workflow_overhead_budget_minutes",
        ),
        deadline_safety_margin_minutes=positive_int(
            value.get("deadline_safety_margin_minutes"),
            "deadline_safety_margin_minutes",
        ),
        observed_schedule_delay_minutes=positive_int(
            value.get("observed_schedule_delay_minutes"),
            "observed_schedule_delay_minutes",
        ),
        schedule_delay_contingency_minutes=positive_int(
            value.get("schedule_delay_contingency_minutes"),
            "schedule_delay_contingency_minutes",
        ),
        schedule_heartbeats_jst=tuple(
            parse_clock(str(item)) for item in heartbeat_values
        ),
    )
    ZoneInfo(policy.timezone)
    if minutes(policy.publication_deadline) <= minutes(policy.collection_window_anchor):
        raise ValueError("publication deadline must follow collection window anchor")
    heartbeat_minutes = [minutes(item) for item in policy.schedule_heartbeats_jst]
    if heartbeat_minutes != sorted(set(heartbeat_minutes)):
        raise ValueError("schedule_heartbeats_jst must be unique and ordered")
    window_start = minutes(policy.final_collection_not_before)
    if heartbeat_minutes[0] > window_start - policy.schedule_delay_absorption_minutes + 5:
        raise ValueError("earliest heartbeat does not absorb the configured schedule delay")
    if not any(window_start <= item <= window_start + 5 for item in heartbeat_minutes):
        raise ValueError("schedule needs an on-time heartbeat at the publication window")
    if max(
        later - earlier
        for earlier, later in zip(heartbeat_minutes, heartbeat_minutes[1:])
    ) > 180:
        raise ValueError("schedule heartbeat gap exceeds three hours")
    return policy


def eligible_latest_issue_dates(
    now: datetime | None = None,
    policy: TimingPolicy | None = None,
) -> set[str]:
    active_policy = policy or load_policy()
    current = (now or datetime.now(ZoneInfo(active_policy.timezone))).astimezone(
        ZoneInfo(active_policy.timezone)
    )
    dates = {current.date().isoformat()}
    if current.time() < active_policy.final_collection_not_before:
        dates.add((current.date() - timedelta(days=1)).isoformat())
    return dates


def scheduled_decision(now: datetime, policy: TimingPolicy) -> str:
    current = now.astimezone(ZoneInfo(policy.timezone))
    current_minutes = current.hour * 60 + current.minute
    if current_minutes < minutes(policy.final_collection_not_before):
        return "wait"
    if current_minutes >= minutes(policy.publication_deadline):
        return "missed"
    return "run"


def near_window_wait_seconds(
    now: datetime,
    policy: TimingPolicy,
    *,
    max_wait_minutes: int = 30,
) -> int:
    """Keep a nearly-on-time GitHub runner alive instead of discarding it."""
    if max_wait_minutes <= 0:
        return 0
    current = now.astimezone(ZoneInfo(policy.timezone))
    start = datetime.combine(
        current.date(),
        policy.final_collection_not_before,
        tzinfo=ZoneInfo(policy.timezone),
    )
    from math import ceil
    seconds = ceil((start - current).total_seconds())
    if 0 < seconds <= max_wait_minutes * 60:
        return seconds
    return 0


def decision(now: datetime, event_name: str, policy: TimingPolicy) -> str:
    if event_name != "schedule":
        return "run"
    return scheduled_decision(now, policy)


def workflow_decision(
    now: datetime,
    event_name: str,
    policy: TimingPolicy,
    workflow_name: str,
) -> str:
    """Allow the collector to recover late while SLA audits still report a miss."""
    result = decision(now, event_name, policy)
    if (
        result == "missed"
        and event_name == "schedule"
        and workflow_name == EVIDENCE_COLLECTION_WORKFLOW
    ):
        # GitHub scheduled events can arrive hours late.  Refusing collection
        # here makes one delayed trigger or transient source error permanently
        # unrecoverable.  The watchdog continues to receive "missed" and report
        # the SLA breach; only the collection owner is allowed to resume the
        # same-day checkpoint chain.
        return "run"
    return result


def scheduled_fresh_collection_allowed(
    now: datetime,
    policy: TimingPolicy | None = None,
) -> bool:
    """Reserve late scheduled heartbeats for checkpoint-only recovery."""
    active_policy = policy or load_policy()
    current = now.astimezone(ZoneInfo(active_policy.timezone))
    return current.time() <= active_policy.latest_full_collection_start


def self_test() -> None:
    policy = load_policy()
    if policy.runtime_budget_minutes != 105:
        raise SystemExit("runtime budget must match the workflow timeout")
    if policy.schedule_delay_contingency_minutes != policy.runtime_budget_minutes:
        raise SystemExit("schedule delay contingency must cover one full runtime budget")
    if policy.final_collection_not_before != time(13, 15):
        raise SystemExit("final collection window must be derived as 13:15 JST")
    if policy.latest_full_collection_start != time(13, 45):
        raise SystemExit("latest full collection start must preserve the runtime budget")
    if not any(
        value > policy.latest_full_collection_start
        for value in policy.schedule_heartbeats_jst
    ):
        raise SystemExit("schedule needs one checkpoint-only recovery heartbeat")
    zone = ZoneInfo(policy.timezone)
    cases = {
        "2099-01-01T13:14:00+09:00": "wait",
        "2099-01-01T13:15:00+09:00": "run",
        "2099-01-01T15:29:00+09:00": "run",
        "2099-01-01T15:30:00+09:00": "run",
        "2099-01-01T19:00:00+09:00": "missed",
    }
    for raw, expected in cases.items():
        actual = scheduled_decision(datetime.fromisoformat(raw).astimezone(zone), policy)
        if actual != expected:
            raise SystemExit(f"timing decision mismatch: {raw}: {actual} != {expected}")
    if decision(datetime.now(zone), "workflow_dispatch", policy) != "run":
        raise SystemExit("manual recovery must not be mistaken for a scheduled heartbeat")
    missed = datetime.fromisoformat("2099-01-01T19:15:00+09:00").astimezone(zone)
    if workflow_decision(
        missed,
        "schedule",
        policy,
        EVIDENCE_COLLECTION_WORKFLOW,
    ) != "run":
        raise SystemExit("late collector could not recover a missing same-day checkpoint")
    if workflow_decision(
        missed,
        "schedule",
        policy,
        "Audit NIGHT SIGNAL publication",
    ) != "missed":
        raise SystemExit("deadline audit no longer reports a missed publication SLA")
    if near_window_wait_seconds(
        datetime.fromisoformat("2099-01-01T12:47:00+09:00"), policy
    ) != 28 * 60:
        raise SystemExit("near-window runner was not retained until 13:15")
    if near_window_wait_seconds(
        datetime.fromisoformat("2099-01-01T12:44:59+09:00"), policy
    ) != 0:
        raise SystemExit("early runner was retained beyond the bounded wait")
    if near_window_wait_seconds(
        datetime.fromisoformat("2099-01-01T13:15:00+09:00"), policy
    ) != 0:
        raise SystemExit("on-window runner should not sleep")
    if not scheduled_fresh_collection_allowed(
        datetime.fromisoformat("2099-01-01T13:45:00+09:00"), policy
    ):
        raise SystemExit("on-budget final collection was rejected")
    if scheduled_fresh_collection_allowed(
        datetime.fromisoformat("2099-01-01T13:46:00+09:00"), policy
    ):
        raise SystemExit("late checkpoint recovery could start a full collection")
    print("PUBLICATION TIMING SELF-TEST PASSED")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--decision", action="store_true")
    parser.add_argument("--issue-deadline", metavar="YYYY-MM-DD")
    parser.add_argument("--near-window-wait-seconds", action="store_true")
    parser.add_argument("--max-wait-minutes", type=int, default=30)
    parser.add_argument("--event-name", default="schedule")
    parser.add_argument("--now")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        self_test()
        return 0
    policy = load_policy()
    if args.near_window_wait_seconds:
        now = (
            datetime.fromisoformat(args.now)
            if args.now
            else datetime.now(ZoneInfo(policy.timezone))
        )
        print(
            near_window_wait_seconds(
                now,
                policy,
                max_wait_minutes=args.max_wait_minutes,
            )
        )
        return 0
    if args.issue_deadline:
        zone = ZoneInfo(policy.timezone)
        issue_date = datetime.strptime(args.issue_deadline, "%Y-%m-%d").date()
        deadline = datetime.combine(issue_date, policy.publication_deadline, tzinfo=zone)
        now = datetime.fromisoformat(args.now) if args.now else datetime.now(zone)
        print("missed" if now >= deadline else "pending")
        return 0
    if args.decision:
        now = (
            datetime.fromisoformat(args.now)
            if args.now
            else datetime.now(ZoneInfo(policy.timezone))
        )
        print(
            workflow_decision(
                now,
                args.event_name,
                policy,
                os.getenv("GITHUB_WORKFLOW", ""),
            )
        )
        return 0
    print(
        json.dumps(
            {
                "timezone": policy.timezone,
                "publication_deadline": policy.publication_deadline.strftime("%H:%M"),
                "runtime_budget_minutes": policy.runtime_budget_minutes,
                "deadline_safety_margin_minutes": policy.deadline_safety_margin_minutes,
                "final_collection_not_before": policy.final_collection_not_before.strftime(
                    "%H:%M"
                ),
                "latest_full_collection_start": policy.latest_full_collection_start.strftime(
                    "%H:%M"
                ),
                "schedule_delay_absorption_minutes": policy.schedule_delay_absorption_minutes,
                "observed_schedule_delay_minutes": policy.observed_schedule_delay_minutes,
                "schedule_delay_contingency_minutes": policy.schedule_delay_contingency_minutes,
                "schedule_heartbeats_jst": [
                    item.strftime("%H:%M") for item in policy.schedule_heartbeats_jst
                ],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
