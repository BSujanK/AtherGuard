"""Stage 3 of docs/superpowers/specs/2026-12-12-aetherguard-year-round-trust.md, development only: the candidate v5.

    python -m aetherguard.hazard.v5_phase check       # liquid inputs at p = 100 equal v4's; liquid + solid = total
    python -m aetherguard.hazard.v5_phase dev         # 20 seeds of year-blocked CV of v4 (reference) and v5; resumable
    python -m aetherguard.hazard.v5_phase summarise   # per-season calibration, matched burden, the declared criteria
    python -m aetherguard.hazard.v5_phase report      # reports/phase9_v5_phase_split.{md,json}

Configuration: configs/hazard_v5.yaml. v5 is v4 with every accumulated-rain input (`irain_*`) replaced by the same input
computed on the liquid daily series x * p / 100 (`lrain_*`: the climatology recomputed on liquid over the same years,
each input keeping the monotone constraint of the one it replaces), plus the solid accumulations `isol_acc_<n>` of the
series x * (1 - p / 100) (unconstrained). The features are built by `features.imerg_features.build_imerg_features` itself,
handed a store that returns the liquid or the solid part of a day, so the IMD-day convention and the NaN rule are the
feature code's. Half-hourly intensity and static inputs are v4's. Nothing here reads a held-out year.

Cross-validation. `hazard.cv.run_cv` with v4's frozen hyper-parameters, folds and tree rule, once per seed
(base seed + seed_stride * i); seed 0 of v4 must reproduce its own development run. Per seed, per model, the raw
out-of-fold scores are calibrated two ways (the pooled metrics of the CV itself, FA@90 and PR-AUC, are `hazard.cv`'s):
* `live`: per-region isotonic on all months as published (`v31_challenger.derive_levels`), thresholds on the raw score;
* `season_loyo`: per region and season (June-September, October-December, January-May) isotonic fitted without the year it
  is applied to, alert thresholds the model's published ones in risk units (`risk_by_region`).
A population of the CV is the weighted universe plus the positives: the burden of an alert is its weighted universe
share, precision is hits per 100,000 alert cell-days, E/O is the summed risk of the alert cell-days over the hits.
At matched burden a model's rows of a region and season are ranked by its calibrated risk, ties by raw score
(as `v4_int.match_burden` ranks), and cut to the weighted universe share v4 alerts there.
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import os
import sys
import time
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from ..alerts import frequency_levels as FL
from ..config import PROJECT_ROOT, data_root, load_config_file
from ..features import imerg_build
from ..features import imerg_features as F
from ..verify.liquid_trigger import FullyLiquid, default_stores
from . import calibration as cal
from . import cv
from . import data as hd
from . import model as hm
from . import v31_challenger as vc
from . import v4_int
from .jsonio import dump_json

DEFAULT_CONFIG = PROJECT_ROOT / "configs" / "hazard_v5.yaml"
LIQUID_PREFIX, SOLID_PREFIX = "lrain", "isol_acc"
LEVELS = {"watch": "Watch+", "warning": "Warning+", "emergency": "Emergency"}
DECIDING_LEVEL = "watch"
SEASONS = FL.SEASON_NAMES
MONSOON, OUT_OF_SEASON = "monsoon", ("post_monsoon", "rest")
SEASON_TEXT = {"monsoon": "Jun-Sep", "post_monsoon": "Oct-Dec", "rest": "Jan-May"}
REGION_TEXT = {"himalaya": "Himalaya", "western_ghats": "Western Ghats"}
EQUIVALENCE_UNIVERSE_ROWS = 20_000
EQUIVALENCE_SEED = 20261212
HEADLINE = f"fa_at_recall_{cv.HEADLINE_RECALL}"
SUM_TOLERANCE = 1e-5                 # liquid + solid against total, relative to max(total, 1 mm): float32 sums of three series


def load_study(path: Path | str | None = None) -> dict:
    study = load_config_file(Path(path or DEFAULT_CONFIG))
    study["v4"] = v4_int.load_study(PROJECT_ROOT / study["base_config"])
    return study


def output_dir(study: dict) -> Path:
    return data_root() / "processed" / "hazard" / study["output_dir"]


# ------------------------------------------------------------------------------------------ liquid and solid series

class PhaseView:
    """The liquid or solid part of a daily precipitation store: `gather` returns x * p / 100 (liquid) or x * (1 - p / 100)
    (solid) for every UTC day. A day with precipitation and no probability counts as fully liquid, as in
    `verify.liquid_trigger`; a day without precipitation stays NaN. With p = 100 everywhere the liquid part is x itself."""

    def __init__(self, rain, phase, part: str) -> None:
        if part not in ("liquid", "solid"):
            raise ValueError(f"part must be 'liquid' or 'solid', got {part!r}")
        self.rain, self.phase, self.part = rain, phase, part

    def gather(self, rows, cols, first_day, length: int) -> np.ndarray:
        total = np.asarray(self.rain.gather(rows, cols, first_day, length), dtype=np.float64)
        share = np.asarray(self.phase.gather(rows, cols, first_day, length), dtype=np.float64)
        liquid = np.where(np.isnan(share), 100.0, share) / 100.0
        return (total * (liquid if self.part == "liquid" else 1.0 - liquid)).astype(np.float32)


def liquid_name(irain_name: str) -> str:
    return LIQUID_PREFIX + irain_name[len("irain"):]


def phase_columns(windows) -> tuple[list[str], list[str]]:
    """(the liquid inputs, the solid inputs) in feature order."""
    unknown = sorted(set(windows) - set(F.ACC_WINDOWS))
    if unknown:
        raise ValueError(f"solid windows {unknown} are not accumulation windows of the feature code {F.ACC_WINDOWS}")
    return [liquid_name(c) for c in F.feature_names()["irain"]], [f"{SOLID_PREFIX}_{n}" for n in windows]


def liquid_climatology(rain, phase, cell_ids):
    """The train-range climatology of `irain_acc{3,7,30}_vs_clim` on the liquid series (same code, same years)."""
    span = imerg_build.build_config()["climatology"]
    return F.imerg_climatology(PhaseView(rain, phase, "liquid"), F.cell_pixels(np.unique(cell_ids)),
                               date.fromisoformat(span["first_day"]), date.fromisoformat(span["last_day"]), pixel_chunk=1500)


def phase_features(frame: pd.DataFrame, rain, phase, windows, clim) -> pd.DataFrame:
    """The liquid and solid input columns (float32) of the (cell_id, date) rows of `frame`, in its row order and index."""
    liquid_names, solid_names = phase_columns(windows)
    liquid = F.build_imerg_features(frame, PhaseView(rain, phase, "liquid"), clim)
    solid = F.build_imerg_features(frame, PhaseView(rain, phase, "solid"), clim)
    out = liquid[F.feature_names()["irain"]].set_axis(liquid_names, axis=1)
    for n, name in zip(windows, solid_names):
        out[name] = solid[f"irain_acc_{n}"]
    return out


def _keys_match(table: pd.DataFrame, frame: pd.DataFrame) -> bool:
    return (len(table) == len(frame) and (table["cell_id"].to_numpy() == frame["cell_id"].to_numpy()).all()
            and (table["date"].to_numpy() == frame["date"].to_numpy()).all())


def cached_phase_tables(dev: hd.Development, directory: Path, windows, say=print) -> dict[str, pd.DataFrame]:
    """The liquid and solid input tables of the development samples and universe, built once and kept in `directory`
    (parquet next to their keys, which must match the development rows on reuse)."""
    frames = {"samples": dev.samples, "universe": dev.universe}
    tables, missing = {}, []
    for name, frame in frames.items():
        path = directory / f"{name}_phase.parquet"
        if not path.is_file():
            missing.append(name)
            continue
        table = pd.read_parquet(path)
        if not _keys_match(table, frame):
            raise ValueError(f"{path} does not hold the keys of the development {name}; delete it to rebuild")
        tables[name] = table.drop(columns=["cell_id", "date"]).set_axis(frame.index)
    if missing:
        directory.mkdir(parents=True, exist_ok=True)
        rain, phase = default_stores()
        try:
            started = time.perf_counter()
            cells = np.concatenate([frames[n]["cell_id"].to_numpy(dtype=np.int64) for n in frames])
            clim = liquid_climatology(rain, phase, cells)
            say(f"liquid climatology: {len(clim.pix)} pixels, {time.perf_counter() - started:.0f}s")
            for name in missing:
                started = time.perf_counter()
                frame = frames[name]
                table = phase_features(frame, rain, phase, windows, clim)
                keyed = pd.concat([frame[["cell_id", "date"]].reset_index(drop=True), table.reset_index(drop=True)], axis=1)
                part = directory / f"{name}_phase.parquet.part"
                keyed.to_parquet(part, index=False)
                os.replace(part, directory / f"{name}_phase.parquet")
                tables[name] = table
                say(f"{name}: {len(frame):,} rows, {time.perf_counter() - started:.0f}s")
        finally:
            rain.close()
            phase.close()
    return tables


def phase_development(dev: hd.Development, tables: dict[str, pd.DataFrame], windows) -> hd.Development:
    """`dev` with the liquid and solid inputs joined onto its samples and universe rows."""
    liquid_names, solid_names = phase_columns(windows)
    clash = sorted(set(liquid_names + solid_names) & set(dev.samples.columns))
    if clash:
        raise ValueError(f"the development rows already hold {clash}")
    column_map = {**dev.column_map, **dict.fromkeys(liquid_names, "lrain"), **dict.fromkeys(solid_names, "isol")}
    return dataclasses.replace(dev, samples=pd.concat([dev.samples, tables["samples"]], axis=1),
                               universe=pd.concat([dev.universe, tables["universe"]], axis=1), column_map=column_map)


# ----------------------------------------------------------------------------------------------------- candidates

def phase_candidates(study: dict, dev: hd.Development) -> tuple[vc.Candidate, vc.Candidate, list[dict]]:
    """(the reference, v5, the mapping table). v5 is the reference with each `irain_*` input renamed to its liquid
    counterpart at the same position and with the same constraint, and the solid inputs appended, unconstrained."""
    study4 = study["v4"]
    selected = v4_int.frozen_selection(study4)
    reference = v4_int.make_candidates(study4, selected["columns"], dev.column_map)[study["reference"]]
    columns, mapping = [], []
    for column, constraint in zip(reference.columns, reference.constraints):
        if column.startswith(("iapi_", "inbr_", "iclim_")):
            raise ValueError(f"{column} is derived from the daily IMERG series but has no liquid counterpart in the study")
        name = liquid_name(column) if column.startswith("irain_") else column
        columns.append(name)
        if name != column:
            mapping.append({"v4": column, "v5": name, "constraint": constraint})
    if [m["v4"] for m in mapping] != F.feature_names()["irain"]:
        raise ValueError("the reference does not hold exactly the irain inputs of the feature code")
    solid = phase_columns(study["solid_windows"])[1]
    mapping += [{"v4": None, "v5": name, "constraint": 0} for name in solid]
    constraints = [*reference.constraints, *([0] * len(solid))]
    description = ("v4 with every accumulated-rain input replaced by its liquid part and the solid accumulations over "
                   f"{', '.join(map(str, study['solid_windows']))} days added (unconstrained)")
    return reference, vc.Candidate(study["candidate"], description, [*columns, *solid], constraints, False), mapping


# ------------------------------------------------------------------------------------------------------- the checks

def check(study: dict, say=print) -> dict:
    """With p forced to 100 the liquid table must equal v4's `irain` table (all development samples and a random draw of
    the universe), bit for bit; and liquid + solid must give the total on the real probabilities."""
    started = time.perf_counter()
    dev = v4_int.load_development(study["v4"], None, v4_int.declared_lag())
    drawn = dev.universe.sample(n=EQUIVALENCE_UNIVERSE_ROWS, random_state=EQUIVALENCE_SEED)
    frames = {"samples": dev.samples, "universe_draw": drawn}
    windows = study["solid_windows"]
    rain, phase = default_stores()
    result = {"universe_rows": EQUIVALENCE_UNIVERSE_ROWS, "equivalence": {}}
    try:
        everywhere = FullyLiquid()
        clim = liquid_climatology(rain, everywhere, np.concatenate([f["cell_id"].to_numpy(dtype=np.int64) for f in frames.values()]))
        for name, frame in frames.items():
            built = phase_features(frame, rain, everywhere, windows, clim)
            irain = F.feature_names()["irain"]
            ours, theirs = built[[liquid_name(c) for c in irain]].to_numpy(), frame[irain].to_numpy(dtype=np.float32)
            equal = np.array_equal(ours, theirs, equal_nan=True)
            both = np.isfinite(ours) & np.isfinite(theirs)
            result["equivalence"][name] = {
                "rows": len(frame), "columns": len(irain), "identical": bool(equal),
                "nan_mismatches": int((np.isnan(ours) != np.isnan(theirs)).sum()),
                "max_abs_difference": float(np.abs(ours[both] - theirs[both]).max()),
                "nan_share": float(np.isnan(theirs).mean())}
            say(f"p = 100, {name}: {len(frame):,} rows x {len(irain)} inputs identical to v4's: {equal}")
            solid = built[phase_columns(windows)[1]]
            if not (solid.fillna(0.0) == 0.0).all().all():
                raise ValueError("a solid input is not zero where the probability is 100")
    finally:
        rain.close()
        phase.close()
    if not all(e["identical"] for e in result["equivalence"].values()):
        raise ValueError(f"liquid inputs at p = 100 differ from v4's irain inputs: {result['equivalence']}")
    tables = cached_phase_tables(dev, output_dir(study) / "features", windows, say)
    sums = {}
    for n, solid_name in zip(windows, phase_columns(windows)[1]):
        total = dev.samples[f"irain_acc_{n}"].to_numpy(dtype=np.float64)
        parts = tables["samples"][f"{LIQUID_PREFIX}_acc_{n}"].to_numpy(dtype=np.float64) + tables["samples"][solid_name].to_numpy(dtype=np.float64)
        ok = np.isfinite(total) & np.isfinite(parts)
        gap = np.abs(parts[ok] - total[ok]) / np.maximum(total[ok], 1.0)
        liquid = tables["samples"][f"{LIQUID_PREFIX}_acc_{n}"].to_numpy(dtype=np.float64)
        sums[n] = {"rows": int(ok.sum()), "max_relative_difference": float(gap.max()),
                   "nan_mismatches": int((np.isnan(total) != np.isnan(parts)).sum()),
                   "liquid_share_of_total": float(liquid[ok].sum() / total[ok].sum())}
        say(f"liquid + solid vs total, {n} days: max relative difference {sums[n]['max_relative_difference']:.2e}")
        if sums[n]["max_relative_difference"] > SUM_TOLERANCE or sums[n]["nan_mismatches"]:
            raise ValueError(f"liquid + solid differ from the total at {n} days: {sums[n]}")
    result.update(sums_on_samples=sums, tolerance=SUM_TOLERANCE, seconds=time.perf_counter() - started)
    dump_json(output_dir(study) / "check.json", result)
    return result


# ------------------------------------------------------------------------------------------------ cross-validation

def seed_of(study: dict, index: int) -> int:
    return int(study["v4"]["base"]["seed"]) + int(study["seed_stride"]) * index


def oof_path(study: dict, name: str, index: int) -> Path:
    return output_dir(study) / "oof" / f"{name}_{index:02d}.npz"


def check_reference(result: cv.CVResult, study: dict) -> dict:
    """Seed 0 of the reference must reproduce the pooled FA@90 and the tree count of its own development run."""
    recorded = json.loads((data_root() / study["reference_results"]).read_text(encoding="utf-8"))
    fa = recorded["comparison"]["metrics"][study["reference"]][HEADLINE]["value"]
    trees = recorded["candidates"][study["reference"]]["n_trees"]
    record = {"recomputed_fa_at_90": result.pooled[HEADLINE], "recorded_fa_at_90": fa,
              "n_trees": result.n_trees, "recorded_n_trees": trees}
    if abs(record["recomputed_fa_at_90"] - fa) > float(study["reproduction_tolerance"]) or result.n_trees != trees:
        raise ValueError(f"{result.name} seed 0 does not reproduce its development run: {record}")
    return record


def run_seed(study: dict, name: str, candidate: vc.Candidate, dev: hd.Development, layout: cv.Layout, index: int,
             say=print) -> bool:
    """Cross-validate `candidate` at seed `index` and keep its raw out-of-fold scores and the gain of each input of a
    full-data refit. Returns False when the result file exists (the run resumes)."""
    path = oof_path(study, name, index)
    if path.exists():
        return False
    selected = v4_int.frozen_selection(study["v4"])
    base = {**study["v4"]["base"], "seed": seed_of(study, index)}
    result = cv.run_cv(dev, layout, candidate.columns, candidate.constraints, selected["hp"], selected["neg_mix"], base, name)
    if index == 0 and name == study["reference"]:
        reproduction = check_reference(result, study)
        say(f"  {name} seed 0 reproduces its development run: {reproduction}")
    rows = hd.training_frame(dev.samples, dev.universe, selected["neg_mix"], base["training"]["universe_negatives"], base["seed"])
    booster, _ = hm.fit_booster(rows, candidate.columns, candidate.constraints, selected["hp"], base["seed"], base["training"],
                                num_rounds=result.n_trees)
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    with open(part, "wb") as handle:
        np.savez(handle, pos=result.oof.pos, neg=result.oof.neg, matched=result.oof.matched, n_trees=result.n_trees,
                 fold_best_iterations=np.asarray(result.fold_best_iterations), seconds=result.seconds, seed=base["seed"],
                 fa_at_90=result.pooled[HEADLINE], pr_auc=result.pooled["pr_auc"],
                 logloss=result.pooled["logloss"], columns=np.asarray(candidate.columns),
                 gain=booster.feature_importance(importance_type="gain"))
    os.replace(part, path)
    say(f"  {name} seed {index}: FA@90 {result.pooled[HEADLINE]:.4f}, {result.n_trees} trees, {result.seconds:.0f}s")
    return True


def run_dev(study: dict, seeds: int | None = None, say=print) -> dict:
    """Both models at every seed; a seed whose file exists is skipped, so the command resumes after a stop."""
    started = time.perf_counter()
    out = output_dir(study)
    windows = study["solid_windows"]
    dev4 = v4_int.load_development(study["v4"], None, v4_int.declared_lag())
    dev5 = phase_development(dev4, cached_phase_tables(dev4, out / "features", windows, say), windows)
    reference, candidate, mapping = phase_candidates(study, dev4)
    layout4, layout5 = cv.make_layout(dev4, study["v4"]["base"]["cv"]["folds"]), cv.make_layout(dev5, study["v4"]["base"]["cv"]["folds"])
    for a, b in ((layout4.positives, layout5.positives), (layout4.negatives, layout5.negatives)):
        if not _keys_match(a, b):
            raise ValueError("the two development frames do not hold the same rows in the same order")
    say(f"development: {len(layout4.positives)} positives, {len(layout4.negatives):,} universe rows; "
        f"v4 {len(reference.columns)} inputs, v5 {len(candidate.columns)} inputs")
    n = int(seeds if seeds is not None else study["seeds"])
    ran = 0
    for index in range(n):
        say(f"seed {index} of {n}")
        ran += run_seed(study, reference.name, reference, dev4, layout4, index, say)
        ran += run_seed(study, candidate.name, candidate, dev5, layout5, index, say)
    result = {"seeds": n, "runs_executed": ran, "seconds": time.perf_counter() - started}
    say(f"{ran} runs executed in {result['seconds']:.0f}s")
    return result


# ------------------------------------------------------------------------------------------ per-season calibration

@dataclass(frozen=True)
class Rows:
    """The rows of one population (positives or weighted universe) the evaluation reads."""
    raw: np.ndarray
    region: np.ndarray
    season: np.ndarray        # position in FL.SEASON_NAMES
    year: np.ndarray
    weight: np.ndarray


def rows_of(frame: pd.DataFrame, raw: np.ndarray, weight: np.ndarray) -> Rows:
    return Rows(np.asarray(raw, dtype=np.float64), frame["region"].to_numpy(),
                FL.season_index(frame["date"].dt.month.to_numpy()), frame["year"].to_numpy(dtype=np.int64),
                np.asarray(weight, dtype=np.float64))


def loyo_season_risk(pos: Rows, neg: Rows, regions) -> tuple[np.ndarray, np.ndarray, list[dict]]:
    """Calibrated risk of every row by the isotonic map of its region and season fitted WITHOUT its year (weighted: positives
    1, universe rows their weights). A region-season whose other years hold no positive falls back to the region's map
    over all seasons without that year; each fallback is returned."""
    risk_pos, risk_neg, fallbacks = np.full(len(pos.raw), np.nan), np.full(len(neg.raw), np.nan), []

    def fit(p_fit: np.ndarray, n_fit: np.ndarray) -> cal.MonotoneCalibrator:
        return cal.MonotoneCalibrator.fit(np.r_[pos.raw[p_fit], neg.raw[n_fit]],
                                          np.r_[np.ones(p_fit.sum()), np.zeros(n_fit.sum())],
                                          np.r_[np.ones(p_fit.sum()), neg.weight[n_fit]])

    for region in regions:
        for season in range(len(SEASONS)):
            p_rs = (pos.region == region) & (pos.season == season)
            n_rs = (neg.region == region) & (neg.season == season)
            for year in np.unique(np.r_[pos.year[p_rs], neg.year[n_rs]]):
                p_fit, n_fit = p_rs & (pos.year != year), n_rs & (neg.year != year)
                if not p_fit.any():
                    p_fit, n_fit = (pos.region == region) & (pos.year != year), (neg.region == region) & (neg.year != year)
                    fallbacks.append({"region": str(region), "season": SEASONS[season], "year": int(year)})
                calibrator = fit(p_fit, n_fit)
                p_out, n_out = p_rs & (pos.year == year), n_rs & (neg.year == year)
                risk_pos[p_out], risk_neg[n_out] = calibrator.predict(pos.raw[p_out]), calibrator.predict(neg.raw[n_out])
    if np.isnan(risk_pos).any() or np.isnan(risk_neg).any():
        raise ValueError("a row has no region-season calibration")
    return risk_pos, risk_neg, fallbacks


@dataclass(frozen=True)
class Treatment:
    """Calibrated risk of the rows and the alert flags of each level under one calibration."""
    risk_pos: np.ndarray
    risk_neg: np.ndarray
    alert_pos: dict[str, np.ndarray]
    alert_neg: dict[str, np.ndarray]


def _per_row(region: np.ndarray, by_region: dict[str, float]) -> np.ndarray:
    out = np.full(len(region), np.nan)
    for name, value in by_region.items():
        out[region == name] = value
    return out


def treatments(pos: Rows, neg: Rows, layout: cv.Layout, oof: cv.Oof, base: dict) -> tuple[dict[str, Treatment], list[dict]]:
    """The `live` and `season_loyo` treatments of one model's out-of-fold scores."""
    calibrator, thresholds = vc.derive_levels(layout, oof, base)
    regions = sorted(set(neg.region))
    live = Treatment(calibrator.predict(pos.raw, pos.region), calibrator.predict(neg.raw, neg.region),
                     {k: pos.raw >= thresholds[k]["raw"] for k in LEVELS}, {k: neg.raw >= thresholds[k]["raw"] for k in LEVELS})
    risk_pos, risk_neg, fallbacks = loyo_season_risk(pos, neg, regions)
    cut = {k: thresholds[k]["risk_by_region"] for k in LEVELS}
    season = Treatment(risk_pos, risk_neg, {k: risk_pos >= _per_row(pos.region, cut[k]) for k in LEVELS},
                       {k: risk_neg >= _per_row(neg.region, cut[k]) for k in LEVELS})
    return {"live": live, "season_loyo": season}, fallbacks


