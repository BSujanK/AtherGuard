"""Rain trigger on liquid precipitation (stage 2 of docs/superpowers/specs/2026-12-12-aetherguard-year-round-trust.md).

    python -m aetherguard.verify.liquid_trigger check        # liquid_acc with the probability forced to 100 against a panel
    python -m aetherguard.verify.liquid_trigger thresholds   # the rain minimum on total and on liquid 7-day rain, and per left-out year
    python -m aetherguard.verify.liquid_trigger panels       # per development year and window: today's chain and the treatment
    python -m aetherguard.verify.liquid_trigger summarise    # the declared criteria, PASS or FAIL each, the live day replayed
    python -m aetherguard.verify.liquid_trigger report       # reports/phase9_liquid_rain_trigger.{json,md}
    python -m aetherguard.verify.liquid_trigger heldout      # THE look (the lead's, once; refuses a second)

The rain trigger of the post-model rules lets a level stand only when the cell's 7-day IMERG rain reaches a minimum
(`post_rules_v3.json`, 11.5 mm, the 5th percentile of the development positives' `irain_acc_7`). IMERG's daily
`probabilityLiquidPrecipitation` says how much of a day's precipitation fell as rain; the store of it is
`ingest.imerg_phase`. The treatment tested here replaces the 7-day rain by the 7-day liquid rain, with its minimum
re-derived by the same rule on the same positives. Nothing else in the chain changes.

Liquid 7-day rain. `features.imerg_features` defines `irain_acc_7`: the IMD-day series is
x_imd[d] = 0.875 * x_utc[d-1] + 0.125 * x_utc[d] on the IMERG Late UTC-day series, the feature is the sum of the 7 IMD days
D-6..D (UTC days D-7..D) and is NaN when any of them is missing. `liquid_acc` is the same sum on the series
x_utc * pliquid / 100 of each UTC day. A UTC day whose probability is missing counts as fully liquid, so a gap never
lowers the rain total below today's.

Today's chain is the published one: the model's thresholds, `uncertain_high` off in the seasons of the adopted
`levels_year_round.json` (October-December), the rain cap and hold release of the live post rules, the hysteresis of the
live alert configuration. The treatment is that chain with the 7-day rain of the panel replaced by the liquid 7-day rain
and the rain rule's minimum by the liquid one, so the capped levels, the hold release and the hysteresis all read it.
The panels are not edited: a copy carries the liquid field.

Declared criteria (spec section 4, stage 2), evaluated leave one year out (the minimum re-derived without the year,
applied to it); the full-data minimum is printed beside:
* June-September: no development slide lost at any level and tolerance against today's chain;
* October-December: at most 1 slide lost; January-May: at most 2;
* Warning+ published cell-days fall in October-May in both regions.
The held-out look (`heldout`, June-December 2018-2025 on `alerts/v4_seasons`) decides by one condition: no W1 slide lost
at any level and tolerance. The BIPAD records are printed beside and do not decide.
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import sys
import time
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
from numpy.lib.stride_tricks import sliding_window_view

from ..alerts import levels as lv
from ..config import PROJECT_ROOT, data_root
from ..features.imerg_features import cell_pixels, imd_day_series
from ..hazard import data as hd
from ..hazard import model as hm
from ..hazard.jsonio import dump_json, jsonable
from ..hazard.train import extra_groups_used
from ..ingest import imerg as imerg_mod
from ..ingest.imerg_phase import PhaseStore
from ..live import backtest as bt
from ..live import burden
from ..live import hardening as H
from ..live import hardening_dev as D
from ..live import postrules as pr
from ..live import run as live_run
from . import operating_options as O
from . import year_round as YR
from .matching import match

RESULTS = "liquid_trigger"                              # under data/processed/alerts/
REPORT_STEM = "phase9_liquid_rain_trigger"
SPEC = "docs/superpowers/specs/2026-12-12-aetherguard-year-round-trust.md"
WINDOWS = YR.WINDOWS
SEASONS = YR.SEASONS
LEVELS = YR.LEVELS
LEVEL_NAMES = YR.LEVEL_NAMES
REGIONS = YR.REGIONS
RAIN_WINDOW = 7
PERCENTILE = 5.0                                        # the rain rule's percentile (hardening_dev, rain_rule)
LOSS_ALLOWED = {"monsoon": 0, "post_monsoon": 1, "rest": 2}     # declared slide losses per season (spec, stage 2)
OUT_OF_SEASON = ("post_monsoon", "rest")
VARIANTS = ("today", "full", "loyo")                    # today's chain; the treatment with the all-year / left-out-year minimum
CHECK_PAIRS = 2000
CHECK_TOLERANCE_MM = 1e-3
HELDOUT_LOOK = "Jun-Dec 2018-2025 (alerts/v4_seasons)"
LIVE_REPLAY_DAY = "2026-12-12"


def results_dir() -> Path:
    return data_root() / "processed" / "alerts" / RESULTS


def thresholds_path() -> Path:
    return results_dir() / "thresholds.json"


def year_path(window: str, year: int) -> Path:
    return results_dir() / f"year_{window}_{year}.json"


def summary_path() -> Path:
    return results_dir() / "summary.json"


def heldout_path() -> Path:
    return results_dir() / "heldout.json"


def started_path() -> Path:
    return results_dir() / "heldout.started"


# ------------------------------------------------------------------------------------------- liquid 7-day rain

class FullyLiquid:
    """A probability source that says 100 percent everywhere: the liquid rain it gives is the total rain."""

    def gather(self, rows, cols, first_day, length: int) -> np.ndarray:
        return np.full((len(np.asarray(rows).ravel()), length), 100.0, dtype=np.float32)


def default_stores(run: str = "late"):
    """(precipitation store, liquid-probability store) of `run` in data/processed/rain."""
    processed = data_root() / "processed" / "rain"
    return imerg_mod.ImergStore(processed, run), PhaseStore(processed, run)


def _windows(cell_ids, first: date, last: date, n: int, rain, phase) -> tuple[np.ndarray, np.ndarray]:
    """(liquid rain over n IMD days, phase gap) for each cell and each day first..last: float32 and bool (cells, days).

    The IMD-day window of day D is D-n+1..D, which needs UTC days D-n..D. `gap` marks the windows in which some UTC day
    had rain but no probability (counted as fully liquid). Cells outside the IMERG domain raise ValueError.
    """
    flat = cell_pixels(cell_ids)
    if (flat < 0).any():
        raise ValueError("a cell lies outside the IMERG domain grid")
    pixels, inverse = np.unique(flat, return_inverse=True)
    rows, cols = np.divmod(pixels, imerg_mod.COLS)
    length = (last - first).days + 1 + n
    start = first - timedelta(days=n)
    total = np.asarray(rain.gather(rows, cols, start, length), dtype=np.float64)
    share = np.asarray(phase.gather(rows, cols, start, length), dtype=np.float64)
    gap = np.isfinite(total) & np.isnan(share)
    liquid = total * (np.where(np.isnan(share), 100.0, share) / 100.0)
    window = sliding_window_view(imd_day_series(liquid), n, axis=1).sum(axis=-1)
    gap_window = sliding_window_view(gap, n + 1, axis=1).any(axis=-1)
    return window.astype(np.float32)[inverse], gap_window[inverse]


def liquid_acc(cell_ids, days, n: int = RAIN_WINDOW, *, rain=None, phase=None) -> np.ndarray:
    """Liquid n-day rain (mm) of each (cell_ids[i], days[i]) pair: float32, NaN where `irain_acc_n` is NaN.

    The definition of `irain_acc_n` with each UTC day's precipitation multiplied by its probability of liquid / 100;
    with a probability of 100 everywhere it equals the feature. `rain` and `phase` are stores with
    `gather(rows, cols, first_day, length)`; the defaults are the IMERG Late store and its liquid-probability store.
    """
    cells = np.asarray(cell_ids, dtype=np.int64)
    when = [pd.Timestamp(d).date() for d in days]
    if len(when) != len(cells):
        raise ValueError("cell_ids and days must have the same length")
    if rain is None or phase is None:
        default_rain, default_phase = default_stores()
        rain = default_rain if rain is None else rain
        phase = default_phase if phase is None else phase
    first, last = min(when), max(when)
    unique, inverse = np.unique(cells, return_inverse=True)
    acc, _ = _windows(unique, first, last, n, rain, phase)
    return acc[inverse, [(d - first).days for d in when]]


def liquid_panel(cell_ids, days: list[date], n: int = RAIN_WINDOW, *, rain=None, phase=None
                 ) -> tuple[np.ndarray, np.ndarray]:
    """`liquid_acc` of every cell on every one of the consecutive `days`: (float32, bool phase gap), both (cells, days)."""
    if any(b - a != timedelta(days=1) for a, b in zip(days, days[1:])):
        raise ValueError("the days of a panel must be consecutive")
    if rain is None or phase is None:
        default_rain, default_phase = default_stores()
        rain = default_rain if rain is None else rain
        phase = default_phase if phase is None else phase
    return _windows(np.asarray(cell_ids, dtype=np.int64), days[0], days[-1], n, rain, phase)


# --------------------------------------------------------------------------------------------- thresholds

def rain_minimum(acc: np.ndarray, percentile: float = PERCENTILE) -> float:
    """The rain rule's minimum: the percentile of the finite values (`hardening_dev.positive_quantiles`)."""
    values = np.asarray(acc, dtype=np.float64)
    return float(np.percentile(values[np.isfinite(values)], percentile))


