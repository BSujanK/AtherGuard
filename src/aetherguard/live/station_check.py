"""What weather stations measured on the day, beside what the satellite gave at each station: a direct check of the rain
behind an alert that changes no level, risk or confidence (spec 2026-12-28-aetherguard-all-season-levels.md, section 6).

    python -m aetherguard.live.station_check stations      # rewrite configs/weather_stations.csv from the GHCN station list

The totals are the stations' own SYNOP reports, decoded by `ingest.synop` for the IMD day (03 to 03 UTC). They never reach the
integrity engine. A station without a usable total says why; it is never read as dry.
"""
from __future__ import annotations

import argparse
import sys
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from ..config import PROJECT_ROOT, data_root
from ..features import imerg_features as IF
from ..grid import haversine_km, latlon_to_cell
from ..ingest import synop as S

STATIONS_CSV = PROJECT_ROOT / "configs" / "weather_stations.csv"
BLOCKS = ("42", "43", "44")           # WMO blocks of India, Nepal and Bhutan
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
