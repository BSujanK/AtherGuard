"""Warning and Emergency held to their monsoon landslide rate in every season (phase 13, development 2007-2017).

    python -m aetherguard.verify.all_seasons sums [--workers 2]    # per year and window: summed risk and landslides
    python -m aetherguard.verify.all_seasons levels [--workers 2]  # per year: levels under the factors fitted without it
    python -m aetherguard.verify.all_seasons report                # the declared checks, reports/phase13_all_season_levels.json
    python -m aetherguard.verify.all_seasons sample | levels --treatment weather | report --treatment weather   # section 2b

Spec, with the checks declared first: docs/superpowers/specs/2026-12-28-aetherguard-all-season-levels.md.

The risk of a cell-day outside June-September is multiplied by a factor c <= 1 before it is compared with the Warning and
Emergency thresholds (the same as dividing the thresholds by c). c belongs to a stratum: the period where the last 7 days'
precipitation was mostly liquid, or one stratum for all periods where it was mostly snow. That treatment failed its detection
check; in the second one (`weather`) c is a function of the period and the day's weather. In both, today's chain decides Watch: a corrected cell can fall from Warning or Emergency to Watch and nowhere else. Nothing here reads a year after 2017.
"""
from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from datetime import timedelta
from functools import partial
from pathlib import Path

import numpy as np
import pandas as pd

from ..alerts import levels as lv
from ..config import PROJECT_ROOT, data_root
from ..features import imerg_features as IF
from ..hazard.jsonio import dump_json, jsonable
from ..ingest.imerg_phase import PhaseStore
from ..live import burden
from ..live import hardening_dev as D
from ..live import post_rules_v4 as P
from ..live import precip_phase as PP
from ..live import run as live_run
from ..live.sources import project_path
from . import operating_options as O
from . import year_round as Y
from .assembly import storm_clusters
from .heldout import event_clusters, late_store
from .matching import match

SPEC = "docs/superpowers/specs/2026-12-28-aetherguard-all-season-levels.md"
TREATMENTS = ("strata", "weather")
REPORTS = {"strata": "phase13_all_season_levels.json", "weather": "phase13_all_season_levels_weather.json"}
REGIONS = O.REGIONS
WINDOWS = Y.WINDOWS
PERIODS = ("monsoon", "october", "cold", "premonsoon")
OUT = PERIODS[1:]
STRATA = (*PERIODS, "snow")
_PERIOD_OF_MONTH = np.array([0, 2, 2, 3, 3, 3, 0, 0, 0, 0, 1, 2, 2])   # index 0 unused
PRIOR = 5.0                    # expected landslides the pooled ratio weighs as (spec section 2)
MIN_RATIO = 0.5
MIN_KEPT = 0.8
FEATURES = ("log_risk", "log_acc_1", "log_acc_3", "log_acc_7", "liquid_share")
RIDGE = 4.0
KEEP_ONE_IN = 40
BOOT = {"draws": 2000, "seed": 20261228}
CHAINS = ("today", "corrected")
CLEAN = "licence_clean"
BIPAD = "bipad_nepal"


# ------------------------------------------------------------------------------------------------ pure parts

def period_index(months) -> np.ndarray:
    return _PERIOD_OF_MONTH[np.asarray(months, dtype=np.int64)]


def panel_periods(y: O.Year) -> np.ndarray:
    """Period of every panel day; warm-up days take that of the first evaluation day (as `year_round.panel_season`)."""
    own = period_index([d.month for d in y.days])
    return np.concatenate([np.full(y.first, own[0]), own])


def strata_of(periods: np.ndarray, snow: np.ndarray) -> np.ndarray:
    """(cells, days) index into STRATA: the day's period, or `snow` for a mostly-snow cell-day outside the monsoon."""
    base = np.broadcast_to(periods, snow.shape)
    return np.where(snow & (base != 0), STRATA.index("snow"), base).astype(np.int8)


def monsoon_ratio(sums: dict[str, dict], risk: str) -> dict[str, float]:
    """Landslides per unit of summed risk in the monsoon at or above Warning; `risk` is `risk` or `risk_capped`."""
    return {r: sums["monsoon"][r]["landslides"] / sums["monsoon"][r][risk] for r in REGIONS}