def stratum_stats(pos: Rows, neg: Rows, p: np.ndarray, n: np.ndarray, treatment: Treatment, level: str) -> dict:
    """The alerts of `level` in the rows `p` (positives) and `n` (universe): burden, hits, precision, expected over observed."""
    a_p, a_n = p & treatment.alert_pos[level], n & treatment.alert_neg[level]
    return _alert_stats(int(p.sum()), float(neg.weight[n].sum()), int(a_p.sum()), float(neg.weight[a_n].sum()),
                        float(treatment.risk_pos[a_p].sum() + (neg.weight[a_n] * treatment.risk_neg[a_n]).sum()))


def _alert_stats(positives: int, weight: float, hits: int, alert_weight: float, expected: float) -> dict:
    alert_cell_days = alert_weight + hits
    return {"positives": positives, "hits": hits, "burden": alert_weight / weight if weight else None,
            "alert_cell_days": alert_cell_days, "expected": expected,
            "precision_per_100k": 1e5 * hits / alert_cell_days if alert_cell_days else None,
            "expected_over_observed": expected / hits if hits else None}


def matched_stats(pos: Rows, neg: Rows, p: np.ndarray, n: np.ndarray, treatment: Treatment, burden: float) -> dict:
    """Rank the stratum's positives and universe rows by calibrated risk (ties by raw score) and alert the top ones whose
    universe weight stays within `burden` of the stratum's universe weight."""
    risk = np.r_[treatment.risk_pos[p], treatment.risk_neg[n]]
    raw = np.r_[pos.raw[p], neg.raw[n]]
    weight = np.r_[np.zeros(p.sum()), neg.weight[n]]
    is_positive = np.r_[np.ones(p.sum(), dtype=bool), np.zeros(n.sum(), dtype=bool)]
    order = np.lexsort((raw, risk))[::-1]
    cumulative = np.cumsum(weight[order])
    taken = int(np.searchsorted(cumulative, burden * weight.sum(), side="right"))
    kept = order[:taken]
    expected = float(risk[kept].dot(np.where(is_positive[kept], 1.0, weight[kept])))
    return _alert_stats(int(p.sum()), float(weight.sum()), int(is_positive[kept].sum()),
                        float(cumulative[taken - 1]) if taken else 0.0, expected)


