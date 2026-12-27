"""NASA LHASA v2 under the right-day scores, April 2015 to December 2017
(docs/superpowers/specs/2026-12-27-aetherguard-right-day.md section 11).

    python -m aetherguard.hazard.right_day_lhasa fetch        # lhasa.npz: one probability per scored cell and day (resumable)
    python -m aetherguard.hazard.right_day_lhasa report       # reports/phase11_right_day_lhasa.{md,json}
"""
from __future__ import annotations

import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from ..config import PROJECT_ROOT, data_root
from ..http import DownloadError
from ..manifest import Manifest
from ..verify import case_crossover as cc
from ..verify import lhasa
from . import right_day as rd
from . import right_day_panel as rp
from .jsonio import dump_json
from .right_day_report import BOOT_SEED, N_BOOT, _ci

FIRST = pd.Timestamp("2015-04-03")
WORKERS = 6


def folder() -> Path:
    return rd.output_dir() / "lhasa"


def study_events() -> pd.DataFrame:
    events = pd.read_parquet(rd.output_dir() / "events.parquet")
    return events[(events["source"] != "bipad_nepal") & (events["date"] >= FIRST)].reset_index(drop=True)


def wanted_days(events: pd.DataFrame) -> list[date]:
    """Every day of each month with an event, from the first day of the archive."""
    months = events["date"].dt.to_period("M").unique()
    days = [d for m in months for d in pd.date_range(m.start_time, m.end_time.normalize()) if d >= FIRST]
    return sorted(d.date() for d in days)


def fetch_day(day: date, ids: np.ndarray, manifest: Manifest) -> str:
    """The cell maxima of one day as a small file; the 12 MB source is removed once read."""
    path = folder() / f"{day}.npy"
    if path.is_file():
        return "kept"
    try:
        source = lhasa.fetch_lhasa(day, folder() / "source", manifest=manifest)
    except DownloadError as exc:
        return f"{type(exc).__name__}"
    try:
        np.save(path, lhasa.cell_max(source, ids, day))
    except lhasa.LhasaFormatError as exc:
        return f"{type(exc).__name__}"
    finally:
        source.unlink()                 # a file that does not decode must not be taken as current by the next run
    return "fetched"


def fetch(say=print) -> int:
    folder().mkdir(parents=True, exist_ok=True)
    events, ids = study_events(), np.sort(rd.scored_cells()["cell_id"].to_numpy(dtype=np.int64))
    days = wanted_days(events)
    held = lhasa.available_days(days[0], days[-1])
    todo = [d for d in days if d in held]
    say(f"{len(events)} events, {len(days)} days, {len(days) - len(todo)} not in the archive")
    manifest = Manifest(folder() / "source_manifest.jsonl", data_root())
    failed = 0
    with ThreadPoolExecutor(WORKERS) as pool:
        for i, (day, state) in enumerate(zip(todo, pool.map(lambda d: fetch_day(d, ids, manifest), todo)), 1):
            failed += state not in ("kept", "fetched")
            if i % 25 == 0 or i == len(todo):
                say(f"{i} of {len(todo)} days, last {day}, {failed} failed")
    return failed


class Lhasa:
    """LHASA values (cell, day), NaN for a cell that is not scored or a day outside the fetched months."""

    def __init__(self, days: pd.DatetimeIndex) -> None:
        self.ids = np.sort(rd.scored_cells()["cell_id"].to_numpy(dtype=np.int64))
        self.days = days
        files = [folder() / f"{d.date()}.npy" for d in days]
        missing = sum(not f.is_file() for f in files)
        if missing:
            raise SystemExit(f"{missing} of {len(days)} days are not on disk; run fetch first")
        self.values = np.stack([np.load(f) for f in files], axis=1)

    def at(self, cell: np.ndarray, day: pd.Series, shift: int = 0) -> np.ndarray:
        row = np.searchsorted(self.ids, cell).clip(max=len(self.ids) - 1)
        column = self.days.get_indexer(pd.DatetimeIndex(day) + pd.Timedelta(days=shift))
        found = (self.ids[row] == cell) & (column >= 0)
        return np.where(found, self.values[row, column], np.nan)

    def place_map(self) -> np.ndarray:
        """(cell, year of 2015-2017) mean over the fetched days of the other years."""
        year = self.days.year.to_numpy()
        return np.stack([np.nanmean(self.values[:, year != y], axis=1) for y in (2015, 2016, 2017)], axis=1)