def fit_factors(sums: dict[str, dict]) -> dict:
    """The factors of the spec from `sums[stratum][region] = {"risk": summed risk, "landslides": n}`, both over the cell-days
    whose risk is at or above the Warning threshold."""
    ratio = monsoon_ratio(sums, "risk")
    seen = {s: sum(sums[s][r]["landslides"] for r in REGIONS) for s in STRATA[1:]}
    expected = {s: sum(sums[s][r]["risk"] * ratio[r] for r in REGIONS) for s in STRATA[1:]}
    pooled = sum(seen.values()) / sum(expected.values())
    factors = {s: min(1.0, (seen[s] + PRIOR * pooled) / (expected[s] + PRIOR)) for s in STRATA[1:]}
    return {"factors": {"monsoon": 1.0, **factors}, "pooled": pooled, "landslides": seen, "expected": expected,
            "monsoon_ratio": ratio}


def fit_weather(z: np.ndarray, period: np.ndarray, expected: np.ndarray, landslide: np.ndarray, weight: np.ndarray) -> dict:
    """Section 2b: Poisson regression of `landslide` with offset log(`expected`), one constant per period of OUT (`period` holds
    indices into PERIODS) and ridge-penalised slopes of the standardised `z`."""
    mean = np.average(z, axis=0, weights=weight)
    sd = np.sqrt(np.average((z - mean) ** 2, axis=0, weights=weight))
    x = np.column_stack([(period[:, None] == np.arange(1, len(PERIODS))).astype(float), (z - mean) / sd])
    penalty = np.r_[np.zeros(len(OUT)), np.full(z.shape[1], RIDGE)]
    beta = np.zeros(x.shape[1])
    for _ in range(50):
        mu = weight * expected * np.exp(x @ beta)
        step = np.linalg.solve((x * mu[:, None]).T @ x + np.diag(penalty), x.T @ (weight * landslide - mu) - penalty * beta)
        beta += np.clip(step, -1, 1)
        if np.abs(step).max() < 1e-8:
            break
    else:
        raise ValueError("the weather correction did not converge")
    return {"constant": dict(zip(OUT, beta[:len(OUT)].tolist())), "slope": dict(zip(FEATURES, beta[len(OUT):].tolist())),
            "mean": mean.tolist(), "sd": sd.tolist()}


def weather_factor(fit: dict, z: np.ndarray, period: np.ndarray) -> np.ndarray:
    """c of cell-days with features `z` (..., features) in `period` (index into PERIODS); 1 in the monsoon."""
    constant = np.array([0.0, *(fit["constant"][p] for p in OUT)])[period]
    slope = np.array([fit["slope"][f] for f in FEATURES])
    c = np.exp(constant + ((z - np.array(fit["mean"])) / np.array(fit["sd"])) @ slope)
    return np.where(period == 0, 1.0, np.minimum(c, 1.0))


def stratum_factor(factors: dict[str, float], strata: np.ndarray) -> np.ndarray:
    return np.array([factors[s] for s in STRATA])[strata]


def corrected_rows(rows: np.ndarray, c: np.ndarray) -> np.ndarray:
    """`rows` (cells, days, 3) with the Warning and Emergency thresholds divided by the cell-day's factor `c`."""
    out = rows.copy()
    out[..., 1:] /= c[..., None]
    return out


def lowered(today: np.ndarray, second: np.ndarray) -> np.ndarray:
    """Today's level, lowered to the second chain's where that is lower, never below Watch when today is at Watch or above."""
    return np.minimum(today, np.maximum(second, lv.WATCH)).astype(np.int8)


def liquid_share(x: np.ndarray, p: np.ndarray, min_acc_mm: float) -> np.ndarray:
    """(cells, days) `liquid_share_7` for consecutive days, from UTC days that start 7 days earlier: `x` mm and `p` liquid
    percent are (cells, days + 7). Day by day this is `live.precip_phase.compute` with day D's phase taken from D-1."""
    w = PP.WINDOW_DAYS
    out = np.empty((x.shape[0], x.shape[1] - w), dtype=np.float32)
    for k in range(out.shape[1]):
        phase = p[:, k:k + w + 1].copy()
        phase[:, w] = phase[:, w - 1]
        out[:, k] = PP.compute(x[:, k:k + w + 1], phase, min_acc_mm)[2]
    return out


