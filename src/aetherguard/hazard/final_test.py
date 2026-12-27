"""The final test of the right-day study on June-December 2018-2025, taken once
(docs/superpowers/specs/2026-12-28-aetherguard-final-test.md).

    python -m aetherguard.hazard.final_test development   # the same scores on 2007-2017, and the chance of passing each mark
    python -m aetherguard.hazard.final_test fit           # the map and the conditional model on all of 2007-2017 (resumable)
    python -m aetherguard.hazard.final_test preflight     # inputs of the held-out slides checked, no score of a slide shown
    python -m aetherguard.hazard.final_test rehearse      # the whole look on made-up slides
    python -m aetherguard.hazard.final_test look          # THE look; refuses a second

The scores of the live v4 come from stored season panels: out of fold for 2007-2017, the frozen model for 2018-2025. Both were
computed on every scored cell and day before this test was written.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd

from ..alerts import levels as lv
from ..alerts.config import load_config_file as load_alert_config
from ..config import PROJECT_ROOT, data_root
from ..features import imerg_build
from ..features import imerg_features as F
from ..features import imerg_intensity as ii
from ..ingest.imerg import ImergStore
from ..live import backtest, burden, oof_v4_full
from ..live import hardening as H
from ..live import post_rules_v4 as P
from ..live import postrules as pr
from ..live import run as live_run
from ..manifest import sha256_file
from ..verify import case_crossover as cc
from ..verify import heldout, ledger
from ..verify import operating_options as oo
from ..verify.assembly import HELDOUT_DIR, storm_clusters
from . import cv
from . import data as hd
from . import model as hm
from . import right_day as rd
from .jsonio import dump_json
from .right_day_alerts import CALENDAR_FILE

SPEC = "docs/superpowers/specs/2026-12-28-aetherguard-final-test.md"
REPORT = Path(PROJECT_ROOT) / "reports" / "phase14_final_test.json"
MONTHS = range(6, 13)
HELD_YEARS = tuple(backtest.SEASON_YEARS)
REGIONS = oo.REGIONS
LEVELS = {"Warning or above": lv.WARNING, "Emergency": lv.EMERGENCY}
N_BOOT, BOOT_SEED, POWER_SEED, FAKE_SEED = 10_000, 20261228, 20261229, 20261230
POWER_DRAWS = 1000
LEVEL = 0.9875                          # 95% shared by the four interval claims (Bonferroni)
MAP_SHARE, SAME_AS_RAIN = 0.8, 0.05
SCORE_TOLERANCE = 1e-6                  # v4 on the built inputs against its stored panel
STORMS_2018, STORMS_LATER = 39, 33      # storm clusters of the licence-clean set (reports/phase8_ground_truth_expansion.md)
FINAL_MODELS = ("calendar_map", "conditional")
HELD_SETS = {"licence_clean": "licence-clean records (decides)", "with_nepal_register": "with Nepal's register, which has no licence (decides nothing)"}
QUESTIONS = {"F1": "The live model's score knows the day: T-AUC above 0.5",
             "F2": "Place and month alone reach at least 80% of the live model's P-AUC gain",
             "F3": "On the day the live model equals one day of rain: T-AUC difference within 0.05",
             "F4": "Warning alerts hit more slides than the same alert days would at a random date of the month",
             "F5": "The running score of the Emergency alerts reaches 20"}
KNOWN = {"F1": "yes, a repeat: 73.3 of 100 as the mean of 86 storm-cluster percentiles", "F2": "no", "F3": "no",
         "F4": "in part: 61 of 87 slides hit at these levels; 74 against 65.3 by date at a larger alert volume",
         "F5": "in part: 40 of 87 slides hit at Emergency"}


def folder() -> Path:
    return data_root() / "processed" / "hazard" / "final_test"


def booster_file(name: str, seed: int) -> Path:
    return folder() / "boosters" / f"{name}_seed{seed}.txt"


# --------------------------------------------------------------------------------------------- slides

def slide_table(cells: np.ndarray, dates, source, regions: pd.Series) -> pd.DataFrame:
    """One row per scored cell and June-December day with a slide: cell_id, date, source, region, event, storm."""
    slides = pd.DataFrame({"cell_id": np.asarray(cells, dtype=np.int64), "date": pd.to_datetime(dates), "source": source})
    slides = slides[slides["cell_id"].isin(regions.index) & slides["date"].dt.month.isin(MONTHS)]
    slides = slides.drop_duplicates(["cell_id", "date"]).sort_values(["date", "cell_id"]).reset_index(drop=True)
    slides["region"] = regions.loc[slides["cell_id"]].to_numpy()
    slides["event"] = np.arange(len(slides))
    slides["storm"] = storm_clusters(slides["event"], slides["cell_id"], slides["date"])
    return slides


def cell_regions() -> pd.Series:
    return rd.scored_cells().set_index("cell_id")["region"]


def development_slides() -> pd.DataFrame:
    events = pd.read_parquet(rd.output_dir() / "events.parquet")
    events = events[events["source"] != "bipad_nepal"]
    return slide_table(events["cell_id"], events["date"], events["source"].to_numpy(), cell_regions())


def held_out_slides() -> dict[str, pd.DataFrame]:
    """The licence-clean records, which decide, and every record with Nepal's register, which has no licence and does not."""
    cfg, root = live_run.load_run_config(), data_root()
    tables = {k: str(root.parent / cfg[k]) for k in ("terrain_table", "region_table")}
    catalog = backtest.load_set("season_2018", cfg={**cfg, **tables}).events
    positives = pd.read_parquet(root / "processed" / "splits" / "positive_cell_days.parquet", columns=["cell_id", "event_date", "split"])
    reported = ledger.load_reported(root / ledger.REPORTED_DIR.relative_to(Path(PROJECT_ROOT) / "data"))
    if reported.empty:
        raise FileNotFoundError("no reported events under the data directory")
    clean = heldout.held_out_events(catalog, reported, positives, backtest.universe_cell_ids())
    everything = heldout.assembly_events(data_root() / "processed" / HELDOUT_DIR)
    out = {}
    for name, table in zip(HELD_SETS, (clean, everything), strict=True):
        table = table[pd.to_datetime(table["date"]).dt.year.isin(HELD_YEARS)]
        out[name] = slide_table(table["cell_id"], table["date"], table["source"].to_numpy(), cell_regions())
    return out


