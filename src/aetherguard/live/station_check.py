"""What weather stations measured on the day, beside what the satellite gave at each station: a direct check of the rain
behind an alert that changes no level, risk or confidence (spec 2026-12-28-aetherguard-all-season-levels.md, section 6).

    python -m aetherguard.live.station_check stations      # rewrite configs/weather_stations.csv from the GHCN station list

The totals are the stations' own SYNOP reports, decoded by `ingest.synop` for the IMD day (03 to 03 UTC). They never reach the
integrity engine. A station without a usable total says why; it is never read as dry.

`step` runs once the levels of the day are decided and writes `station_check.json` to the run directory. The bulletins come from
the US National Weather Service's ring, which keeps about a day. A rerun that gets none keeps the file of the earlier run.
"""
from __future__ import annotations

import argparse
import logging
import sys
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import requests

from ..config import PROJECT_ROOT, data_root
from ..features import imerg_features as IF
from ..grid import haversine_km, latlon_to_cell
from ..ingest import synop as S
from ..ingest import synop_store as store
from .sources import project_path, write_json_atomic

log = logging.getLogger(__name__)

KEY = "station_check"                 # the block of configs/live_run.yaml and the record of run.json
FILE = "station_check.json"
STATIONS_CSV = PROJECT_ROOT / "configs" / "weather_stations.csv"
BLOCKS = ("42", "43", "44")           # WMO blocks of India, Nepal and Bhutan
CONNECTIONS = 4                       # files read at a time
TIMEOUT_S = 20.0                      # to connect, and between two pieces of an answer
REACH_KM = 100.0                      # stations farther than this from every scored cell are left out of the table


def read_station_list(path: Path, blocks: tuple[str, ...] = BLOCKS) -> pd.DataFrame:
    """Stations of `ghcnd-stations.txt` (NOAA, fixed width) with a WMO number in `blocks`."""
    rows = [(line[80:85], line[41:71].strip().title(), float(line[12:20]), float(line[21:30]), float(line[31:37]))
            for line in Path(path).read_text(encoding="ascii", errors="replace").splitlines()
            if line[80:85].strip() and line[80:82] in blocks]
    out = pd.DataFrame(rows, columns=["wmo", "name", "lat", "lon", "elev_m"])
    out["elev_m"] = out["elev_m"].where(out["elev_m"] > -900)       # -999.9: not known
    return out.drop_duplicates("wmo").sort_values("wmo").reset_index(drop=True)


def load_stations(path: Path = STATIONS_CSV) -> pd.DataFrame:
    return pd.read_csv(path, dtype={"wmo": str})


def day_totals(reports: list[S.Report], wmo: list[str], day: date) -> pd.DataFrame:
    """(wmo, measured_mm, how) of the IMD day `day`; `measured_mm` is NaN when there is no usable total."""
    versions = S.latest_versions(reports)
    found = [S.imd_day_total(versions, station, day) for station in wmo]
    return pd.DataFrame({"wmo": wmo, "measured_mm": np.array([np.nan if v is None else v for v, _ in found], dtype=float),
                         "how": [how for _, how in found]})


def satellite_at(view, stations: pd.DataFrame, day: date) -> np.ndarray:
    """IMERG on the IMD day `day` at each station's pixel (mm); `view` has `gather(rows, cols, first_day, length)`."""
    rows, cols = np.divmod(IF.cell_pixels(latlon_to_cell(stations["lat"].to_numpy(), stations["lon"].to_numpy())), IF.imerg_mod.COLS)
    utc = view.gather(rows, cols, day - timedelta(days=1), 2)
    return IF.imd_day_series(utc)[:, 0]


def _download(url: str, stop_at: float) -> bytes:
    """The body of `url`; TimeoutError once `stop_at` has passed, however slowly the bytes come."""
    with requests.get(url, headers=store.HEADERS, timeout=TIMEOUT_S, stream=True) as response:
        response.raise_for_status()
        body = bytearray()
        for piece in response.iter_content(65536):
            if time.monotonic() > stop_at:
                raise TimeoutError("the time for the bulletins is used up")
            body += piece
    return bytes(body)


def fetch_reports(day: date, now: datetime, budget_s: float, fetch: Callable[[str], bytes] | None = None
                  ) -> tuple[list[S.Report], dict]:
    """The reports in the ring files written from just before the end of the IMD day `day` up to `now`, and how many files were
    listed, read, failed and, once `budget_s` seconds had passed, not read."""
    stop_at = time.monotonic() + budget_s
    fetch = fetch or (lambda url: _download(url, stop_at))
    first = S.imd_day_window(day)[1] - timedelta(minutes=10)
    listed = [(name, stamp) for name, _, stamp in store.parse_listing(fetch(store.RING_URL + "ls-l").decode("latin-1"), now)
              if first <= stamp <= now]
    late = object()

    def read(name: str):
        if time.monotonic() > stop_at:
            return late
        try:
            return fetch(store.RING_URL + name).decode("latin-1")
        except Exception as exc:          # one unreadable file does not lose the others
            log.warning("ring file %s not read: %s", name, type(exc).__name__)
            return None

    with ThreadPoolExecutor(CONNECTIONS) as pool:
        texts = list(pool.map(read, [name for name, _ in listed]))
    reports = [r for text, (_, stamp) in zip(texts, listed) if isinstance(text, str) for r in S.parse_bulletins(text, stamp, BLOCKS)]
    return reports, {"listed": len(listed), "read": sum(isinstance(t, str) for t in texts),
                     "failed": sum(t is None for t in texts), "not_read": sum(t is late for t in texts)}


