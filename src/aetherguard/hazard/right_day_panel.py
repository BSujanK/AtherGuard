"""Every day of 2007-2017 at a random sample of scored places and at every event place, with out-of-fold scores
(docs/superpowers/specs/2026-12-27-aetherguard-right-day.md section 10.2).

    python -m aetherguard.hazard.right_day_panel              # one parquet of inputs and one npz of scores per year (resumable)

Arrays are (place, day): the sampled places first, then the event places.
"""
from __future__ import annotations

import sys
import time

import lightgbm as lgb
import numpy as np
import pandas as pd

from ..features import imerg_build
from ..features import imerg_features as F
from ..features import imerg_intensity as ii
from ..ingest.imerg import ImergStore
from ..live import backtest
from . import model as hm
from . import right_day as rd

PLACES = 2000
PLACE_SEED = 20261228
YEARS = range(rd.FIRST_DAY.year, rd.LAST_DAY.year + 1)


def panel_places(events: pd.DataFrame, cells: pd.DataFrame, n: int = PLACES, seed: int = PLACE_SEED) -> pd.DataFrame:
    """`n` random scored cells, each region by its share, with `weight` = cells they stand for; then the event cells, weight 0."""
    rng = np.random.default_rng(seed)
    parts = []
    for region, group in cells.groupby("region"):
        size = round(n * len(group) / len(cells))
        picked = np.sort(rng.choice(group["cell_id"].to_numpy(dtype=np.int64), size, replace=False))
        parts.append(pd.DataFrame({"cell_id": picked, "terrain_cell_id": picked, "region": region, "weight": len(group) / size}))
    own = events[["cell_id", "terrain_cell_id", "region"]].drop_duplicates().sort_values(["cell_id", "terrain_cell_id"])
    return pd.concat([*parts, own.assign(weight=0.0)], ignore_index=True)


def folder():
    return rd.output_dir() / "panel"


def year_frame(places: pd.DataFrame, year: int) -> pd.DataFrame:
    days = pd.date_range(f"{year}-01-01", f"{year}-12-31")
    frame = places.loc[places.index.repeat(len(days)), ["cell_id", "terrain_cell_id"]].reset_index(drop=True)
    frame["date"] = np.tile(days.to_numpy(), len(places))
    return frame


def build_inputs(places: pd.DataFrame, columns: list[str], lag: int, say=print) -> None:
    inputs = imerg_build.default_inputs()
    store = ImergStore(inputs.index_path.parent, run="late")
    clim = backtest.default_clim({}, store, F.cell_pixels(np.unique(places["cell_id"])), folder() / "imerg_climatology.npz")
    loader, terrain = ii.DayLoader(ii.default_root()), rd.terrain_inputs()
    for year in YEARS:
        path = folder() / f"inputs_{year}.parquet"
        if path.is_file():
            continue
        started = time.perf_counter()
        table = rd.add_inputs(year_frame(places, year), store, clim, loader, lag, terrain)[columns]
        part = path.with_suffix(".part")
        table.to_parquet(part, index=False)
        part.replace(path)
        say(f"{year}: {len(table):,} rows, {time.perf_counter() - started:.0f}s")


def seed_mean(name: str, fold: int, x: np.ndarray) -> np.ndarray:
    models = [lgb.Booster(model_file=rd.booster_path(name, s, fold)) for s in range(rd.SEEDS)]
    return np.mean([m.predict(x, raw_score=True) for m in models], axis=0).astype(np.float32)


def score_year(year: int, folds: list[list[int]], columns: list[str], n_places: int, say=print) -> None:
    """`pooled` out of fold, and `conditional` of every fold's model: a fold's normal days come from the years its model may see."""
    path = folder() / f"scores_{year}.npz"
    if path.is_file():
        return
    started = time.perf_counter()
    x = hm.feature_matrix(pd.read_parquet(folder() / f"inputs_{year}.parquet"), columns)
    own = next(k for k, block in enumerate(folds) if year in block)
    pooled = seed_mean("pooled", own, x).reshape(n_places, -1)
    conditional = np.stack([seed_mean("conditional", k, x).reshape(n_places, -1) for k in range(len(folds))])
    np.savez(path, pooled=pooled, conditional=conditional)
    say(f"{year}: scored in {time.perf_counter() - started:.0f}s")


def main() -> int:
    folder().mkdir(parents=True, exist_ok=True)
    study, _, columns, _, lag = rd.load_study()
    events = pd.read_parquet(rd.output_dir() / "events.parquet")
    places = panel_places(events[events["source"] != "bipad_nepal"], rd.scored_cells())
    places.to_parquet(folder() / "places.parquet", index=False)
    build_inputs(places, columns, lag)
    for year in YEARS:
        score_year(year, study["base"]["cv"]["folds"], columns, len(places))
    return 0


if __name__ == "__main__":
    sys.exit(main())