def made_up_slides(n: int = 90) -> pd.DataFrame:
    """Random scored cells on random June-December days of 2018-2025: nothing should be found in them."""
    rng, regions = np.random.default_rng(FAKE_SEED), cell_regions()
    days = pd.DatetimeIndex([d for y in HELD_YEARS for d in pd.date_range(f"{y}-06-01", f"{y}-12-31")])
    return slide_table(rng.choice(regions.index.to_numpy(), n), rng.choice(days, n), "made up", regions)


# --------------------------------------------------------------------------------------------- season panels

def panel_path(year: int) -> Path:
    if year in HELD_YEARS:
        return H.alerts_dir(P.V4_SEASONS) / f"season_{year}_v4.npz"
    return oof_v4_full.panel_path(oof_v4_full.out_dir(), "jun_dec", year)


class Season:
    """June-December of one year on every scored cell: the live model's score, one day of rain and the published levels."""

    def __init__(self, year: int, card: dict, config, rules) -> None:
        panel = oo.load_light(panel_path(year))
        first = next(i for i, d in enumerate(panel.days) if (d.month, d.day) == (MONTHS[0], 1))
        self.days = pd.DatetimeIndex(panel.days[first:])
        if not self.days.equals(pd.date_range(f"{year}-06-01", f"{year}-12-31")):
            raise ValueError(f"{year}: the panel does not hold every day of June to December")
        self.cells = panel.cells["cell_id"].to_numpy(dtype=np.int64)
        self.region = panel.cells["region"].to_numpy(dtype=str)
        with np.load(panel_path(year), allow_pickle=False) as z:
            self.score = {"v4": z["raw"][:, first:], "rain1": z["acc_1"][:, first:]}
        if any(np.isnan(s).any() for s in self.score.values()):
            raise ValueError(f"{year}: a cell-day has no score")
        y = oo.Year.from_panel(year, panel, first)
        thresholds = {(r, s): tuple(card[r].as_array()) for r in REGIONS for s in oo.WINDOW_SEASONS["jun_dec"]}
        self.published = oo.chain_levels(y, thresholds, card, config, rules)[2]


def seasons(years):
    cfg = live_run.load_run_config()
    config = load_alert_config(data_root().parent / cfg["alert_config"])
    rules, card = pr.load_rules(data_root().parent / cfg["post_rules"]), oo.card_thresholds()
    for year in years:
        yield year, Season(year, card, config, rules)


# --------------------------------------------------------------------------------------------- scores of the slides

def month_rows(slides: pd.DataFrame) -> pd.DataFrame:
    return rd.month_days(slides.assign(terrain_cell_id=slides["cell_id"]))


