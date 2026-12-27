"""Alerts on the daily panel: one pooled alert against a standing notice with day alerts inside it, the known-hazard simulation and
the running score (docs/superpowers/specs/2026-12-27-aetherguard-right-day.md sections 5, 6, 10.2 and 10.3).

    python -m aetherguard.hazard.right_day_alerts             # reports/phase11_right_day_alerts.{md,json}
"""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd

from ..config import PROJECT_ROOT
from ..features import static_w5 as sw
from ..verify import case_crossover as cc
from . import model as hm
from . import right_day as rd
from . import right_day_panel as rp
from .jsonio import dump_json
from .right_day_report import BOOT_SEED, N_BOOT, STORM_MONTHS, WARNING_SHARE, _ci

BURDENS = (0.02, 0.05, 0.10, WARNING_SHARE)
DAY_SHARES = (0.1, 0.2, 1 / 3, 0.5, 1.0)
DECLARED_SHARE = 1 / 3
SEASON = range(4, 11)                   # April to October: the days WARNING_SHARE is a share of in the published comparison
ODDS = (1, 3, 10, 50)
HISTORIES, REPORTS = 200, 1000
NULL_HISTORIES, MANY_HISTORIES = 2000, 100_000
UNIFORM, CALENDAR, DAILY = "uniform", "calendar", "day by day"        # the three forms of the running score
SIM_SEED = 20261229
CALENDAR_WINDOW = 7
CALENDAR_FILE = Path(PROJECT_ROOT) / "configs" / "storm_calendar.json"


# --------------------------------------------------------------------------------------------- the panel

class Panel:
    """Out-of-fold scores as (place, day) arrays over 2007-2017, with the events' positions in them."""

    def __init__(self) -> None:
        study, _, self.columns, _, _ = rd.load_study()
        self.folds = study["base"]["cv"]["folds"]
        self.places = pd.read_parquet(rp.folder() / "places.parquet")
        self.weight = self.places["weight"].to_numpy()
        self.days = pd.date_range(rd.FIRST_DAY, rd.LAST_DAY)
        self.month_index = (self.days.year - rd.FIRST_DAY.year) * 12 + self.days.month - 1
        self.month_starts = np.flatnonzero(np.r_[True, np.diff(self.month_index) > 0])
        self.month_length = np.diff(np.r_[self.month_starts, len(self.days)])
        fold_of = {y: k for k, block in enumerate(self.folds) for y in block}
        self.day_fold = self.days.year.map(fold_of).to_numpy()
        self.pooled = self._score("pooled")
        self.standing = self._standing()
        events = pd.read_parquet(rd.output_dir() / "events.parquet")
        self.events = events[events["source"] != "bipad_nepal"].reset_index(drop=True)
        own = self.places[self.weight == 0].reset_index()
        keys = ["cell_id", "terrain_cell_id"]
        self.event_place = self.events[keys].merge(own, on=keys, how="left")["index"].to_numpy()
        self.event_day = (self.events["date"] - rd.FIRST_DAY).dt.days.to_numpy()

    def _score(self, name: str, fold: int | None = None) -> np.ndarray:
        parts = [np.load(rp.folder() / f"scores_{y}.npz")[name] for y in rp.YEARS]
        return np.concatenate([p if fold is None else p[fold] for p in parts], axis=1)

    def _standing(self) -> np.ndarray:
        """calendar_map score of every (place, month of 2007-2017), out of fold."""
        columns = [c for c in self.columns if not c.startswith(("irain_", "iint_"))]
        n_days = len(pd.date_range("2007-01-01", "2007-12-31"))
        static = pd.read_parquet(rp.folder() / "inputs_2007.parquet", columns=columns).iloc[::n_days].reset_index(drop=True)
        rows = static.loc[static.index.repeat(12)].assign(month=np.tile(np.arange(1, 13), len(static)))
        x = hm.feature_matrix(rows, [*columns, "month"])
        by_fold = [np.mean([lgb.Booster(model_file=rd.booster_path("calendar_map", s, k)).predict(x, raw_score=True)
                            for s in range(rd.SEEDS)], axis=0).reshape(len(static), 12) for k in range(len(self.folds))]
        first = self.month_starts
        return np.stack([by_fold[self.day_fold[d]][:, self.days.month[d] - 1] for d in first], axis=1)

    def usual_day_cuts(self, shares) -> tuple[np.ndarray, np.ndarray]:
        """(conditional score out of fold, cuts[share, place, month]): the cut a share of the same place's days of that calendar
        month exceed in the years of the other folds, all scored by the model of the month's own fold."""
        score = np.empty_like(self.pooled)
        cuts = np.empty((len(shares), len(self.places), len(self.month_starts)), dtype=np.float32)
        month = self.days.month.to_numpy()
        for k in range(len(self.folds)):
            values = self._score("conditional", k)
            score[:, self.day_fold == k] = values[:, self.day_fold == k]
            for m in range(1, 13):
                usual = np.quantile(values[:, (month == m) & (self.day_fold != k)], [1 - s for s in shares], axis=1)
                for j in np.flatnonzero((self.day_fold[self.month_starts] == k) & (month[self.month_starts] == m)):
                    cuts[:, :, j] = usual
        return score, cuts

    def by_day(self, monthly: np.ndarray) -> np.ndarray:
        return np.repeat(monthly, self.month_length, axis=1)

    def burden(self, alert: np.ndarray) -> float:
        """Share of all scored place-days under `alert`."""
        return float(self.weight @ alert.mean(axis=1) / self.weight.sum())

    def season(self) -> Panel:
        """The same panel with the days and slides of April to October only."""
        out = copy.copy(self)
        keep = self.days.month.isin(SEASON)
        out.days, out.pooled = self.days[keep], self.pooled[:, keep]
        out.month_index = (out.days.year - rd.FIRST_DAY.year) * len(SEASON) + out.days.month - SEASON[0]
        out.month_starts = np.flatnonzero(np.r_[True, np.diff(out.month_index) > 0])
        out.month_length = np.diff(np.r_[out.month_starts, len(out.days)])
        inside = keep[self.event_day]
        out.events, out.event_place = self.events[inside].reset_index(drop=True), self.event_place[inside]
        out.event_day = np.searchsorted(np.flatnonzero(keep), self.event_day[inside])
        return out


