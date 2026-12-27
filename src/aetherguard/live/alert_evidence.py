"""What stands behind the warnings of a day (spec 2026-12-27-aetherguard-alert-evidence): how usual each level is for that district and
time of year, how many people live in its raised cells, what such levels meant in 2007-2017, and whether the day's alert volume is one
the system was tested in. It reads what is published and changes none of it.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from ..alerts import frequency_levels as FL
from ..alerts.levels import LEVEL_NAMES
from . import issue_log
from .district_warnings import EMERGENCY, WARNING, DistrictRule
from .sources import project_path

FILE = "alert_evidence.json"
BANDS = ("below Warning", "Warning", "Emergency")
VOLUMES = ("Warning+", "Emergency")


def calendar_day(day: date) -> int:
    """0-364; 29 February shares the place of the 28th."""
    return date(2001, day.month, 28 if (day.month, day.day) == (2, 29) else day.day).timetuple().tm_yday - 1


def half_month(day: date) -> int:
    """0-23."""
    return 2 * (day.month - 1) + (day.day > 15)


def published_table(day: dict, live_dir: Path) -> pd.DataFrame:
    """The cell levels behind one target day of `district_warnings.build`, also when the day is carried from an earlier run."""
    if day["carried"]:
        line = next(e for e in issue_log.all_entries(live_dir) if e["issued_utc"] == day["issued_utc"] and e["run_date"] == day["run_date"])
        table = issue_log.snapshot(live_dir, line)
        return table[table["lead"] == day["lead"]]
    name = "alerts.parquet" if day["lead"] == 0 else f"risk_D{day['lead']}.parquet"
    return pd.read_parquet(Path(live_dir) / day["run_date"] / name, columns=["cell_id", "level", "risk"])


def volume(table: pd.DataFrame, target: date, reference: dict, rule: DistrictRule) -> list[dict]:
    """Per region: the share of scored cells at Warning or above and at Emergency, and the range of the same time of year."""
    scored = table[np.isfinite(table["risk"].to_numpy(dtype=np.float64))]
    district = rule.cell_district.reindex(scored["cell_id"].to_numpy())
    region = district.map(dict(enumerate(reference["districts"][i]["region"] for i in rule.ids))).to_numpy()
    out = []
    for name, by_day in reference["volume"].items():
        level = scored["level"].to_numpy()[region == name]
        if not len(level):
            continue
        entry = {"region": name, "cells": len(level), "outside": False}
        for key, least, (median, limit, highest) in zip(VOLUMES, (WARNING, EMERGENCY), by_day[calendar_day(target)]):
            share = float((level >= least).mean())
            entry[key] = {"share": share, "median": median, "limit": limit, "highest": highest}
            entry["outside"] |= share > limit
        out.append(entry)
    return out


def of_districts(day: dict, table: pd.DataFrame, reference: dict, rule: DistrictRule, people: pd.Series) -> dict[str, dict]:
    """{district_id: usual, people} of the districts at Warning or above."""
    target, raised = date.fromisoformat(day["date"]), table[table["level"] >= WARNING]
    lives = pd.Series(people.reindex(raised["cell_id"]).to_numpy(), index=rule.cell_district.reindex(raised["cell_id"]).to_numpy()).groupby(level=0).sum()
    out = {}
    for d in day["districts"]:
        if d["level"] >= WARNING:
            usual = reference["districts"][d["district_id"]]["usual"][half_month(target)]
            out[d["district_id"]] = {"usual": usual[d["level"] - WARNING], "people": round(float(lives.get(rule.index.get_loc(d["district_id"]), 0.0)))}
    return out


def build(warnings: dict, live_dir: Path, rule: DistrictRule, reference: dict, people: pd.Series) -> dict:
    days, checked, strata = [], [], set()
    for day in warnings["days"]:
        if not day["available"]:
            continue
        table = published_table(day, live_dir)
        found = of_districts(day, table, reference, rule, people)
        days.append({"date": day["date"], "districts": found})
        if day["lead"] == 0:
            target = date.fromisoformat(day["date"])
            checked = volume(table, target, reference, rule)
            season = FL.season_of_month(target.month)
            strata = {(reference["districts"][i]["region"], season) for i in found}
    return {"date": warnings["date"], "years": reference["years"], "days": days, "volume": checked,
            "outside_tested_range": any(v["outside"] for v in checked) if checked else None,
            "track_record": [r for r in reference["track_record"] if (r["region"], r["season"]) in strata],
            "failed_checks": [c for c in reference["checks"] if not c["passed"]]}


def load(cfg: dict) -> tuple[dict, pd.Series]:
    block = cfg["alert_evidence"]
    people = pd.read_parquet(project_path(block["people"])).set_index("cell_id")["people"]
    return json.loads(project_path(block["reference"]).read_text(encoding="utf-8")), people


def beside(warnings: dict, evidence: dict) -> dict:
    """A copy of the district warnings whose rows carry their evidence, for the CAP drafts."""
    by_day = {d["date"]: d["districts"] for d in evidence["days"]}
    return {**warnings, "days": [{**day, "districts": [{**d, **by_day.get(day["date"], {}).get(d["district_id"], {})} for d in day["districts"]]}
                                 for day in warnings["days"]]}


def usual_text(level: int, usual: float) -> str:
    return f"In 2007-2017 the district was at {LEVEL_NAMES[level]}{' or above' if level < EMERGENCY else ''} on {usual:.0%} of the days at this time of year."


def record_lines(row: dict) -> list[str]:
    """What the levels of one region and season were followed by, as counts."""
    name = row["region"].replace("_", " ").title()
    months = {"monsoon": "June to September", "post_monsoon": "October to December", "rest": "January to May"}[row["season"]]
    counts = "; ".join(f"{b}: {row['levels'][b]['landslide_days']} of {row['levels'][b]['district_days']:,}" for b in reversed(BANDS))
    text = f"- {name}, {months}, 2007-2017, district-days with a recorded landslide: {counts}."
    if not row["enough"]:
        return [text + " Too few landslides to say what a level is worth."]
    s = row["same_place"]
    text += (f" Of the {s['of']} landslide days {s['hits']} were at Warning or above; how often the same districts are there anyway explains {s['expected']:.0f}"
             f" (ratio {s['ratio']:.2f}, interval {s['ci'][0]:.2f} to {s['ci'][1]:.2f}).")
    return [text + ("" if s["ci"][0] > 1 else " So for these months it is not shown that a warning picks the day and not only the place.")]


def lines(record: dict) -> list[str]:
    """The bulletin section; none for a run without the evidence."""
    if not record:
        return []
    out = ["## What stands behind these warnings", ""]
    if record["status"] != "ok":
        return [*out, f"Not available: {record['reason']}.", ""]
    for v in record["volume"]:
        w, e = v["Warning+"], v["Emergency"]
        out.append(f"- {v['region'].replace('_', ' ').title()}: {w['share']:.1%} of cells at Warning or above, {e['share']:.1%} at Emergency. "
                   f"At this time of year in 2007-2017: usually {w['median']:.1%} and {e['median']:.1%}, 99 of 100 days up to {w['limit']:.1%} and {e['limit']:.1%}."
                   + (" **Above that range: the levels may be less reliable than their record.**" if v["outside"] else ""))
    for row in record["track_record"]:
        out += record_lines(row)
    if record["failed_checks"]:
        out.append("- These counts are no chance of a landslide today. Most landslides are never recorded, and the share that is changed over the years "
                   f"(declared check {', '.join(c['check'] for c in record['failed_checks'])} failed; `reports/phase12_alert_evidence.md`).")
    return [*out, ""]
