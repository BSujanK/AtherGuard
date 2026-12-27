"""Does the model know the day? Case-crossover evaluation and training on the 2007-2017 development events
(docs/superpowers/specs/2026-12-27-aetherguard-right-day.md, written before any result).

    python -m aetherguard.hazard.right_day tables             # events, place-month referents, same-day cells; reads no score
    python -m aetherguard.hazard.right_day fit --seed 0       # out-of-fold scores of every model for one seed (resumable)
    python -m aetherguard.hazard.right_day_report             # reports/phase11_right_day.{md,json}

A stratum is one event with the other days of its calendar month at the same cell. Each table row carries the 41 inputs of v4,
built by the code that built v4's training rows. No row dated outside 2007-2017 is read.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd

from ..config import data_root
from ..features import imerg_build
from ..features import imerg_features as F
from ..features import imerg_intensity as ii
from ..features import static_w5 as sw
from ..features.compute import STAT_COLUMNS
from ..features.sampling import EventBuffer
from ..ingest.imerg import ImergStore
from ..live import backtest
from ..verify.assembly import storm_clusters
from . import cv, v4_int
from . import data as hd
from . import model as hm

STUDY = "configs/hazard_v4.yaml"
FIRST_DAY, LAST_DAY = pd.Timestamp("2007-01-01"), pd.Timestamp("2017-12-31")
SPACE_CELLS = 200
SPACE_SEED = 20261227
SEEDS = 5
FULL_MIX = "matched_plus_universe"
SEED_STEP = 1000
RAIN_RULES = {"rain1": "irain_acc_1", "rain3": "irain_acc_3", "rain7": "irain_acc_7", "rain3_clim": "irain_acc3_vs_clim"}
FITTED = ("calendar_map", "pooled", "within_bce", "conditional", "clogit")
RIDGES = (0.1, 1.0, 10.0, 100.0, 1000.0)


def output_dir() -> Path:
    return data_root() / "processed" / "hazard" / "right_day"


def booster_path(name: str, seed: int, fold: int, tag: str = "", folder: Path | None = None) -> Path:
    return (folder or output_dir()) / "boosters" / f"{name}{tag}_seed{seed}_fold{fold}.txt"


# --------------------------------------------------------------------------------------------- events and referents

def collect_events(positives: pd.DataFrame, added: pd.DataFrame, cells: pd.DataFrame) -> pd.DataFrame:
    """One row per event cell-day: the frozen positives, then the added records in scored cells. `source` keeps them apart."""
    frozen = positives[["cell_id", "terrain_cell_id", "date", "region"]].assign(source="frozen")
    extra = added[added["cell_id"].isin(cells["cell_id"])]
    extra = extra[["cell_id", "date", "region", "source"]].assign(terrain_cell_id=extra["cell_id"])
    events = pd.concat([frozen, extra], ignore_index=True).astype({"cell_id": np.int64, "terrain_cell_id": np.int64})
    events = events.drop_duplicates(["cell_id", "date"]).sort_values(["date", "cell_id"]).reset_index(drop=True)
    if not events["date"].between(FIRST_DAY, LAST_DAY).all():
        raise ValueError("an event lies outside the development period")
    events["event"] = np.arange(len(events))
    events["storm"] = storm_clusters(events["event"].to_numpy(), events["cell_id"].to_numpy(), events["date"])
    return events


def month_days(events: pd.DataFrame) -> pd.DataFrame:
    """Every day of each event's calendar month at its cell; `label` 1 on the event day. Other event days of the same cell are
    left out, so no stratum counts a known slide day as a quiet one."""
    first = events["date"].dt.to_period("M").dt.start_time
    length = events["date"].dt.days_in_month.to_numpy()
    rows = events.loc[events.index.repeat(length)].reset_index(drop=True)
    offset = np.concatenate([np.arange(n) for n in length])
    rows["date"] = first.repeat(length).reset_index(drop=True) + pd.to_timedelta(offset, unit="D")
    event_day = events["date"].repeat(length).reset_index(drop=True)
    rows["gap"] = (rows["date"] - event_day).dt.days.astype(np.int16)
    known = pd.MultiIndex.from_frame(events[["cell_id", "date"]])
    other = pd.MultiIndex.from_frame(rows[["cell_id", "date"]]).isin(known) & (rows["gap"] != 0).to_numpy()
    rows["label"] = (rows["gap"] == 0).astype(np.int8)
    return rows[~other].reset_index(drop=True)


def same_day_cells(events: pd.DataFrame, cells: pd.DataFrame, n: int = SPACE_CELLS, seed: int = SPACE_SEED) -> pd.DataFrame:
    """`n` random scored cells of the event's region on the event's day, never a cell with an event that day."""
    rng = np.random.default_rng(seed)
    pools = {r: g["cell_id"].to_numpy(dtype=np.int64) for r, g in cells.groupby("region")}
    hit = events.groupby("date")["cell_id"].agg(set)
    parts = []
    for row in events.itertuples():
        pool = pools[row.region]
        pool = pool[~np.isin(pool, list(hit[row.date]))]
        picked = rng.choice(pool, n, replace=False)
        parts.append(pd.DataFrame({"event": row.event, "cell_id": picked, "terrain_cell_id": picked, "date": row.date}))
    return pd.concat(parts, ignore_index=True)


def add_inputs(frame: pd.DataFrame, store, clim, loader: ii.DayLoader, lag: int, terrain: pd.DataFrame) -> pd.DataFrame:
    """`frame` with the rain, intensity, terrain and land-surface inputs of v4 for its (cell_id, date) rows."""
    rain = F.build_imerg_features(frame, store, clim)
    intensity = ii.frame_features(frame, loader, lag)
    stat = terrain.reindex(frame["terrain_cell_id"].to_numpy()).set_axis(frame.index)
    return sw.join_static(pd.concat([frame, rain, intensity, stat], axis=1), sw.static_table())


def reproduction_gap(rows: pd.DataFrame, stored: pd.DataFrame, columns: list[str]) -> float:
    """Largest absolute difference between the built event-day inputs and the stored training inputs of the same cell-days."""
    built = rows[(rows["label"] == 1) & (rows["source"] == "frozen")]
    both = built.merge(stored.drop_duplicates(["cell_id", "date"]), on=["cell_id", "date"], suffixes=("", "_stored"))
    if len(both) != len(built):
        raise ValueError(f"{len(built) - len(both)} frozen events have no stored row")
    a, b = both[columns].to_numpy(np.float64), both[[f"{c}_stored" for c in columns]].to_numpy(np.float64)
    if (np.isnan(a) != np.isnan(b)).any():
        raise ValueError("built and stored inputs differ in their missing values")
    return float(np.nanmax(np.abs(a - b)))


def terrain_inputs() -> pd.DataFrame:
    """The terrain inputs of every cell with terrain, indexed by cell_id."""
    table = pd.read_parquet(data_root() / "processed" / "terrain" / "cell_terrain.parquet", columns=["cell_id", *STAT_COLUMNS])
    return table.set_index("cell_id").add_prefix("stat_").astype(np.float32)


def scored_cells() -> pd.DataFrame:
    """The cells the model is trained and scored on, with their region."""
    regions = pd.read_parquet(hd.features_dir() / "cell_regions.parquet", columns=["cell_id", "region"])
    return regions[regions["cell_id"].isin(backtest.universe_cell_ids())].reset_index(drop=True)


def load_study() -> tuple[dict, hd.Development, list[str], list[int], int]:
    """v4's configuration, development rows, inputs, monotone constraints and declared intensity lag."""
    study = v4_int.load_study(STUDY)
    lag = v4_int.declared_lag()
    dev = v4_int.load_development(study, None, lag)
    candidate = v4_int.make_candidates(study, v4_int.frozen_selection(study)["columns"], dev.column_map)[study["challenger"]]
    return study, dev, candidate.columns, candidate.constraints, lag