def cut_for(score: np.ndarray, weight: np.ndarray, share: float) -> float:
    """The score that `share` of the total weight reaches or exceeds."""
    order = np.argsort(-score, kind="stable")
    return float(score[order][np.searchsorted(np.cumsum(weight[order]), share * weight.sum())])


# --------------------------------------------------------------------------------------------- two statements

def alert_summary(p: Panel, alert: np.ndarray, draws: np.ndarray) -> dict:
    """Hits, hits at a random date of the slide's month, and the days of the year a hit place is under alert."""
    hit = alert[p.event_place, p.event_day].astype(float)
    counts = np.add.reduceat(alert, p.month_starts, axis=1, dtype=np.int32)
    chance = counts[p.event_place, p.month_index[p.event_day]] / p.month_length[p.month_index[p.event_day]]
    yearly = counts.reshape(len(alert), len(rp.YEARS), -1).sum(axis=2)[p.event_place, p.days.year.to_numpy()[p.event_day] - rp.YEARS[0]]
    return {"burden": p.burden(alert), "hits": int(hit.sum()), "hits_by_chance_date": float(chance.sum()), "excess": cc.mean_interval(hit - chance, draws),
            "days_a_year_at_hit_places": float(yearly[hit == 1].mean()), "hit": hit, "chance": chance}


def two_statements(p: Panel, draws: np.ndarray) -> dict:
    sampled = p.weight > 0
    day_weight = np.repeat(p.weight[sampled], p.pooled.shape[1])
    month_weight = np.outer(p.weight[sampled], p.month_length).ravel()
    ordered = np.argsort(-p.pooled[sampled].ravel(), kind="stable")
    cumulative = np.cumsum(day_weight[ordered]) / day_weight.sum()
    ranked = p.pooled[sampled].ravel()[ordered]

    def pooled_alert(share):
        return p.pooled >= ranked[min(np.searchsorted(cumulative, share), len(ranked) - 1)]

    day_score, cuts = p.usual_day_cuts(DAY_SHARES)
    over = [day_score >= p.by_day(c) if s < 1 else np.ones_like(p.pooled, dtype=bool) for s, c in zip(DAY_SHARES, cuts)]
    rows, declared = [], None
    for burden in BURDENS:
        rows.append({"rule": "pooled alert", "notice": None, "day_share": None, **alert_summary(p, pooled_alert(burden), draws)})
    for notice in BURDENS:
        in_notice = p.by_day(p.standing >= cut_for(p.standing[sampled].ravel(), month_weight, notice))
        for share, day in zip(DAY_SHARES, over):
            both = alert_summary(p, in_notice & day, draws)
            same = alert_summary(p, pooled_alert(both["burden"]), draws)
            rows.append({"rule": "notice and day", "notice": notice, "day_share": share, **both, "pooled_hits_same_burden": same["hits"],
                         "pooled_excess_same_burden": same["excess"], "pooled_days_a_year_same_burden": same["days_a_year_at_hit_places"],
                         "difference": cc.mean_interval(both["hit"] - same["hit"], draws),
                         "excess_difference": cc.mean_interval(both["hit"] - both["chance"] - same["hit"] + same["chance"], draws)})
            if notice == WARNING_SHARE and share == DECLARED_SHARE:
                declared = {**rows[-1]["difference"], "burden": both["burden"], "hits": both["hits"], "pooled_hits": same["hits"]}
    for row in rows:
        del row["hit"], row["chance"]
    verdict = "supported" if declared["low"] > 0 else "pooled alert better" if declared["high"] < 0 else "not supported"
    return {"rows": rows, "D1": {**declared, "verdict": verdict}}


