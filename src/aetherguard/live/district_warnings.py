"""District warnings: one level per district and target day, from the published cell levels (spec 2026-12-23, part D).

The rule is the one confirmed on held-out landslides (reports/phase8_district_cap.md, the alternative rule): a district is at a
level when the share of its scored cells at that level or above reaches a share set per region and season, so that at most 50% /
25% / 10% of district-days are at Watch / Warning / Emergency. The cell levels do not change. The rule can leave a district
below Warning although one of its cells is at Emergency, so such a district is listed as well, marked `cells`.

Only lead 0 was confirmed; the forecast days are marked `rule_confirmed: false`. A target day that today's run cannot forecast
keeps the newest forecast issued for it before, marked `carried` with its time of issue. A lead whose cells have no score (no
rain data) is no forecast either: its levels are held ones, and reading them as calm would withdraw standing warnings.

The levels count snow as rain. For the day of the run a district therefore says how many of its raised cells had mostly snow in
the last 7 days (`mostly_snow`, from live.precip_phase); for the forecast days that is not known.
"""
from __future__ import annotations

import json
import logging
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from ..alerts import frequency_levels as FL
from ..alerts.levels import LEVEL_NAMES
from . import issue_log, precip_phase
from .republish import scored
from .sources import project_path

log = logging.getLogger(__name__)
WARNING, EMERGENCY = 2, 3
FILE = "district_warnings.json"
TABLE_COLUMNS = ("cell_id", "level", "risk")
LEADS = (0, 1, 2, 3)
UNNAMED = {"DATA NOT AVAILABLE": "Unnamed district"}          # how the boundary file marks a district it has no name for


class DistrictRule:
    """The shares of the rule file, and the district of every cell."""

    def __init__(self, rule: dict, cells: pd.DataFrame, states: pd.DataFrame | None = None) -> None:
        self.ids = np.asarray(rule["districts"]["district_id"], dtype=str)
        self.shares = np.asarray(rule["shares"], dtype=np.float64)                 # (districts, seasons, levels)
        if self.shares.shape != (len(self.ids), len(rule["seasons"]), 3) or tuple(rule["seasons"]) != FL.SEASON_NAMES:
            raise ValueError("the district rule file does not hold one share per district, season and level")
        self.index = pd.Index(self.ids)
        known = cells[cells["district_id"].isin(self.ids)]
        self.cell_district = pd.Series(self.index.get_indexer(known["district_id"]), index=known["cell_id"].to_numpy())
        names = known.drop_duplicates("district_id").set_index("district_id").reindex(self.ids)
        self.names, self.countries = names["district"].replace(UNNAMED).to_numpy(dtype=object), names["country"].to_numpy(dtype=object)
        self.states = np.full(len(self.ids), None, dtype=object)
        if states is not None:
            joined = known.merge(states[["cell_id", "state"]].dropna(), on="cell_id")
            common = joined.groupby("district_id")["state"].agg(lambda s: s.value_counts().index[0]).reindex(self.ids)
            self.states = common.where(common.notna(), None).to_numpy(dtype=object)
        self.caps, self.attribution = rule["caps"], rule["attribution"]

    @classmethod
    def load(cls, cfg: dict) -> "DistrictRule":
        block = cfg["district_warnings"]
        places = cfg.get("places_table")
        states = (pd.read_parquet(project_path(places), columns=["cell_id", "state"])
                  if places and project_path(places).is_file() else None)
        return cls(json.loads(project_path(block["rule"]).read_text(encoding="utf-8")),
                   pd.read_parquet(project_path(block["cells"])), states)

    def assess(self, table: pd.DataFrame, target: date) -> pd.DataFrame:
        """One row per district with cells in `table` (cell_id, level, risk): its level and the cells behind it. The share
        counts scored cells only; the cell counts include a cell held at a level without a score."""
        district = self.cell_district.reindex(table["cell_id"].to_numpy()).to_numpy()
        inside = np.isfinite(district)
        district = district[inside].astype(np.int64)
        level = table["level"].to_numpy()[inside]
        scored = np.isfinite(table["risk"].to_numpy(dtype=np.float64)[inside])
        n = len(self.ids)
        cells = np.bincount(district, minlength=n)
        n_scored = np.bincount(district[scored], minlength=n)
        at_least = np.column_stack([np.bincount(district[scored & (level >= k)], minlength=n) for k in (1, 2, 3)])
        exact = np.column_stack([np.bincount(district[level == k], minlength=n) for k in (1, 2, 3)])
        with np.errstate(invalid="ignore", divide="ignore"):
            share = np.where(n_scored[:, None] > 0, at_least / np.maximum(n_scored, 1)[:, None], np.nan)
        reached = share >= self.shares[:, int(FL.season_index(np.array([target.month]))[0])]
        district_level = np.where(reached[:, 2], 3, np.where(reached[:, 1], 2, np.where(reached[:, 0], 1, 0)))
        out = pd.DataFrame({"district_id": self.ids, "district": self.names, "state": self.states, "country": self.countries,
                            "level": district_level, "cells": cells, "scored": n_scored, "watch": exact[:, 0],
                            "warning": exact[:, 1], "emergency": exact[:, 2]})
        return out[out["cells"] > 0].reset_index(drop=True)


    def count(self, cell_ids: np.ndarray) -> pd.Series:
        """How many of `cell_ids` lie in each district."""
        district = self.cell_district.reindex(cell_ids).dropna().to_numpy(dtype=np.int64)
        return pd.Series(np.bincount(district, minlength=len(self.ids)), index=self.ids)


