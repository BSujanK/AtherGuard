"""What the system said, when it said it, and what happened: the live service judged from its issue log.

    python -m aetherguard.verify accountability [--today YYYY-MM-DD]     # reports/accountability.{json,md}

The rules were declared before the live landslides were collected (spec 2026-12-23-aetherguard-accountability, section 4):

* only the first publication of a run day counts, whichever host made it; a statement made after the day it is about never
  counts, and a day without a statement counts as "nothing said", so an outage at a landslide is a miss;
* D+1 to D+3 count when issued before the target day began (IST). Lead 0 is issued on the day itself, so it is shown apart and
  never called a warning in advance;
* a warning in advance is one the newest forecast before the day still held; levels held over without rain data say nothing;
* a hit at a level: a cell within 10 km was at that level or above for the day of the landslide;
* chance: the share of the days with a statement, so that an outage does not make chance look small (`local`: around the same place, `regional`: around every assessed cell of the region) at which
  such an alarm stood. Gain is hits over the hits expected by chance; the p-value is the Poisson-binomial upper tail.

Landslides are read from `<data>/raw/manual/live_events/*.csv` (the header of `verify.ledger`), a folder of its own so that a
live event never enters the frozen held-out inventories."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from itertools import groupby
from pathlib import Path

import numpy as np
import pandas as pd

from ..alerts.levels import LEVEL_NAMES
from ..config import PROJECT_ROOT, data_root
from ..hazard.jsonio import dump_json
from ..grid import region_of
from ..live import issue_log
from ..live.republish import scored
from ..manifest import sha256_file
from . import case_crossover as cc
from .heldout import event_clusters
from .ledger import load_reported
from .matching import Tolerance, rows_within

REPORT_STEM = "accountability"
LEADS, LEVELS = (0, 1, 2, 3), (1, 2, 3)
TOLERANCE_KM = Tolerance().km
FEW_SLIDES = 10
NO_RUN, TOO_LATE, NO_FORECAST, BLIND = "no run", "computed after the day", "no forecast", "no rain data, so no score"
COMPLETE, INCOMPLETE = "complete", "incomplete"
CALENDAR_FILE = Path(PROJECT_ROOT) / "configs" / "storm_calendar.json"
SCORE_LEAD, SCORE_LEVEL, CLOSING_DAYS = 1, 2, 30


def events_dir() -> Path:
    return data_root() / "raw" / "manual" / "live_events"


# ------------------------------------------------------------------------------------------------- the statements

def first_publications(entries: list[dict]) -> dict[date, dict]:
    """{run day: its first publication}."""
    out: dict[date, dict] = {}
    for entry in sorted(entries, key=lambda e: e["issued_utc"]):
        out.setdefault(date.fromisoformat(entry["run_date"]), entry)
    return out


def statement(first: dict[date, dict], target: date, lead: int) -> tuple[dict | None, str | None]:
    """(the publication that spoke about `target` at `lead` in time, None) or (None, why there is none)."""
    entry = first.get(target - timedelta(days=lead))
    if entry is None:
        return None, NO_RUN
    when = issue_log.timing(entry["issued_utc"], target)
    if when == issue_log.AFTER or (lead > 0 and when != issue_log.ADVANCE):
        return None, TOO_LATE
    if not entry["leads"][str(lead)]["published"]:
        return None, NO_FORECAST
    if not scored(entry["leads"][str(lead)]):
        return None, BLIND
    return entry, None


class Record:
    """Levels said in time, per lead: `levels[lead]` is cells x days, -1 where nothing was said (or the cell has no row)."""

    def __init__(self, live_dir: Path, cells: pd.DataFrame, today: date, entries: list[dict] | None = None) -> None:
        self.entries = issue_log.all_entries(live_dir) if entries is None else entries
        if not self.entries:
            raise ValueError("the issue log is empty: run `python -m aetherguard.live log import` or a live run first")
        self.first = first_publications(self.entries)
        start = min(self.first)
        self.days = [start + timedelta(days=k) for k in range((today - start).days + 1)]
        self.cells = cells.sort_values("cell_id").reset_index(drop=True)
        ids = pd.Index(self.cells["cell_id"].to_numpy(dtype=np.int64))
        self.levels = {k: np.full((len(ids), len(self.days)), -1, dtype=np.int8) for k in LEADS}
        self.why = {k: [None] * len(self.days) for k in LEADS}
        self.expected_slides = 0.0
        loaded: dict[str, pd.DataFrame] = {}
        for lead in LEADS:
            for j, target in enumerate(self.days):
                entry, self.why[lead][j] = statement(self.first, target, lead)
                if entry is None:
                    continue
                table = loaded.setdefault(entry["hash"], None)
                if table is None:
                    table = loaded[entry["hash"]] = issue_log.snapshot(live_dir, entry)
                said = table[table["lead"] == lead]
                rows = ids.get_indexer(said["cell_id"])
                self.levels[lead][rows[rows >= 0], j] = said["level"].to_numpy()[rows >= 0]
                if lead == 0:
                    self.expected_slides += float(np.nansum(said["risk"].to_numpy(dtype=np.float64)))
        self.near = rows_within(ids.to_numpy(), ids.to_numpy(), TOLERANCE_KM)

    def share(self, alarmed: np.ndarray, lead: int) -> np.ndarray:
        """The share of the days with a statement at `lead` on which `alarmed` (..., days) holds."""
        said = np.array([why is None for why in self.why[lead]])
        return alarmed[..., said].mean(axis=-1) if said.any() else np.zeros(alarmed.shape[:-1])

    def around(self, rows: np.ndarray, lead: int) -> np.ndarray:
        """The highest level among `rows` on every day."""
        return self.levels[lead][rows].max(axis=0) if len(rows) else np.full(len(self.days), -1, dtype=np.int8)


# ------------------------------------------------------------------------------------------------------ service

def service(record: Record, today: date) -> dict:
    days, late_day = [], {}
    for day in record.days:
        entry = record.first.get(day)
        if entry is None:
            days.append({"date": day.isoformat(), "status": NO_RUN})
            continue
        when = issue_log.timing(entry["issued_utc"], day)
        absent = [k for k in "0123" if not scored(entry["leads"][k])]
        days.append({"date": day.isoformat(), "issued_utc": entry["issued_utc"], "issuer": entry["issuer"], "kind": entry["kind"],
                     "status": TOO_LATE if when == issue_log.AFTER else INCOMPLETE if absent else COMPLETE,
                     "absent_leads": [int(k) for k in absent], "audit_violations": entry["audit_violations"]})
        if when == issue_log.SAME_DAY:
            local = datetime.fromisoformat(entry["issued_utc"]).astimezone(issue_log.IST)
            late_day[day] = local.hour * 60 + local.minute
    counts = {s: sum(d["status"] == s for d in days) for s in (COMPLETE, INCOMPLETE, TOO_LATE, NO_RUN)}
    minutes = sorted(late_day.values())
    clock = lambda m: f"{m // 60:02d}:{m % 60:02d}"
    return {"first_day": record.days[0].isoformat(), "last_day": today.isoformat(), "n_days": len(days), "counts": counts,
            "median_first_issue_ist": clock(minutes[len(minutes) // 2]) if minutes else None,
            "latest_first_issue_ist": clock(minutes[-1]) if minutes else None,
            "reissued_days": sum(n > 1 for n in pd.Series([(e["issuer"], e["run_date"]) for e in record.entries]).value_counts()),
            "outages": outages([d["status"] == COMPLETE for d in days]), "days": days}


def outages(complete: list[bool]) -> dict:
    """The service as reliability figures (Guzzetti et al. 2020, section 6.4): an outage is a run of days without all four days in time."""
    lengths = [len(list(run)) for good, run in groupby(complete) if not good]
    return {"available": sum(complete) / len(complete), "count": len(lengths), "mean_days": sum(lengths) / len(lengths) if lengths else 0.0,
            "longest_days": max(lengths, default=0), "days_between": sum(complete) / len(lengths) if lengths else None}


# ------------------------------------------------------------------------------------------- landslides and skill

def independent(events: pd.DataFrame) -> pd.DataFrame:
    """One row per landslide: the most precisely located report of each group within 10 km and 1 day."""
    if events.empty:
        return events.assign(reports=pd.Series(dtype="int64"), first_date=events["date"])
    events = events.assign(cluster=event_clusters(events[["cell_id", "date"]]))
    events["reports"] = events.groupby("cluster")["cell_id"].transform("size")
    events["first_date"] = events.groupby("cluster")["date"].transform("min")
    return (events.sort_values(["cluster", "accuracy_km", "date"], na_position="last").drop_duplicates("cluster")
            .sort_values(["date", "cell_id"]).drop(columns="cluster").reset_index(drop=True))


def findings(record: Record, events: pd.DataFrame) -> list[dict]:
    """Per landslide: what was said at each lead about its place and day, and how often that was said there anyway."""
    out = []
    panel = record.cells["cell_id"].to_numpy(dtype=np.int64)
    near = rows_within(events["cell_id"].to_numpy(dtype=np.int64), panel, TOLERANCE_KM) if len(events) else []
    for (_, event), rows in zip(events.iterrows(), near):
        j = record.days.index(event["date"].date())
        leads = {}
        for lead in LEADS:
            series = record.around(rows, lead)
            said, why = int(series[j]), record.why[lead][j]
            leads[str(lead)] = {
                "level": said if why is None and len(rows) else None, "level_name": LEVEL_NAMES[said] if said >= 0 else None,
                "why_nothing": why or ("no assessed cell within 10 km" if not len(rows) else None),
                "days_at_or_above": {LEVEL_NAMES[k]: float(record.share(series >= k, lead)) for k in LEVELS}}
        advance = [v["level"] for k, v in leads.items() if k != "0" and v["level"] is not None]
        out.append({"date": event["date"].date().isoformat(), "place": event["location_text"], "source_url": event["source_url"],
                    "accuracy_km": event["accuracy_km"], "reports": int(event["reports"]), "cells_within_10_km": len(rows),
                    "region": region_of(event["latitude"], event["longitude"]), "leads": leads,
                    "best_level_in_advance": max(advance) if advance else None, "finding": finding(leads, advance)})
    return out


def finding(leads: dict, advance: list[int]) -> str:
    """One sentence. `advance` holds the levels said before the day, newest first: a warning that a later forecast took back did
    not stand when the day came."""
    if advance and advance[0] >= 2:
        return f"warned in advance ({LEVEL_NAMES[advance[0]]})"
    today = leads["0"]["level"]
    if today is not None and today >= 2:
        return f"{LEVEL_NAMES[today]} on the day itself, not in advance"
    if advance and max(advance) >= 2:
        return f"missed: an earlier forecast of {LEVEL_NAMES[max(advance)]} was taken back before the day"
    if not advance and today is None:
        return f"missed: nothing on record ({leads['0']['why_nothing']})"
    return "missed: below Warning"


def upper_tail(p: np.ndarray, hits: int) -> float:
    """P(at least `hits` successes) of independent trials with probabilities `p`."""
    mass = np.array([1.0])
    for value in p:
        mass = np.convolve(mass, [1.0 - value, value])
    return float(min(mass[hits:].sum(), 1.0))


def skill(record: Record, found: list[dict]) -> list[dict]:
    """Hits against chance per lead and level. A landslide with no assessed cell within 10 km is a miss like any other."""
    regions = record.cells["region"].to_numpy(dtype=object)
    lengths = np.array([len(n) for n in record.near])
    flat, starts = np.concatenate(record.near), np.concatenate(([0], np.cumsum(lengths)[:-1]))
    out = []
    for lead in LEADS:
        around = np.maximum.reduceat(record.levels[lead][flat], starts, axis=0)
        for level in LEVELS:
            alarmed = record.share(around >= level, lead)
            regional_share = {r: float(alarmed[regions == r].mean()) for r in np.unique(regions)}
            hits = sum((f["leads"][str(lead)]["level"] or 0) >= level for f in found)
            local = np.array([f["leads"][str(lead)]["days_at_or_above"][LEVEL_NAMES[level]] for f in found])
            regional = np.array([regional_share.get(f["region"], 0.0) for f in found])
            row = {"lead": lead, "level": LEVEL_NAMES[level], "slides": len(found), "hits": hits, "alarmed_share": regional_share,
                   "cell_days_at_level": int((record.levels[lead] >= level).sum())}
            for name, p in (("local", local), ("regional", regional)):
                expected = float(p.sum())
                row[name] = {"expected_hits": expected, "gain": hits / expected if expected > 0 else None,
                             "p_value": upper_tail(p, hits) if len(p) else None}
            out.append(row)
    return out


# ------------------------------------------------------------------------------------------------ running score

def month_bets(record: Record, slides: pd.DataFrame, calendar: dict, month: pd.Period) -> dict:
    """{region: its landslides in `month` and the value of the bet on their dates}."""
    whole = pd.date_range(month.start_time, month.end_time.normalize())
    index = np.array([j for j, day in enumerate(record.days) if whole[0].date() <= day <= whole[-1].date()])
    observed = whole.isin(pd.to_datetime([record.days[j] for j in index]))
    said = np.array([why is None for why in record.why[SCORE_LEAD]])
    panel = record.cells["cell_id"].to_numpy(dtype=np.int64)
    out = {}
    for region, storms in calendar["storm_days_of_year"].items():
        law, bets = cc.calendar_law(whole.day_of_year.to_numpy(), np.array(storms))[observed], []
        own = slides[(slides["region"] == region) & (slides["first_date"].dt.to_period("M") == month)]
        near = rows_within(own["cell_id"].to_numpy(dtype=np.int64), panel, TOLERANCE_KM) if len(own) else []
        for (_, slide), cells in zip(own.iterrows(), near):
            if len(cells):
                alert = (record.around(cells, SCORE_LEAD) >= SCORE_LEVEL).astype(float)
                j = record.days.index(slide["first_date"].date())
                bets.append({"date": slide["first_date"].date().isoformat(), "place": slide["location_text"], "alert": bool(alert[j]),
                             "e_value": cc.day_by_day_e_value(alert[index], cc.recent_rate(alert, said)[index], j - int(index[0]), cc.BET, law)})
        out[region] = {"slides": len(own), "bets": bets, "e_value": float(np.mean([b["e_value"] for b in bets])) if bets else 1.0}
    return out


def frozen(reports: pd.DataFrame) -> list[dict]:
    """The reports as a closed line keeps them."""
    rows = reports.assign(date=reports["date"].dt.strftime("%Y-%m-%d"), accuracy_km=reports["accuracy_km"].astype(object).where(reports["accuracy_km"].notna(), None))
    return rows.sort_values(["date", "source_url", "location_text"]).to_dict("records")


def for_open_months(reports: pd.DataFrame, closed: list[dict]) -> pd.DataFrame:
    """The reports that make up the landslides of the open months: those of the closed months as they were on file at the closing,
    whatever was added or corrected since, and those of the open months now. A frozen report whose date was moved into an open month
    does not count there again."""
    if not closed:
        return reports
    old = pd.DataFrame([r for line in closed for r in line["reports"]], columns=list(reports.columns))
    old = old.astype({"date": "datetime64[ns]", "accuracy_km": "float64", "cell_id": "int64"})
    named = lambda frame: list(zip(frame["source_url"], frame["location_text"], frame["date"]))
    on_file = set(named(reports))
    moved = {(url, place) for url, place, day in named(old) if (url, place, day) not in on_file}
    new = reports[~reports["date"].dt.strftime("%Y-%m").isin([line["month"] for line in closed])]
    new = new[[(url, place) not in moved for url, place, _ in named(new)]]
    return pd.concat([f for f in (old, new) if len(f)] or [new], ignore_index=True)


def running_score(live_dir: Path, events_folder: Path, cells: pd.DataFrame, reports: pd.DataFrame, chain: list[dict], today: date,
                  close: bool = False) -> dict:
    """The evidence that the alerts know the day (spec 2026-12-27, sections 14 and 15). Only lines written at the time of issue count.
    With `close`, every month that ended more than CLOSING_DAYS ago goes into a chained file; later reports no longer change it."""
    chain = [c for c in chain if c["issuer"] in issue_log.HOSTS]
    if broken := [c["issuer"] for c in chain if c["problems"]]:
        return {"score": None, "why": f"the issue log of {', '.join(broken)} does not verify"}
    logged = {c["issuer"]: issue_log.entries(live_dir, c["issuer"]) for c in chain}
    live = [e for lines in logged.values() for e in lines if e["kind"] == issue_log.LIVE]
    if not live:
        return {"score": None, "why": "nothing was logged at the time of issue yet"}
    path = issue_log.closed_file(live_dir)
    if close:
        issue_log.finish_last_line(path)
    try:
        lines = issue_log.closed_months(live_dir)
    except issue_log.IssueLogError as exc:
        return {"score": None, "why": str(exc)}
    for line in lines:
        for host, head in line["log_heads"].items():
            if head not in {e["hash"] for e in logged.get(host, [])}:
                return {"score": None, "why": f"the issue log of {host} no longer holds the line it ended with when {line['month']} was closed"}
    record, calendar = Record(live_dir, cells, today, live), json.loads(CALENDAR_FILE.read_text(encoding="utf-8"))
    reports = reports[reports["date"].between(pd.Timestamp(record.days[0]), pd.Timestamp(today))].reset_index(drop=True)

    def landslides(of: pd.DataFrame) -> pd.DataFrame:
        slides = independent(of)
        return slides.assign(region=[region_of(a, o) for a, o in zip(slides["latitude"], slides["longitude"])])

    if close:
        for month in pd.PeriodIndex(record.days, freq="M").unique():
            if str(month) in {line["month"] for line in lines} or today <= month.end_time.date() + timedelta(days=CLOSING_DAYS):
                continue
            of_month = reports[reports["date"].dt.to_period("M") == month]
            line = {"month": str(month), "closed_on": today.isoformat(),
                    "regions": month_bets(record, landslides(for_open_months(reports, lines)), calendar, month),
                    "reports": frozen(of_month),
                    "events_sha256": {f.name: sha256_file(f) for f in sorted(Path(events_folder).glob("*.csv"))},
                    "calendar_sha256": sha256_file(CALENDAR_FILE), "log_heads": {c["issuer"]: c["head"] for c in chain if logged[c["issuer"]]},
                    "previous": lines[-1]["hash"] if lines else issue_log.GENESIS}
            lines.append({**line, "hash": issue_log.entry_hash(line)})
            path.parent.mkdir(parents=True, exist_ok=True)
            issue_log.write_line(path, lines[-1])
    regions, on_file = {}, landslides(reports)
    on_file = on_file[on_file["first_date"].dt.strftime("%Y-%m").isin([line["month"] for line in lines])]
    for region in calendar["storm_days_of_year"]:
        values = cc.running_evidence([line["regions"][region]["e_value"] for line in lines]).tolist()
        regions[region] = {"months": len(lines), "slides": sum(line["regions"][region]["slides"] for line in lines),
                           "slides_on_file_now": int((on_file["region"] == region).sum()), "score": values[-1] if values else 1.0,
                           "highest": max([1.0, *values])}
    return {"score": regions, "why": None, "since": record.days[0].isoformat(), "head": lines[-1]["hash"] if lines else None,
            "closed": [{"month": line["month"], "closed_on": line["closed_on"]} for line in lines]}


# ------------------------------------------------------------------------------------------------------- report

def build(live_dir: Path, events_folder: Path, cells: pd.DataFrame, today: date, close: bool = False) -> dict:
    record = Record(live_dir, cells, today)
    events = load_reported(events_folder)
    inside = events["date"].between(pd.Timestamp(record.days[0]), pd.Timestamp(today))
    slides = independent(events[inside].reset_index(drop=True))
    found = findings(record, slides)
    chain = [issue_log.verify(live_dir, name, messages=False) for name in issue_log.issuers(live_dir)]
    return {"today": today.isoformat(), "log": chain, "service": service(record, today), "slides": found, "skill": skill(record, found),
            "running_score": running_score(live_dir, events_folder, cells, events, chain, today, close),
            "expected_slides": record.expected_slides,
            "slides_on_issued_days": sum(record.why[0][record.days.index(date.fromisoformat(f["date"]))] is None for f in found),
            "imported_lines": sum(e["kind"] == issue_log.IMPORTED for e in record.entries), "reports_in_period": int(inside.sum()),
            "enough_slides": len(found) >= FEW_SLIDES}


def _p(value: float | None, form: str = ".0%") -> str:
    return "-" if value is None else format(value, form)


def outage_line(o: dict) -> str:
    text = f"Complete service on {o['available']:.0%} of the days, {o['count']} outage{'' if o['count'] == 1 else 's'}"
    if o["count"]:
        text += f" (mean {o['mean_days']:.1f} days, longest {o['longest_days']}), {o['days_between']:.1f} days of complete service per outage"
    return text + ". An outage is a run of days without all four days issued in time."


def running_score_lines(r: dict) -> list[str]:
    if r["score"] is None:
        return [f"No score: {r['why']}."]
    lines = [("Does an alert issued the day before know the day? Each landslide is a bet on its date against the usual dates of past storms, settled day by day with what "
              "had been said by then. The score starts at 1. A landslide soon after an alert begins raises it; one without an alert, or late in a long alert, usually lowers it. "
              f"Alerts without skill reach {cc.EVIDENCE_LIMIT:.0f} in at most 1 of 20 services, if such landslides follow the past calendar. That holds for each region by itself; "
              "two regions are two chances."), "",
             ("Two things can raise the score without skill: an alert can lead to a report, and the service collects the reports itself, "
              "so until a month is closed it could add or re-date one with the alerts known. And the file of closed months can be replaced as a whole; "
              "only a copy of its last hash kept elsewhere shows that."), "",
             ("On 2007-2017, with the alerts of another year in place of the real ones, at most 1.0% of histories reached the limit "
              "(`reports/phase11_right_day_alerts.md`, C7)."), "",
             (f"Only what was logged at the time of issue counts, from {r['since']} on. A month is closed {CLOSING_DAYS} days after its end and not computed again. "
              "No alert level depends on the score."), "",
             "| Region | Closed months | Landslides counted | On file now for those months | Score | Highest so far |", "|---|---|---|---|---|---|"]
    lines += [f"| {k} | {e['months']} | {e['slides']} | {e['slides_on_file_now']} | {e['score']:.2f} | {e['highest']:.2f} |" for k, e in r["score"].items()]
    if r["head"]:
        lines += ["", "Closed: " + ", ".join(f"{c['month']} on {c['closed_on']}" for c in r["closed"]) + f". Hash of the last closed month: `{r['head']}`; the daily bulletin prints it too."]
    return lines


def markdown(r: dict) -> str:
    s, counts = r["service"], r["service"]["counts"]
    lines = ["# What the system said, and what happened", "",
             f"Written by `python -m aetherguard.verify accountability` on {r['today']} from the issue log. The rules were declared before "
             "the landslides below were collected; those marked as added on 2026-12-23 came after the first one (`docs/superpowers/specs/2026-12-23-aetherguard-accountability.md`, section 4).", "",
             "## Service", "",
             f"{s['n_days']} days from {s['first_day']} to {s['last_day']}: {counts[COMPLETE]} with all four days issued in time, "
             f"{counts[INCOMPLETE]} with a day missing or without scores, {counts[TOO_LATE]} whose stored files were computed after the day, "
             f"{counts[NO_RUN]} without a run. First issue of a day: median {s['median_first_issue_ist']} IST, latest "
             f"{s['latest_first_issue_ist']} IST. Days issued more than once by the same issuer: {s['reissued_days']}.", "", outage_line(s["outages"]), ""]
    for c in r["log"]:
        lines.append(f"- Issue log `{c['issuer']}`: {c['entries']} lines, head `{c['head']}`, "
                     + ("intact: every line and every level issued." if not c["problems"] else f"**{len(c['problems'])} problems**: {c['problems'][0]}."))
    if r["imported_lines"]:
        lines.append(f"- {r['imported_lines']} lines were imported from days before the log existed; their time of issue is the time the stored files "
                     "were computed, and anything said earlier on such a day is lost.")
    problems = [d for d in s["days"] if d["status"] != COMPLETE or d.get("audit_violations")]
    if problems:
        lines += ["", "| Day | What was wrong |", "|---|---|"]
        for d in problems:
            notes = {COMPLETE: [], INCOMPLETE: ["no scored levels for " + ", ".join(f"D+{k}" if k else "D" for k in d.get("absent_leads", []))]
                     }.get(d["status"], [d["status"]])
            if d.get("audit_violations"):
                notes.append(f"{d['audit_violations']} audit violations")
            lines.append(f"| {d['date']} | {'; '.join(notes)} |")
    lines += ["", "## Reported landslides", ""]
    if not r["slides"]:
        lines.append("None on file for these days. That says nothing about how many happened.")
    for f in r["slides"]:
        lines += [f"### {f['date']}, {f['place']}", "", f"**{f['finding'][0].upper() + f['finding'][1:]}.** [Report]({f['source_url']}), located to "
                  f"{f['accuracy_km']:g} km, {f['cells_within_10_km']} assessed cells within 10 km.", "",
                  "| Said | Level | Days this place was at Warning or above | At Emergency |", "|---|---|---|---|"]
        for k, v in f["leads"].items():
            label = "on the day" if k == "0" else f"{k} day{'s' if k != '1' else ''} before"
            lines.append(f"| {label} | {v['level_name'] if v['why_nothing'] is None else 'nothing: ' + v['why_nothing']} | "
                         f"{_p(v['days_at_or_above']['Warning'])} | {_p(v['days_at_or_above']['Emergency'])} |")
        lines.append("")
    lines += ["## Better than chance?", ""]
    if not r["enough_slides"]:
        lines += [f"Fewer than {FEW_SLIDES} landslides: these numbers decide nothing yet.", ""]
    if r["slides"]:
        lines += ["| Lead | Level | Hits | Expected at this place by chance | p | Expected anywhere in the region | p |", "|---|---|---|---|---|---|---|"]
        for row in r["skill"]:
            a, b = row["local"], row["regional"]
            lines.append(f"| {'D' if row['lead'] == 0 else 'D+' + str(row['lead'])} | {row['level']}{'' if row['level'] == LEVEL_NAMES[-1] else '+'} | {row['hits']} of {row['slides']} | "
                         f"{a['expected_hits']:.2f} | {_p(a['p_value'], '.2f')} | {b['expected_hits']:.2f} | {_p(b['p_value'], '.2f')} |")
        lines.append("")
    lines += ["## Running score", "", *running_score_lines(r["running_score"])]
    lines += ["", f"The issued risks add up to {r['expected_slides']:.1f} landslides over the days issued in time; on file for those days: "
              f"{r['slides_on_issued_days']}. Most "
              "landslides are never reported, so the share of alerts followed by a report is a lower bound and is not given as precision.", ""]
    return "\n".join(lines)


def load_cells() -> pd.DataFrame:
    return pd.read_parquet(data_root() / "processed" / "features" / "cell_regions.parquet", columns=["cell_id", "region"])


def assessed_cells(live_dir: Path, entries: list[dict]) -> np.ndarray:
    return np.unique(np.concatenate([issue_log.snapshot(live_dir, e)["cell_id"].unique() for e in (entries[0], entries[-1])]))


def write(live_dir: Path, out: Path, today: date | None = None, say=print) -> dict:
    now = datetime.now(issue_log.IST).date()
    today = today or now
    entries = issue_log.all_entries(live_dir)
    if not entries:
        raise ValueError("the issue log is empty: run `python -m aetherguard.live log import` or a live run first")
    cells = load_cells()
    folder = events_dir()
    folder.mkdir(parents=True, exist_ok=True)
    result = build(live_dir, folder, cells[cells["cell_id"].isin(assessed_cells(live_dir, entries))], today, close=today == now)
    out.mkdir(parents=True, exist_ok=True)
    dump_json(out / f"{REPORT_STEM}.json", result)
    (out / f"{REPORT_STEM}.md").write_text(markdown(result), encoding="utf-8")
    say(f"landslides on file: {len(result['slides'])}; wrote {out / REPORT_STEM}.md")
    return result