def ratio_draws(events: pd.DataFrame, exposure: dict, hit: str, boot: dict = BOOT) -> dict:
    """Landslides found outside the monsoon over the number the monsoon rates of the same regions give, per period and for
    the three together, with a 95% interval over storm clusters. `exposure[period][region]` is published cell-days."""
    hits = events[events[hit]]
    clusters, codes = np.unique(events["storm_id"].to_numpy(), return_inverse=True)
    codes = codes[events[hit].to_numpy()]
    rng = np.random.default_rng(boot["seed"])
    weights = np.vstack([np.ones(len(clusters)),
                         rng.multinomial(len(clusters), np.full(len(clusters), 1 / len(clusters)), boot["draws"])])
    period, region = hits["period"].to_numpy(), hits["region"].to_numpy()

    def count(mask):
        return weights[:, codes[mask]].sum(axis=1)

    monsoon = {r: count((period == "monsoon") & (region == r)) / exposure["monsoon"][r] for r in REGIONS}
    seen = {p: count(period == p) for p in OUT}
    expected = {p: sum(monsoon[r] * exposure[p][r] for r in REGIONS) for p in OUT}
    seen["all"], expected["all"] = sum(seen[p] for p in OUT), sum(expected[p] for p in OUT)
    out = {}
    for p in (*OUT, "all"):
        ratio = seen[p] / expected[p]
        out[p] = {"landslides": int(seen[p][0]), "expected": round(float(expected[p][0]), 2), "ratio": round(float(ratio[0]), 3),
                  "ci95": [round(float(v), 3) for v in np.percentile(ratio[1:], [2.5, 97.5])]}
    return out


def timing_ratio(events: pd.DataFrame, share: np.ndarray, hit: str, boot: dict = BOOT) -> dict:
    """Landslides found over the number the same cells' usual share of such days gives (`share`, per event)."""
    clusters, codes = np.unique(events["storm_id"].to_numpy(), return_inverse=True)
    found = np.bincount(codes, events[hit].to_numpy(dtype=float))
    usual = np.bincount(codes, share)
    draws = np.random.default_rng(boot["seed"]).integers(0, len(clusters), (boot["draws"], len(clusters)))
    with np.errstate(divide="ignore", invalid="ignore"):
        ratio = found[draws].sum(axis=1) / usual[draws].sum(axis=1)
    return {"landslides": int(len(events)), "found": int(found.sum()), "by_chance": round(float(usual.sum()), 2),
            "ratio": round(float(found.sum() / usual.sum()), 2),
            "ci95": [round(float(v), 2) for v in np.nanpercentile(ratio, [2.5, 97.5])]}


# ------------------------------------------------------------------------------------------------ inputs

def results_dir() -> Path:
    return data_root() / "processed" / "alerts" / "all_seasons"


def development_landslides() -> pd.DataFrame:
    """(cell_id, date, source) of 2007-2017, one row per cell and day; a licence-clean row wins over a Nepal-register one."""
    base = O.development_events_all()[["cell_id", "date"]].assign(source=CLEAN)
    added = pd.read_parquet(data_root() / "processed" / "labels_dev_v2" / "added_positives.parquet",
                            columns=["cell_id", "date", "source"])
    added["source"] = np.where(added["source"] == BIPAD, BIPAD, CLEAN)
    both = pd.concat([base, added], ignore_index=True)
    both["date"] = pd.to_datetime(both["date"]).dt.normalize()
    if not both["date"].dt.year.isin(burden.DEV_YEARS).all():
        raise ValueError("a landslide outside the development years")
    return (both.sort_values(["date", "cell_id", "source"], ascending=[True, True, False], kind="stable")
            .drop_duplicates(["cell_id", "date"]).reset_index(drop=True))


