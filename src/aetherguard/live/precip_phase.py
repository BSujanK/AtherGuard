"""How much of the last 7 days' precipitation was snow, per cell (stage 6b of docs/superpowers/specs/2026-12-12-aetherguard-year-round-trust.md).

The alert chain reads IMERG precipitation as rain. In the western Himalaya from October to May much of it is snow, and
fresh snow rarely triggers a landslide when it falls. This step measures, for lead 0, the part of each cell's 7-day
precipitation that IMERG's daily `probabilityLiquidPrecipitation` calls liquid. It changes no level, risk or existing
file: its output is `precip_phase.parquet` beside the run's tables and the `precip_phase` block of run.json.

    acc_7    = sum_d w_d x_d                  UTC days D-7..D, w = 0.875, 1 (x6), 0.125: the run's `irain_acc_7`
    liquid_7 = sum_d w_d x_d p_d / 100        p_d the liquid percent of the IMERG run (Late or Early) that supplied x_d
    liquid_share_7 = liquid_7 / acc_7         NaN under `min_acc_mm`, or when a day with x_d > 0 has no p_d

`x` is the run's own `LiveRainView` series. UTC day D (GFS tail or persistence) has no phase and takes the phase of D-1.
A cell is "mostly snow" when its liquid share is below `mostly_snow_liquid_share_below`. `acc_check_max_abs_mm`, the
largest difference to `irain_acc_7`, is recorded and never stops the run. Any exception gives `status: failed` and no
file; the run publishes as before.

Configuration: the `precip_phase` block of configs/live_run.yaml.
"""
from __future__ import annotations

import logging
import os
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from ..alerts import levels as lv
from ..features import imerg_features as F
from ..ingest import imerg as imerg_grid
from ..ingest.align import IMD_SHARE_OF_CURRENT_UTC_DAY, IMD_SHARE_OF_PREVIOUS_UTC_DAY
from ..ingest.imerg_phase import PhaseStore
from .sources import describe_error, project_path

log = logging.getLogger("aetherguard.live")

KEY = "precip_phase"
FILE = "precip_phase.parquet"
SOURCE = "NASA GPM IMERG V07 probabilityLiquidPrecipitation, daily, same run as the precipitation (ingest.imerg_phase)"
WINDOW_DAYS = 7
WEIGHTS = np.array([IMD_SHARE_OF_PREVIOUS_UTC_DAY, *[1.0] * (WINDOW_DAYS - 1), IMD_SHARE_OF_CURRENT_UTC_DAY])
RUNS = ("late", "early")
LEVELS = (1, 2, 3)