def build_tables(say=print) -> None:
    out = output_dir()
    out.mkdir(parents=True, exist_ok=True)
    _, dev, columns, _, lag = load_study()
    cells = scored_cells()
    added = pd.read_parquet(data_root() / "processed" / "labels_dev_v2" / "added_positives.parquet")
    events = collect_events(dev.positives, added, cells)
    say(f"{len(events)} events in {events['storm'].nunique()} storm clusters: {events['source'].value_counts().to_dict()}; "
        f"{len(added) - (events['source'] != 'frozen').sum()} added records outside the scored cells or repeated")
    inputs = imerg_build.default_inputs()
    store = ImergStore(inputs.index_path.parent, run="late")
    pixels = F.cell_pixels(np.union1d(cells["cell_id"].to_numpy(), events["cell_id"].to_numpy()))
    clim = backtest.default_clim({}, store, pixels, out / "imerg_climatology.npz")
    loader = ii.DayLoader(ii.default_root())
    terrain = terrain_inputs()
    for name, frame in (("month", month_days(events)), ("space", same_day_cells(events, cells))):
        started = time.perf_counter()
        table = add_inputs(frame, store, clim, loader, lag, terrain)
        if name == "month":
            gap = reproduction_gap(table, dev.positives, columns)
            say(f"stored inputs reproduced on the frozen events: largest difference {gap:g}")
            if gap > 0:
                raise ValueError("the built inputs differ from the stored training inputs")
        table.to_parquet(out / f"{name}.parquet", index=False)
        say(f"{name}: {len(table):,} rows, {table[columns].isna().any(axis=1).mean():.3%} with a missing input, "
            f"{time.perf_counter() - started:.0f}s")
    events.to_parquet(out / "events.parquet", index=False)