def liquid_shares(y: O.Year, cfg: dict) -> np.ndarray:
    """(cells, panel days): the liquid share of the last 7 days' precipitation, NaN where it is not defined."""
    block = cfg["precip_phase"]
    flat = IF.cell_pixels(y.cell_ids)
    if (flat < 0).any():
        raise ValueError(f"{y.window} {y.year}: a panel cell lies outside the IMERG grid")
    pixels, back = np.unique(flat, return_inverse=True)
    rows, cols = np.divmod(pixels, IF.imerg_mod.COLS)
    first, length = y.panel.days[0] - timedelta(days=PP.WINDOW_DAYS), len(y.panel.days) + PP.WINDOW_DAYS
    rain = late_store(cfg).gather(rows, cols, first, length)
    phase = PhaseStore(project_path(cfg["imerg"]["processed_dir"]), "late").gather(rows, cols, first, length)
    return liquid_share(rain, phase, float(block["min_acc_mm"]))[back]


def measured_caps() -> dict[str, float]:
    """The highest chance the live model's calibration has measured, per region (`run.json` calls it `measured_max`)."""
    model = live_run.load_live_model(P.v4_cfg(live_run.load_run_config()))
    return {r: model.region_calibrator.by_region[r].measured_max() for r in REGIONS}


def capped_risk(y: O.Year) -> np.ndarray:
    """(cells, panel days) risk, no higher than the chance measured in the cell's region."""
    caps = measured_caps()
    return np.minimum(np.asarray(y.panel["risk"], dtype=np.float64), np.array([caps[r] for r in y.region])[:, None])


def weather_features(y: O.Year, card: dict, share: np.ndarray) -> np.ndarray:
    """(cells, panel days, FEATURES); a cell-day without a score has NaN risk and stays NaN."""
    warning = np.array([card[r].as_array()[1] for r in y.region])[:, None]
    with np.errstate(divide="ignore"):
        log_risk = np.log(capped_risk(y) / warning)
    return np.stack([log_risk, *(np.log1p(np.asarray(y.panel[f"acc_{w}"], dtype=np.float64)) for w in (1, 3, 7)),
                     np.where(np.isfinite(share), share, 1.0)], axis=-1)


def _year(year: int, window: str):
    burden._assert_development((year,))
    cfg, config, rules, card = Y.chain_inputs()
    slides = development_landslides()
    y = O.Year(year, window, slides, panel=None)
    y.events = y.events.merge(slides, on=["cell_id", "date"], how="left", validate="one_to_one")
    share = liquid_shares(y, cfg)
    strata = strata_of(panel_periods(y), share < float(cfg["precip_phase"]["mostly_snow_liquid_share_below"]))
    return y, share, strata, config, rules, card


def _event_rows(y: O.Year) -> tuple[np.ndarray, np.ndarray]:
    ci = pd.Index(y.cell_ids).get_indexer(y.events["cell_id"])
    di = pd.Index(pd.to_datetime(pd.Series(y.days))).get_indexer(y.events["date"])
    if (ci < 0).any() or (di < 0).any():
        raise ValueError(f"{y.window} {y.year}: a landslide lies outside the panel")
    return ci, di


def base_rows(y: O.Year, card: dict) -> np.ndarray:
    return O.full_row_thresholds(y, Y.season_thresholds(card, {}))


# ------------------------------------------------------------------------------------------------ steps

def sums_path(window: str, year: int) -> Path:
    return results_dir() / f"sums_{window}_{year}.json"


def sample_path(window: str, year: int) -> Path:
    return results_dir() / f"sample_{window}_{year}.npz"


def levels_path(window: str, year: int, treatment: str = "strata") -> Path:
    return results_dir() / f"levels_{'' if treatment == 'strata' else treatment + '_'}{window}_{year}.json"


def sums_year(window: str, year: int) -> str:
    y, _, strata, _, _, card = _year(year, window)
    risk, strata = y.risk, strata[:, y.first:]
    warning = np.array([card[r].as_array()[1] for r in y.region])[:, None]
    above = y.scored & (np.nan_to_num(risk) >= warning)
    capped = capped_risk(y)[:, y.first:]
    ci, di = _event_rows(y)
    clean = (y.events["source"] == CLEAN).to_numpy()
    out = {}
    for si, s in enumerate(STRATA):
        out[s] = {}
        for r in REGIONS:
            cells = y.region == r
            here = above[cells] & (strata[cells] == si)
            ev = clean & (y.region[ci] == r) & (strata[ci, di] == si) & above[ci, di]
            out[s][r] = {"cell_days": int(here.sum()), "risk": float(risk[cells][here].sum()),
                         "risk_capped": float(capped[cells][here].sum()), "landslides": int(ev.sum())}
    dump_json(sums_path(window, year), {"year": year, "window": window, "sums": out})
    return f"{window} {year}"