def positives(rain=None, phase=None) -> pd.DataFrame:
    """The in-domain development positives the rain rule was derived on (train + validation samples of
    `hardening_dev.positive_quantiles`): cell_id, date, year, the stored `irain_acc_7`, the same recomputed from the store
    (`total`) and the liquid 7-day rain."""
    cfg = hm.hazard_config(D.PROJECT_HAZARD_CONFIG)
    samples = hd.load_development(None, cfg["extra_groups"], extra_groups_used(cfg), cfg["meta_columns"]).samples
    rows = samples[(samples["kind"] == "positive") & samples["in_domain"].astype(bool)]
    table = pd.DataFrame({"cell_id": rows["cell_id"].to_numpy(dtype=np.int64), "date": pd.to_datetime(rows["date"]).to_numpy(),
                          "stored": rows["irain_acc_7"].to_numpy(dtype=np.float64)})
    table["year"] = pd.DatetimeIndex(table["date"]).year
    if rain is None or phase is None:
        default_rain, default_phase = default_stores()
        rain = default_rain if rain is None else rain
        phase = default_phase if phase is None else phase
    table["total"] = liquid_acc(table["cell_id"], table["date"], rain=rain, phase=FullyLiquid())
    table["liquid"] = liquid_acc(table["cell_id"], table["date"], rain=rain, phase=phase)
    return table


def derive_thresholds(table: pd.DataFrame, live_minimum: float) -> dict:
    """The rain minimum on total rain (reproducing the live one) and on liquid rain, over all positives and with each
    development year left out. `table` has the columns of `positives`."""
    out = {"n_positives": int(table["stored"].notna().sum()), "percentile": PERCENTILE, "live_minimum_mm": live_minimum,
           "total_from_stored_feature_mm": rain_minimum(table["stored"]),
           "total_recomputed_mm": rain_minimum(table["total"]), "liquid_mm": rain_minimum(table["liquid"]),
           "liquid_loyo_mm": {}, "total_loyo_mm": {}}
    for year in sorted(table["year"].unique()):
        rest = table[table["year"] != year]
        out["liquid_loyo_mm"][str(year)] = rain_minimum(rest["liquid"])
        out["total_loyo_mm"][str(year)] = rain_minimum(rest["total"])
    out["reproduces_live_minimum"] = bool(np.isclose(out["total_from_stored_feature_mm"], live_minimum, rtol=0, atol=1e-6))
    out["positives_below"] = {name: {"total": int((table["total"] < m).sum()), "liquid": int((table["liquid"] < m).sum())}
                              for name, m in (("live_minimum", live_minimum), ("liquid_minimum", out["liquid_mm"]))}
    return out


# ------------------------------------------------------------------------------------------ the chain

