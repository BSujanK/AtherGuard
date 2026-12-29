"""What a started run of the workflow live-daily does now: run, sleep on the runner until the run time, wait an hour, or stop.

    python scripts/cloud_gate.py            reads EVENT, ENABLED, RELAY and OLDER_RUNS; writes `do`, `date` and `started`

GitHub starts a scheduled run minutes to nine hours after its time and drops some altogether: from 17 to 23 December 2026 every start between
05:00 and 16:00 IST was missing, while runs did start between 00:30 and 04:30. So a run that starts early waits for the run time
in steps of an hour (a GitHub environment with a wait timer, which holds no runner), and only the last part on the runner.
"""
from __future__ import annotations

import os
import time
from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
RUN_AT = 11 * 60                # minutes after midnight, IST
LONGEST_SLEEP = 90              # minutes; more than an hour, so that the last step does not end after the run time


def decide(now: datetime, event: str, enabled: bool, relay: bool, older_runs: int) -> str:
    """`run`, `sleep`, `hour` or `stop`. A run started by hand always goes ahead; the `relay` is a run that this workflow started after an
    hour of waiting. One waiting run is enough, so another one that starts early stops while an older one is there."""
    if event == "workflow_dispatch" and not relay:
        return "run"
    if not enabled:
        return "stop"
    left = RUN_AT - (now.hour * 60 + now.minute)
    if left <= 0:
        return "run"
    if older_runs and not relay:
        return "stop"
    return "sleep" if left <= LONGEST_SLEEP else "hour"


def main() -> int:
    now = datetime.now(IST)
    what = decide(now, os.environ["EVENT"], os.environ.get("ENABLED") == "true", os.environ.get("RELAY") == "true",
                  int(os.environ.get("OLDER_RUNS") or 0))
    print(f"{now:%H:%M} IST: {what}", flush=True)
    if what == "sleep":
        run_at = now.replace(hour=RUN_AT // 60, minute=RUN_AT % 60, second=0, microsecond=0)
        time.sleep((run_at - now).total_seconds())
        what = "run"
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        output.write(f"do={what}\ndate={now:%Y-%m-%d}\nstarted={int(now.timestamp())}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