def sample_year(window: str, year: int) -> str:
    """Section 2b: every licence-clean landslide cell-day outside the monsoon at or above Watch, and one in KEEP_ONE_IN others."""
    y, share, _, _, _, card = _year(year, window)
    z = weather_features(y, card, share)[:, y.first:]
    periods = np.broadcast_to(panel_periods(y)[y.first:], y.scored.shape)
    watch = np.array([card[r].as_array()[0] for r in y.region])[:, None]
    use = y.scored & (np.nan_to_num(y.risk) >= watch) & (periods != 0)
    ci, di = _event_rows(y)
    clean = (y.events["source"] == CLEAN).to_numpy()
    slide = np.zeros(use.shape, dtype=bool)
    slide[ci[clean], di[clean]] = True
    drawn = np.random.default_rng([BOOT["seed"], year, WINDOWS.index(window)]).random(use.shape) < 1 / KEEP_ONE_IN
    cells, days = np.nonzero(use & (slide | drawn))
    hit = slide[cells, days]
    np.savez(sample_path(window, year), z=z[cells, days], period=periods[cells, days], risk=capped_risk(y)[:, y.first:][cells, days], landslide=hit,
             region=np.array([REGIONS.index(r) for r in y.region])[cells], weight=np.where(hit, 1.0, float(KEEP_ONE_IN)))
    return f"{window} {year}"


def weather_fit(without: int | None = None) -> dict:
    parts = [np.load(sample_path(w, year)) for year in burden.DEV_YEARS if year != without for w in WINDOWS]
    d = {k: np.concatenate([p[k] for p in parts]) for k in ("z", "period", "risk", "landslide", "region", "weight")}
    ratio = monsoon_ratio(total_sums(without), "risk_capped")
    expected = d["risk"] * np.array([ratio[r] for r in REGIONS])[d["region"]]
    return fit_weather(d["z"], d["period"], expected, d["landslide"].astype(float), d["weight"])


def total_sums(without: int | None = None) -> dict:
    total = {s: {r: {"cell_days": 0, "risk": 0.0, "risk_capped": 0.0, "landslides": 0} for r in REGIONS} for s in STRATA}
    for year in burden.DEV_YEARS:
        if year == without:
            continue
        for window in WINDOWS:
            part = json.loads(sums_path(window, year).read_text(encoding="utf-8"))["sums"]
            for s in STRATA:
                for r in REGIONS:
                    for k, v in part[s][r].items():
                        total[s][r][k] += v
    return total


def published(y: O.Year, card: dict, config, rules, rows: np.ndarray, uncertain: np.ndarray) -> np.ndarray:
    """The published chain (rain cap, hold release, hysteresis) on thresholds `rows`; `uncertain` marks the panel days on
    which the upper bound may raise a cell to Watch (all but October-December today)."""
    panel = y.panel
    point = lv.level_from_risk(panel["risk"], rows)
    raw = np.where(uncertain[None, :], lv.raw_level(panel["risk"], panel["new_hi"], rows)[0], point).astype(np.int8)
    season = D.Season(y.year, panel, y.first, y.events, {r: card[r] for r in REGIONS})
    return D.levels_from_raw(season, raw, config, rules, row_thresholds=rows)[:, y.first:]


def both_chains(y: O.Year, c: np.ndarray, card: dict, config, rules) -> dict[str, np.ndarray]:
    rows = base_rows(y, card)
    uncertain = Y.panel_season(y) != Y.SEASONS.index("post_monsoon")
    today = published(y, card, config, rules, rows, uncertain)
    second = published(y, card, config, rules, corrected_rows(rows, c), uncertain)
    return {"today": today, "corrected": lowered(today, second)}