def chain_inputs():
    """(config, rules, card, seasons whose `uncertain_high` is off) of today's published chain."""
    cfg, config, rules, card = YR.chain_inputs()
    if rules.rain is None or set(rules.rain.minimum_mm) != {RAIN_WINDOW}:
        raise ValueError(f"the live rain rule is not a {RAIN_WINDOW}-day minimum: {rules.rain}")
    scales, uncertain = YR.document_treatment(json.loads(YR.document_path().read_text(encoding="utf-8")))
    if any(s != 1.0 for s in scales.values()):
        raise ValueError("the adopted year-round treatment scales the thresholds; only `uncertain_high` is live")
    return config, rules, card, tuple(s for s, on in uncertain.items() if not on)


def with_liquid_rain(y: O.Year, acc7: np.ndarray) -> O.Year:
    """A copy of the year whose panel carries `acc7` (cells x panel days) as `acc_7`; NaN where the panel's is NaN."""
    panel = y.panel
    liquid = np.where(np.isfinite(panel["acc_7"]), acc7, np.nan).astype(panel["acc_7"].dtype)
    swapped = H.Panel(panel.cells, panel.days, panel.n_members, {**panel.values, "acc_7": liquid})
    return O.Year(y.year, y.window, y.events, panel=swapped, first=y.first)


def with_minimum(rules: pr.PostRules, minimum_mm: float) -> pr.PostRules:
    return dataclasses.replace(rules, rain=pr.RainRule({RAIN_WINDOW: float(minimum_mm)}))


def published_levels(y: O.Year, card: dict, config, rules: pr.PostRules, uncertain_off: tuple[str, ...]) -> dict:
    """Levels of the evaluation days: `year_round.treatment_levels` at scale 1, with `uncertain_high` off in the seasons
    of `uncertain_off` (the published chain) and the rain rule reading the year's panel."""
    panel = y.panel
    rows = O.full_row_thresholds(y, YR.season_thresholds(card, {}))
    point = lv.level_from_risk(panel["risk"], rows)
    raw = lv.raw_level(panel["risk"], panel["new_hi"], rows)[0]
    off = np.isin(YR.panel_season(y), [SEASONS.index(s) for s in uncertain_off])
    raw = np.where(off[None, :], point, raw).astype(np.int8)
    ok = D.rain_ok(panel, rules.rain)
    capped = np.where(ok, raw, rules.cap_array()[raw]).astype(np.int8)
    season = D.Season(y.year, panel, y.first, y.events, {r: card[r] for r in REGIONS})
    published = D.levels_from_raw(season, raw, config, rules, row_thresholds=rows)
    f = y.first
    return {"capped": capped[:, f:], "published": published[:, f:], "rain_ok": ok[:, f:]}


def band_counts(levels: np.ndarray, scored: np.ndarray, region: np.ndarray, season: np.ndarray, band: np.ndarray) -> dict:
    """{"region|season|band": [scored cell-days, Watch+, Warning+, Emergency]}."""
    out = {}
    for r in REGIONS:
        for si, s in enumerate(SEASONS):
            for b in range(len(YR.ELEVATION_EDGES) + 1):
                block = np.ix_((region == r) & (band == b), season == si)
                sc = scored[block]
                if sc.any():
                    out[f"{r}|{s}|{b}"] = [int(sc.sum())] + [int(((levels[block] >= k) & sc).sum()) for k in LEVELS]
    return out


# --------------------------------------------------------------------------------------- development panels

def score_year(y: O.Year, card: dict, config, rules: pr.PostRules, uncertain_off, minima: dict, rain, phase) -> dict:
    """One development year of one window: today's chain and the treatment with each minimum in `minima`
    ({"full": mm, "loyo": mm}), by stratum and elevation band, with the levels of every event at both tolerances."""
    acc, gap = liquid_panel(y.panel.cells["cell_id"], y.panel.days, rain=rain, phase=phase)
    total, _ = liquid_panel(y.panel.cells["cell_id"], y.panel.days, rain=rain, phase=FullyLiquid())
    stored = np.asarray(y.panel["acc_7"])
    finite = np.isfinite(stored)
    scored_gap = gap[:, y.first:] & y.scored
    treated = with_liquid_rain(y, acc)
    levels = {"today": published_levels(y, card, config, rules, uncertain_off)}
    for name, minimum in minima.items():
        levels[name] = published_levels(treated, card, config, with_minimum(rules, minimum), uncertain_off)
    band = YR.elevation_band(YR.cell_elevation(y.cell_ids))
    region, season, scored = y.region, y.season, y.scored
    entry = {"year": y.year, "window": y.window, "first_day": y.days[0].isoformat(), "last_day": y.days[-1].isoformat(),
             "scored_cell_days": int(scored.sum()), "scored_with_phase_gap": int(scored_gap.sum()),
             "acc7_check": {"cells_days_compared": int(finite.sum()),
                            "max_abs_diff_mm": float(np.nanmax(np.abs(np.where(finite, total, 0.0) - np.where(finite, stored, 0.0)))),
                            "nan_mismatch": int((finite & ~np.isfinite(total)).sum())},
             "liquid_below_total_share": float(((acc < stored - CHECK_TOLERANCE_MM) & finite)[:, y.first:][scored].mean()),
             "variants": {}}
    events = None
    for name, lev in levels.items():
        published = lev["published"]
        counts = YR.stratum_counts(published, scored, region, season)
        ok = {f"{r}|{s}": int((lev["rain_ok"][np.ix_(region == r, season == si)] & scored[np.ix_(region == r, season == si)]).sum())
              for r in REGIONS for si, s in enumerate(SEASONS)}
        variant = {"counts": counts, "rain_ok": ok, "bands": band_counts(published, scored, region, season, band),
                   "event_level": {}}
        for t, tol in O.TOLERANCES.items():
            m = match(published, y.cell_ids, y.days, y.events, tol)
            if events is None:
                events = m.events.reset_index(drop=True)
            elif len(m.events) != len(events):
                raise ValueError(f"{y.window} {y.year}: {name} matched {len(m.events)} events against {len(events)}")
            variant["event_level"][t] = [int(v) for v in m.event_level]
        entry["variants"][name] = variant
    events = events if events is not None else pd.DataFrame({"cell_id": [], "date": []})
    ci = pd.Index(y.cell_ids).get_indexer(events["cell_id"].to_numpy(dtype=np.int64))
    di = pd.Index(pd.to_datetime(pd.Series(y.days))).get_indexer(pd.to_datetime(events["date"]))
    if (ci < 0).any() or (di < 0).any():
        raise ValueError(f"{y.window} {y.year}: an event is outside the panel's cells or days")
    entry["events"] = [{"cell_id": int(y.cell_ids[i]), "date": pd.Timestamp(events["date"].iloc[n]).date().isoformat(),
                        "region": str(region[i]), "season": SEASONS[int(season[j])], "band": int(band[i]),
                        "acc_7": float(stored[i, y.first + j]), "liquid_acc_7": float(acc[i, y.first + j])}
                       for n, (i, j) in enumerate(zip(ci, di))]
    return entry