def evaluate_seed(study: dict, layout: cv.Layout, oofs: dict[str, cv.Oof]) -> dict:
    """Per model: the natural alerts of both treatments in every region and season, and the alerts matched to the
    weighted universe share the reference alerts under `season_loyo` (so the comparison isolates the inputs)."""
    base = study["v4"]["base"]
    pos_weight = np.ones(len(layout.positives))
    pop, treated, fallbacks = {}, {}, {}
    for name, oof in oofs.items():
        pos, neg = rows_of(layout.positives, oof.pos, pos_weight), rows_of(layout.negatives, oof.neg, layout.neg_weight)
        pop[name] = (pos, neg)
        treated[name], fallbacks[name] = treatments(pos, neg, layout, oof, base)
    regions = sorted(set(pop[study["reference"]][1].region))
    out = {name: {"natural": {v: {} for v in ("live", "season_loyo")}, "matched": {}, "fallbacks": fallbacks[name]} for name in oofs}
    for region in regions:
        for s, season in enumerate(SEASONS):
            masks = {name: ((pos.region == region) & (pos.season == s), (neg.region == region) & (neg.season == s))
                     for name, (pos, neg) in pop.items()}
            for name, (pos, neg) in pop.items():
                p, n = masks[name]
                for variant, treatment in treated[name].items():
                    stats = {level: stratum_stats(pos, neg, p, n, treatment, level) for level in LEVELS}
                    if variant == "season_loyo":
                        stats[DECIDING_LEVEL]["by_year"] = {
                            str(year): {k: v for k, v in stratum_stats(pos, neg, p & (pos.year == year), n & (neg.year == year),
                                                                       treatment, DECIDING_LEVEL).items() if k in ("expected", "hits")}
                            for year in np.unique(neg.year[n])}
                    out[name]["natural"][variant].setdefault(region, {})[season] = stats
            ref_pos, ref_neg = pop[study["reference"]]
            ref_p, ref_n = masks[study["reference"]]
            for name, (pos, neg) in pop.items():
                p, n = masks[name]
                out[name]["matched"].setdefault(region, {})[season] = {}
                for level in LEVELS:
                    burden = out[study["reference"]]["natural"]["season_loyo"][region][season][level]["burden"]
                    out[name]["matched"][region][season][level] = {
                        "target_burden": burden, **matched_stats(pos, neg, p, n, treated[name]["season_loyo"], burden)}
    return out