# --------------------------------------------------------------------------------------------- conditional loss

def stratum_starts(stratum: np.ndarray) -> np.ndarray:
    """Start index of each run of equal values; the rows of a stratum must be contiguous."""
    starts = np.flatnonzero(np.r_[True, stratum[1:] != stratum[:-1]])
    if len(starts) != len(np.unique(stratum)):
        raise ValueError("the rows of a stratum are not contiguous")
    return starts


def softmax_by(score: np.ndarray, starts: np.ndarray) -> np.ndarray:
    size = np.diff(np.r_[starts, len(score)])
    shifted = np.exp(score - np.repeat(np.maximum.reduceat(score, starts), size))
    return shifted / np.repeat(np.add.reduceat(shifted, starts), size)


def conditional_loss(score: np.ndarray, label: np.ndarray, starts: np.ndarray) -> float:
    """Mean negative log-probability of the event day within its place-month."""
    return float(-np.log(np.maximum(softmax_by(score, starts)[label == 1], 1e-300)).mean())


def _conditional_objective(starts: np.ndarray, label: np.ndarray):
    def objective(score, _):
        p = softmax_by(score, starts)
        return p - label, np.maximum(p * (1.0 - p), 1e-12)
    return objective


# --------------------------------------------------------------------------------------------- fits

def boost(train: pd.DataFrame, valid: pd.DataFrame | None, columns, constraints, hp, seed, settings, conditional: bool,
          rounds: int) -> lgb.Booster:
    """One boosted model. Log-loss with `sample_weight`, or the stratum softmax loss when `conditional`; with `valid` the number
    of trees is chosen on it."""
    params = hm.lgb_params(hp, constraints, seed, settings)
    x = hm.feature_matrix(train, columns)
    if conditional:
        params["objective"] = _conditional_objective(stratum_starts(train["event"].to_numpy()), train["label"].to_numpy())
        data = lgb.Dataset(x, label=train["label"].to_numpy(), free_raw_data=False)
    else:
        data = lgb.Dataset(x, label=train["label"].to_numpy(), weight=train["sample_weight"].to_numpy(), free_raw_data=False)
    if valid is None:
        return lgb.train(params, data, num_boost_round=rounds)
    held = lgb.Dataset(hm.feature_matrix(valid, columns), label=valid["label"].to_numpy(), reference=data,
                       weight=None if conditional else valid["sample_weight"].to_numpy(), free_raw_data=False)
    metric = None
    if conditional:
        label, starts = valid["label"].to_numpy(), stratum_starts(valid["event"].to_numpy())

        def metric(score, _):
            return "conditional", conditional_loss(score, label, starts), False
    else:
        params["metric"] = "binary_logloss"
    return lgb.train(params, data, num_boost_round=rounds, valid_sets=[held], feval=metric,
                     callbacks=[lgb.early_stopping(settings["early_stopping_rounds"], verbose=False)])


def rain_matrix(frame: pd.DataFrame, columns: list[str]) -> np.ndarray:
    return np.log1p(frame[columns].to_numpy(np.float64))