def panels(say=print, years=burden.DEV_YEARS) -> list[Path]:
    """Step 3, resumable: one result file per development year and window; an existing file is kept."""
    burden._assert_development(years)
    if not thresholds_path().is_file():
        raise FileNotFoundError(f"{thresholds_path()} is missing: run `thresholds` first")
    found = json.loads(thresholds_path().read_text(encoding="utf-8"))
    config, rules, card, uncertain_off = chain_inputs()
    rain, phase = default_stores()
    todo_events = O.development_events_all(years)
    results_dir().mkdir(parents=True, exist_ok=True)
    written = []
    for window in WINDOWS:
        for year in years:
            path = year_path(window, year)
            if path.is_file():
                say(f"{path.name} exists")
                written.append(path)
                continue
            started = time.perf_counter()
            minima = {"full": found["liquid_mm"], "loyo": found["liquid_loyo_mm"][str(year)]}
            result = score_year(O.Year(year, window, todo_events), card, config, rules, uncertain_off, minima, rain, phase)
            result["seconds"] = time.perf_counter() - started
            part = path.with_name(path.name + ".part")
            dump_json(part, result)
            part.replace(path)
            say(f"{path.name}: {len(result['events'])} events, {result['seconds']:.0f}s")
            written.append(path)
    return written


# ----------------------------------------------------------------------------------------------- criteria

def loss_summary(lost: dict[str, dict[str, int]]) -> dict[str, int]:
    """The largest number of slides lost at any level and tolerance, per season."""
    return {season: max(values.values(), default=0) for season, values in lost.items()}


def evaluate_criteria(lost: dict[str, dict[str, int]], warning_plus: dict[str, dict[str, int]]) -> list[dict]:
    """The declared criteria of the stage (module doc). `lost[season]` = {"tolerance|level": slides lost};
    `warning_plus[region]` = {"today": cell-days, "treatment": cell-days} of published Warning+ in October-May."""
    worst = loss_summary(lost)
    out = []
    for season in SEASONS:
        allowed = LOSS_ALLOWED[season]
        out.append({"criterion": f"{YR.SEASON_TEXT[season]}: at most {allowed} development slide(s) lost at any level "
                                 "and tolerance", "observed": worst.get(season, 0), "limit": allowed,
                    "passed": worst.get(season, 0) <= allowed})
    for region in REGIONS:
        today, treatment = warning_plus[region]["today"], warning_plus[region]["treatment"]
        out.append({"criterion": f"{YR.REGION_TEXT[region]}: Warning+ published cell-days fall in October-May",
                    "observed": treatment - today, "limit": "below 0", "passed": treatment < today})
    return out


def load_parts(years=burden.DEV_YEARS) -> list[dict]:
    parts = []
    for window in WINDOWS:
        for year in years:
            path = year_path(window, year)
            if not path.is_file():
                raise FileNotFoundError(f"{path} is missing: run `panels` first")
            parts.append(json.loads(path.read_text(encoding="utf-8")))
    return parts


def event_table(parts: list[dict]) -> pd.DataFrame:
    """Every development event with its levels under each variant and tolerance, and its slide label."""
    from .heldout import event_clusters
    frames = []
    for part in parts:
        e = pd.DataFrame(part["events"])
        if e.empty:
            continue
        e["year"] = part["year"]
        for name, variant in part["variants"].items():
            for t, values in variant["event_level"].items():
                e[f"{name}|{t}"] = values
        frames.append(e)
    table = pd.concat(frames, ignore_index=True)
    table["date"] = pd.to_datetime(table["date"])
    table["slide"] = event_clusters(table[["cell_id", "date"]])
    return table


def burden_total(parts: list[dict], variant: str, season: str, region: str | None = None) -> np.ndarray:
    """[scored cell-days, Watch+, Warning+, Emergency] published in `season`, both regions or one."""
    total = np.zeros(4, dtype=np.int64)
    for part in parts:
        for r in ([region] if region else REGIONS):
            total += np.asarray(part["variants"][variant]["counts"].get(f"{r}|{season}", [0, 0, 0, 0]), dtype=np.int64)
    return total


def slides_detected(events: pd.DataFrame, variant: str, season: str) -> dict[str, int]:
    ev = events[events["season"] == season]
    return {f"{t}|{k}": YR.slide_hits(ev[f"{variant}|{t}"].to_numpy(), ev["slide"].to_numpy(), k)
            for t in O.TOLERANCES for k in LEVELS}


def slides_lost(today_level, treatment_level, labels, level: int) -> int:
    """Slides detected at `level` by today's levels and not by the treatment. A slide the treatment gains does not make up for one."""
    best = pd.DataFrame({"today": np.asarray(today_level), "treatment": np.asarray(treatment_level)}).groupby(np.asarray(labels)).max()
    return int(((best["today"] >= level) & (best["treatment"] < level)).sum())