def load_oof(study: dict, name: str, index: int) -> dict:
    with np.load(oof_path(study, name, index)) as stored:
        return {key: stored[key] for key in stored.files}


def seed_record(study: dict, layout: cv.Layout, index: int, say=print) -> dict:
    """The evaluation of seed `index`, kept in the output directory (the summary resumes from them)."""
    path = output_dir(study) / "eval" / f"seed_{index:02d}.json"
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    names = [study["reference"], study["candidate"]]
    stored = {name: load_oof(study, name, index) for name in names}
    oofs = {name: cv.Oof(s["pos"], s["neg"], s["matched"]) for name, s in stored.items()}
    started = time.perf_counter()
    record = {"index": index, "seed": int(stored[names[0]]["seed"]), "models": evaluate_seed(study, layout, oofs)}
    for name in names:
        record["models"][name].update(fa_at_90=float(stored[name]["fa_at_90"]), pr_auc=float(stored[name]["pr_auc"]),
                                      logloss=float(stored[name]["logloss"]), n_trees=int(stored[name]["n_trees"]),
                                      fold_best_iterations=stored[name]["fold_best_iterations"].tolist(),
                                      cv_seconds=float(stored[name]["seconds"]))
    path.parent.mkdir(parents=True, exist_ok=True)
    dump_json(path, record)
    say(f"  seed {index} evaluated in {time.perf_counter() - started:.0f}s")
    return record


