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
FEW = 20                            # landslide days under which a level is not said to be worth anything
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")
SEASON_MONTHS = {"monsoon": "June to September", "post_monsoon": "October to December", "rest": "January to May"}
PEOPLE_ATTRIBUTION = "Residents: WorldPop 2020, 1 km, UN adjusted (CC BY 4.0, doi:10.5258/SOTON/WP00671)"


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
    """Per region: the share of scored cells at Warning or above and at Emergency, beside the days of that time of year in 2007-2017.
    `unusual`: larger than on 99 of 100 of them; `unseen`: larger than on any."""
    scored = table[np.isfinite(table["risk"].to_numpy(dtype=np.float64))]
    district = rule.cell_district.reindex(scored["cell_id"].to_numpy())
    region = district.map(dict(enumerate(reference["districts"][i]["region"] for i in rule.ids))).to_numpy()
    out = []
    for name, by_day in reference["volume"].items():
        level = scored["level"].to_numpy()[region == name]
        if not len(level):
            continue
        entry = {"date": target.isoformat(), "region": name, "cells": len(level), "unusual": False, "unseen": False}
        for key, least, (median, limit, highest) in zip(VOLUMES, (WARNING, EMERGENCY), by_day[calendar_day(target)]):
            share = float((level >= least).mean())
            entry[key] = {"share": share, "median": median, "limit": limit, "highest": highest}
            entry["unusual"] |= share > limit
            entry["unseen"] |= share > highest
        out.append(entry)
    return out


def residents(count: float) -> int | None:
    """Two significant digits: the grid does not know more. None where a cell has no figure."""
    return int(float(f"{count:.2g}")) if np.isfinite(count) else None


def of_districts(day: dict, table: pd.DataFrame, reference: dict, rule: DistrictRule, people: pd.Series) -> dict[str, dict]:
    """{district_id: usual, people} of the districts at Warning or above."""
    target, raised = date.fromisoformat(day["date"]), table.loc[table["level"] >= WARNING, "cell_id"]
    lives, district = people.reindex(raised).to_numpy(dtype=np.float64), rule.cell_district.reindex(raised).to_numpy()
    out = {}
    for d in day["districts"]:
        if d["level"] >= WARNING:
            usual = reference["districts"][d["district_id"]]["usual"][half_month(target)]
            out[d["district_id"]] = {"usual": usual[d["level"] - WARNING],
                                     "people": residents(lives[district == rule.index.get_loc(d["district_id"])].sum())}
    return out


def month_record(region: str, month: int, reference: dict) -> dict:
    """The landslide days by level in that month of 2007-2017, and how far the season's warnings picked the day and not only the place."""
    counts, season = reference["by_month"][region][month - 1], FL.season_of_month(month)
    known = next(r for r in reference["track_record"] if (r["region"], r["season"]) == (region, season))
    enough = sum(k for _, k in counts) >= FEW
    return {"region": region, "month": month, "enough": enough, "levels": {b: {"district_days": n, "landslide_days": k} for b, (n, k) in zip(BANDS, counts)},
            "season": season, "same_season": known.get("same_season") if enough else None}


def build(warnings: dict, live_dir: Path, rule: DistrictRule, reference: dict, people: pd.Series) -> dict:
    days, checked, warned = [], [], set()
    for day in warnings["days"]:
        if not day["available"]:
            continue
        table, target = published_table(day, live_dir), date.fromisoformat(day["date"])
        found = of_districts(day, table, reference, rule, people)
        days.append({"date": day["date"], "districts": found})
        checked += volume(table, target, reference, rule)
        warned |= {(reference["districts"][i]["region"], target.month) for i in found}
    return {"date": warnings["date"], "years": reference["years"], "days": days, "volume": checked,
            "track_record": [month_record(*key, reference) for key in sorted(warned)],
            "failed_checks": [c for c in reference["checks"] if not c["passed"]], "attribution": PEOPLE_ATTRIBUTION}