def mean_scores(frame: str) -> dict[str, np.ndarray]:
    runs = [np.load(rd.output_dir() / f"scores_seed{s}.npz") for s in range(rd.SEEDS)]
    return {m: np.mean([r[f"{m}__{frame}"] for r in runs], axis=0) for m in ("calendar_map", "pooled", "conditional")}


def sampled_rows(days: pd.DatetimeIndex) -> pd.DataFrame:
    """Rain and the pooled score of the sampled places on `days`."""
    places, parts = pd.read_parquet(rp.folder() / "places.parquet"), []
    keep = np.flatnonzero(places["weight"] > 0)
    for year in sorted(set(days.year)):
        calendar = pd.date_range(f"{year}-01-01", f"{year}-12-31")
        chosen = np.flatnonzero(calendar.isin(days))
        rain = pd.read_parquet(rp.folder() / f"inputs_{year}.parquet", columns=["irain_acc_1"]).to_numpy().reshape(len(places), -1)
        pooled = np.load(rp.folder() / f"scores_{year}.npz")["pooled"]
        parts.append(pd.DataFrame({"cell_id": np.repeat(places["cell_id"].to_numpy()[keep], len(chosen)), "weight": np.repeat(places["weight"].to_numpy()[keep], len(chosen)),
                                   "date": np.tile(calendar[chosen], len(keep)), "rain1": rain[np.ix_(keep, chosen)].ravel(),
                                   "pooled": pooled[np.ix_(keep, chosen)].ravel()}))
    return pd.concat(parts, ignore_index=True)


def report() -> dict:
    root, events = rd.output_dir(), study_events()
    month, space = (pd.read_parquet(root / f"{n}.parquet", columns=["event", "cell_id", "date", "irain_acc_1", *extra])
                    for n, extra in (("month", ["label", "source"]), ("space", [])))
    month = month[month["source"] != "bipad_nepal"].reset_index(drop=True)
    space = space[space["event"].isin(month["event"])].reset_index(drop=True)
    for frame, name in ((month, "month"), (space, "space")):
        for model, values in mean_scores(name).items():
            frame[model] = values
        frame.rename(columns={"irain_acc_1": "rain1"}, inplace=True)
    source = Lhasa(pd.DatetimeIndex(wanted_days(events)))
    for frame in (month, space):
        for name, shift in (("lhasa", 0), ("lhasa_day_before", -1), ("lhasa_day_after", 1)):
            frame[name] = source.at(frame["cell_id"].to_numpy(), frame["date"], shift)
    known = month["lhasa"].notna()
    complete = month[known & (month["label"] == 1)]["event"]
    month, space = month[known & month["event"].isin(complete)], space[space["event"].isin(complete) & space["lhasa"].notna()]
    declared = len(events)
    events = events.set_index("event").loc[np.sort(complete)]
    draws = cc.cluster_draws(events["storm"].to_numpy(), N_BOOT, BOOT_SEED)
    own = month[month["label"] == 1].sort_values("event")

    place_map = source.place_map()
    sampled = sampled_rows(source.days)
    sampled["lhasa"] = source.at(sampled["cell_id"].to_numpy(), sampled["date"])

    def map_of(frame):
        return place_map[np.searchsorted(source.ids, frame["cell_id"].to_numpy()), frame["date"].dt.year.to_numpy() - 2015]

    sampled = sampled.assign(lhasa_map=map_of(sampled)).dropna(subset=["lhasa", "lhasa_map"])
    own = own.assign(lhasa_map=map_of(own))
    if own["lhasa_map"].isna().any():
        raise ValueError("an event cell has no LHASA map value")

    def time_shares(name):
        rows = month.dropna(subset=[name])
        rows = rows[rows["event"].isin(rows.loc[rows["label"] == 1, "event"])]
        ids, shares = cc.rank_shares(rows[name], rows["label"], rows["event"])
        return pd.Series(shares, ids).reindex(events.index).to_numpy()

    def space_shares(name):
        score = np.r_[own[name], space[name]]
        return cc.rank_shares(score, np.r_[np.ones(len(own)), np.zeros(len(space))], np.r_[own["event"], space["event"]])[1]

    shares = {n: time_shares(n) for n in ("lhasa", "conditional", "pooled", "rain1", "lhasa_day_before", "lhasa_day_after")}
    area = {n: cc.weighted_auc(own[n].to_numpy(), sampled[n].to_numpy(), sampled["weight"].to_numpy()) for n in ("lhasa", "lhasa_map", "pooled", "rain1")}
    ratio = (area["lhasa_map"] - 0.5) / (area["lhasa"] - 0.5)
    return {"declared_events": declared, "events": len(events), "storms": int(events["storm"].nunique()), "days": int((~np.isnan(source.values).all(axis=0)).sum()),
            "t_auc": {n: cc.mean_interval(v, draws) for n, v in shares.items()},
            "s_auc": {n: cc.mean_interval(space_shares(n), draws) for n in ("lhasa", "pooled", "rain1")}, "p_auc": area,
            "L1": {"ratio": ratio, "supported": ratio >= 0.8, "rain1_ratio": (area["rain1"] - 0.5) / (area["lhasa"] - 0.5)},
            "L2": {n: cc.mean_interval(shares["lhasa"] - shares[n], draws) for n in ("conditional", "pooled", "rain1")}}