def score_slides(slide_sets: dict[str, pd.DataFrame], years, map_scores: dict, say=print) -> dict[str, dict]:
    """Per set and slide: the share of the month's other days (`t`), of the region's other cells on the day (`s`) and of all
    cell-days (`p`) scored below it, whether it was under alert and how often the place was that month, and the place's alert days.
    `map_scores[year]`: the map's score as (cell, month) in the order of the panel."""
    models = ("v4", "rain1", "calendar_map")
    out = {name: {"slides": s, "rows": month_rows(s), "t": {}, "s": {m: np.full(len(s), np.nan) for m in models}, "alert_days": {}}
           for name, s in slide_sets.items()}
    own = {n: {m: np.full(len(o["slides"]), np.nan) for m in models} for n, o in out.items()}
    row_scores = {n: {m: np.full(len(o["rows"]), np.nan) for m in ("v4", "rain1")} for n, o in out.items()}
    hits = {n: {k: np.full((2, len(o["slides"])), np.nan) for k in LEVELS} for n, o in out.items()}
    for year, season in seasons(years):
        index = pd.Index(season.cells)
        for name, o in out.items():
            rows, slides = o["rows"], o["slides"]
            here = np.flatnonzero(rows["date"].dt.year == year)
            r, d = index.get_indexer(rows["cell_id"].iloc[here]), season.days.get_indexer(rows["date"].iloc[here])
            for m in ("v4", "rain1"):
                row_scores[name][m][here] = season.score[m][r, d]
            for e in slides[slides["date"].dt.year == year].itertuples():
                row, day = index.get_loc(e.cell_id), season.days.get_loc(e.date)
                hit_today = slides.loc[slides["date"] == e.date, "cell_id"]
                others = (season.region == e.region) & ~np.isin(season.cells, hit_today)
                month = season.days.month == e.date.month
                today = {"v4": season.score["v4"][:, day], "rain1": season.score["rain1"][:, day],
                         "calendar_map": map_scores[year][:, e.date.month - 1]}
                for m, values in today.items():
                    own[name][m][e.event] = values[row]
                    o["s"][m][e.event] = (values[others] < values[row]).mean() + (values[others] == values[row]).mean() / 2
                for level, at_least in LEVELS.items():
                    alert = season.published[row] >= at_least
                    hits[name][level][:, e.event] = alert[day], alert[month].mean()
                o["alert_days"][e.cell_id, year] = season.published[row].copy()
        say(f"{year}: scored")
    for name, o in out.items():
        for m, values in row_scores[name].items():
            o["t"][m] = cc.rank_shares(values, o["rows"]["label"], o["rows"]["event"])[1]
        o["hits"], o["row_scores"] = hits[name], row_scores[name]
    _shares_of_all(out, own, years, map_scores)
    return out


def _shares_of_all(out: dict, own: dict, years, map_scores: dict) -> None:
    """Adds `p`: per slide the share of all scored cell-days of the period below it, ties half."""
    below = {n: {m: np.zeros(len(v)) for m, v in s.items()} for n, s in own.items()}
    total = 0
    for year in years:
        days = pd.date_range(f"{year}-06-01", f"{year}-12-31")
        with np.load(panel_path(year), allow_pickle=False) as z:
            fields = {m: np.sort(z[f][:, -len(days):], axis=None) for m, f in (("v4", "raw"), ("rain1", "acc_1"))}
        length = np.bincount(days.month, minlength=13)
        total += len(fields["v4"])
        for n, scores in own.items():
            for m, ranked in fields.items():
                below[n][m] += (np.searchsorted(ranked, scores[m], "left") + np.searchsorted(ranked, scores[m], "right")) / 2
            for month in MONTHS:
                ranked, values = np.sort(map_scores[year][:, month - 1]), scores["calendar_map"]
                below[n]["calendar_map"] += length[month] * (np.searchsorted(ranked, values, "left") + np.searchsorted(ranked, values, "right")) / 2
    for n, o in out.items():
        o["p"] = {m: v / total for m, v in below[n].items()}


# --------------------------------------------------------------------------------------------- the map and the conditional model

def map_columns(columns: list[str]) -> list[str]:
    return [*(c for c in columns if not c.startswith(("irain_", "iint_"))), "month"]


def static_months(columns: list[str], cells: np.ndarray) -> np.ndarray:
    """The map's inputs for every (cell, month of the year)."""
    from ..features import static_w5 as sw
    frame = pd.DataFrame({"cell_id": np.repeat(cells, 12), "month": np.tile(np.arange(1, 13), len(cells))})
    static = rd.terrain_inputs().reindex(frame["cell_id"].to_numpy()).set_axis(frame.index)
    return hm.feature_matrix(sw.join_static(pd.concat([frame, static], axis=1), sw.static_table()), map_columns(columns))