def fit_clogit(x: np.ndarray, label: np.ndarray, starts: np.ndarray, ridge: float, steps: int = 50) -> np.ndarray:
    """Ridge conditional logistic regression by Newton steps, each halved until the penalised loss falls."""
    size = np.diff(np.r_[starts, len(label)])
    beta = np.zeros(x.shape[1])

    def loss(b):
        return conditional_loss(x @ b, label, starts) * len(starts) + 0.5 * ridge * b @ b

    current = loss(beta)
    for _ in range(steps):
        p = softmax_by(x @ beta, starts)
        centred = x - np.repeat(np.add.reduceat(x * p[:, None], starts, axis=0), size, axis=0)
        gradient = centred[label == 1].sum(axis=0) - ridge * beta
        step = np.linalg.solve((centred * p[:, None]).T @ centred + ridge * np.eye(len(beta)), gradient)
        scale = 1.0
        while loss(beta + scale * step) > current and scale > 1e-6:
            scale /= 2
        beta = beta + scale * step
        previous, current = current, loss(beta)
        if previous - current < 1e-8 * abs(previous):
            break
    return beta


def clogit_scores(train: pd.DataFrame, inner: np.ndarray, frames: list[pd.DataFrame], columns: list[str]) -> list[np.ndarray]:
    """Linear conditional model on log(1 + rain input): ridge chosen on the `inner` rows of `train`, refitted on all of `train`."""
    x, label, stratum = rain_matrix(train, columns), train["label"].to_numpy(), train["event"].to_numpy()

    def scaled_fit(rows, ridge):
        centre, spread = np.nanmean(x[rows], axis=0), np.nanstd(x[rows], axis=0)
        z = np.nan_to_num((x[rows] - centre) / spread)
        return centre, spread, fit_clogit(z, label[rows], stratum_starts(stratum[rows]), ridge)

    def apply(model, matrix):
        return np.nan_to_num((matrix - model[0]) / model[1]) @ model[2]

    starts = stratum_starts(stratum[inner])
    losses = [conditional_loss(apply(scaled_fit(~inner, r), x[inner]), label[inner], starts) for r in RIDGES]
    model = scaled_fit(np.ones(len(train), dtype=bool), RIDGES[int(np.argmin(losses))])
    return [apply(model, rain_matrix(f, columns)) for f in frames]


# --------------------------------------------------------------------------------------------- out-of-fold scores

def training_design(dev: hd.Development, month: pd.DataFrame, events: pd.DataFrame, columns: list[str]) -> hd.Development:
    """v4's development rows with the added events as positives; negatives within v4's buffer of an added event are removed."""
    added = month[(month["label"] == 1) & (month["source"] != "frozen")]
    buffer = EventBuffer(events["cell_id"], events["date"], cells=3, days=3)
    rows = added[["cell_id", "terrain_cell_id", "date", "region", *columns]].assign(
        split=np.where(added["date"].dt.year <= 2015, hd.TRAIN, hd.VALIDATION), label=np.int8(1), kind="positive",
        in_domain=True, month=added["date"].dt.month.astype(np.int8), year=added["date"].dt.year)
    quiet = dev.samples[dev.samples["kind"] == "negative"]
    quiet = quiet[~buffer.hits(quiet["cell_id"], quiet["date"])]
    samples = pd.concat([dev.positives, rows, quiet], ignore_index=True)
    samples["month"] = samples["date"].dt.month.astype(np.int8)
    universe = dev.universe.copy()
    universe["in_buffer"] |= buffer.hits(universe["cell_id"], universe["date"])
    return hd.Development(samples[[c for c in dev.samples.columns if c in samples]], universe, dev.column_map, dev.universe_sizes)