def levels_year(treatment: str, window: str, year: int) -> str:
    y, share, strata, config, rules, card = _year(year, window)
    if treatment == "strata":
        factors = fit_factors(total_sums(without=year))["factors"]
        c = stratum_factor(factors, strata)
    else:
        factors = weather_fit(without=year)
        z = np.nan_to_num(weather_features(y, card, share), neginf=0.0)
        c = weather_factor(factors, z, np.broadcast_to(panel_periods(y), strata.shape))
    chains = both_chains(y, c, card, config, rules)
    periods, scored = panel_periods(y)[y.first:], y.scored
    snow = strata[:, y.first:] == STRATA.index("snow")
    ci, di = _event_rows(y)
    slides = development_landslides()
    watched = np.flatnonzero(np.isin(y.cell_ids, slides["cell_id"].unique()))
    out = {"year": year, "window": window, "factors": factors, "counts": {}, "event_cells": {},
           "watch_changed": int(((chains["today"] >= 1) != (chains["corrected"] >= 1)).sum()),
           "raised": int((chains["corrected"] > chains["today"]).sum()),
           "monsoon_changed": int((chains["today"] != chains["corrected"])[:, periods == 0].sum())}
    events = y.events.assign(date=y.events["date"].dt.strftime("%Y-%m-%d"), region=y.region[ci],
                             period=[PERIODS[k] for k in periods[di]], snow=snow[ci, di], scored=scored[ci, di])
    for name, levels in chains.items():
        out["counts"][name] = {
            p: {r: {"cell_days": int((b := np.ix_(y.region == r, periods == pi)) and scored[b].sum()),
                    "at_or_above": [int(((levels[b] >= k) & scored[b]).sum()) for k in Y.LEVELS],
                    "mostly_snow": [int(((levels[b] >= k) & scored[b] & snow[b]).sum()) for k in Y.LEVELS]}
                for r in REGIONS} for pi, p in enumerate(PERIODS)}
        events[name] = levels[ci, di]
        near = match(levels, y.cell_ids, y.days, y.events, O.TOLERANCES["tolerant"])
        found = pd.DataFrame({"cell_id": near.events["cell_id"], f"{name}_near": near.event_level.astype(int),
                              "date": pd.to_datetime(near.events["date"]).dt.strftime("%Y-%m-%d")})
        events = events.merge(found, on=["cell_id", "date"], how="left", validate="one_to_one")
        out["event_cells"][name] = {
            PERIODS[pi]: [[int(y.cell_ids[c]), int(scored[c][periods == pi].sum()),
                           *(int(((levels[c] >= k) & scored[c])[periods == pi].sum()) for k in Y.LEVELS)] for c in watched]
            for pi in np.unique(periods)}
    out["events"] = events.to_dict("records")
    dump_json(levels_path(window, year, treatment), jsonable(out))
    return f"{window} {year}"


def run(step, path, workers: int, say=print) -> None:
    results_dir().mkdir(parents=True, exist_ok=True)
    todo = [(w, y) for y in burden.DEV_YEARS for w in WINDOWS if not path(w, y).is_file()]
    with ProcessPoolExecutor(workers) as pool:
        for done in pool.map(step, *zip(*todo)) if todo else ():
            say(done)


# ------------------------------------------------------------------------------------------------ the declared checks

def collect(treatment: str) -> dict:
    parts = [json.loads(levels_path(w, y, treatment).read_text(encoding="utf-8")) for y in burden.DEV_YEARS for w in WINDOWS]
    events = pd.DataFrame([e for p in parts for e in p["events"]])
    events["slide_id"] = event_clusters(events[["cell_id", "date"]])
    events["storm_id"] = storm_clusters(events["slide_id"], events["cell_id"], events["date"])
    exposure, usual = {}, {}
    for name in CHAINS:
        exposure[name] = {p: {r: np.sum([x["counts"][name][p][r]["at_or_above"] for x in parts], axis=0) for r in REGIONS}
                          for p in PERIODS}
        rows = [(p, *row) for x in parts for p, cells in x["event_cells"][name].items() for row in cells]
        table = pd.DataFrame(rows, columns=["period", "cell_id", "days", "watch", "warning", "emergency"])
        usual[name] = table.groupby(["period", "cell_id"]).sum()
    return {"parts": parts, "events": events, "exposure": exposure, "usual": usual}