# ------------------------------------------------------------------------------------------------------ the criteria

def spread(values) -> dict:
    values = np.asarray([v for v in values if v is not None], dtype=np.float64)
    if not len(values):
        return {"n": 0, "mean": None, "sd": None, "min": None, "max": None}
    return {"n": int(len(values)), "mean": float(values.mean()), "sd": float(values.std(ddof=1)) if len(values) > 1 else 0.0,
            "min": float(values.min()), "max": float(values.max())}


def evaluate_criteria(precision: dict, expected: dict, hits: dict, reference: str, candidate: str,
                      published: dict | None = None) -> list[dict]:
    """The two declared criteria on per-seed values.

    `precision[model][region]`: the June-September precision (hits per 100,000 alert cell-days) at the reference's burden,
    one value per seed. Passes when the candidate's seed mean is not below the reference's by more than the reference's own
    seed standard deviation.
    `expected[model]["<region>|<season>"]` and `hits[...]`: the summed risk of the Watch+ cell-days and the hits, per seed.
    The E/O of a model is its summed expected over its summed hits over the seeds; the criterion passes when the
    candidate's is closer to 1 than the reference's, in every region and out-of-season period. `published`
    (`{"expected": ..., "hits": ...}` of the reference as published) is reported beside and never decides."""
    rows = []
    for region in sorted(precision[reference]):
        ref, new = spread(precision[reference][region]), spread(precision[candidate][region])
        rows.append({"criterion": "monsoon_precision", "region": region, "season": MONSOON, "reference": ref, "candidate": new,
                     "margin": ref["sd"], "difference": new["mean"] - ref["mean"],
                     "passed": bool(new["mean"] >= ref["mean"] - ref["sd"])})

    def ratio(sums_expected, sums_hits):
        return float(np.sum(sums_expected) / np.sum(sums_hits)) if np.sum(sums_hits) else None

    for key in sorted(expected[reference]):
        region, season = key.split("|")
        ref = ratio(expected[reference][key], hits[reference][key])
        new = ratio(expected[candidate][key], hits[candidate][key])
        row = {"criterion": "out_of_season_eo", "region": region, "season": season, "reference_eo": ref, "candidate_eo": new,
               "passed": bool(ref is not None and new is not None and abs(new - 1) < abs(ref - 1))}
        if published is not None:
            pub = ratio(published["expected"][key], published["hits"][key])
            row.update(published_eo=pub, closer_than_published=bool(pub is not None and new is not None and abs(new - 1) < abs(pub - 1)))
        rows.append(row)
    return rows


def _by_seed(records: list[dict], pick) -> list:
    return [pick(r) for r in records]