# --------------------------------------------------------------------------------------------- C4, a known hazard

def standard(x: np.ndarray) -> np.ndarray:
    return (x - x.mean()) / x.std()


def place_month_shares(score: np.ndarray) -> np.ndarray:
    """(place-month, day) scores to the share of the month's other days scored below each day, ties half."""
    n = score.shape[1]
    out = np.empty(score.shape)
    for d in range(n):
        out[:, d] = ((score < score[:, [d]]).sum(axis=1) + ((score == score[:, [d]]).sum(axis=1) - 1) / 2) / (n - 1)
    return out


def pooled_shares(score: np.ndarray) -> np.ndarray:
    """Share of all place-days scored below each place-day, ties half."""
    flat = np.sort(score, axis=None)
    return ((np.searchsorted(flat, score.ravel(), "left") + np.searchsorted(flat, score.ravel(), "right")) / 2 / flat.size).reshape(score.shape)


def simulation_blocks(p: Panel) -> dict:
    """The June-September rain of the sampled places as (place, year, month, first 30 days) arrays, and each place's fixed terms."""
    keep = np.flatnonzero(p.weight > 0)
    wanted, blocks = ["irain_acc_1", "irain_acc_30"], []
    for year in rp.YEARS:
        table = pd.read_parquet(rp.folder() / f"inputs_{year}.parquet", columns=wanted).to_numpy(np.float64)
        table = np.log1p(table.reshape(len(p.places), -1, len(wanted))[keep])
        start = [pd.Timestamp(year, m, 1).dayofyear - 1 for m in STORM_MONTHS]
        blocks.append(np.stack([table[:, s:s + 30] for s in start], axis=1))
    rain = np.stack(blocks, axis=1)
    if np.isnan(rain).any():
        raise ValueError("the simulation needs complete rain")
    static = pd.read_parquet(rp.folder() / "inputs_2007.parquet", columns=["stat_relief", "stat_slope_mean"]).iloc[::365].iloc[keep]
    roads = sw.static_table().set_index("cell_id")["road_density"].loc[p.places["terrain_cell_id"].iloc[keep]]
    if roads.isna().any():
        raise ValueError("a sampled place has no road density")
    return {"rain1": standard(rain[..., 0]), "rain30": standard(rain[..., 1]),
            "place": standard(static["stat_relief"].to_numpy(np.float64)) + standard(static["stat_slope_mean"].to_numpy(np.float64)),
            "road_rank": roads.rank(method="average", pct=True).to_numpy()}


def known_hazard(blocks: dict) -> dict:
    """T-AUC and P-AUC of four scorers of known order as reporting grows uneven. Both are means over the reported slides of a share
    fixed by the place-day, so each history needs only its drawn place-days."""
    shape = blocks["rain1"].shape
    place, road = (blocks[k][:, None, None, None] for k in ("place", "road_rank"))
    truth = place + blocks["rain1"] + 0.5 * blocks["rain30"]
    scorers = {"true hazard": truth, "rain and place": place + blocks["rain1"], "roads and wet month": standard(road) + 0.5 * blocks["rain30"],
               "place alone": np.broadcast_to(place, shape)}
    time_share = {n: place_month_shares(np.asarray(s).reshape(-1, shape[-1])).ravel() for n, s in scorers.items()}
    all_share = {n: pooled_shares(np.asarray(s)).ravel() for n, s in scorers.items()}
    rng, rows = np.random.default_rng(SIM_SEED), []
    for odds in ODDS:
        rate = (np.exp(truth) * odds ** road).ravel()
        total = np.cumsum(rate)
        draws = np.searchsorted(total, rng.random((HISTORIES, REPORTS)) * total[-1], side="right")
        for n in scorers:
            t, a = time_share[n][draws].mean(axis=1), all_share[n][draws].mean(axis=1)
            rows.append({"odds": odds, "scorer": n, "t_auc": float(t.mean()), "t_auc_sd": float(t.std()), "p_auc": float(a.mean()), "p_auc_sd": float(a.std())})
    table = pd.DataFrame(rows).pivot(index="scorer", columns="odds")
    moved = float((table["t_auc"].sub(table["t_auc"][1], axis=0)).abs().to_numpy().max())
    order = {o: table["p_auc"][o].sort_values(ascending=False).index.tolist() for o in ODDS}
    flipped = order[ODDS[0]] != order[ODDS[-1]]
    return {"rows": rows, "largest_t_auc_move": moved, "p_auc_order": order, "supported": moved < 0.01 and flipped}