def listed(assessed: pd.DataFrame) -> list[dict]:
    """The districts a reader must see: at Warning or above by the rule, or below it with a cell at Emergency."""
    by_rule = assessed["level"] >= WARNING
    rows = assessed[by_rule | (assessed["emergency"] > 0)].copy()
    rows["listed_for"] = np.where(rows["level"] >= WARNING, "rule", "cells")
    rows["level_name"] = [LEVEL_NAMES[k] for k in rows["level"]]
    rows = rows.sort_values(["level", "emergency", "warning", "district_id"], ascending=[False, False, False, True])
    return [{k: (v.item() if isinstance(v, np.generic) else v) for k, v in row.items()} for row in rows.to_dict("records")]


def standing_forecast(logged: list[dict], target: date, issued_before: datetime) -> tuple[dict, str] | None:
    """(log line, lead) of the newest forecast of `target` issued before that day and before `issued_before`."""
    found = [(e, k) for e in logged for k, lead in e["leads"].items()
             if scored(lead) and lead["date"] == target.isoformat()
             and issue_log.timing(e["issued_utc"], target) == issue_log.ADVANCE
             and datetime.fromisoformat(e["issued_utc"]) < issued_before]
    return max(found, key=lambda pair: (pair[0]["issued_utc"], -int(pair[1])), default=None)


def _add_snow(assessed: pd.DataFrame, table: pd.DataFrame, rule: DistrictRule, run_dir: Path, below: float) -> None:
    try:
        phase = pd.read_parquet(run_dir / precip_phase.FILE, columns=["cell_id", "liquid_share_7"])
    except (OSError, ValueError) as exc:
        log.warning("no snow count for the districts: %s", type(exc).__name__)
        return
    snow = phase.loc[phase["liquid_share_7"] < below, "cell_id"]
    raised = table.loc[table["level"] >= WARNING, "cell_id"]
    assessed["mostly_snow"] = rule.count(raised[raised.isin(snow)].to_numpy()).reindex(assessed["district_id"]).to_numpy()


def build(day: date, summary: dict, live_dir: Path, rule: DistrictRule, issued: datetime) -> dict:
    """The district levels of D to D+3: from today's run, else from the forecast that still stands, else none."""
    run_dir, logged, days = Path(live_dir) / day.isoformat(), None, []
    for lead in LEADS:
        target = day + timedelta(days=lead)
        entry = {"date": target.isoformat(), "lead": lead, "rule_confirmed": lead == 0, "carried": False,
                 "issued_utc": issued.isoformat(timespec="seconds"), "run_date": day.isoformat()}
        own = summary["leads"][str(lead)]
        if scored(own):
            table = pd.read_parquet(run_dir / ("alerts.parquet" if lead == 0 else f"risk_D{lead}.parquet"), columns=list(TABLE_COLUMNS))
        else:
            logged = issue_log.all_entries(live_dir) if logged is None else logged
            standing = standing_forecast(logged, target, issued)
            if standing is None:
                days.append({**entry, "available": False, "districts": [], "unassessed": [],
                             "reason": "No cell has the rain data a score needs." if own["published"] else own["reason"]})
                continue
            line, key = standing
            table = issue_log.snapshot(live_dir, line)
            table = table[table["lead"] == int(key)]
            entry.update(carried=True, lead=int(key), rule_confirmed=False, issued_utc=line["issued_utc"], run_date=line["run_date"])
        assessed = rule.assess(table, target)
        have_score = assessed[assessed["scored"] > 0]
        if entry["lead"] == 0 and (summary.get("precip_phase") or {}).get("status") == "ok":
            _add_snow(assessed, table, rule, run_dir, summary["precip_phase"]["mostly_snow_liquid_share_below"])
        days.append({**entry, "available": True, "districts": listed(assessed),
                     "unassessed": assessed.loc[assessed["scored"] == 0, "district_id"].tolist(),
                     "levels": {LEVEL_NAMES[k]: int((have_score["level"] == k).sum()) for k in range(4)},
                     "not_assessed": int((assessed["scored"] == 0).sum())})
    return {"date": day.isoformat(), "rule": {"caps": rule.caps, "evidence": "reports/phase8_district_cap.md"},
            "attribution": rule.attribution, "days": days}