def summarise(study: dict, say=print) -> dict:
    started = time.perf_counter()
    dev = v4_int.load_development(study["v4"], None, v4_int.declared_lag())
    layout = cv.make_layout(dev, study["v4"]["base"]["cv"]["folds"])
    del dev
    n = int(study["seeds"])
    records = [seed_record(study, layout, i, say) for i in range(n)]
    reference, candidate = study["reference"], study["candidate"]
    regions = sorted(records[0]["models"][reference]["matched"])
    strata = [f"{r}|{s}" for r in regions for s in OUT_OF_SEASON]
    models = (reference, candidate)

    def natural(record, model, variant, region, season, level="watch"):
        return record["models"][model]["natural"][variant][region][season][level]

    precision = {m: {r: _by_seed(records, lambda x, m=m, r=r: x["models"][m]["matched"][r][MONSOON][DECIDING_LEVEL]["precision_per_100k"])
                     for r in regions} for m in models}
    expected = {m: {k: _by_seed(records, lambda x, m=m, k=k: natural(x, m, "season_loyo", *k.split("|"))["expected"]) for k in strata} for m in models}
    hits = {m: {k: _by_seed(records, lambda x, m=m, k=k: natural(x, m, "season_loyo", *k.split("|"))["hits"]) for k in strata} for m in models}
    published = {"expected": {k: _by_seed(records, lambda x, k=k: natural(x, reference, "live", *k.split("|"))["expected"]) for k in strata},
                 "hits": {k: _by_seed(records, lambda x, k=k: natural(x, reference, "live", *k.split("|"))["hits"]) for k in strata}}
    criteria = evaluate_criteria(precision, expected, hits, reference, candidate, published)

    cv_table = {m: {"fa_at_90": spread([r["models"][m]["fa_at_90"] for r in records]),
                    "pr_auc": spread([r["models"][m]["pr_auc"] for r in records]),
                    "n_trees": spread([r["models"][m]["n_trees"] for r in records]),
                    "cv_seconds": float(sum(r["models"][m]["cv_seconds"] for r in records))} for m in models}
    paired = np.asarray([r["models"][candidate]["fa_at_90"] - r["models"][reference]["fa_at_90"] for r in records])
    cv_table["paired_fa_at_90_difference"] = {**spread(paired), "seeds_candidate_lower": int((paired < 0).sum())}

    detail = {}
    for region in regions:
        for season in SEASONS:
            for level in LEVELS:
                key = f"{region}|{season}|{level}"
                detail[key] = {m: {
                    "matched_precision": spread([r["models"][m]["matched"][region][season][level]["precision_per_100k"] for r in records]),
                    "matched_hits": spread([r["models"][m]["matched"][region][season][level]["hits"] for r in records]),
                    "matched_realised_burden": spread([r["models"][m]["matched"][region][season][level]["burden"] for r in records]),
                    "season_loyo": {k: spread([natural(r, m, "season_loyo", region, season, level)[k] for r in records])
                                    for k in ("burden", "hits", "precision_per_100k", "expected_over_observed")},
                    "live": {k: spread([natural(r, m, "live", region, season, level)[k] for r in records])
                             for k in ("burden", "hits", "precision_per_100k", "expected_over_observed")}}
                    for m in models}
                detail[key]["target_burden"] = spread([r["models"][reference]["matched"][region][season][level]["target_burden"] for r in records])
                detail[key]["positives"] = records[0]["models"][reference]["matched"][region][season][level]["positives"]

    by_year = {m: {k: {year: {q: float(sum(r["models"][m]["natural"]["season_loyo"][k.split("|")[0]][k.split("|")[1]][DECIDING_LEVEL]["by_year"][year][q]
                                           for r in records)) for q in ("expected", "hits")}
                       for year in records[0]["models"][m]["natural"]["season_loyo"][k.split("|")[0]][k.split("|")[1]][DECIDING_LEVEL]["by_year"]}
                   for k in strata} for m in models}
    gains = {}
    for m in models:
        stored = [load_oof(study, m, i) for i in range(n)]
        columns = [str(c) for c in stored[0]["columns"]]
        shares = np.asarray([s["gain"] / s["gain"].sum() for s in stored])
        ranks = np.asarray([(-sh).argsort().argsort() + 1 for sh in shares])
        gains[m] = {c: {"gain_share": spread(shares[:, i]), "rank": spread(ranks[:, i])} for i, c in enumerate(columns)}
    fallbacks = {m: sorted({(f["region"], f["season"], f["year"]) for r in records for f in r["models"][m]["fallbacks"]}) for m in models}

    reference_dev = json.loads((data_root() / study["reference_results"]).read_text(encoding="utf-8"))
    result = {"seeds": n, "base_seed": study["v4"]["base"]["seed"], "seed_stride": study["seed_stride"], "regions": regions,
              "deciding_level": DECIDING_LEVEL, "criteria": criteria, "passed": all(c["passed"] for c in criteria),
              "cv": cv_table, "detail": detail, "by_year": by_year, "importance": gains,
              "calibration_fallbacks": {m: [list(f) for f in v] for m, v in fallbacks.items()},
              "positives_by_region_season": {f"{r}|{s}": detail[f"{r}|{s}|watch"]["positives"] for r in regions for s in SEASONS},
              "reference_development_run_seconds": reference_dev["seconds"], "summary_seconds": time.perf_counter() - started}
    dump_json(output_dir(study) / "summary.json", result)
    for line in criteria_lines(result):
        say(line)
    return result


def criteria_lines(result: dict) -> list[str]:
    lines = []
    for c in result["criteria"]:
        verdict = "PASS" if c["passed"] else "FAIL"
        if c["criterion"] == "monsoon_precision":
            lines.append(f"{verdict}  Jun-Sep precision at the reference's Watch+ burden, {c['region']}: v5 {c['candidate']['mean']:.3f} against v4 "
                         f"{c['reference']['mean']:.3f} hits per 100k alert cell-days (seed sd of v4 {c['reference']['sd']:.3f})")
        else:
            lines.append(f"{verdict}  E/O at Watch+, {c['region']} {c['season']}: v5 {_f(c['candidate_eo'])} against v4 {_f(c['reference_eo'])}"
                         f" (v4 as published {_f(c.get('published_eo'))})")
    lines.append(f"{'PASS' if result['passed'] else 'FAIL'}  all declared criteria")
    return lines


def _f(x, digits: int = 2) -> str:
    return "n/a" if x is None else f"{x:.{digits}f}"


# -------------------------------------------------------------------------------------------------------- the report

