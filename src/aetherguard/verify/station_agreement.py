"""How far from a weather station its day total still says something about the rain (phase 13, July-November 2026).

    python -m aetherguard.verify.station_agreement      # reports/phase13_station_agreement.json

Spec 2026-12-28-aetherguard-all-season-levels.md, section 6. Every station A with a total for an IMD day is paired with every
station B up to `EDGES_KM[-1]` away. The satellite at B is predicted by what the gauge at A measured (both log(1 + mm)). The skill is
1 - (squared error of that) / (squared error of B's own mean over the period): above 0 the gauge at A tells more than the average
does. The same is done with the gauge at B in place of the satellite. Intervals: bootstrap over days. No landslide is read.
"""
from __future__ import annotations

import sys
from datetime import timedelta

import numpy as np
import pandas as pd

from ..config import PROJECT_ROOT
from ..grid import haversine_km
from ..hazard.jsonio import dump_json, jsonable
from ..ingest import synop as S
from ..ingest import synop_store as T
from ..live import run as live_run
from ..live import station_check as C
from .heldout import late_store

REPORT = "phase13_station_agreement.json"
EDGES_KM = (0, 1, 10, 25, 50, 75, 100, 150)
CLIMB_M = 1000.0
MIN_DAYS = 30
WET_MM = 10.0
BOOT = {"draws": 1000, "seed": 20261228}


def skill(error: np.ndarray, spread: np.ndarray, day: np.ndarray, boot: dict = BOOT) -> dict:
    """1 - sum(error) / sum(spread) with a 95% interval over days (`error` and `spread` are squared, one per pair and day)."""
    codes = np.unique(day, return_inverse=True)[1]
    e, s = np.bincount(codes, error), np.bincount(codes, spread)
    draws = np.random.default_rng(boot["seed"]).integers(0, len(e), (boot["draws"], len(e)))
    values = 1 - e[draws].sum(axis=1) / s[draws].sum(axis=1)
    return {"skill": round(float(1 - e.sum() / s.sum()), 3), "ci95": [round(float(v), 3) for v in np.percentile(values, [2.5, 97.5])]}


def pair_table(stations: pd.DataFrame) -> pd.DataFrame:
    lat, lon, elev = (stations[c].to_numpy(dtype=float) for c in ("lat", "lon", "elev_m"))
    km = haversine_km(lat[:, None], lon[:, None], lat[None], lon[None])
    a, b = np.nonzero(km <= EDGES_KM[-1])
    return pd.DataFrame({"a": a, "b": b, "km": km[a, b], "climb": np.abs(elev[a] - elev[b])})


def by_distance(gauge: np.ndarray, target: np.ndarray, pairs: pd.DataFrame) -> list[dict]:
    """One row per distance band; `gauge` and `target` are (days, stations) mm with NaN for no value."""
    x, y = np.log1p(gauge), np.log1p(target)
    spread = (y - np.nanmean(y, axis=0)) ** 2
    out = []
    for lo, hi in zip(EDGES_KM[:-1], EDGES_KM[1:]):
        band = pairs[(pairs["km"] >= lo) & (pairs["km"] < hi)]
        for name, part in (("all", band), ("level", band[band["climb"] < CLIMB_M]), ("steep", band[band["climb"] >= CLIMB_M])):
            a, b = part["a"].to_numpy(), part["b"].to_numpy()
            ok = np.isfinite(x[:, a]) & np.isfinite(y[:, b])
            if not ok.any():
                continue
            day = np.nonzero(ok)[0]
            wet = (gauge[:, a] >= WET_MM) & ok
            out.append({"km": [lo, hi], "height": name, "station_pairs": int(len(part)), "pair_days": int(ok.sum()),
                        **skill(((x[:, a] - y[:, b]) ** 2)[ok], spread[:, b][ok], day),
                        "wet_when_gauge_wet": round(float((target[:, b][wet] >= WET_MM).mean()), 3) if wet.any() else None})
    return out


def build_report() -> dict:
    stations = C.load_stations()
    stations = stations[stations["elev_m"].notna()].reset_index(drop=True)
    reports = T.to_reports(T.load_store())
    times = [r.time for r in reports]
    store = late_store(live_run.load_run_config())
    last = min(max(times).date(), store.dates()[-1])
    days = [d.date() for d in pd.date_range(min(times).date() + timedelta(days=1), last)]
    versions = S.latest_versions(reports)
    gauge = np.array([[np.nan if (v := S.imd_day_total(versions, w, d)[0]) is None else v for w in stations["wmo"]] for d in days])
    satellite = np.array([C.satellite_at(store, stations, d) for d in days])
    enough = (np.isfinite(gauge) & np.isfinite(satellite)).sum(axis=0) >= MIN_DAYS
    stations, gauge, satellite = stations[enough].reset_index(drop=True), gauge[:, enough], satellite[:, enough]
    pairs = pair_table(stations)
    return {"spec": "docs/superpowers/specs/2026-12-28-aetherguard-all-season-levels.md", "first_day": days[0], "last_day": days[-1],
            "stations": int(len(stations)), "min_days": MIN_DAYS, "wet_mm": WET_MM, "climb_m": CLIMB_M, "bootstrap": BOOT,
            "satellite_at_b": by_distance(gauge, satellite, pairs),
            "gauge_at_b": by_distance(gauge, gauge, pairs[pairs["a"] != pairs["b"]])}


if __name__ == "__main__":
    report = jsonable(build_report())
    dump_json(PROJECT_ROOT / "reports" / REPORT, report)
    for key in ("satellite_at_b", "gauge_at_b"):
        print(key, *(f"{r['km']} {r['height']:5} n={r['pair_days']:6} {r['skill']:+.2f} {r['ci95']} wet {r['wet_when_gauge_wet']}"
                     for r in report[key]), sep="\n")
    sys.exit(0)