def map_by_year(years, columns: list[str], folds: list[list[int]]) -> dict[int, np.ndarray]:
    """{year: the map's score per (cell, month)}: out of fold in the development years, the final model after them."""
    with np.load(panel_path(years[0]), allow_pickle=False) as z:
        cells = z["cell_id"]
    x, done = static_months(columns, cells), {}
    for year in years:
        fold = next((k for k, block in enumerate(folds) if year in block), None)
        if fold not in done:
            files = [booster_file("calendar_map", s) if fold is None else rd.booster_path("calendar_map", s, fold) for s in range(rd.SEEDS)]
            done[fold] = np.mean([lgb.Booster(model_file=f).predict(x, raw_score=True) for f in files], axis=0).reshape(len(cells), 12)
    return {y: done[next((k for k, block in enumerate(folds) if y in block), None)] for y in years}


def fit_final(say=print) -> None:
    """The map and the conditional model on every development slide, each seed with the median tree count of its seven folds."""
    study, dev, columns, constraints, _ = rd.load_study()
    settings, hp = study["base"]["training"], rd.v4_int.frozen_selection(study)["hp"]
    events = pd.read_parquet(rd.output_dir() / "events.parquet")
    events = events[events["source"] != "bipad_nepal"]
    month = pd.read_parquet(rd.output_dir() / "month.parquet")
    month = month[month["event"].isin(events["event"])].reset_index(drop=True).assign(sample_weight=1.0)
    design = rd.training_design(dev, month, events, columns)
    cv.make_layout(design, study["base"]["cv"]["folds"])
    of_map = map_columns(columns)
    of_map_constraints = [constraints[columns.index(c)] if c in columns else 0 for c in of_map]
    (folder() / "boosters").mkdir(parents=True, exist_ok=True)
    for seed in range(rd.SEEDS):
        trees = np.load(rd.output_dir() / f"scores_seed{seed}.npz")
        model_seed = study["base"]["seed"] + rd.SEED_STEP * seed + 100
        for name, cols, cons in (("calendar_map", of_map, of_map_constraints), ("conditional", columns, constraints)):
            path = booster_file(name, seed)
            if path.is_file():
                continue
            conditional = name == "conditional"
            rows = month if conditional else hd.training_frame(design.samples, design.universe, rd.FULL_MIX, settings["universe_negatives"], model_seed)
            rounds = int(np.median(trees[f"trees__{name}"]))
            part = path.with_suffix(".part")
            rd.boost(rows, None, cols, cons, hp, model_seed, settings, conditional, rounds).save_model(part)
            part.replace(path)
            say(f"{path.name}: {rounds} trees on {len(rows):,} rows")


# --------------------------------------------------------------------------------------------- the running score

def storm_bets(o: dict, level: int, laws: dict[str, np.ndarray] | None) -> pd.DataFrame:
    """The day-by-day e-value (right-day spec, section 14) of every storm: region, year, month, value. `laws`: the storm days of
    the year of each region the calendar law is drawn from; if not given, those of the set's other years."""
    slides, rows = o["slides"], []
    first = slides["date"] == slides.groupby("storm")["date"].transform("min")
    for (region, storm), g in slides[first].groupby(["region", "storm"]):
        day = g["date"].iloc[0]
        season = pd.date_range(f"{day.year}-06-01", f"{day.year}-12-31")
        share = np.mean([o["alert_days"][c, day.year] >= level for c in g["cell_id"]], axis=0)
        month = np.flatnonzero(season.month == day.month)
        if laws is None:
            others = slides[first & (slides["region"] == region) & (slides["date"].dt.year != day.year)].drop_duplicates("storm")
            past = others["date"].dt.day_of_year.to_numpy()
        else:
            past = laws[region]
        law = cc.calendar_law(season[month].day_of_year.to_numpy(), past)
        rows.append({"region": region, "storm": storm, "year": day.year, "month": day.month,
                     "value": cc.day_by_day_e_value(share[month], cc.recent_rate(share)[month], day.day - 1, cc.BET, law)})
    return pd.DataFrame(rows)


def evidence(bets: pd.DataFrame) -> pd.Series:
    """The running product over the months of the mean bet of each month's storms, both regions together."""
    return bets.groupby(["year", "month"])["value"].mean().cumprod()