def step(day: date, cfg: dict, view, alerts: pd.DataFrame, run_dir: Path, now: datetime,
         fetch: Callable[[str], bytes] | None = None) -> dict:
    """The run.json `station_check` record of the run of `day`; writes `<run_dir>/station_check.json` when it is ok. Never
    raises: a failure is the record. The totals cannot be fetched again after a day, so without new ones the file of an earlier
    run of the same day stays (`kept_earlier`)."""
    block = cfg.get(KEY) or {}
    if not block.get("enabled"):
        return {"status": "disabled", "reason": f"`{KEY}.enabled` is not true in configs/live_run.yaml"}
    try:
        record = _measure(day, block, view, alerts, run_dir, now.astimezone(timezone.utc), fetch)
    except Exception as exc:              # a side output: whatever goes wrong, the run publishes as before
        log.warning("station check of %s failed: %s", day, type(exc).__name__)
        record = {"status": "failed", "reason": type(exc).__name__}
    return record if record["status"] == "ok" else {**record, "kept_earlier": (run_dir / FILE).is_file()}


def _measure(day: date, block: dict, view, alerts: pd.DataFrame, run_dir: Path, now: datetime, fetch) -> dict:
    end, radius = S.imd_day_window(day)[1], float(block["radius_km"])
    if not timedelta(0) <= now - end <= timedelta(hours=float(block["ring_hours"])):
        return {"status": "unavailable", "reason": "the bulletins of this day are not in the ring, which keeps about a day"}
    reports, files = fetch_reports(day, now, float(block["budget_s"]), fetch)
    stations = load_stations(project_path(block["stations"]))
    table = stations.merge(day_totals(reports, stations["wmo"].tolist(), day), on="wmo", validate="one_to_one")
    table["satellite_mm"] = satellite_at(view, stations, day)
    clean = lambda v, digits: None if pd.isna(v) else round(float(v), digits)
    rows = [{"wmo": r.wmo, "name": r.name, "lat": r.lat, "lon": r.lon, "elev_m": clean(r.elev_m, 0),
             "measured_mm": clean(r.measured_mm, 1), "satellite_mm": clean(r.satellite_mm, 1), "how": r.how}
            for r in table.itertuples(index=False)]
    known = table[table["measured_mm"].notna()]
    if known.empty:
        return {"status": "unavailable", "reason": "no station's total for this day was in the bulletins", "files": files}
    write_json_atomic(run_dir / FILE, {"day": day.isoformat(), "window_end_utc": end.isoformat(timespec="minutes"),
                                       "radius_km": radius,
                                       "all_read": files["read"] == files["listed"], "source": store.NWS_LICENCE, "stations": rows})
    high = alerts[alerts["level"] >= 2]
    near = np.array([haversine_km(a, b, known["lat"].to_numpy(), known["lon"].to_numpy()).min() <= radius
                     for a, b in zip(high["lat"], high["lon"])], dtype=bool)
    return {"status": "ok", "reason": None, "file": FILE, "files": files, "radius_km": radius,
            "radius_from": block["measured"], "stations": len(table), "stations_with_total": len(known),
            "warning_or_above": {"cells": len(high), "with_station_in_radius": int(near.sum())}}


def build_stations(say=print) -> pd.DataFrame:
    from ..integrity.stations import ghcnd_raw_dir
    table = read_station_list(ghcnd_raw_dir() / "ghcnd-stations.txt")
    cells = pd.read_parquet(data_root() / "processed" / "terrain" / "cell_terrain.parquet", columns=["lat", "lon"])
    nearest = np.array([haversine_km(a, b, cells["lat"].to_numpy(), cells["lon"].to_numpy()).min()
                        for a, b in zip(table["lat"], table["lon"])])
    inside = IF.cell_pixels(latlon_to_cell(table["lat"].to_numpy(), table["lon"].to_numpy())) >= 0
    table = table[(nearest <= REACH_KM) & inside].reset_index(drop=True)
    table.to_csv(STATIONS_CSV, index=False, lineterminator="\n")
    say(f"{len(table)} stations within {REACH_KM:.0f} km of a scored cell")
    return table


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("step", choices=("stations",))
    parser.parse_args(argv)
    build_stations()
    return 0


if __name__ == "__main__":
    sys.exit(main())