def compute(x: np.ndarray, p: np.ndarray, min_acc_mm: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(acc_7, liquid_7, liquid_share_7) float64 (n,) of cells whose UTC days D-7..D are the columns of `x` (mm, NaN for
    a missing day) and `p` (liquid percent, NaN for a missing phase; column D already holds D-1's phase)."""
    x, p = np.asarray(x, dtype=np.float64), np.asarray(p, dtype=np.float64)
    acc = (WEIGHTS * x).sum(axis=1)
    liquid = (WEIGHTS * np.where(x > 0, x * p / 100.0, 0.0)).sum(axis=1)
    liquid[np.isnan(acc)] = np.nan
    share = np.full(len(acc), np.nan)
    enough = acc >= min_acc_mm
    share[enough] = liquid[enough] / acc[enough]
    return acc, liquid, share


def _level_counts(levels: np.ndarray, share: np.ndarray, below: float) -> dict:
    out = {}
    for level in LEVELS:
        here = share[levels == level]
        known = here[np.isfinite(here)]
        out[lv.LEVEL_NAMES[level]] = {"cells": int(len(here)), "with_share": int(len(known)),
                                      "mostly_snow": int((known < below).sum()),
                                      "median_liquid_share": round(float(np.median(known)), 3) if len(known) else None}
    return out


def _measure(day: date, view, stores: dict, cells: pd.DataFrame, irain: pd.DataFrame, alerts: pd.DataFrame, block: dict,
            run_dir: Path) -> dict:
    min_acc, below = float(block["min_acc_mm"]), float(block["mostly_snow_liquid_share_below"])
    first = day - timedelta(days=WINDOW_DAYS)
    days = [first + timedelta(days=k) for k in range(WINDOW_DAYS + 1)]
    runs = [view.run_of(d) for d in days[:-1]]
    for run in RUNS:
        have = set(stores[run].dates())
        todo = [d for d, r in zip(days, runs) if r == run and d not in have]
        if todo:
            stores[run].update(todo)
    flat = F.cell_pixels(cells["cell_id"].to_numpy(dtype=np.int64))
    inside = flat >= 0
    rows, cols = flat[inside] // imerg_grid.COLS, flat[inside] % imerg_grid.COLS
    x = np.full((len(cells), WINDOW_DAYS + 1), np.nan)
    p = np.full_like(x, np.nan)
    x[inside] = view.gather(rows, cols, first, WINDOW_DAYS + 1)
    for run in RUNS:
        liquid = stores[run].gather(rows, cols, first, WINDOW_DAYS)
        for k in (k for k, r in enumerate(runs) if r == run):
            p[inside, k] = liquid[:, k]
    p[:, WINDOW_DAYS] = p[:, WINDOW_DAYS - 1]
    acc, liquid, share = compute(x, p, min_acc)
    both = np.isfinite(acc) & np.isfinite(irain["irain_acc_7"].to_numpy(dtype=np.float64))
    frame = pd.DataFrame({"cell_id": cells["cell_id"].to_numpy(dtype=np.int64), "acc_7": acc.astype(np.float32),
                          "liquid_7": liquid.astype(np.float32), "liquid_share_7": share.astype(np.float32)})
    part = run_dir / (FILE + ".part")
    frame.to_parquet(part, index=False, compression="snappy")
    os.replace(part, run_dir / FILE)
    levels = alerts.set_index("cell_id")["level"].reindex(frame["cell_id"]).to_numpy()
    return {"status": "ok", "reason": None, "source": SOURCE, "products": {d.isoformat(): view.product(d) for d in days},
            "day_d_phase_from": days[-2].isoformat(), "min_acc_mm": min_acc, "mostly_snow_liquid_share_below": below,
            "acc_check_max_abs_mm": (round(float(np.abs(acc[both] - irain["irain_acc_7"].to_numpy(dtype=np.float64)[both]).max()), 6)
                                     if both.any() else None),
            "cells_with_share": int(np.isfinite(share).sum()), "by_level": _level_counts(levels, share, below)}


def step(day: date, cfg: dict, stores: dict | None, view, cells: pd.DataFrame, irain: pd.DataFrame, alerts: pd.DataFrame,
         run_dir: Path) -> dict:
    """The run.json `precip_phase` record of the run of `day`; writes `<run_dir>/precip_phase.parquet` when it is ok.

    `stores` maps `late` / `early` to an object with `dates()`, `update(days)` and `gather(rows, cols, first_day, length)`
    (`PhaseStore`); None builds the stores of `imerg.processed_dir`. Never raises: a failure is the record.
    """
    block = cfg.get(KEY) or {}
    (run_dir / FILE).unlink(missing_ok=True)
    if not block.get("enabled"):
        return {"status": "disabled", "reason": f"`{KEY}.enabled` is not true in configs/live_run.yaml"}
    own = stores is None
    try:
        if own:
            stores = {run: PhaseStore(project_path(cfg["imerg"]["processed_dir"]), run) for run in RUNS}
        return _measure(day, view, stores, cells, irain, alerts, block, run_dir)
    except Exception as exc:    # the phase is a side output: whatever goes wrong, the run publishes as before
        log.warning("precipitation phase of %s failed: %s", day, describe_error(exc))
        (run_dir / FILE).unlink(missing_ok=True)
        return {"status": "failed", "reason": describe_error(exc)}
    finally:
        if own and stores is not None:
            for store in stores.values():
                store.close()