def calendar_storms() -> dict[str, np.ndarray]:
    return {r: np.array(d) for r, d in json.loads(CALENDAR_FILE.read_text(encoding="utf-8"))["storm_days_of_year"].items()}


# --------------------------------------------------------------------------------------------- claims

def gain_share(o: dict, draws: np.ndarray, model: str, level: float) -> dict:
    """The share of the live model's gain in P-AUC over 0.5 that `model` alone reaches."""
    def share(d):
        w = d / d.sum(axis=1, keepdims=True)
        return (w @ o["p"][model] - 0.5) / (w @ o["p"]["v4"] - 0.5)
    n, tail = len(o["p"]["v4"]), (1 - level) / 2
    low, high = np.quantile(share(draws), [tail, 1 - tail])
    return {"mean": float(share(np.ones((1, n)))[0]), "low": float(low), "high": float(high), "n": n}


def verdict(low: float, high: float, floor: float, ceiling: float = np.inf) -> str:
    """Where the interval lies against the range the claim allows."""
    if low > floor and high < ceiling:
        return "supported"
    return "contradicted" if high < floor or low > ceiling else "not supported"


def claims(o: dict, draws: np.ndarray, bets: pd.DataFrame) -> dict:
    """The five claims of the spec with their verdicts, from one set of slides."""
    day = cc.mean_interval(o["t"]["v4"], draws, LEVEL)
    of_map, overall = gain_share(o, draws, "calendar_map", LEVEL), cc.mean_interval(o["p"]["v4"], draws, LEVEL)
    rain = cc.mean_interval(o["t"]["v4"] - o["t"]["rain1"], draws, LEVEL)
    hit, chance = o["hits"]["Warning or above"]
    excess = cc.mean_interval(hit - chance, draws, LEVEL)
    path = evidence(bets)
    knows_the_day = verdict(day["low"], day["high"], 0.5)
    return {"F1": {**day, "verdict": knows_the_day},
            "F2": {**of_map, "verdict": verdict(of_map["low"], of_map["high"], MAP_SHARE) if overall["low"] > 0.5 else "not supported"},
            "F3": {**rain, "verdict": verdict(rain["low"], rain["high"], -SAME_AS_RAIN, SAME_AS_RAIN) if knows_the_day == "supported" else "not supported"},
            "F4": {**excess, "hits": int(hit.sum()), "by_chance_date": float(chance.sum()), "verdict": verdict(excess["low"], excess["high"], 0.0)},
            "F5": {"final": float(path.iloc[-1]), "highest": float(path.max()), "months": len(path), "storms": len(bets),
                   "verdict": "supported" if path.max() >= cc.EVIDENCE_LIMIT else "not supported"}}


def described(o: dict, draws: np.ndarray, laws) -> dict:
    """Everything shown beside the claims at 95%, deciding nothing."""
    out = {"slides": len(o["slides"]), "storms": int(o["slides"]["storm"].nunique()), "models": {}}
    for m in o["t"]:
        out["models"].setdefault(m, {})["t_auc"] = cc.mean_interval(o["t"][m], draws)
    for m in o["p"]:
        entry = out["models"].setdefault(m, {})
        entry["s_auc"], entry["p_auc"] = cc.mean_interval(o["s"][m], draws), cc.mean_interval(o["p"][m], draws)
    out["gain_share"] = {m: gain_share(o, draws, m, 0.95) for m in ("calendar_map", "rain1")}
    if "conditional" in o["t"]:
        for other in ("v4", "rain1"):
            out[f"conditional_minus_{other}"] = cc.mean_interval(o["t"]["conditional"] - o["t"][other], draws)
    out["alerts"], out["running_score"] = {}, {}
    for name, level in LEVELS.items():
        hit, chance = o["hits"][name]
        out["alerts"][name] = {"hits": int(hit.sum()), "by_chance_date": float(chance.sum()), "excess": cc.mean_interval(hit - chance, draws)}
        bets = storm_bets(o, level, laws)
        parts = {"both regions": bets} | {r: bets[bets["region"] == r] for r in REGIONS}
        out["running_score"][name] = {part: {"storms": len(b), "months": len(evidence(b)), "final": float(evidence(b).iloc[-1]),
                                             "highest": float(evidence(b).max())} for part, b in parts.items() if len(b)}
    for part, keep in {**{r: o["slides"]["region"] == r for r in REGIONS}, "2018": o["slides"]["date"].dt.year == 2018,
                       "2019 and later": o["slides"]["date"].dt.year > 2018}.items():
        if keep.sum() > 1:
            out.setdefault("subsets", {})[part] = {
                m: cc.mean_interval(np.where(keep, o["t"][m], np.nan), draws[draws[:, keep].sum(axis=1) > 0]) for m in o["t"]}
    return out