def fit_seed(seed: int, sources=("frozen", "gfld"), tag: str = "", say=print, folder: Path | None = None) -> Path:
    """Out-of-fold scores of every fitted model on the month, space and universe rows for one seed, one npz per run, in `folder`
    (the study's own by default)."""
    out = (folder or output_dir()) / f"scores{tag}_seed{seed}.npz"
    if out.exists():
        say(f"{out.name} exists")
        return out
    study, dev, columns, constraints, _ = load_study()
    settings, selected = study["base"]["training"], v4_int.frozen_selection(study)
    root = output_dir()
    events = pd.read_parquet(root / "events.parquet")
    events = events[events["source"].isin(sources)]
    month, space = (pd.read_parquet(root / f"{n}.parquet") for n in ("month", "space"))
    month, space = (t[t["event"].isin(events["event"])].reset_index(drop=True) for t in (month, space))
    design = training_design(dev, month, events, columns)
    layout = cv.make_layout(design, study["base"]["cv"]["folds"])
    universe = layout.negatives
    for frame in (month, space):
        frame["month"] = frame["date"].dt.month.astype(np.int8)
    fold_of = {year: k for k, block in enumerate(layout.folds) for year in block}
    folds = {"month": month["date"].dt.year.map(fold_of).to_numpy(), "space": space["date"].dt.year.map(fold_of).to_numpy(),
             "universe": layout.neg_fold}
    frames = {"month": month, "space": space, "universe": universe}
    scores = {(m, f): np.full(len(frames[f]), np.nan) for m in FITTED for f in frames}
    trees = {m: [] for m in FITTED if m != "clogit"}
    map_columns = [c for c in columns if not c.startswith(("irain_", "iint_"))] + ["month"]
    map_constraints = [constraints[columns.index(c)] if c in columns else 0 for c in map_columns]
    rain_columns = [c for c in columns if c.startswith(("irain_", "iint_")) and c != "irain_share1_3"]
    within = month.assign(sample_weight=1.0)
    for k in range(len(layout.folds)):
        started = time.perf_counter()
        inner_years = layout.folds[(k + 1) % len(layout.folds)]
        outer = [y for block in layout.folds for y in block if y not in layout.folds[k]]
        model_seed = study["base"]["seed"] + SEED_STEP * seed + k

        def pooled_rows(years, mix, seed=model_seed):
            keep_s, keep_u = design.samples["year"].isin(years), design.universe["year"].isin(years)
            return hd.training_frame(design.samples[keep_s], design.universe[keep_u], mix, settings["universe_negatives"], seed)

        def month_rows(years, _):
            return within[within["date"].dt.year.isin(years)].reset_index(drop=True)

        recipes = {"calendar_map": (pooled_rows, map_columns, map_constraints, False), "pooled": (pooled_rows, columns, constraints, False),
                   "within_bce": (month_rows, columns, constraints, False), "conditional": (month_rows, columns, constraints, True)}
        rows = {f: np.flatnonzero(folds[f] == k) for f in frames}
        for name, (make, cols, cons, conditional) in recipes.items():
            train, inner = make([y for y in outer if y not in inner_years], FULL_MIX), make(inner_years, "matched_only")
            chosen = boost(train, inner, cols, cons, selected["hp"], model_seed, settings, conditional, settings["max_rounds"]).best_iteration
            booster = boost(make(outer, FULL_MIX), None, cols, cons, selected["hp"], model_seed, settings, conditional, chosen)
            trees[name].append(chosen)
            path = booster_path(name, seed, k, tag, folder)
            path.parent.mkdir(exist_ok=True)
            booster.save_model(path)
            for f, index in rows.items():
                scores[name, f][index] = booster.predict(hm.feature_matrix(frames[f].iloc[index], cols), raw_score=True)
        train = month_rows(outer, None)
        fitted = clogit_scores(train, train["date"].dt.year.isin(inner_years).to_numpy(),
                               [frames[f].iloc[i] for f, i in rows.items()], rain_columns)
        for (f, index), values in zip(rows.items(), fitted):
            scores["clogit", f][index] = values
        say(f"seed {seed} fold {k} ({layout.folds[k]}): trees {({m: t[-1] for m, t in trees.items()})}, "
            f"{time.perf_counter() - started:.0f}s")
    if any(np.isnan(v).any() for v in scores.values()):
        raise ValueError("a row was left without a score")
    part = out.with_name(out.stem + ".part.npz")
    np.savez_compressed(part, universe_weight=universe["weight"].to_numpy(), universe_region=universe["region"].to_numpy(dtype="U16"),
                        month_event=month["event"].to_numpy(), space_event=space["event"].to_numpy(),
                        universe_rain=universe[list(RAIN_RULES.values())].to_numpy(np.float32),
                        **{f"{m}__{f}": v.astype(np.float32) for (m, f), v in scores.items()},
                        **{f"trees__{m}": np.array(t) for m, t in trees.items()})
    part.replace(out)
    say(f"wrote {out.name}")
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("tables", "fit"))
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--with-bipad", action="store_true", help="the sensitivity set with the records of no stated licence")
    args = parser.parse_args(argv)
    if args.command == "tables":
        build_tables()
    elif args.with_bipad:
        fit_seed(args.seed, ("frozen", "gfld", "bipad_nepal"), "_bipad")
    else:
        fit_seed(args.seed)
    return 0


if __name__ == "__main__":
    sys.exit(main())
