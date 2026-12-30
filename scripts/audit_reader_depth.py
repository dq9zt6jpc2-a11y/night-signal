"""Offline diagnostic. Pass packet.json review.json [source_to_translation.json]. Never publishes or edits."""
import json
import re
import sys
from collections import Counter
from pathlib import Path

import night_signal_core as core


def replay_repair(rows, missing, points, title, facts, translations):
    """No network fallback. Reuse a translation only for an identical source."""
    import night_signal_independent_editor as ed

    def translate(_, batch):
        return {"facts": {row["id"]: translations[row["fact"]]
                          for row in json.loads(batch) if row["fact"] in translations}}

    try:
        extra = ed.repair_missing_facts({"evidence": rows}, missing, translate, lambda: True)
    except ed.RecoverableReviewError:
        return "repair_unresolved"
    revised = points + [(p["text"], p["evidence_ids"], p["source_fact_ids"], []) for p in extra]
    if (core.reader_missing_context(title, facts, revised)
            or core.missing_reader_roles(title, facts, revised)
            or core.state_contract.reader_summary_violations(title, " ".join(p[0] for p in revised))):
        return "repair_unresolved"
    return "reader_checks_only_passed"


def audit(packet, review, translations=None):
    if not packet.get("evidence_sha256") or packet["evidence_sha256"] != review["evidence_sha256"]:
        raise ValueError("review does not match packet")
    events = {(req["request_id"], event["id"]): event["evidence"]
              for req in packet["requests"] for event in req["payload"]["events"]}
    date = packet["issue_date"]
    counts = Counter()
    for response in review["responses"]:
        for event in response["response"]["events"]:
            rows = events[response["request_id"], event["event_id"]]
            for item in event["items"]:
                title = item["title"]
                points = [(p["text"], p["evidence_ids"], p["source_fact_ids"], [])
                          for p in item["summary_points"]]
                facts = []
                for row in rows:
                    for ref, text in re.findall(r"\[(e\d+:f\d+)\]\s*(.*?)(?=\[e\d+:f\d+\]|$)",
                                                row.get("body", ""), re.S):
                        if (core.ARTICLE_OPTIONAL_REQUIRED_FACT_RE.search(text)
                                or core.ARTICLE_REQUIRED_FACT_TAIL_RE.search(text)
                                or core.dated_prior_action(text.strip(), date)):
                            continue
                        facts.append(dict(id=ref, evidence_id=row["id"], text=text.strip()))
                counts["items"] += 1
                old = core.reader_missing_context(title, facts, points)
                roles = core.missing_reader_roles(title, facts, points)
                if old or roles:
                    counts["inspect"] += 1
                    missing = sorted(roles | ({old} if old else set()))
                    print(date, title, missing)
                    counts[replay_repair(rows, missing, points, title, facts, translations or {})] += 1
                if len(points) < 2 or old:
                    continue
                required = {ref for row in rows for ref in row["required_fact_ids"]}
                if required <= set(points[0][2]) and not core.reader_missing_context(title, facts, points[:1]):
                    # A deletion can also remove irrelevant links. Inspect separately.
                    newly_flagged = core.missing_reader_roles(title, facts, points[:1]) - roles
                    print("tail deletion", title, sorted(newly_flagged))
                    counts["deletions_for_review"] += 1
                    counts["new_alerts"] += bool(newly_flagged)
    print(date, dict(counts))


if __name__ == "__main__":
    audit(*(json.loads(Path(path).read_text(encoding="utf-8")) for path in sys.argv[1:]))