def evaluate_variant(parts: list[dict], events: pd.DataFrame, variant: str) -> dict:
    """The burden and detection of `variant` against today by season, and the declared criteria."""
    seasons, lost = {}, {}
    for season in SEASONS:
        today_hits, hits = slides_detected(events, "today", season), slides_detected(events, variant, season)
        ev = events[events["season"] == season]
        lost[season] = {f"{t}|{k}": slides_lost(ev[f"today|{t}"], ev[f"{variant}|{t}"], ev["slide"], k)
                        for t in O.TOLERANCES for k in LEVELS}
        seasons[season] = {
            "slides": int(events[events["season"] == season]["slide"].nunique()),
            "today_hits": today_hits, "hits": hits, "lost": lost[season],
            "burden": {r: {"today": burden_total(parts, "today", season, r).tolist(),
                           variant: burden_total(parts, variant, season, r).tolist()} for r in REGIONS}}
    warning = {r: {"today": int(sum(burden_total(parts, "today", s, r)[2] for s in OUT_OF_SEASON)),
                   "treatment": int(sum(burden_total(parts, variant, s, r)[2] for s in OUT_OF_SEASON))} for r in REGIONS}
    return {"seasons": seasons, "warning_plus_oct_may": warning, "criteria": evaluate_criteria(lost, warning)}


def band_reduction(parts: list[dict], variant: str) -> list[dict]:
    """Warning+ published cell-days today and under `variant` by region, season and elevation band."""
    total: dict[str, np.ndarray] = {}
    for part in parts:
        for name in ("today", variant):
            for k, counts in part["variants"][name]["bands"].items():
                total.setdefault(f"{name}|{k}", np.zeros(4, dtype=np.int64))
                total[f"{name}|{k}"] += np.asarray(counts, dtype=np.int64)
    rows = []
    for key in sorted({k.split("|", 1)[1] for k in total}):
        today, treated = total.get(f"today|{key}", np.zeros(4)), total.get(f"{variant}|{key}", np.zeros(4))
        r, s, b = key.split("|")
        rows.append({"region": r, "season": s, "band": int(b), "scored_cell_days": int(today[0]),
                     "today_warning_plus": int(today[2]), "treatment_warning_plus": int(treated[2]),
                     "reduction": None if not today[2] else float(1.0 - treated[2] / today[2])})
    return rows


# ------------------------------------------------------------------------------------------- the live day

def live_replay(day: str, minimum_mm: float) -> dict:
    """The published live day under the liquid rain trigger: of its Warning and Emergency cells, how many have a 7-day
    liquid rain under `minimum_mm`. The live `irain_acc_7` is kept and the liquid loss of each UTC day of the window
    (IMERG Early, which holds the days the run read) is taken off it with the IMD-day weights: 0.875 for the oldest
    day, 1 for the six after it. The part of the running UTC day D (weight 0.125) counts as liquid."""
    folder = data_root() / "live" / day
    alerts = pd.read_parquet(folder / "alerts.parquet", columns=["cell_id", "region", "level", "level_name", "rain_ok"])
    features = pd.read_parquet(folder / "features_D0.parquet", columns=["cell_id", "irain_acc_7"])
    frame = alerts.merge(features, on="cell_id", how="left", validate="one_to_one")
    rain, phase = default_stores("early")
    when = date.fromisoformat(day)
    first = when - timedelta(days=RAIN_WINDOW)
    flat = cell_pixels(frame["cell_id"].to_numpy())
    rows, cols = np.divmod(np.where(flat < 0, 0, flat), imerg_mod.COLS)
    total = np.asarray(rain.gather(rows, cols, first, RAIN_WINDOW), dtype=np.float64)
    share = np.asarray(phase.gather(rows, cols, first, RAIN_WINDOW), dtype=np.float64)
    snow = total * (1.0 - np.where(np.isnan(share), 100.0, share) / 100.0)
    weights = np.array([0.875] + [1.0] * (RAIN_WINDOW - 1))
    frame["liquid_acc_7"] = frame["irain_acc_7"].to_numpy() - np.nansum(snow * weights, axis=1)
    frame.loc[flat < 0, "liquid_acc_7"] = np.nan
    out = {"day": day, "minimum_mm": minimum_mm, "levels": {}}
    for name in ("Warning", "Emergency"):
        g = frame[frame["level_name"] == name]
        below = g["liquid_acc_7"] < minimum_mm
        out["levels"][name] = {"published_cells": int(len(g)), "already_under_total_minimum": int((~g["rain_ok"]).sum()),
                               "liquid_acc_7_under_minimum": int(below.sum()),
                               "of_which_total_acc_7_at_or_above_live_minimum": int((below & g["rain_ok"]).sum())}
    out["warning_plus_capped"] = out["levels"]["Warning"]["liquid_acc_7_under_minimum"] + \
        out["levels"]["Emergency"]["liquid_acc_7_under_minimum"]
    return out


# ----------------------------------------------------------------------------------------- steps 1, 2, 4

def check(say=print) -> dict:
    """Step 1: `liquid_acc` with the probability forced to 100 against the `acc_7` of a development panel, on a sample of
    (cell, day) pairs of its evaluation days; and the positives' recomputed total against the stored feature."""
    y = O.Year(2012, "jun_dec", O.development_events_all((2012,)))
    stored = np.asarray(y.panel["acc_7"])[:, y.first:]
    rng = np.random.default_rng(20261212)
    cells = rng.integers(0, len(y.cell_ids), CHECK_PAIRS)
    days = rng.integers(0, len(y.days), CHECK_PAIRS)
    rain, _ = default_stores()
    got = liquid_acc(y.cell_ids[cells], [y.days[d] for d in days], rain=rain, phase=FullyLiquid())
    want = stored[cells, days]
    both = np.isfinite(want)
    diff = np.abs(got[both].astype(np.float64) - want[both])
    out = {"panel": f"{y.window}_{y.year}", "pairs": CHECK_PAIRS, "finite_in_panel": int(both.sum()),
           "nan_in_panel_finite_here": int((~both & np.isfinite(got)).sum()),
           "finite_in_panel_nan_here": int((both & ~np.isfinite(got)).sum()),
           "max_abs_diff_mm": float(diff.max()), "equal_exactly": int((diff == 0).sum()), "tolerance_mm": CHECK_TOLERANCE_MM,
           "passed": bool(diff.max() <= CHECK_TOLERANCE_MM and not (both & ~np.isfinite(got)).any())}
    say(json.dumps(out))
    results_dir().mkdir(parents=True, exist_ok=True)
    dump_json(results_dir() / "check.json", out)
    if not out["passed"]:
        raise ValueError(f"liquid_acc with probability 100 does not reproduce the panel's acc_7: {out}")
    return out


