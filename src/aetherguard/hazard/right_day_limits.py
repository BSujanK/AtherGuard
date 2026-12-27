"""What limits the day: the conditional model with one added input group at a time
(docs/superpowers/specs/2026-12-27-aetherguard-right-day.md section 10.1).

    python -m aetherguard.hazard.right_day_limits             # out-of-fold scores of every group and seed, then reports/phase11_right_day_limits.{md,json}
"""
from __future__ import annotations

import json
import sys

import numpy as np
import pandas as pd

from ..config import PROJECT_ROOT
from ..features import imerg_build
from ..features import imerg_features as F
from ..features import imerg_intensity as ii
from ..features import sources as fs
from ..ingest.imerg import ImergStore
from ..live import backtest
from ..verify import case_crossover as cc
from . import model as hm
from . import right_day as rd
from . import v4_int, v6_gauge
from .right_day_report import BOOT_SEED, N_BOOT

AFTER = "after_acc_1"
AREA = [*(f"inbr_{s}_acc_{n}" for s in ("max", "mean") for n in F.NBR_WINDOWS), *(f"iapi_{round(k * 100)}" for k in F.API_DECAYS)]
SAME_DAY = [f"{c}_same_day" for c in ii.feature_names()]
GROUPS = {"after": ([AFTER], [1]), "intensity": (SAME_DAY, [1] * len(SAME_DAY)), "area": (AREA, [1] * len(AREA)),
          "gauge": (v6_gauge.COLUMNS, [*([1] * len(v6_gauge.ACC)), 0])}
LEVEL = 1 - 0.05 / len(GROUPS)


def extra_inputs(month: pd.DataFrame) -> pd.DataFrame:
    """The added columns for the place-month rows. The IMD day of date D ends at 08:30 IST on D, so the rain after that hour is the
    one-day total of D + 1; it is left empty for the last development day."""
    inputs = imerg_build.default_inputs()
    store = ImergStore(inputs.index_path.parent, run="late")
    pixels = F.cell_pixels(np.unique(month["cell_id"].to_numpy()))
    clim = backtest.default_clim({}, store, pixels, rd.output_dir() / "imerg_climatology.npz")
    later = month[["cell_id", "date"]].assign(date=month["date"] + pd.Timedelta(days=1))
    after = F.build_imerg_features(later, store, clim)["irain_acc_1"].where(later["date"] <= rd.LAST_DAY)
    same_day = ii.frame_features(month, ii.DayLoader(ii.default_root()), 0).set_axis(SAME_DAY, axis=1)
    gauge = v6_gauge.gauge_features(month, fs.load_imd(inputs.index_path.parent), store)
    return pd.concat([after.rename(AFTER), same_day, gauge], axis=1)


def group_scores(name: str, seed: int, month: pd.DataFrame, study: dict, columns: list[str], constraints: list[int]) -> np.ndarray:
    """Out-of-fold scores of the conditional model with group `name` added; same rows, folds, seeds and tree choice as `fit_seed`."""
    extra, signs = GROUPS[name]
    columns, constraints = [*columns, *extra], [*constraints, *signs]
    settings, hp, folds = study["base"]["training"], v4_int.frozen_selection(study)["hp"], study["base"]["cv"]["folds"]
    year = month["date"].dt.year
    out = np.full(len(month), np.nan)
    for k, block in enumerate(folds):
        inner_years = folds[(k + 1) % len(folds)]
        model_seed = study["base"]["seed"] + rd.SEED_STEP * seed + k
        fit, inner, outer = (month[m].reset_index(drop=True) for m in
                             (~year.isin([*block, *inner_years]), year.isin(inner_years), ~year.isin(block)))
        chosen = rd.boost(fit, inner, columns, constraints, hp, model_seed, settings, True, settings["max_rounds"]).best_iteration
        booster = rd.boost(outer, None, columns, constraints, hp, model_seed, settings, True, chosen)
        rows = np.flatnonzero(year.isin(block))
        out[rows] = booster.predict(hm.feature_matrix(month.iloc[rows], columns), raw_score=True)
    return out


def markdown(result: dict) -> str:
    lines = ["# What limits the choice of the day", "",
             ("Written by `python -m aetherguard.hazard.right_day_limits`. The conditional model with one added input group at a time, "
             "development years only (docs/superpowers/specs/2026-12-27-aetherguard-right-day.md, section 10.1). Intervals: "
             f"{result['level']:.2%}, storm clusters. `after` is the rain of the 24 hours after 08:30 IST on the slide's date: an upper bound, "
             "not an input that a warning could have had."), "",
             "| Added inputs | T-AUC | Minus the conditional model |", "|---|---|---|"]
    lines += [f"| {name} | {e['t_auc']:.4f} | {e['gain']['mean']:+.4f} [{e['gain']['low']:+.4f}, {e['gain']['high']:+.4f}] |"
              for name, e in result["groups"].items()]
    return "\n".join(lines) + "\n"


def build() -> dict:
    root = rd.output_dir()
    month = pd.read_parquet(root / "month.parquet")
    month = month[month["source"] != "bipad_nepal"].reset_index(drop=True)
    path = root / "extra_inputs.parquet"
    if not path.is_file():
        extra_inputs(month).to_parquet(path, index=False)
    month = pd.concat([month, pd.read_parquet(path)], axis=1)
    study, _, columns, constraints, _ = rd.load_study()
    events = pd.read_parquet(root / "events.parquet").set_index("event").loc[np.unique(month["event"])]
    draws = cc.cluster_draws(events["storm"].to_numpy(), N_BOOT, BOOT_SEED)
    base = np.mean([np.load(root / f"scores_seed{s}.npz")["conditional__month"] for s in range(rd.SEEDS)], axis=0)
    base_shares = cc.rank_shares(base, month["label"], month["event"])[1]
    groups = {}
    for name in GROUPS:
        stored = root / f"limits_{name}.npy"
        if not stored.is_file():
            np.save(stored, np.mean([group_scores(name, s, month, study, columns, constraints) for s in range(rd.SEEDS)], axis=0))
        shares = cc.rank_shares(np.load(stored), month["label"], month["event"])[1]
        groups[name] = {"t_auc": float(shares.mean()), "gain": cc.mean_interval(shares - base_shares, draws, LEVEL)}
    return {"events": len(events), "level": LEVEL, "conditional_t_auc": float(base_shares.mean()), "groups": groups}


def main() -> int:
    result = build()
    stem = PROJECT_ROOT / "reports" / "phase11_right_day_limits"
    stem.with_suffix(".json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8", newline="\n")
    stem.with_suffix(".md").write_text(markdown(result), encoding="utf-8", newline="\n")
    print(markdown(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