def chance_of_passing(o: dict, bets: pd.DataFrame) -> dict:
    """How often each claim passes when the study has as few storms as the held-out set: storms drawn from the development years,
    one crowded year and seven thin ones."""
    rng, storms = np.random.default_rng(POWER_SEED), o["slides"].drop_duplicates("storm")
    by_year = {y: g["storm"].to_numpy() for y, g in storms.assign(year=storms["date"].dt.year).groupby("year")}
    passed, crowded = [], [y for y, s in by_year.items() if len(s) >= STORMS_2018]
    for _ in range(POWER_DRAWS):
        full = rng.choice(crowded)
        thin = rng.choice([y for y in by_year if y != full], 7, replace=False)
        pool = np.concatenate([by_year[y] for y in thin])
        chosen = np.r_[rng.choice(by_year[full], STORMS_2018, replace=False), rng.choice(pool, STORMS_LATER, replace=False)]
        keep = o["slides"]["storm"].isin(chosen).to_numpy()
        part = {"slides": o["slides"][keep], "t": {m: v[keep] for m, v in o["t"].items()}, "p": {m: v[keep] for m, v in o["p"].items()},
                "hits": {k: v[:, keep] for k, v in o["hits"].items()}}
        draws = cc.cluster_draws(part["slides"]["storm"].to_numpy(), 1000, int(rng.integers(2**31)))
        passed.append({k: c["verdict"] == "supported" for k, c in claims(part, draws, bets[bets["storm"].isin(chosen)]).items()})
    return pd.DataFrame(passed).mean().to_dict()


def study_folds() -> tuple[list[str], list[list[int]]]:
    study, _, columns, _, _ = rd.load_study()
    return columns, study["base"]["cv"]["folds"]


def development(say=print) -> dict:
    columns, folds = study_folds()
    slides, years = development_slides(), list(burden.DEV_YEARS)
    o = score_slides({"development": slides}, years, map_by_year(years, columns, folds), say)["development"]
    draws = cc.cluster_draws(slides["storm"].to_numpy(), N_BOOT, BOOT_SEED)
    result = {"claims": claims(o, draws, storm_bets(o, lv.EMERGENCY, None)), "described": described(o, draws, None), "chance_of_passing": {}}
    for name, level in LEVELS.items():
        result["chance_of_passing"][f"F5 on {name}"] = (power := chance_of_passing(o, storm_bets(o, level, None)))["F5"]
    result["chance_of_passing"] |= {k: v for k, v in power.items() if k != "F5"}
    folder().mkdir(parents=True, exist_ok=True)
    dump_json(folder() / "development.json", result)
    return result


# --------------------------------------------------------------------------------------------- the look

def inputs_file(name: str) -> Path:
    return folder() / f"inputs_{name}.parquet"


def build_inputs(name: str, slides: pd.DataFrame, columns: list[str], lag: int) -> float:
    """Writes the 41 inputs of every day of the slides' months; returns the largest difference between v4 on them and its panel."""
    rows = month_rows(slides)
    inputs = imerg_build.default_inputs()
    store = ImergStore(inputs.index_path.parent, run="late")
    clim = backtest.default_clim(store, F.cell_pixels(rd.scored_cells()["cell_id"].to_numpy()), rd.output_dir() / "imerg_climatology.npz")
    table = rd.add_inputs(rows, store, clim, ii.DayLoader(ii.default_root()), lag, rd.terrain_inputs())
    table.to_parquet(inputs_file(name), index=False)
    model = live_run.load_live_model(P.v4_cfg(live_run.load_run_config()))
    mine = model.raw_score(table)
    gaps = []
    for year, g in table.groupby(table["date"].dt.year):
        with np.load(panel_path(year), allow_pickle=False) as z:
            days = pd.DatetimeIndex(z["days"])
            stored = z["raw"][pd.Index(z["cell_id"]).get_indexer(g["cell_id"]), days.get_indexer(g["date"])]
        gaps.append(np.abs(stored - mine[g.index]).max())
    return float(np.max(gaps))


def frozen_files() -> dict[str, str]:
    """The data the look depends on, by checksum; the code, the configuration and the spec are held by the commit."""
    cfg = live_run.load_run_config()
    files = [*(data_root().parent / cfg[k] for k in ("alert_config", "post_rules", "terrain_table", "region_table")),
             *(panel_path(y) for y in HELD_YEARS), *(booster_file(m, s) for m in FINAL_MODELS for s in range(rd.SEEDS)),
             *(inputs_file(n) for n in HELD_SETS), folder() / "development.json"]
    return {f.name: sha256_file(f) for f in files}