# --------------------------------------------------------------------------------------------- C5, the running score

def storm_curves(p: Panel, alert: np.ndarray) -> dict:
    """{region: {month index: [curve]}}: curve[k] is the share of a storm's slides under alert had all of them come k days later,
    counted round the month. k = 0 is what happened. A storm belongs to the month of its first slide; later months are dropped."""
    out: dict = {}
    month = p.month_index[p.event_day]
    for (region, _), group in p.events.assign(row=np.arange(len(p.events)), m=month).groupby(["region", "storm"]):
        first = group["m"].min()
        rows = group.loc[group["m"] == first, "row"].to_numpy()
        start, length = p.month_starts[first], p.month_length[first]
        window = alert[p.event_place[rows], start:start + length]
        offset = p.event_day[rows] - start
        curve = np.mean([np.roll(w, -o) for w, o in zip(window, offset)], axis=0)
        out.setdefault(region, {}).setdefault(int(first), []).append(curve)
    return out


def running_score(p: Panel, alert: np.ndarray) -> dict:
    """The evidence for the pooled alert, and how often a history without skill crosses the limit: each month's storms are moved
    together to a random day of the month."""
    rng, result = np.random.default_rng(SIM_SEED), {}
    for region, months in storm_curves(p, alert).items():
        by_day = [np.array([cc.month_e_value(curves, [k] * len(curves), cc.BET) for k in range(len(curves[0]))]) for _, curves in sorted(months.items())]
        real = cc.running_evidence([e[0] for e in by_day])
        nulls = np.array([e[rng.integers(len(e), size=NULL_HISTORIES)] for e in by_day]).T
        crossed = (np.cumprod(nulls, axis=1) >= cc.EVIDENCE_LIMIT).any(axis=1).mean()
        reached = np.flatnonzero(real >= cc.EVIDENCE_LIMIT)
        first_months = sorted(months)
        result[region] = {"months": len(by_day), "storms": sum(len(c) for c in months.values()), "final": float(real[-1]), "false_crossings": float(crossed),
                          "months_to_limit": int(reached[0]) + 1 if len(reached) else None,
                          "limit_reached_in": f"{p.days[p.month_starts[first_months[reached[0]]]]:%Y-%m}" if len(reached) else None}
    return {"regions": result, "supported": max(r["false_crossings"] for r in result.values()) <= 0.05}


# --------------------------------------------------------------------------------------------- the running score, second form (section 12)