def thresholds(say=print) -> dict:
    """Step 2: the live minimum reproduced from the development positives, and the liquid one (all years, each year left out)."""
    _, rules, _, _ = chain_inputs()
    table = positives()
    out = derive_thresholds(table, rules.rain.minimum_mm[RAIN_WINDOW])
    out["positives_by_month"] = {int(m): int(n) for m, n in
                                 pd.DatetimeIndex(table["date"]).month.value_counts().sort_index().items()}
    out["recompute_max_abs_diff_mm"] = float(np.nanmax(np.abs(table["total"] - table["stored"])))
    out["liquid_below_total_share"] = float((table["liquid"] < table["total"] - CHECK_TOLERANCE_MM).mean())
    results_dir().mkdir(parents=True, exist_ok=True)
    dump_json(thresholds_path(), out)
    say(json.dumps({k: out[k] for k in ("n_positives", "live_minimum_mm", "total_from_stored_feature_mm", "total_recomputed_mm",
                                       "liquid_mm", "reproduces_live_minimum")}))
    if not out["reproduces_live_minimum"]:
        raise ValueError(f"the 5th percentile of the positives' irain_acc_7 is {out['total_from_stored_feature_mm']}, "
                         f"not the live {out['live_minimum_mm']}")
    return out


def summarise(say=print, years=burden.DEV_YEARS) -> dict:
    """Step 4: the declared criteria on the development panels (leave one year out, the all-year minimum beside), the
    elevation bands, the phase gaps and the live day replayed; writes summary.json."""
    parts = load_parts(years)
    events = event_table(parts)
    found = json.loads(thresholds_path().read_text(encoding="utf-8"))
    say(f"{len(events)} development events, {events['slide'].nunique()} slides")
    scored = sum(p["scored_cell_days"] for p in parts)
    gaps = sum(p["scored_with_phase_gap"] for p in parts)
    result = {"created_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "spec": SPEC, "years": list(years),
              "thresholds": found, "chain": {"uncertain_high_off": list(chain_inputs()[3])},
              "check": json.loads((results_dir() / "check.json").read_text(encoding="utf-8")),
              "phase_gaps": {"scored_cell_days": int(scored), "with_phase_gap": int(gaps), "share": gaps / scored},
              "acc7_reconstruction_max_abs_diff_mm": max(p["acc7_check"]["max_abs_diff_mm"] for p in parts),
              "variants": {v: evaluate_variant(parts, events, v) for v in ("loyo", "full")},
              "bands": {v: band_reduction(parts, v) for v in ("loyo", "full")},
              "slides": {s: int(events[events["season"] == s]["slide"].nunique()) for s in SEASONS},
              "live_replay": live_replay(LIVE_REPLAY_DAY, found["liquid_mm"])}
    dump_json(summary_path(), result)
    for c in result["variants"]["loyo"]["criteria"]:
        say(f"{'PASS' if c['passed'] else 'FAIL'}  {c['criterion']} (observed {c['observed']}, limit {c['limit']})")
    return result


# --------------------------------------------------------------------------------------------- the report

def _p(x, digits: int = 1) -> str:
    return YR._p(x, digits)


def findings(result: dict) -> list[str]:
    """The answer, written from the numbers."""
    t, loyo, live = result["thresholds"], result["variants"]["loyo"], result["live_replay"]
    failed = [c for c in loyo["criteria"] if not c["passed"]]
    out = [f"{len(loyo['criteria']) - len(failed)} of {len(loyo['criteria'])} declared criteria pass leave one year out; "
           + ("none failed." if not failed else
              "failed: " + "; ".join(f"{c['criterion'].split(':')[0]} (observed {c['observed']}, limit {c['limit']})"
                                     for c in failed) + ".")]
    out.append(f"The rain minimum on liquid rain is {t['liquid_mm']:.2f} mm against {t['live_minimum_mm']:.2f} mm on total "
               "rain. A cell whose rain is almost all liquid passes a lower bar than today, so burden rises where there is "
               "little snow.")
    high = {r: [row for row in result["bands"]["loyo"] if row["region"] == r and row["season"] != "monsoon" and row["band"] >= 3]
            for r in REGIONS}
    today, treated = (sum(row[k] for row in high["himalaya"]) for k in ("today_warning_plus", "treatment_warning_plus"))
    out.append(f"Himalaya above 3,000 m, October-May: Warning+ cell-days {today:,} today, {treated:,} with the liquid trigger "
               f"({_p(1 - treated / today, 0)} fewer).")
    out.append(f"Live day {live['day']}: {live['warning_plus_capped']} of the {live['levels']['Warning']['published_cells'] + live['levels']['Emergency']['published_cells']} "
               f"Warning and Emergency cells have a liquid 7-day rain under {live['minimum_mm']:.2f} mm and would be capped.")
    return out


