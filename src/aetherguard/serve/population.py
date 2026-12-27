"""Inhabitants of every cell, from WorldPop's 2020 grids (spec 2026-12-27-aetherguard-alert-evidence, E4).

    python -m aetherguard.serve.population <folder with the country files>

The files are WorldPop "Unconstrained individual countries 2000-2020, UN adjusted (1 km)", `<iso3>_ppp_2020_1km_Aggregated_UNadj.tif`, from
data.worldpop.org. A pixel counts for the cell its centre lies in. The table says where people live, not who is in danger.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

from ..config import PROJECT_ROOT
from ..grid import cell_center, latlon_to_cell
from . import districts as DI

FILE = PROJECT_ROOT / "configs" / "cell_population.csv"
COUNTRIES = ("ind", "npl", "btn", "pak", "chn", "bgd", "mmr")
ATTRIBUTION = "population: WorldPop 2020, 1 km, UN adjusted (CC BY 4.0, doi:10.5258/SOTON/WP00671)"


def cell_sums(values: np.ndarray, lat: np.ndarray, lon: np.ndarray, cells: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(people, pixels with a value) per cell of `cells` (sorted), from a grid with the given row and column centres."""
    ids = latlon_to_cell(np.repeat(lat, len(lon)), np.tile(lon, len(lat)))
    at = np.minimum(np.searchsorted(cells, ids), len(cells) - 1)
    known = (cells[at] == ids) & (values.ravel() >= 0)
    return (np.bincount(at[known], weights=values.ravel()[known], minlength=len(cells)), np.bincount(at[known], minlength=len(cells)))


def build(folder: Path, cells: np.ndarray) -> pd.DataFrame:
    import rasterio
    from rasterio.windows import from_bounds

    cells = np.sort(np.asarray(cells, dtype=np.int64))
    lat, lon = cell_center(cells)
    people, pixels = np.zeros(len(cells)), np.zeros(len(cells), dtype=np.int64)
    for iso in COUNTRIES:
        with rasterio.open(Path(folder) / f"{iso}_ppp_2020_1km_Aggregated_UNadj.tif") as src:
            b, pad = src.bounds, 0.1
            west, east = max(b.left, lon.min() - pad), min(b.right, lon.max() + pad)
            south, north = max(b.bottom, lat.min() - pad), min(b.top, lat.max() + pad)
            if west >= east or south >= north:
                continue
            window = from_bounds(west, south, east, north, src.transform).round_offsets().round_lengths()
            values, t = src.read(1, window=window), src.window_transform(window)
        found = cell_sums(values, t.f + t.e * (np.arange(values.shape[0]) + 0.5), t.c + t.a * (np.arange(values.shape[1]) + 0.5), cells)
        people, pixels = people + found[0], pixels + found[1]
    return pd.DataFrame({"cell_id": cells, "people": np.where(pixels > 0, people, np.nan), "pixels": pixels})


def main() -> int:
    cells = pd.read_parquet(DI.out_dir() / "cell_districts.parquet", columns=["cell_id"])["cell_id"].to_numpy()
    table = build(Path(sys.argv[1]), cells)
    table[["cell_id", "people"]].round().astype("int32").to_csv(FILE, index=False, lineterminator="\n")
    print(f"{len(table)} cells, {table['people'].sum() / 1e6:.1f} million people, {int(table['people'].isna().sum())} cells without data, "
          f"pixels per cell {table['pixels'].min()}-{table['pixels'].max()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