def _answer_section(study: dict, result: dict) -> list[str]:
    spec = study["spec"]
    lines = ["# Stage 3: v5, phase-split inputs and per-season calibration (phase 9, development)", "",
             f"Resume: `python -m aetherguard.hazard.v5_phase dev` (skips every finished seed; then `summarise` and `report`). "
             f"Log: `data/processed/hazard/{study['output_dir']}/run.log`. Spec: `{spec}`, stage 3. Development years 2007-2017 "
             "only; no held-out year, no 2018-2025 panel is read or scored.", "",
             "## Answer", "",
             f"{'All' if result['passed'] else 'Not all'} declared criteria pass ({sum(c['passed'] for c in result['criteria'])} of "
             f"{len(result['criteria'])}). No held-out look was taken.", ""]
    lines += ["| criterion | region | season | v4 | v5 | verdict |", "|---|---|---|---|---|---|"]
    for c in result["criteria"]:
        if c["criterion"] == "monsoon_precision":
            lines.append(f"| precision at v4's Watch+ burden (hits per 100k) | {REGION_TEXT[c['region']]} | {SEASON_TEXT[c['season']]} | "
                         f"{_f(c['reference']['mean'], 3)} (sd {_f(c['reference']['sd'], 3)}) | {_f(c['candidate']['mean'], 3)} "
                         f"(sd {_f(c['candidate']['sd'], 3)}) | {'PASS' if c['passed'] else 'FAIL'} |")
        else:
            lines.append(f"| E/O at Watch+ | {REGION_TEXT[c['region']]} | {SEASON_TEXT[c['season']]} | {_f(c['reference_eo'])} | "
                         f"{_f(c['candidate_eo'])} | {'PASS' if c['passed'] else 'FAIL'} |")
    lines += ["", "Both models carry the per-season leave-one-year-out calibration, so the comparison isolates the inputs. Beside it, "
              "E/O of v4 as published (one isotonic map per region over all months, in-sample): "
              + ", ".join(f"{REGION_TEXT[c['region']]} {SEASON_TEXT[c['season']]} {_f(c['published_eo'])}"
                          f"{' (v5 closer)' if c['closer_than_published'] else ' (v5 not closer)'}"
                          for c in result["criteria"] if c["criterion"] == "out_of_season_eo") + ".", ""]
    return lines


def _run_section(result: dict) -> list[str]:
    lines = ["## What was run", "",
             f"{result['seeds']} seeds of year-blocked cross-validation 2007-2017 per model (base seed {result['base_seed']} plus "
             f"{result['seed_stride']} per seed; seed 0 of v4 reproduces its development run), v4's frozen folds, hyper-parameters, "
             "negative mix and tree rule, `hazard.cv.run_cv`, the pooled-OOF metrics of `hazard.metrics`. Per seed and model the raw "
             "out-of-fold scores are calibrated two ways:", "",
             "- as published: per-region isotonic on all months, fitted on all development years (in-sample); the alert thresholds are "
             "that model's published ones.",
             "- per season: isotonic per region and season (Jun-Sep, Oct-Dec, Jan-May), the map applied to a year fitted without "
             "that year; the alert thresholds are the model's published risk thresholds (`risk_by_region`).", "",
             "Metrics. Burden of an alert = the weighted universe share it covers in the stratum. Precision = hits per 100,000 alert "
             "cell-days. E/O = the summed calibrated risk of the alert cell-days over the hits (1 = calibrated). Hits are development "
             "positive cell-days (every month, 789 in all). June-September precision is taken at the Watch+ burden of v4 under the "
             "per-season calibration: each model's rows of the stratum are ranked by its calibrated risk, ties by raw score, and cut "
             "to that weighted universe share. \"Beyond the seed spread\" is read as: v5's seed mean is below v4's by more than "
             "the seed standard deviation of v4. The E/O of a model is its summed expected over its summed hits across the seeds.", ""]
    return lines


def _cv_section(result: dict, reference: str, candidate: str) -> list[str]:
    ref_cv, new_cv, diff = result["cv"][reference], result["cv"][candidate], result["cv"]["paired_fa_at_90_difference"]
    lines = ["## Cross-validation (pooled OOF, all months)", "",
             "| model | FA@90 mean (sd) over seeds | PR-AUC mean | trees mean |", "|---|---|---|---|",
             f"| v4 | {_f(ref_cv['fa_at_90']['mean'], 4)} ({_f(ref_cv['fa_at_90']['sd'], 4)}) | {_f(ref_cv['pr_auc']['mean'], 4)} | {_f(ref_cv['n_trees']['mean'], 0)} |",
             f"| v5 | {_f(new_cv['fa_at_90']['mean'], 4)} ({_f(new_cv['fa_at_90']['sd'], 4)}) | {_f(new_cv['pr_auc']['mean'], 4)} | {_f(new_cv['n_trees']['mean'], 0)} |", "",
             f"FA@90 is a false-alarm share (lower is better). v5 minus v4 per seed: mean {_f(diff['mean'], 4)}, sd {_f(diff['sd'], 4)}; "
             f"v5 lower in {diff['seeds_candidate_lower']} of {result['seeds']} seeds. This is not one of the declared criteria.", ""]
    return lines


def _mapping_and_checks_section(mapping: list[dict], checks: dict) -> list[str]:
    lines = ["## Input mapping (v4 input, v5 input, monotone constraint)", "", "| v4 input | v5 input | constraint |", "|---|---|---|"]
    names = {1: "non-decreasing", -1: "non-increasing", 0: "none"}
    lines += [f"| {m['v4'] or '(new)'} | {m['v5']} | {names[m['constraint']]} |" for m in mapping]
    lines += ["", "Unchanged: the ten `stat_*` terrain inputs, the six `iint_*` intensity inputs (their phase split needs the half-hourly "
              "probability, which is not in the store) and the nine static susceptibility inputs. `irain_*` is the whole of v4's "
              "IMERG-daily family: v4 holds no `iapi_*`, `inbr_*` or `iclim_*` input.", ""]
    eq = checks["equivalence"]
    lines += ["## Checks before training", "",
              f"- p forced to 100: the 16 liquid inputs equal v4's `irain_*` inputs bit for bit on {eq['samples']['rows']:,} development "
              f"samples and {eq['universe_draw']['rows']:,} drawn universe rows (NaN mismatches {eq['samples']['nan_mismatches']} and "
              f"{eq['universe_draw']['nan_mismatches']}); the solid inputs are zero there.",
              "- liquid + solid = total on the real probabilities (development samples; float32 sums, tolerance "
              f"{checks['tolerance']:g} relative to max(total, 1 mm)): " + "; ".join(
                  f"{n} days max relative difference {s['max_relative_difference']:.1e}, liquid share of the total rain {s['liquid_share_of_total']:.1%}"
                  for n, s in checks["sums_on_samples"].items()) + ".", ""]
    return lines


def _out_of_season_section(result: dict, reference: str, candidate: str) -> list[str]:
    lines = ["## Out-of-season detection at matched burden (not deciding)", "",
             "Development positives alerted at Watch+ when each model is cut to v4's per-season Watch+ burden of the stratum "
             "(seed mean).", "", "| region | season | positives | burden | v4 hits | v5 hits | v4 precision | v5 precision |", "|---|---|---|---|---|---|---|---|"]
    for region in result["regions"]:
        for season in OUT_OF_SEASON:
            d = result["detail"][f"{region}|{season}|watch"]
            lines.append(f"| {REGION_TEXT[region]} | {SEASON_TEXT[season]} | {d['positives']} | {_f(100 * d['target_burden']['mean'], 2)}% | "
                         f"{_f(d[reference]['matched_hits']['mean'], 1)} | {_f(d[candidate]['matched_hits']['mean'], 1)} | "
                         f"{_f(d[reference]['matched_precision']['mean'], 2)} | {_f(d[candidate]['matched_precision']['mean'], 2)} |")
    return lines


