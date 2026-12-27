"""Exercise midnight eligibility without network, models or publication."""
from datetime import datetime, time
from zoneinfo import ZoneInfo
from night_signal_editor_recovery_decision import assess, load_policy


def check():
    policy = load_policy()
    def decision(hour=1, saved=True, **changes):
        report = dict(issue_date="2026-12-27", evidence_ready=True, needs_editor_action=True)
        report.update(changes)
        now = datetime(2026, 12, 28, hour, 0, tzinfo=ZoneInfo(policy.timezone))
        return assess(report, now, policy, [time(13)], 20, saved_only=saved)
    ok = decision()
    assert ok["reason"] == "eligible_for_late_recovery"
    assert ok["deadline_missed"] and not ok["retry_fits"]
    assert decision(saved=False)["reason"] == "different_issue_day"
    assert decision(issue_date="2026-12-26")["reason"] == "different_issue_day"
    assert decision(5)["reason"] == "insufficient_deadline_budget"
    for key in ("published", "review_ready", "correction_ready"):
        assert decision(**{key: True})["reason"] == "existing_publication_or_review"
    assert decision(evidence_ready=False)["reason"] == "final_evidence_missing"
    assert decision(needs_editor_action=False)["reason"] == "no_editor_action_requested"
    assert decision(owner_heartbeat_outcomes={"primary":"started"},
                    owner_heartbeat_checked_at={"primary":"2026-12-28T00:55:00+09:00"})["reason"] == "active_owner_bounded_lease"


if __name__ == "__main__":
    check()