def markdown(result: dict) -> str:
    t, loyo, full = result["thresholds"], result["variants"]["loyo"], result["variants"]["full"]
    chk, gaps, live = result["check"], result["phase_gaps"], result["live_replay"]
    lines = ["# Rain trigger on liquid precipitation (phase 9, development)", "",
             f"Development years {result['years'][0]}-{result['years'][-1]}, out of fold, every scored cell "
             f"(`data/processed/alerts/{RESULTS}/summary.json`, from `python -m aetherguard.verify.liquid_trigger`). "
             "Nothing here is wired into the live run.", "", "## Answer", ""] + [f"- {x}" for x in findings(result)] + [
             "", "## Declared criteria (spec section 4, stage 2), leave one year out", "",
             "| criterion | observed | limit | result |", "|---|---|---|---|"]
    for c in loyo["criteria"]:
        lines.append(f"| {c['criterion']} | {c['observed']} | {c['limit']} | {'PASS' if c['passed'] else 'FAIL'} |")
    lines += ["", "The same criteria with the minimum derived on all eleven years (not the deciding estimate):", "",
              "| criterion | observed | limit | result |", "|---|---|---|---|"]
    for c in full["criteria"]:
        lines.append(f"| {c['criterion']} | {c['observed']} | {c['limit']} | {'PASS' if c['passed'] else 'FAIL'} |")
    lines += ["", "## The rain minimum", "",
              f"The live rule is the {t['percentile']:g}th percentile of the 7-day rain at the {t['n_positives']} in-domain "
              f"development positives (every month, 2007-2017): {t['live_minimum_mm']:.4f} mm. Recomputed from the stored "
              f"feature: {t['total_from_stored_feature_mm']:.4f} mm. The same rule on the liquid 7-day rain: "
              f"**{t['liquid_mm']:.4f} mm**.", "",
              "| year left out | liquid minimum (mm) | total minimum (mm) |", "|---|---|---|"]
    for year, value in t["liquid_loyo_mm"].items():
        lines.append(f"| {year} | {value:.4f} | {t['total_loyo_mm'][year]:.4f} |")
    lines += ["", "## Reconstruction of the 7-day rain", "",
              f"`liquid_acc` with the probability forced to 100 on {chk['pairs']} random (cell, day) pairs of the "
              f"{chk['panel']} panel: {chk['finite_in_panel']} finite in the panel, largest difference "
              f"{chk['max_abs_diff_mm']:.2e} mm, {chk['equal_exactly']} exactly equal. On every panel cell-day of the "
              f"development years the largest difference was {result['acc7_reconstruction_max_abs_diff_mm']:.2e} mm. "
              f"Scored cell-days whose 7-day window had a day without probability (counted as fully liquid): "
              f"{gaps['with_phase_gap']} of {gaps['scored_cell_days']:,} ({_p(gaps['share'], 3)}).", "",
              "## Burden and detection by season (leave one year out)", "",
              "Published cell-days at the level or above, as a share of scored cell-days; slides are independent slides "
              "(records within 10 km and a day merged), detected at the level by the published levels. Lost: detected today and not by the treatment, whatever it gains elsewhere.", "",
              "| season | region | Watch+ today | Watch+ treatment | Warning+ today | Warning+ treatment | Emergency today | "
              "Emergency treatment |", "|---|---|---|---|---|---|---|---|"]
    for season in SEASONS:
        for r in REGIONS:
            b = loyo["seasons"][season]["burden"][r]
            today, treated = b["today"], b["loyo"]
            lines.append(f"| {YR.SEASON_TEXT[season]} | {YR.REGION_TEXT[r]} | " + " | ".join(
                f"{_p(today[i] / today[0], 2)} | {_p(treated[i] / treated[0], 2)}" for i in (1, 2, 3)) + " |")
    lines += ["", "| season | slides | level and tolerance | detected today | detected treatment | lost |",
              "|---|---|---|---|---|---|"]
    for season in SEASONS:
        s = loyo["seasons"][season]
        for key in s["today_hits"]:
            tol, level = key.split("|")
            lines.append(f"| {YR.SEASON_TEXT[season]} | {s['slides']} | {LEVEL_NAMES[int(level)]}, {tol} | "
                         f"{s['today_hits'][key]} | {s['hits'][key]} | {s['lost'][key]} |")
    lines += ["", "## Warning+ published cell-days by elevation band (leave one year out)", "",
              "| region | season | band | Warning+ today | Warning+ treatment | reduction |", "|---|---|---|---|---|---|"]
    for row in result["bands"]["loyo"]:
        if row["season"] == "monsoon" or not row["today_warning_plus"]:
            continue
        lines.append(f"| {YR.REGION_TEXT[row['region']]} | {YR.SEASON_TEXT[row['season']]} | {YR.BAND_TEXT[row['band']]} | "
                     f"{row['today_warning_plus']:,} | {row['treatment_warning_plus']:,} | {_p(row['reduction'], 0)} |")
    lines += ["", f"## The live day {live['day']} replayed", "",
              f"Liquid 7-day rain minimum {live['minimum_mm']:.2f} mm. Of the published cells, those whose liquid 7-day "
              "rain is under it would be capped one level (Warning and Emergency to Watch; their hold window is one day).", "",
              "| level | published cells | under the total-rain minimum already | liquid rain under the minimum | of those, "
              "total rain at or above the live minimum |", "|---|---|---|---|---|"]
    for name, row in live["levels"].items():
        lines.append(f"| {name} | {row['published_cells']} | {row['already_under_total_minimum']} | "
                     f"{row['liquid_acc_7_under_minimum']} | {row['of_which_total_acc_7_at_or_above_live_minimum']} |")
    lines += ["", f"Warning+ cells that would be capped: {live['warning_plus_capped']}.", "",
              "## The held-out look", "",
              f"`python -m aetherguard.verify.liquid_trigger heldout` on {HELDOUT_LOOK}, taken once by the lead. It decides by "
              "one condition: no W1 slide lost at any level and tolerance against today's chain. The BIPAD records are "
              "printed beside it and do not decide.", "", "## Caveats", ""]
    lines += [f"- {x}" for x in CAVEATS] + [""]
    return "\n".join(lines)


CAVEATS = [
    "The probability is IMERG's own daily value; how GES DISC aggregates it from the half-hourly values has not been checked.",
    "A day without a probability counts as fully liquid, so a gap can only keep an alert, never remove one.",
    "The live-day replay keeps the live run's `irain_acc_7` and takes off the snow part from the IMERG Early store; the 0.125 "
    "weight of the running UTC day counts as liquid. It is one day, not a validation.",
    "Detection counts what the catalogues recorded; out of season the counts of slides are small, so a loss of one or two "
    "slides is within what the declared limits allow.",
]


def build_report(say=print) -> dict:
    result = json.loads(summary_path().read_text(encoding="utf-8"))
    if heldout_path().is_file():
        result["heldout"] = json.loads(heldout_path().read_text(encoding="utf-8"))
    reports = PROJECT_ROOT / "reports"
    dump_json(reports / f"{REPORT_STEM}.json", result)
    text = markdown(result)
    if result.get("heldout"):
        text += "\n" + "\n".join(heldout_lines(result["heldout"])) + "\n"
    (reports / f"{REPORT_STEM}.md").write_text(text, encoding="utf-8")
    say(f"written reports/{REPORT_STEM}.json and .md")
    return result


# ------------------------------------------------------------------------------------------- the held-out look