def preflight(say=print) -> dict:
    columns, _ = study_folds()
    lag, out = rd.v4_int.declared_lag(), {"commit": committed(), "at": f"{datetime.now(UTC):%Y-%m-%dT%H:%M:%SZ}", "sets": {}}
    for name, slides in held_out_slides().items():
        gap = build_inputs(name, slides, columns, lag)
        out["sets"][name] = {"slides": len(slides), "storms": int(slides["storm"].nunique()), "score_difference": gap}
        say(f"{name}: {out['sets'][name]}")
        if not gap <= SCORE_TOLERANCE:
            raise ValueError(f"{name}: v4 on the built inputs differs from its panel by {gap}")
    out["files"] = frozen_files()
    dump_json(folder() / "preflight.json", out)
    return out


def evaluate(slide_sets: dict[str, pd.DataFrame], say=print) -> dict:
    columns, folds = study_folds()
    scored = score_slides(slide_sets, HELD_YEARS, map_by_year(HELD_YEARS, columns, folds), say)
    laws, result = calendar_storms(), {}
    for name, o in scored.items():
        table = pd.read_parquet(inputs_file(name))
        if not table[["event", "cell_id", "date"]].equals(o["rows"][["event", "cell_id", "date"]]):
            raise ValueError(f"{name}: the stored inputs belong to other slides")
        x = hm.feature_matrix(table, columns)
        values = np.mean([lgb.Booster(model_file=booster_file("conditional", s)).predict(x, raw_score=True) for s in range(rd.SEEDS)], axis=0)
        o["t"]["conditional"] = cc.rank_shares(values, o["rows"]["label"], o["rows"]["event"])[1]
        draws = cc.cluster_draws(o["slides"]["storm"].to_numpy(), N_BOOT, BOOT_SEED)
        result[name] = {"claims": claims(o, draws, storm_bets(o, lv.EMERGENCY, laws)), "described": described(o, draws, laws)}
    return result


def committed() -> str:
    """The commit the look runs from; refuses uncommitted changes to the spec or the code."""
    def git(*args):
        return subprocess.run(["git", "-C", str(PROJECT_ROOT), *args], check=True, capture_output=True, text=True).stdout.strip()
    if git("status", "--porcelain", "--untracked-files=no", "--", SPEC, "src", "configs"):
        raise RuntimeError("commit the spec and the code before the look")
    git("ls-files", "--error-unmatch", SPEC)
    return git("rev-parse", "HEAD")


def look(say=print) -> dict:
    commit, checked = committed(), json.loads((folder() / "preflight.json").read_text(encoding="utf-8"))
    if checked["commit"] != commit or checked["files"] != frozen_files():
        raise RuntimeError("the commit or a file changed since the preflight")
    if REPORT.exists():
        raise FileExistsError(f"{REPORT.name} exists: the look has been taken")
    with open(folder() / "look_started.json", "x", encoding="utf-8") as f:          # one look, even if it fails half way
        json.dump({"commit": commit, "at": f"{datetime.now(UTC):%Y-%m-%dT%H:%M:%SZ}"}, f)
    result = {"taken": f"{datetime.now(UTC):%Y-%m-%dT%H:%M:%SZ}", "commit": commit, "spec": SPEC, "files": checked["files"],
              "sets": evaluate(held_out_slides(), say), "development": json.loads((folder() / "development.json").read_text(encoding="utf-8"))}
    dump_json(REPORT, result)
    REPORT.with_suffix(".md").write_text(markdown(result), encoding="utf-8", newline="\n")
    return result


def rehearse(say=print) -> dict:
    """The look and its report on made-up slides, written beside the other outputs of the test."""
    slides, (columns, _) = made_up_slides(), study_folds()
    say(f"largest difference between v4 on the built inputs and its panel: {build_inputs('made_up', slides, columns, rd.v4_int.declared_lag())}")
    found = evaluate({"made_up": slides}, say)["made_up"]
    report = {"taken": "as a REHEARSAL ON MADE-UP SLIDES", "commit": "none", "spec": SPEC, "sets": dict.fromkeys(HELD_SETS, found),
              "development": json.loads((folder() / "development.json").read_text(encoding="utf-8"))}
    (folder() / "rehearsal.md").write_text(markdown(report), encoding="utf-8", newline="\n")
    return found