def markdown(r: dict) -> str:
    lines = ["# NASA LHASA v2 under the same-place scores, April 2015 to December 2017", "",
             (f"{r['events']} of the {r['declared_events']} reported slides of the period (the others lie in cells that are not scored), in {r['storms']} storm clusters, {r['days']} archived days. LHASA v2 was trained on 2015-2018 records of the same global "
              "catalogue, and its day may hold rain that falls after the 08:30 IST cut of the other scores. Both favour LHASA. Declared first: "
              "`docs/superpowers/specs/2026-12-27-aetherguard-right-day.md` section 11."), "",
             "| score | T-AUC | S-AUC | P-AUC |", "|---|---|---|---|"]
    for n in ("lhasa", "lhasa_map", "pooled", "conditional", "rain1", "lhasa_day_before", "lhasa_day_after"):
        t, s, p = r["t_auc"].get(n), r["s_auc"].get(n), r["p_auc"].get(n)
        lines.append(f"| {n} | {_ci(t) if t else ''} | {_ci(s) if s else ''} | {f'{p:.3f}' if p else ''} |")
    lines += ["", (f"- L1: LHASA's own place map reaches {r['L1']['ratio']:.0%} of its P-AUC gain (declared 80%): **{'supported' if r['L1']['supported'] else 'not supported'}**. "
                  f"Gains do not add up: rain1 reaches {r['L1']['rain1_ratio']:.0%} of the same gain.")]
    lines += [f"- L2: T-AUC of LHASA minus {n}: {_ci(e, True)}{' (not declared)' if n == 'pooled' else ''}." for n, e in r["L2"].items()]
    lines += ["", "S-AUC, and LHASA one day earlier and later (fewer days to compare, since neighbouring months were not fetched), are descriptive."]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    command = (argv or sys.argv[1:])[0]
    if command == "fetch":
        return 1 if fetch() else 0
    if command != "report":
        raise SystemExit("fetch or report")
    result = report()
    stem = Path(PROJECT_ROOT) / "reports" / "phase11_right_day_lhasa"
    dump_json(stem.with_suffix(".json"), result)
    stem.with_suffix(".md").write_text(markdown(result), encoding="utf-8", newline="\n")
    print(markdown(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