def evaluate(data: dict, name: str, sources: tuple[str, ...]) -> dict:
    events = data["events"]
    events = events[events["source"].isin(sources) & events["scored"]].reset_index(drop=True)
    out = {"landslides": {p: int((events["period"] == p).sum()) for p in PERIODS}, "rate_ratio": {}, "timing": {}}
    for k, level in ((2, "Warning"), (3, "Emergency")):
        events["hit"] = events[name] >= k
        exposure = {p: {r: int(data["exposure"][name][p][r][k - 1]) for r in REGIONS} for p in PERIODS}
        out["rate_ratio"][level] = ratio_draws(events, exposure, "hit")
        outside = events[events["period"] != "monsoon"]
        usual = data["usual"][name].loc[list(zip(outside["period"], outside["cell_id"]))]
        share = (usual[level.lower()] / usual["days"]).to_numpy()
        out["timing"][level] = timing_ratio(outside, share, "hit")
    return out


def kept(data: dict, sources: tuple[str, ...]) -> dict:
    """D3: independent slides outside the monsoon found within 10 km and 1 day at Warning or above."""
    events = data["events"]
    events = events[events["source"].isin(sources) & (events["period"] != "monsoon")]
    best = events.groupby("slide_id")[[f"{n}_near" for n in CHAINS]].max()
    out = {"slides": int(len(best))}
    for k, level in ((1, "Watch"), (2, "Warning"), (3, "Emergency")):
        out[level] = {n: int((best[f"{n}_near"] >= k).sum()) for n in CHAINS}
    return out


def decide(corrected: dict, found: dict, parts: list[dict]) -> dict:
    rr, w = corrected["rate_ratio"], found["Warning"]
    checks = {
        "D1": all(rr[lev][p]["ratio"] >= MIN_RATIO for lev in rr for p in OUT)
        and all(rr[lev]["all"]["ci95"][0] >= MIN_RATIO for lev in rr),
        "D2": all(p["watch_changed"] == p["raised"] == p["monsoon_changed"] == 0 for p in parts),
        "D3": w["corrected"] >= MIN_KEPT * w["today"],
        "D4": corrected["timing"]["Warning"]["ci95"][0] > 1.0}
    return {**checks, "all": all(checks.values())}


def build_report(treatment: str) -> dict:
    data = collect(treatment)
    if treatment == "strata":
        fitted = {"factors_all_years": fit_factors(total_sums()),
                  "factors_without_year": {str(y): fit_factors(total_sums(without=y))["factors"] for y in burden.DEV_YEARS}}
    else:
        fitted = {"factors_all_years": weather_fit(), "factors_without_year": {str(y): weather_fit(y) for y in burden.DEV_YEARS}}
    clean, everything = (CLEAN,), (CLEAN, BIPAD)
    corrected = evaluate(data, "corrected", clean)
    burden_table = {name: {p: {r: {"cell_days": int(sum(x["counts"][name][p][r]["cell_days"] for x in data["parts"])),
                                   "at_or_above": [int(v) for v in data["exposure"][name][p][r]]} for r in REGIONS}
                           for p in PERIODS} for name in CHAINS}
    return {"spec": SPEC, "years": [burden.DEV_YEARS[0], burden.DEV_YEARS[-1]], "bootstrap": BOOT,
            "treatment": treatment, **fitted, "sums": total_sums(), "burden": burden_table,
            "licence_clean": {"today": evaluate(data, "today", clean), "corrected": corrected, "slides_found": kept(data, clean)},
            "with_nepal_register": {"today": evaluate(data, "today", everything),
                                    "corrected": evaluate(data, "corrected", everything),
                                    "slides_found": kept(data, everything)},
            "decision": decide(corrected, kept(data, clean), data["parts"])}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("step", choices=("sums", "sample", "levels", "report"))
    parser.add_argument("--treatment", choices=TREATMENTS, default="strata")
    parser.add_argument("--workers", type=int, default=2)
    args = parser.parse_args(argv)
    if args.step == "sums":
        run(sums_year, sums_path, args.workers)
    elif args.step == "sample":
        run(sample_year, sample_path, args.workers)
    elif args.step == "levels":
        run(partial(levels_year, args.treatment), partial(levels_path, treatment=args.treatment), args.workers)
    else:
        result = jsonable(build_report(args.treatment))
        dump_json(PROJECT_ROOT / "reports" / REPORTS[args.treatment], result)
        print(json.dumps(result["decision"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
