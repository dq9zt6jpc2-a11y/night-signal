#!/usr/bin/env python3
"""Validate an independent, create-only collection wakeup for the current JST issue."""
import json
import sys
from datetime import datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

def validate(event, changed, record, now):
    now = now.astimezone(ZoneInfo("Asia/Tokyo"))
    issue = now.date().isoformat()
    if event.get("ref") != "refs/heads/main" or changed != [f"collection-triggers/{issue}.json"]:
        raise ValueError("wakeup must change only today's exact trigger on trusted main")
    if record.get("contract") != "night-signal-collection-wakeup-v1" or record.get("issue_date") != issue:
        raise ValueError("wrong trigger contract or issue date")
    if record.get("source") != "independent-scheduled-task":
        raise ValueError("unknown wakeup source")
    try:
        created = datetime.fromisoformat(record["checked_at"])
        if created.tzinfo is None:
            raise ValueError("missing timezone")
        created = created.astimezone(ZoneInfo("Asia/Tokyo"))
    except (TypeError, KeyError, ValueError) as exc:
        raise ValueError("invalid wakeup timestamp") from exc
    if created.date()!=now.date() or not time(13,15) <= created.time() <= time(13,35) or created > now:
        raise ValueError("wakeup creation outside authorized window")
    # A queued run may be late; the caller will permit only checkpoint reuse after 13:45.
    return issue

if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        event={"ref":"refs/heads/main"}
        path=["collection-triggers/2026-12-01.json"]
        record={"contract":"night-signal-collection-wakeup-v1","source":"independent-scheduled-task","issue_date":"2026-12-01","checked_at":"2026-12-01T13:20:00+09:00"}
        now=datetime.fromisoformat("2026-12-01T13:21:00+09:00")
        assert validate(event,path,record,now)=="2026-12-01"
        assert validate(event,path,record,datetime.fromisoformat("2026-12-01T13:46:00+09:00"))=="2026-12-01"  # caller permits checkpoint only
        for ev,ch,rec,t in [(event,path+["site/index.html"],record,now),
                           ({"ref":"refs/heads/other"},path,record,now),
                           (event,path,{**record,"checked_at":"2026-12-01T13:40:00+09:00"},now),
                           (event,path,{**record,"checked_at":"2026-12-01T13:20:00"},now),
                           (event,path,{**record,"issue_date":"2026-11-30"},now),
                           (event,path,record,datetime.fromisoformat("2026-12-02T13:21:00+09:00"))]:
            try: validate(ev,ch,rec,t)
            except ValueError: pass
            else: raise AssertionError("unsafe collection wakeup accepted")
        print("COLLECTION WAKEUP SAFETY REGRESSION PASSED")
    else:
        now=datetime.now(ZoneInfo("Asia/Tokyo"))
        path=Path("collection-triggers")/(now.date().isoformat()+".json")
        print(validate(json.loads(Path(sys.argv[1]).read_text()),Path(sys.argv[2]).read_text().splitlines(),json.loads(path.read_text()),now))