def paired_detection(today: np.ndarray, treatment: np.ndarray, cell_ids, days, events: pd.DataFrame) -> dict:
    """Slides of `events` detected by today's levels and by the treatment at each level and tolerance, overall and by season."""
    from . import heldout
    out = {"slides": 0, "today": {}, "treatment": {}, "lost": {}, "lost_by_season": {}}
    for t, tol in O.TOLERANCES.items():
        mt = match(today, cell_ids, days, events, tol)
        mr = match(treatment, cell_ids, days, events, tol)
        e = mt.events
        if e.empty:
            for k in LEVELS:
                out["today"][f"{t}|{k}"] = out["treatment"][f"{t}|{k}"] = out["lost"][f"{t}|{k}"] = 0
            continue
        labels = heldout.event_clusters(e)
        out["slides"] = int(len(np.unique(labels)))
        seasons = np.array([YR.FL.season_of_month(pd.Timestamp(x).month) for x in e["date"]])
        for k in LEVELS:
            a, b = YR.slide_hits(mt.event_level, labels, k), YR.slide_hits(mr.event_level, labels, k)
            out["today"][f"{t}|{k}"], out["treatment"][f"{t}|{k}"], out["lost"][f"{t}|{k}"] = \
                a, b, slides_lost(mt.event_level, mr.event_level, labels, k)
            for s in SEASONS:
                inside = seasons == s
                out["lost_by_season"].setdefault(s, {})[f"{t}|{k}"] = \
                    slides_lost(mt.event_level[inside], mr.event_level[inside], labels[inside], k)
    return out


def decide(detection: dict) -> dict:
    """The held-out decision: the W1 slides lost at any level and tolerance (the only deciding condition)."""
    lost = detection["heldout_w1"]["lost"]
    worst = max(lost.values(), default=0)
    return {"adopt": worst <= 0, "w1_slides": detection["heldout_w1"]["slides"], "max_w1_slides_lost": int(worst),
            "failed": [] if worst <= 0 else ["detection veto (W1)"]}


def heldout_look(say=print) -> dict:
    """THE look: today's chain and the liquid trigger on June-December 2018-2025 (`alerts/v4_seasons`), the W1 slides
    lost, the burden beside, the assembly v2 sets (with and without BIPAD) beside. Refuses unless the development
    summary exists, and when a look was taken or started; writes the started marker first."""
    from . import heldout
    for path in (heldout_path(), started_path()):
        if path.exists():
            raise FileExistsError(f"{path.name} exists: this study's one held-out look was taken or started")
    if not summary_path().is_file():
        raise FileNotFoundError(f"{summary_path()} is missing: run the development steps first")
    started_path().write_text(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) + "\n", encoding="utf-8")
    minimum = json.loads(thresholds_path().read_text(encoding="utf-8"))["liquid_mm"]
    cfg = live_run.load_run_config()
    config, rules, card, uncertain_off = chain_inputs()
    liquid_rules = with_minimum(rules, minimum)
    rain, phase = default_stores()
    counts = {"today": {}, "treatment": {}}
    days, today_all, treat_all, cell_ids = [], [], [], None
    for year, panel, _ in YR.heldout_years():
        say(f"held-out season {year}")
        y = O.Year.from_panel(year, panel, panel.days.index(date(year, 6, 1)))
        acc, _ = liquid_panel(y.panel.cells["cell_id"], y.panel.days, rain=rain, phase=phase)
        today = published_levels(y, card, config, rules, uncertain_off)["published"]
        treated = published_levels(with_liquid_rain(y, acc), card, config, liquid_rules, uncertain_off)["published"]
        for name, levels in (("today", today), ("treatment", treated)):
            for k, v in YR.stratum_counts(levels, y.scored, y.region, y.season).items():
                counts[name].setdefault(k, np.zeros(4, np.int64))
                counts[name][k] += np.asarray(v, np.int64)
        days += y.days
        today_all.append(today)
        treat_all.append(treated)
        cell_ids = y.cell_ids
        del panel, y
    today_all, treat_all = np.concatenate(today_all, axis=1), np.concatenate(treat_all, axis=1)
    sets = {"heldout_w1": heldout.load_event_table(cfg)}
    v2 = heldout.assembly_events(data_root() / "processed" / "heldout_v2")
    sets["heldout_v2_all_unlicensed_included"] = v2
    sets["heldout_v2_licence_clean"] = v2[~v2["source"].astype(str).str.contains("bipad", case=False)]
    detection = {}
    for name, ev in sets.items():
        ev = ev[pd.to_datetime(ev["date"]).dt.year.isin(bt.SEASON_YEARS)]
        kept, _ = heldout.events_on_days(ev, days)
        detection[name] = paired_detection(today_all, treat_all, cell_ids, days, kept)
    result = {"created_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "look": HELDOUT_LOOK,
              "liquid_minimum_mm": minimum,
              "burden": {n: {k: (v / v[0]).tolist() if v[0] else None for k, v in c.items()} for n, c in counts.items()},
              "detection": detection, "decision": decide(detection)}
    with open(heldout_path(), "x", encoding="utf-8") as handle:
        handle.write(json.dumps(jsonable(result), indent=2, allow_nan=False) + "\n")
    say(f"adopt: {result['decision']['adopt']} failed: {result['decision']['failed']}")
    return result


def heldout_lines(look: dict) -> list[str]:
    dec = look["decision"]
    lines = [f"## The held-out look: {'no W1 slide lost' if dec['adopt'] else 'W1 slide(s) lost'}", "",
             f"{look['look']}, liquid minimum {look['liquid_minimum_mm']:.4f} mm. W1 slides {dec['w1_slides']}; "
             f"largest number lost at any level and tolerance: {dec['max_w1_slides_lost']}.", ""]
    for name, det in look["detection"].items():
        lines.append(f"{name}: {det['slides']} slide(s); detected today {det['today']}, treatment {det['treatment']}.")
    return lines + [""]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m aetherguard.verify.liquid_trigger", description=__doc__.split("\n\n")[0])
    parser.add_argument("command", choices=["check", "thresholds", "panels", "summarise", "report", "heldout"])
    args = parser.parse_args(argv)
    say = lambda m: print(m, flush=True)       # noqa: E731
    {"check": check, "thresholds": thresholds, "panels": panels, "summarise": summarise, "report": build_report,
     "heldout": heldout_look}[args.command](say=say)
    return 0


if __name__ == "__main__":
    sys.exit(main())
