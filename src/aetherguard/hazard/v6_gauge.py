"""Gauge rain as a model input: candidate v6r (spec 2026-12-23-aetherguard-accountability, section 6). Development only.

    python -m aetherguard.hazard.v6_gauge dev [--seeds N]     # the seeds of v6r (v4's are those of v5_phase); resumable
    python -m aetherguard.hazard.v6_gauge report              # the declared criteria -> reports/phase10_gauge_rain.{md,json}

v6r is v4 plus the rain totals of the IMD gauge grid over 1, 3, 7 and 30 IMD days ending the day BEFORE the target day (at
the 11:00 IST run the grid of the target day does not exist) and the ratio of the 30-day total to IMERG's. The grid is read
one column west, as the live run reads it. Cells outside India have no gauge value; LightGBM routes the missing ones.
Folds, hyper-parameters, negatives, seeds and calibration are those of `v5_phase`, whose stored v4 scores are the reference.
"""
from __future__ import annotations

import argparse
import dataclasses
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

from ..config import PROJECT_ROOT, data_root
from ..features import imerg_features as F
from ..features import sources as fs
from ..ingest import imerg as imerg_mod
from . import cv
from . import data as hd
from . import metrics as mt
from . import v31_challenger as vc
from . import v4_int
from . import v5_phase as V5
from .jsonio import dump_json

CANDIDATE = "v6r"
OUTPUT_DIR = "v6_gauge"             # under data/processed/hazard
REPORT_STEM = "phase10_gauge_rain"
SPEC = "docs/superpowers/specs/2026-12-23-aetherguard-accountability.md"
WINDOWS = (1, 3, 7, 30)
ACC = [f"imd_acc_{n}" for n in WINDOWS]
RATIO = "imd_vs_irain_30"
COLUMNS = [*ACC, RATIO]
RATIO_MIN_MM = 10.0
LON_OFFSET_COLUMNS = -1
LEVELS = ("warning", "emergency")
SEASON = "monsoon"
N_BOOT, BOOT_SEED = 1000, 20261223


# ----------------------------------------------------------------------------------------------------------- inputs

def gauge_features(frame: pd.DataFrame, imd, imerg_store) -> pd.DataFrame:
    """`COLUMNS` (float32) for the (cell_id, date) rows of `frame`. Every window ends the day before the row's date; a
    window with a missing day is NaN, and the ratio is NaN under `RATIO_MIN_MM` of IMERG rain."""
    cells = frame["cell_id"].to_numpy(dtype=np.int64)
    days = F.day_numbers(frame["date"].to_numpy())
    longest = max(WINDOWS)
    out = pd.DataFrame(index=frame.index)
    rain = imd.gather(fs._imd_pixels(cells, LON_OFFSET_COLUMNS), days - longest, longest).astype(np.float64)
    for n, name in zip(WINDOWS, ACC):
        out[name] = rain[:, longest - n:].sum(axis=1).astype(np.float32)
    satellite = imerg_totals(cells, days, longest, imerg_store)
    with np.errstate(divide="ignore", invalid="ignore"):
        out[RATIO] = np.where(satellite >= RATIO_MIN_MM, rain.sum(axis=1) / satellite, np.nan).astype(np.float32)
    return out