def _season_section(result: dict, reference: str, candidate: str) -> list[str]:
    lines = ["", "## Per region and season (seed means; per-season calibration unless noted)", "",
             "| region | season | level | v4 burden | v5 burden | v4 E/O | v5 E/O | v4 E/O as published | v5 E/O as published |",
             "|---|---|---|---|---|---|---|---|---|"]
    for region in result["regions"]:
        for season in SEASONS:
            for level, text in LEVELS.items():
                d = result["detail"][f"{region}|{season}|{level}"]
                lines.append(f"| {REGION_TEXT[region]} | {SEASON_TEXT[season]} | {text} | "
                             f"{_f(100 * d[reference]['season_loyo']['burden']['mean'], 2)}% | {_f(100 * d[candidate]['season_loyo']['burden']['mean'], 2)}% | "
                             f"{_f(d[reference]['season_loyo']['expected_over_observed']['mean'])} | {_f(d[candidate]['season_loyo']['expected_over_observed']['mean'])} | "
                             f"{_f(d[reference]['live']['expected_over_observed']['mean'])} | {_f(d[candidate]['live']['expected_over_observed']['mean'])} |")
    return lines


def _by_year_section(result: dict, reference: str, candidate: str) -> list[str]:
    lines = ["", "## Where the out-of-season E/O comes from (not deciding)", "",
             "Summed over the seeds, per left-out year: expected events of the Watch+ cell-days / hits, under the per-season "
             "leave-one-year-out calibration. The E/O of the criteria is the column totals' ratio.", ""]
    for key in result["by_year"][reference]:
        region, season = key.split("|")
        years = sorted(result["by_year"][reference][key])
        lines += [f"{REGION_TEXT[region]}, {SEASON_TEXT[season]}:", "", "| model | " + " | ".join(years) + " |", "|---|" + "---|" * len(years)]
        for m, label in ((reference, "v4"), (candidate, "v5")):
            lines.append(f"| {label} | " + " | ".join(f"{result['by_year'][m][key][y]['expected']:.0f} / {result['by_year'][m][key][y]['hits']:.0f}" for y in years) + " |")
        lines.append("")
    top = [max(v["expected"] for v in result["by_year"][m][k].values()) / sum(v["expected"] for v in result["by_year"][m][k].values())
           for m in (reference, candidate) for k in result["by_year"][m]]
    lines += [f"In each stratum and model the single largest left-out year carries {min(top):.0%} to {max(top):.0%} of the expected "
              "events, so the E/O of these criteria rests on a few years; why those years are large was not diagnosed.", ""]
    return lines


def _solid_section(result: dict, candidate: str, mapping: list[dict]) -> list[str]:
    solid = [m["v5"] for m in mapping if m["v4"] is None]
    lines = ["", "## Solid inputs in v5 (not deciding)", "",
             "Gain share of a full-data refit at each seed (share of the model's total split gain), mean (sd) and mean rank among "
             f"{len(result['importance'][candidate])} inputs.", "", "| input | gain share | rank |", "|---|---|---|"]
    for name in solid:
        g = result["importance"][candidate][name]
        lines.append(f"| {name} | {_f(100 * g['gain_share']['mean'], 2)}% ({_f(100 * g['gain_share']['sd'], 2)}) | {_f(g['rank']['mean'], 1)} |")
    return lines


def _notes_section(result: dict, reference: str, candidate: str) -> list[str]:
    ref_cv, new_cv = result["cv"][reference], result["cv"][candidate]
    fallbacks = result["calibration_fallbacks"]
    lines = ["", "## Notes", "",
             "- Positives per region and season (development): " + "; ".join(
                 f"{REGION_TEXT[k.split('|')[0]]} {SEASON_TEXT[k.split('|')[1]]} {v}" for k, v in result["positives_by_region_season"].items()) + ".",
             "- Calibration fallbacks (a region-season whose other years hold no positive, calibrated by the region's all-season map without "
             f"that year): v4 {len(fallbacks[reference])}, v5 {len(fallbacks[candidate])}."
             + (" " + "; ".join(f"{r} {SEASON_TEXT[s]} {y}" for r, s, y in fallbacks[candidate]) if fallbacks[candidate] else ""),
             "- The published alert thresholds were derived on all development years, so the per-season treatment is leave-one-year-out "
             "in its calibration maps only, for both models alike.",
             f"- Runtime: v4's own development run took {result['reference_development_run_seconds']:.0f} s for two models at one seed. "
             f"Here {result['seeds']} seeds of v4 took {ref_cv['cv_seconds']:.0f} s of cross-validation and of v5 {new_cv['cv_seconds']:.0f} s.", ""]
    return lines


def markdown(study: dict, result: dict, checks: dict, mapping: list[dict]) -> str:
    reference, candidate = study["reference"], study["candidate"]
    lines = _answer_section(study, result)
    lines += _run_section(result)
    lines += _cv_section(result, reference, candidate)
    lines += _mapping_and_checks_section(mapping, checks)
    lines += _out_of_season_section(result, reference, candidate)
    lines += _season_section(result, reference, candidate)
    lines += _by_year_section(result, reference, candidate)
    lines += _solid_section(result, candidate, mapping)
    lines += _notes_section(result, reference, candidate)
    return "\n".join(lines)


def build_report(study: dict, say=print) -> dict:
    out = output_dir(study)
    result = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    checks = json.loads((out / "check.json").read_text(encoding="utf-8"))
    dev = v4_int.load_development(study["v4"], None, v4_int.declared_lag())
    mapping = phase_candidates(study, dev)[2]
    reports = PROJECT_ROOT / "reports"
    stem = study["report_stem"]
    (reports / f"{stem}.md").write_text(markdown(study, result, checks, mapping), encoding="utf-8", newline="\n")
    dump_json(reports / f"{stem}.json", {"spec": study["spec"], "mapping": mapping, "checks": checks, **result})
    say(f"wrote reports/{stem}.md and .json")
    return result


# ------------------------------------------------------------------------------------------------------------- CLI

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Stage 3 (development): v5, phase-split inputs and per-season calibration.")
    parser.add_argument("stage", choices=("check", "dev", "summarise", "report"))
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--seeds", type=int, help="dev: run only this many seeds (a smoke run)")
    args = parser.parse_args(argv)
    study = load_study(args.config)
    if args.stage == "check":
        check(study)
    elif args.stage == "dev":
        run_dev(study, args.seeds)
    elif args.stage == "summarise":
        summarise(study)
    else:
        build_report(study)
    return 0


if __name__ == "__main__":
    sys.exit(main())