def load(cfg: dict) -> tuple[dict, pd.Series]:
    block = cfg["alert_evidence"]
    people = pd.read_csv(project_path(block["people"])).set_index("cell_id")["people"]
    return json.loads(project_path(block["reference"]).read_text(encoding="utf-8")), people


def beside(warnings: dict, evidence: dict) -> dict:
    """A copy of the district warnings whose rows carry their evidence, for the CAP drafts."""
    by_day = {d["date"]: d["districts"] for d in evidence["days"]}
    return {**warnings, "days": [{**day, "districts": [{**d, **by_day.get(day["date"], {}).get(d["district_id"], {})} for d in day["districts"]]}
                                 for day in warnings["days"]]}


def share_text(share: float | None) -> str:
    return "not known" if share is None else "none" if share == 0 else "under 1%" if share < 0.01 else f"{share:.0%}"


def draft_text(level: int, usual: float | None, people: int | None) -> str:
    """The sentences of a CAP draft."""
    at = LEVEL_NAMES[level] + (" or above" if level < EMERGENCY else "")
    text = f"In 2007-2017 the district was at {at} on {share_text(usual)} of the days at this time of year (levels of the day itself, not forecasts)."
    if people is not None:
        text += f" About {people:,} people live in the cells at Warning or Emergency; how many of them are in danger is not known."
    return text


def record_line(row: dict) -> str:
    counts = "; ".join(f"{b} {row['levels'][b]['landslide_days']} of {row['levels'][b]['district_days']:,}" for b in reversed(BANDS))
    text = f"- {_region(row)}, {MONTHS[row['month'] - 1]} 2007-2017, district-days with a recorded landslide: {counts}."
    if not row["enough"]:
        return text + " Too few landslides in this month to say what a level is worth."
    s = row["same_season"]
    text += (f" From {SEASON_MONTHS[row['season']]}, {s['hits']} of {s['of']} landslide days were at Warning or above; how often the same districts are there "
             f"anyway explains {s['expected']:.0f} (ratio {s['ratio']:.2f}, interval {s['ci'][0]:.2f} to {s['ci'][1]:.2f}).")
    return text + ("" if s["ci"][0] > 1 else " So for these months it is not shown that a warning picks the day and not only the place.")


def _region(row: dict) -> str:
    return row["region"].replace("_", " ").title()


def volume_line(v: dict) -> str:
    w, e = v["Warning+"], v["Emergency"]
    mark = (" **Larger than on any of those days: the system was not tested on a day like this.**" if v["unseen"] else
            " **Unusually large: about 1 day in 100 was like this.**" if v["unusual"] else "")
    return (f"- {v['date']}, {_region(v)}: {w['share']:.1%} of cells at Warning or above, {e['share']:.1%} at Emergency. At this time of year in 2007-2017: "
            f"usually {w['median']:.1%} and {e['median']:.1%}, on 99 of 100 days up to {w['limit']:.1%} and {e['limit']:.1%}.{mark}")


def lines(record: dict) -> list[str]:
    """The bulletin section; none for a run without the evidence."""
    if not record:
        return []
    out = ["## What stands behind these warnings", ""]
    if record["status"] != "ok":
        return [*out, f"Not available: {record['reason']}.", ""]
    out.append("Compared with the levels the same chain gives for 2007-2017, for the day itself and on the late satellite rain. Forecast days and today's "
               "early rain are therefore compared with something slightly different.")
    out.append("")
    if not any(v["date"] == record["date"] for v in record["volume"]):
        out.append(f"- {record['date']}: no cell has a score, so the size of the day could not be checked.")
    out += [volume_line(v) for v in record["volume"] if v["date"] == record["date"] or v["unusual"]]
    out += [record_line(row) for row in record["track_record"]]
    if record["failed_checks"]:
        out.append("- These counts are no chance of a landslide today: most landslides are never recorded, and the recorded rate was not stable from year to "
                   f"year (declared check {', '.join(c['check'] for c in record['failed_checks'])} failed; `reports/phase12_alert_evidence.md`).")
    return [*out, f"- People in raised cells are residents, not people in danger. {record['attribution']}.", ""]