def imerg_totals(cells: np.ndarray, days: np.ndarray, length: int, store) -> np.ndarray:
    """IMERG rain over the `length` IMD days ending the day before each row's date (UTC days mixed as in the features)."""
    flat = F.cell_pixels(cells)
    out = np.full(len(cells), np.nan)
    for day in np.unique(days[flat >= 0]):
        rows = np.flatnonzero((days == day) & (flat >= 0))
        first = pd.Timestamp(int(day) - length - 1, unit="D").date()
        utc = store.gather(flat[rows] // imerg_mod.COLS, flat[rows] % imerg_mod.COLS, first, length + 1)
        out[rows] = F.imd_day_series(utc).sum(axis=1)
    return out


def output_dir() -> Path:
    return data_root() / "processed" / "hazard" / OUTPUT_DIR


def gauge_tables(dev: hd.Development, say=print) -> dict[str, pd.DataFrame]:
    """The inputs of the development samples and universe, built once (parquet beside their keys)."""
    folder, tables = output_dir() / "features", {}
    stores = None
    for name, frame in {"samples": dev.samples, "universe": dev.universe}.items():
        path = folder / f"{name}.parquet"
        if path.is_file():
            table = pd.read_parquet(path)
            if not V5._keys_match(table, frame):
                raise ValueError(f"{path} was built for other development rows; delete it to rebuild")
        else:
            started = time.perf_counter()
            processed = data_root() / "processed" / "rain"
            stores = stores or (fs.load_imd(processed), imerg_mod.ImergStore(processed, "late"))
            table = pd.concat([frame[["cell_id", "date"]], gauge_features(frame, *stores)], axis=1)
            folder.mkdir(parents=True, exist_ok=True)
            table.to_parquet(path, index=False)
            say(f"{name}: {len(table):,} rows, {table[ACC[-1]].notna().mean():.1%} with gauge rain, {time.perf_counter() - started:.0f}s")
        tables[name] = table[COLUMNS].set_axis(frame.index)
    if stores:
        stores[1].close()
    return tables


def with_gauge(dev: hd.Development, tables: dict[str, pd.DataFrame]) -> hd.Development:
    return dataclasses.replace(dev, samples=pd.concat([dev.samples, tables["samples"]], axis=1),
                               universe=pd.concat([dev.universe, tables["universe"]], axis=1),
                               column_map={**dev.column_map, **dict.fromkeys(COLUMNS, "imd")})


def candidate_of(reference: vc.Candidate) -> vc.Candidate:
    return vc.Candidate(CANDIDATE, "v4 plus IMD gauge rain over 1, 3, 7 and 30 days ending the day before, and its ratio to IMERG",
                        [*reference.columns, *COLUMNS], [*reference.constraints, *([1] * len(ACC)), 0], False)


# ------------------------------------------------------------------------------------------------ the runs

def load(say=print):
    """(v5 study, v6r's own study record, reference candidate, development rows with the gauge inputs)."""
    study5 = V5.load_study()
    dev = v4_int.load_development(study5["v4"], None, v4_int.declared_lag())
    selected = v4_int.frozen_selection(study5["v4"])
    reference = v4_int.make_candidates(study5["v4"], selected["columns"], dev.column_map)[study5["reference"]]
    return study5, {**study5, "output_dir": OUTPUT_DIR, "candidate": CANDIDATE}, reference, with_gauge(dev, gauge_tables(dev, say))


def run_dev(seeds: int | None = None, say=print) -> None:
    study5, study, reference, dev = load(say)
    layout = cv.make_layout(dev, study["v4"]["base"]["cv"]["folds"])
    for index in range(seeds or int(study["seeds"])):
        if not V5.oof_path(study5, reference.name, index).is_file():
            raise FileNotFoundError(f"no stored reference scores of seed {index}: run v5_phase dev first")
        V5.run_seed(study, CANDIDATE, candidate_of(reference), dev, layout, index, say)


# ------------------------------------------------------------------------------------------------ the criteria

def pr_auc_bootstrap(layout: cv.Layout, reference: list[cv.Oof], candidate: list[cv.Oof], n_boot: int = N_BOOT,
                     seed: int = BOOT_SEED) -> dict:
    """The seed-mean PR-AUC of both models and the paired interval of the difference: event days of the positives and
    universe rows within their stratum are resampled, the same resample for every seed of both models."""
    days = pd.factorize(layout.positives["date"])[0]
    groups = [np.flatnonzero(layout.strata == s) for s in np.unique(layout.strata)]
    rng = np.random.default_rng(seed)
    n_neg, draws = len(layout.negatives), []
    for _ in range(n_boot):
        picked = np.bincount(rng.integers(0, days.max() + 1, days.max() + 1), minlength=days.max() + 1)
        counts = np.zeros(n_neg)
        for rows in groups:
            counts[rows] = np.bincount(rng.integers(0, len(rows), len(rows)), minlength=len(rows))
        draws.append((np.repeat(np.arange(len(days)), picked[days]), counts))

    def mean_over_seeds(oofs):
        point, boot = 0.0, np.zeros(n_boot)
        for oof in oofs:
            order = np.argsort(-oof.neg, kind="stable")
            scores = mt.ScoreSet(oof.pos, oof.neg, layout.neg_weight)
            point += scores.point([], [])["pr_auc"]
            weight = layout.neg_weight[order]
            for b, (pos_rows, counts) in enumerate(draws):
                cum = np.concatenate(([0.0], np.cumsum(weight * counts[order])))
                boot[b] += scores.average_precision(np.sort(oof.pos[pos_rows])[::-1], cum)
        return point / len(oofs), boot / len(oofs)

    ref_point, ref_boot = mean_over_seeds(reference)
    cand_point, cand_boot = mean_over_seeds(candidate)
    lo, hi = mt.confidence_interval(cand_boot - ref_boot, 0.95)
    return {"reference": ref_point, "candidate": cand_point, "difference": cand_point - ref_point, "lo": lo, "hi": hi,
            "n_boot": n_boot, "event_days": int(days.max() + 1), "positives": len(days)}


def matched(study5: dict, layout: cv.Layout, reference: cv.Oof, candidate: cv.Oof) -> dict:
    """{model: {region: {level: {hits, positives, precision}}}} of June-September at v4's own burden."""
    study = {**study5, "candidate": CANDIDATE}
    record = V5.evaluate_seed(study, layout, {study5["reference"]: reference, CANDIDATE: candidate})
    return {name: {region: {level: entry[SEASON][level] for level in LEVELS} for region, entry in model["matched"].items()}
            for name, model in record.items()}


def judge(pr: dict, seeds: list[dict], reference: str = "v4", candidate: str = CANDIDATE) -> list[dict]:
    """The three declared criteria, one entry per check."""
    checks = [{"criterion": 1, "what": "pooled PR-AUC higher, 95% interval above 0", "reference": pr["reference"],
               "candidate": pr["candidate"], "passed": bool(pr["difference"] > 0 and pr["lo"] > 0)}]
    for region in seeds[0][reference]:
        for level in LEVELS:
            def values(model, key):
                return np.array([s[model][region][level][key] for s in seeds], dtype=float)
            ref, cand = values(reference, "precision_per_100k"), values(candidate, "precision_per_100k")
            sd = float(ref.std(ddof=1)) if len(ref) > 1 else 0.0
            checks.append({"criterion": 2, "what": f"hits per 100,000 alert cell-days, {region}, {level}", "reference": float(ref.mean()),
                           "candidate": float(cand.mean()), "seed_sd": sd, "passed": bool(cand.mean() >= ref.mean() - sd)})
            ref, cand = values(reference, "hits"), values(candidate, "hits")
            checks.append({"criterion": 3, "what": f"landslide cell-days detected, {region}, {level}", "reference": float(ref.mean()),
                           "candidate": float(cand.mean()), "positives": int(seeds[0][reference][region][level]["positives"]),
                           "passed": bool(cand.mean() >= ref.mean())})
    return sorted(checks, key=lambda c: c["criterion"])


def report(say=print) -> dict:
    study5, study, reference, dev = load(say)
    layout = cv.make_layout(dev, study["v4"]["base"]["cv"]["folds"])

    def oofs(which, name):
        stored = [V5.load_oof(which, name, i) for i in range(int(study["seeds"]))]
        return [cv.Oof(s["pos"], s["neg"], s["matched"]) for s in stored]
    ref, cand = oofs(study5, reference.name), oofs(study, CANDIDATE)
    pr = pr_auc_bootstrap(layout, ref, cand)
    checks = judge(pr, [matched(study5, layout, r, c) for r, c in zip(ref, cand)], reference.name)
    gain = np.mean([(g := V5.load_oof(study, CANDIDATE, i)["gain"]) / g.sum() for i in range(len(cand))], axis=0)
    result = {"spec": SPEC, "candidate": CANDIDATE, "reference": reference.name, "seeds": len(ref), "pr_auc": pr, "checks": checks,
              "passed": all(c["passed"] for c in checks), "held_out_used": False,
              "gauge_rain_available": {k: float(f[ACC[-1]].notna().mean()) for k, f in (("positives", layout.positives), ("universe", layout.negatives))},
              "gain_share": dict(zip(COLUMNS, map(float, gain[-len(COLUMNS):])))}
    dump_json(PROJECT_ROOT / "reports" / f"{REPORT_STEM}.json", result)
    (PROJECT_ROOT / "reports" / f"{REPORT_STEM}.md").write_text(markdown(result), encoding="utf-8")
    say(markdown(result))
    return result


def markdown(r: dict) -> str:
    pr = r["pr_auc"]
    lines = ["# Gauge rain as a model input: v6r against v4", "",
             f"Development seasons 2007-2017 only, year-blocked, {r['seeds']} seeds, criteria declared in `{r['spec']}` (section 6). No "
             "held-out data was read. Written by `python -m aetherguard.hazard.v6_gauge report`.", "",
             f"**Result: {'v6r meets every criterion' if r['passed'] else 'v6r is not adopted'}.**", "",
             f"PR-AUC {pr['candidate']:.5f} against {pr['reference']:.5f}: difference {pr['difference']:+.5f}, 95% interval "
             f"{pr['lo']:+.5f} to {pr['hi']:+.5f} ({pr['positives']} landslide cell-days on {pr['event_days']} days).", "",
             "| Criterion | Check | v4 | v6r | Seed SD | Met |", "|---|---|---|---|---|---|"]
    lines += [f"| {c['criterion']} | {c['what']}{' (of ' + str(c['positives']) + ')' if 'positives' in c else ''} | {c['reference']:.4g} | "
              f"{c['candidate']:.4g} | {format(c['seed_sd'], '.3g') if 'seed_sd' in c else ''} | {'yes' if c['passed'] else 'no'} |" for c in r["checks"]]
    have = r["gauge_rain_available"]
    lines += ["", f"The gauge grid covers {have['positives']:.0%} of the landslides and {have['universe']:.0%} of the universe rows; Nepal and "
              "Bhutan have none. Share of the model's gain: " + ", ".join(f"`{k}` {v:.1%}" for k, v in r["gain_share"].items()) + ".", ""]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Gauge rain as a model input, development seasons only.")
    parser.add_argument("stage", choices=("dev", "report"))
    parser.add_argument("--seeds", type=int, help="dev: run only this many seeds")
    args = parser.parse_args(argv)
    run_dev(args.seeds) if args.stage == "dev" else report()
    return 0


if __name__ == "__main__":
    sys.exit(main())