# --------------------------------------------------------------------------------------------- report

def _interval(e: dict, form: str = ".3f") -> str:
    return f"{e['mean']:{form}} [{e['low']:{form}}, {e['high']:{form}}]"


def _claim(name: str, c: dict) -> str:
    if name == "F5":
        return f"highest {c['highest']:.3g}, end {c['final']:.3g} ({c['storms']} storms, {c['months']} months)"
    if name == "F4":
        return f"{_interval(c, '+.3f')}; {c['hits']} of {c['n']} hit, {c['by_chance_date']:.1f} at a random date"
    return _interval(c, "+.3f" if name == "F3" else ".3f")


def markdown(r: dict) -> str:
    dev = r["development"]
    lines = ["# The final test: June-December 2018-2025", "",
             f"Taken once, {r['taken']}, from commit `{r['commit'][:7]}`. The claims, pass marks and earlier uses of these slides were written first: `{r['spec']}`.", "",
             ("The slides are not new: earlier model decisions and an earlier manuscript used them (section 2 of the spec), and the table says what "
              "was known. A slide is a cell and day with a reported slide."), "",
             "## Claims", "",
             "F1 to F4 have 98.75% intervals (95% for the four together) over storm clusters. The licence-clean records decide.", "",
             "| claim | " + " | ".join(HELD_SETS.values()) + " | 2007-2017, out of fold | chance of support, declared | known before |", "|---" * 6 + "|"]
    for name, question in QUESTIONS.items():
        cells = [f"{_claim(name, r['sets'][s]['claims'][name])}: **{r['sets'][s]['claims'][name]['verdict']}**" for s in HELD_SETS]
        power = dev["chance_of_passing"]["F5 on Emergency" if name == "F5" else name]
        lines.append(f"| {name}. {question} | " + " | ".join(cells) + f" | {_claim(name, dev['claims'][name])} | {power:.1%} | {KNOWN[name]} |")
    for title, d in [*((HELD_SETS[s], r["sets"][s]["described"]) for s in HELD_SETS), ("2007-2017, out of fold", dev["described"])]:
        lines += ["", f"## Described: {title}", "", f"{d['slides']} slides in {d['storms']} storm clusters. 95% intervals; no test.", "",
                  "| score | T-AUC | S-AUC | P-AUC |", "|---|---|---|---|"]
        lines += [f"| {m} | " + " | ".join(_interval(e[k]) if k in e else "" for k in ("t_auc", "s_auc", "p_auc")) + " |" for m, e in d["models"].items()]
        lines += ["", "Share of v4's P-AUC gain over 0.5 reached alone (the shares overlap and do not add up): "
                  + ", ".join(f"`{m}` {_interval(e)}" for m, e in d["gain_share"].items()) + "."]
        for other in ("v4", "rain1"):
            if f"conditional_minus_{other}" in d:
                lines += ["", f"T-AUC of `conditional` minus `{other}`: {_interval(d[f'conditional_minus_{other}'], '+.3f')}."]
        lines += ["", "| alert | slides hit | at a random date | excess share |", "|---|---|---|---|"]
        lines += [f"| {n} | {a['hits']} | {a['by_chance_date']:.1f} | {_interval(a['excess'], '+.3f')} |" for n, a in d["alerts"].items()]
        lines += ["", "| running score | part | storms | months | highest | end |", "|---|---|---|---|---|---|"]
        lines += [f"| {n} | {part} | {e['storms']} | {e['months']} | {e['highest']:.3g} | {e['final']:.3g} |" for n, parts in d["running_score"].items() for part, e in parts.items()]
        lines += ["", "| part of the slides | n | " + " | ".join(f"T-AUC {m}" for m in d["models"] if "t_auc" in d["models"][m]) + " |",
                  "|---|---|" + "---|" * sum("t_auc" in e for e in d["models"].values())]
        lines += [f"| {part} | {next(iter(e.values()))['n']} | " + " | ".join(_interval(v) for v in e.values()) + " |" for part, e in d.get("subsets", {}).items()]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("development", "fit", "preflight", "rehearse", "look"))
    command = parser.parse_args(argv).command
    if command == "development":
        print(json.dumps(development(), indent=1, default=float))
    elif command == "fit":
        fit_final()
    elif command == "preflight":
        preflight()
    elif command == "rehearse":
        print(json.dumps(rehearse()["claims"], indent=1, default=float))
    else:
        print(json.dumps({k: v["claims"] for k, v in look()["sets"].items()}, indent=1, default=float))
    return 0


if __name__ == "__main__":
    sys.exit(main())
