"""Is the service doing its job today? (spec 2026-12-23, part G)

    python -m aetherguard.live health [--date today] [--deadline HH:MM]

Prints what is wrong and writes it to `<live_dir>/health.json`. The exit code is 1 when something is wrong. A run or lead that is still
missing before `--deadline` (IST) is only a warning, because a later start can still deliver it; a broken issue log, a
file changed after it was issued or a run that failed its own audit is a failure at any hour."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from . import issue_log

GAP_DAYS = 7
CHAIN_DAYS = 3          # the cloud run holds the files of the last days only


def check(live_dir: Path, day: date) -> dict:
    """{date, late, failures, gaps}: `late` can still be mended by a later run of the day, `failures` cannot."""
    live_dir, late, failures = Path(live_dir), [], []
    path = live_dir / day.isoformat() / "run.json"
    if not path.is_file():
        late.append(f"no run for {day}")
    else:
        summary = json.loads(path.read_text(encoding="utf-8"))
        absent = [f"D+{k}" if k != "0" else "D" for k, v in sorted(summary["leads"].items()) if not v["published"]]
        if absent:
            late.append(f"no forecast for {', '.join(absent)}")
        if summary["imd_day_inputs"]["D"]["product"] == "missing":
            late.append("the rain of the day could not be assembled")
        if not summary["leads"]["0"]["n_scored"]:
            late.append("no cell has a score for the day")
        if (summary.get("audit") or {}).get("total_violations"):
            failures.append(f"the audit of the run found {summary['audit']['total_violations']} violations")
        for key, name in (("district_warnings", "the district warnings"), ("issue", "the issue log entry")):
            if (summary.get(key) or {}).get("status") == "failed":
                failures.append(f"{name} failed: {summary[key]['reason']}")
        try:
            changed = issue_log.unlogged_files(live_dir, day)
        except issue_log.IssueLogError:
            changed = []                                # reported by the chain check below
        if changed:
            failures.append(f"published files that the issue log does not list: {', '.join(changed)}")
    for issuer in issue_log.issuers(live_dir):
        problems = issue_log.verify(live_dir, issuer, day - timedelta(days=CHAIN_DAYS))["problems"]
        if problems:
            failures.append(f"the issue log of {issuer} is not intact: {problems[0]}" + (f" (and {len(problems) - 1} more)" if len(problems) > 1 else ""))
    gaps = [d.isoformat() for k in range(GAP_DAYS, 0, -1)
            if not (live_dir / (d := day - timedelta(days=k)).isoformat() / "run.json").is_file()]
    return {"date": day.isoformat(), "late": late, "failures": failures, "gaps": gaps}


def main(live_dir: Path, day: date, deadline: str = "00:00", now: datetime | None = None) -> int:
    now = (now or datetime.now(timezone.utc)).astimezone(issue_log.IST)
    limit = datetime.combine(day, datetime.strptime(deadline, "%H:%M").time(), tzinfo=issue_log.IST)
    result = check(live_dir, day)
    failed = bool(result["failures"] or (result["late"] and now >= limit))
    result.update(checked_ist=now.isoformat(timespec="seconds"), healthy=not (result["failures"] or result["late"]))
    Path(live_dir).mkdir(parents=True, exist_ok=True)
    (Path(live_dir) / "health.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    for text in result["failures"]:
        print(f"FAILURE: {text}")
    for text in result["late"]:
        print(f"{'FAILURE' if now >= limit else 'waiting'}: {text}")
    if result["gaps"]:
        print(f"days without a run in the last {GAP_DAYS}: {', '.join(result['gaps'])}")
    if result["healthy"]:
        print(f"{day}: healthy")
    return int(failed)