class DatedStorms:
    """Storms by the places hit on their first day, grouped by region and month of the panel, with the calendar law of each month."""

    def __init__(self, p: Panel) -> None:
        self.p, self.per_year = p, len(p.month_starts) // len(rp.YEARS)
        events = p.events.assign(place=p.event_place, day=p.event_day)
        first = events["day"] == events.groupby(["region", "storm"])["day"].transform("min")
        storms = events[first].groupby(["region", "storm"]).agg(day=("day", "first"), places=("place", lambda x: tuple(sorted(set(x))))).reset_index()
        storms["month"] = np.asarray(p.month_index)[storms["day"]]
        self.months = {region: sorted((int(m), [(int(d) - int(p.month_starts[m]), q) for d, q in zip(g["day"], g["places"])]) for m, g in own.groupby("month"))
                       for region, own in storms.groupby("region")}
        self.law = {region: {m: self._law(own, m) for m, _ in self.months[region]} for region, own in storms.groupby("region")}

    def _law(self, storms: pd.DataFrame, m: int) -> np.ndarray:
        """The calendar law of month `m` from the storms of the other years."""
        days = self.p.days
        own = days[self.p.month_starts[m]:self.p.month_starts[m] + self.p.month_length[m]]
        others = days[storms["day"].to_numpy()]
        return cc.calendar_law(own.day_of_year.to_numpy(), others[others.year != own.year[0]].day_of_year.to_numpy())

    def e_values(self, alert: np.ndarray, region: str, form: str = CALENDAR, year_of=None) -> list[float]:
        """The e-value of every month with a storm. `year_of[i]`: the year whose alerts stand in for those of the i-th month."""
        out, days_a_year = [], alert.shape[1] // len(rp.YEARS)
        for i, (m, storms) in enumerate(self.months[region]):
            source = m if year_of is None else m % self.per_year + self.per_year * int(year_of[i])
            start, length = self.p.month_starts[source], self.p.month_length[m]
            if form == DAILY:
                first = source // self.per_year * days_a_year
                values = []
                for d, places in storms:
                    share = alert[list(places), first:start + length].mean(axis=0)
                    values.append(cc.day_by_day_e_value(share[start - first:], cc.recent_rate(share)[start - first:], d, cc.BET, self.law[region][m]))
                out.append(float(np.mean(values)))
                continue
            shares = [alert[list(places), start:start + length].mean(axis=0) for _, places in storms]
            out.append(cc.month_e_value(shares, [d for d, _ in storms], cc.BET, None if form == UNIFORM else self.law[region][m]))
        return out

    def score(self, alert: np.ndarray, form: str = CALENDAR) -> dict:
        """The evidence for `alert` in each region and how often it passes the limit when each month's alerts are another year's."""
        rng, out = np.random.default_rng(SIM_SEED), {}
        for region, months in self.months.items():
            real = cc.running_evidence(self.e_values(alert, region, form))
            by_year = np.array([self.e_values(alert, region, form, np.full(len(months), y)) for y in range(len(rp.YEARS))])
            own = np.array([m // self.per_year for m, _ in months])
            swapped = year_swaps(by_year, own, rng, NULL_HISTORIES)
            many = year_swaps(by_year, own, np.random.default_rng(SIM_SEED + 1), MANY_HISTORIES)
            reached = np.flatnonzero(real >= cc.EVIDENCE_LIMIT)
            out[region] = {"months": len(months), "storms": sum(len(s) for _, s in months), "final": float(real[-1]), "path": real.tolist(),
                           "path_months": [f"{self.p.days[self.p.month_starts[m]]:%Y-%m}" for m, _ in months],
                           "months_to_limit": int(reached[0]) + 1 if len(reached) else None,
                           "limit_reached_in": f"{self.p.days[self.p.month_starts[months[reached[0]][0]]]:%Y-%m}" if len(reached) else None,
                           "year_swap_crossings": float((swapped >= cc.EVIDENCE_LIMIT).any(axis=1).mean()),
                           "year_swap_crossings_many": float((many >= cc.EVIDENCE_LIMIT).any(axis=1).mean()),
                           "year_swaps_ending_as_high": int((swapped[:, -1] >= real[-1]).sum())}
        return out


def year_swaps(by_year: np.ndarray, own: np.ndarray, rng: np.random.Generator, n: int) -> np.ndarray:
    """(history, month) running score when each month takes the alerts of another year, drawn at random. `by_year[y, i]`: the e-value of
    month i with the alerts of year y; `own[i]`: its own year."""
    other = (own + rng.integers(1, len(by_year), size=(n, len(own)))) % len(by_year)
    return np.cumprod(by_year[other, np.arange(len(own))], axis=1)


def calendar_rate(p: Panel, alert: np.ndarray) -> np.ndarray:
    """(place, day): the share of the other years in which the place was under `alert` within CALENDAR_WINDOW days of the date."""
    n_days = p.pooled.shape[1] // len(rp.YEARS)
    by_year = alert.reshape(len(alert), len(rp.YEARS), n_days).astype(np.float32)
    kernel = np.ones(2 * CALENDAR_WINDOW + 1)
    width = np.convolve(np.ones(n_days), kernel, "same")
    total = np.apply_along_axis(np.convolve, 1, by_year.sum(axis=1), kernel, "same") / width
    own = np.stack([np.apply_along_axis(np.convolve, 1, by_year[:, y], kernel, "same") / width for y in range(len(rp.YEARS))], axis=1)
    return ((total[:, None] - own) / (len(rp.YEARS) - 1)).reshape(alert.shape)


def storm_calendar(p: Panel) -> dict:
    """The first day of every storm as a day of the year, by region: what the live running score draws its calendar law from."""
    storms = p.events.assign(first=p.days[p.event_day]).groupby(["region", "storm"])["first"].min()
    return {"years": [int(p.days[0].year), int(p.days[-1].year)],
            "storm_days_of_year": {r: sorted(g.dt.day_of_year.tolist()) for r, g in storms.groupby(level="region")}}


def third_form_claims(rows: list[dict]) -> dict:
    """C7 and C8 of section 14, over every region and burden."""
    cases = [e for r in rows for e in r["third_form"].values()]
    return {"C7": {"supported": all(e["year_swap_crossings_many"] <= 0.05 for e in cases)},
            "C8": {"supported": all(e["months_to_limit"] is not None for e in cases)}}


def reactions(storms: DatedStorms) -> dict:
    """How often a score is misled by what a service does after a slide: one storm in every month with one, its date drawn from the
    calendar law, and an alert that stands until the storm comes, or only from the next day on."""
    rng, out = np.random.default_rng(SIM_SEED), {}
    for region, months in storms.months.items():
        laws = [storms.law[region][m] for m, _ in months]
        for name, before in (("withdrawn after the slide", 1.0), ("raised after the slide", 0.0)):
            values = {CALENDAR: [], DAILY: []}
            for law in laws:
                own = {form: np.empty(len(law)) for form in values}
                for d in range(len(law)):
                    share = np.where(np.arange(len(law)) <= d, before, 1 - before)
                    own[CALENDAR][d] = cc.month_e_value([share], [d], cc.BET, law)
                    own[DAILY][d] = cc.day_by_day_e_value(share, cc.recent_rate(share), d, cc.BET, law)
                drawn = rng.choice(len(law), size=NULL_HISTORIES, p=law)
                for form, history in values.items():
                    history.append(own[form][drawn])
            out.setdefault(region, {})[name] = {form: float((np.cumprod(v, axis=0) >= cc.EVIDENCE_LIMIT).any(axis=0).mean()) for form, v in values.items()}
    return out


def season_alerts(p: Panel) -> dict:
    """The pooled alert on a share of the place-days of April to October, and its running score in both forms."""
    season = p.season()
    sampled = season.weight > 0
    ranked, weight = season.pooled[sampled].ravel(), np.repeat(season.weight[sampled], season.pooled.shape[1])
    draws = cc.cluster_draws(season.events["storm"].to_numpy(), N_BOOT, BOOT_SEED)
    rows, storms = [], DatedStorms(season)
    for share in BURDENS:
        alert = season.pooled >= cut_for(ranked, weight, share)
        rate = calendar_rate(season, alert)
        calendar = rate >= cut_for(rate[sampled].ravel(), weight, share)
        row = alert_summary(season, alert, draws)
        del row["hit"], row["chance"]
        rows.append({**row, "share": share, "running_score": running_score(season, alert)["regions"],
                     "second_form": storms.score(alert), "first_form_year_swap": storms.score(alert, UNIFORM),
                     "third_form": storms.score(alert, DAILY), "calendar_alert_third_form": storms.score(calendar, DAILY),
                     "calendar_alert": storms.score(calendar), "calendar_alert_place_days": season.burden(calendar)})
    supported = all(e["year_swap_crossings"] <= 0.05 for r in rows for e in r["second_form"].values())
    return {**third_form_claims(rows), "after_the_slide": reactions(storms),
            "C6": {"supported": supported, "calendar_below_limit": all(e["final"] < cc.EVIDENCE_LIMIT for r in rows for e in r["calendar_alert"].values())},
            "events": len(season.events), "days_in_season": int(season.month_length[:len(SEASON)].sum()), "rows": rows}


# --------------------------------------------------------------------------------------------- report

def markdown(r: dict) -> str:
    d, c4, c5 = r["two_statements"]["D1"], r["C4"], r["C5"]
    lines = ["# Alerts, a known hazard and a running score", "",
             ("Stage two of `docs/superpowers/specs/2026-12-27-aetherguard-right-day.md`. 2007-2017, out-of-fold scores, "
              f"{r['events']} landslide cell-days (a cell and day with a reported slide, called a slide below), every day at {r['sampled']} sampled places. Intervals resample storm clusters."), "",
             "## One alert or two statements", "",
             (f"D1: standing notices on {WARNING_SHARE:.2%} of place-days with day alerts on the top third of a place's usual days cover "
              f"{d['burden']:.2%} of place-days and hit {d['hits']}; the pooled alert on as many place-days hits {d['pooled_hits']}. "
              f"Difference in hit share {_ci(d, True)}: **{d['verdict']}**."), "",
             ("The last three columns were added after D1 was read and test nothing. The spec named the burdens 2, 5, 10 and 16.44% as totals; the table sets "
              "the notice to these shares, so the totals of the two-part rules are lower."), "",
             ("| rule | notice | day share | place-days | hits | at a random date | excess share | days a year at hit places | pooled hits, same place-days | "
              "excess minus pooled excess | pooled days a year at hit places |"), "|---" * 11 + "|"]
    for e in r["two_statements"]["rows"]:
        lines.append(f"| {e['rule']} | {'' if e['notice'] is None else format(e['notice'], '.1%')} | {'' if e['day_share'] is None else format(e['day_share'], '.2f')} | "
                     f"{e['burden']:.2%} | {e['hits']} | {e['hits_by_chance_date']:.0f} | {_ci(e['excess'], True)} | {e['days_a_year_at_hit_places']:.0f} | "
                     + (f"{e['pooled_hits_same_burden']} | {_ci(e['excess_difference'], True)} | {e['pooled_days_a_year_same_burden']:.0f} |" if e["notice"] else "| | |"))
    lines += ["", "## C4: a known hazard under uneven reporting", "",
              (f"{HISTORIES} histories of {REPORTS} reports. Largest move of a T-AUC {c4['largest_t_auc_move']:.4f} (declared limit 0.01). P-AUC order at even "
               f"reporting: {', '.join(c4['p_auc_order'][1])}; at 50 to 1: {', '.join(c4['p_auc_order'][50])}. **{'Supported' if c4['supported'] else 'Not supported'}**."), "",
              "| scorer | " + " | ".join(f"T-AUC, {o}:1" for o in ODDS) + " | " + " | ".join(f"P-AUC, {o}:1" for o in ODDS) + " |", "|---" * (2 * len(ODDS) + 1) + "|"]
    for name in dict.fromkeys(e["scorer"] for e in c4["rows"]):
        own = [e for e in c4["rows"] if e["scorer"] == name]
        lines.append(f"| {name} | " + " | ".join(f"{e['t_auc']:.3f}" for e in own) + " | " + " | ".join(f"{e['p_auc']:.3f}" for e in own) + " |")
    lines += ["", "## C5: the running score", "",
              (f"Bet {cc.BET}; limit {cc.EVIDENCE_LIMIT:.0f}; {NULL_HISTORIES:,} histories without skill, whose dates come from the uniform law the score assumes, so the bound holds by construction; see the second form below. **{'Supported' if c5['supported'] else 'Not supported'}**."), "",
              "| region | months with a slide | storms | histories without skill that reach the limit | evidence at the end of 2017 | months needed to reach the limit |",
              "|---|---|---|---|---|---|"]
    lines += [f"| {k} | {e['months']} | {e['storms']} | {e['false_crossings']:.2%} | {e['final']:.3g} | {e['months_to_limit'] or 'not reached'} |"
              for k, e in c5["regions"].items()]
    lines += ["", "The same score for pooled alerts on fewer place-days (added after C5 was read):", "",
              "| place-days | region | histories without skill that reach the limit | evidence at the end of 2017 | months needed to reach the limit |", "|---|---|---|---|---|"]
    lines += [f"| {float(share):.2%} | {k} | {e['false_crossings']:.2%} | {e['final']:.3g} | {e['months_to_limit'] or 'not reached'} |"
              for share, regions in r["running_score_by_burden"].items() for k, e in regions.items()]
    season = r["season"]
    lines += ["", "## The pooled alert on a share of season days (added 2026-12-27, a correction)", "",
              (f"The {WARNING_SHARE:.2%} of the published comparison is a share of the place-days of April to October. The tables above took it of all "
               f"days of the year, which is a heavier alert. Here every share is of the {season['days_in_season']} season days, for the {season['events']} slides of those months."), "",
              "| season place-days | hits | at a random date | excess share | days a season at hit places | region | months with a slide needed to reach the limit | reached in | false crossings |",
              "|---" * 9 + "|"]
    for e in season["rows"]:
        for k, score in e["running_score"].items():
            lines.append(f"| {e['share']:.2%} | {e['hits']} | {e['hits_by_chance_date']:.0f} | {_ci(e['excess'], True)} | {e['days_a_year_at_hit_places']:.0f} | {k} | "
                         f"{score['months_to_limit'] or 'not reached'} of {score['months']} | {score['limit_reached_in'] or ''} | {score['false_crossings']:.2%} |")
    lines += ["", "## The running score, second form (section 12)", "",
              (f"The storm's date is drawn from the calendar law of the other years' storms. C6, at most 5% of year-swap histories reach the limit: "
               f"**{'supported' if season['C6']['supported'] else 'not supported'}**. An alert that knows only the calendar ends below the limit: "
               f"**{'yes' if season['C6']['calendar_below_limit'] else 'no'}**."), "",
              ("| season place-days | region | months to the limit | reached in | evidence, end of 2017 | year swaps that end as high (not declared) | year-swap crossings, 2,000 histories | the same, 100,000 (after review) | first form, year-swap crossings | "
               "calendar alert, second form: highest evidence | calendar alert, evidence at the end |"), "|---" * 11 + "|"]
    for e in season["rows"]:
        for k, score in e["second_form"].items():
            lines.append(f"| {e['share']:.2%} | {k} | {score['months_to_limit'] or 'not reached'} of {score['months']} | {score['limit_reached_in'] or ''} | {score['final']:.3g} | "
                         f"{score['year_swaps_ending_as_high']} of {NULL_HISTORIES} | {score['year_swap_crossings']:.2%} | {score['year_swap_crossings_many']:.2%} | {e['first_form_year_swap'][k]['year_swap_crossings']:.2%} | {max(e['calendar_alert'][k]['path']):.2f} | {e['calendar_alert'][k]['final']:.2f} |")
    lines += ["", "## The running score, third form: a bet settled day by day (section 14)", "",
              (f"Only alerts issued up to the day of the storm enter. C7, at most 5% of {MANY_HISTORIES:,} year-swap histories reach the limit: "
               f"**{'supported' if season['C7']['supported'] else 'not supported'}**. C8, the real alerts reach it everywhere by the end of 2017: "
               f"**{'supported' if season['C8']['supported'] else 'not supported'}**."), "",
              ("| season place-days | region | months to the limit | reached in | evidence, end of 2017 | highest evidence | year-swap crossings | "
               "calendar alert: highest evidence | calendar alert, evidence at the end |"), "|---" * 9 + "|"]
    for e in season["rows"]:
        for k, score in e["third_form"].items():
            other = e["calendar_alert_third_form"][k]
            lines.append(f"| {e['share']:.2%} | {k} | {score['months_to_limit'] or 'not reached'} of {score['months']} | {score['limit_reached_in'] or ''} | {score['final']:.3g} | "
                         f"{max(score['path']):.3g} | {score['year_swap_crossings_many']:.2%} | {max(other['path']):.2f} | {other['final']:.2f} |")
    lines += ["", (f"What a service does after a slide. Share of {NULL_HISTORIES:,} histories without skill that reach the limit, dates drawn from the calendar law "
                   "(the third form holds by construction):"), "", "| region | alert | second form | third form |", "|---|---|---|---|"]
    lines += [f"| {k} | {name} | {e[CALENDAR]:.2%} | {e[DAILY]:.2%} |" for k, both in season["after_the_slide"].items() for name, e in both.items()]
    return "\n".join(lines) + "\n"


def build(p: Panel) -> dict:
    draws = cc.cluster_draws(p.events["storm"].to_numpy(), N_BOOT, BOOT_SEED)
    sampled = p.weight > 0
    ranked, weight = p.pooled[sampled].ravel(), np.repeat(p.weight[sampled], p.pooled.shape[1])
    scores = {share: running_score(p, p.pooled >= cut_for(ranked, weight, share)) for share in BURDENS}
    return {"events": len(p.events), "sampled": int(sampled.sum()), "two_statements": two_statements(p, draws),
            "C4": known_hazard(simulation_blocks(p)), "C5": scores[WARNING_SHARE],
            "running_score_by_burden": {f"{share:.4f}": e["regions"] for share, e in scores.items()},
            "season": season_alerts(p)}


def main() -> int:
    p = Panel()
    result = build(p)
    calendar = storm_calendar(p)
    if not CALENDAR_FILE.is_file():
        dump_json(CALENDAR_FILE, calendar)
    elif json.loads(CALENDAR_FILE.read_text(encoding="utf-8")) != calendar:
        raise SystemExit(f"{CALENDAR_FILE.name} holds other storms; the live score needs it unchanged")
    stem = Path(PROJECT_ROOT) / "reports" / "phase11_right_day_alerts"
    dump_json(stem.with_suffix(".json"), result)
    stem.with_suffix(".md").write_text(markdown(result), encoding="utf-8", newline="\n")
    print(markdown(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
