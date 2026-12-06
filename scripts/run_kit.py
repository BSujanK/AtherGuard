"""The public run kit: the files a fresh clone needs to run `python -m aetherguard.live run`, in a public Hugging Face dataset.

    python scripts/run_kit.py build --day YYYY-MM-DD --data DATA_DIR --out STAGING_DIR
    python scripts/run_kit.py publish --dir STAGING_DIR [--repo ID]     needs HF_TOKEN; creates the dataset PUBLIC
    python scripts/run_kit.py fetch [--root REPO_ROOT] [--repo ID]      anonymous; unpacks into <root>/data and verifies

`build` copies the state set of one run date (the models, static tables, rain stores and caches the run reads) and
writes MANIFEST.json, README.md and LICENSES.md beside it. It leaves out everything whose terms do not allow
redistribution or that holds results of a run (see `forbidden`) and stops if one of those paths would be copied.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
from huggingface_hub import HfApi, snapshot_download

from cloud_state import local_files, sha256_of

KIT_REPO = "BSujanK/aetherguard-run-kit"
REPO_TYPE = "dataset"
STATIC_TABLE = "processed/features/static_w5/cell_static.parquet"
INTENSITY_DIR = "processed/imerg_intensity/late"
INTENSITY_DAYS = 14                 # day files D-14..D: the lag-1 model reads D-3..D-1, the rest is slack
FORBIDDEN_TEXT = ("imd", "bipad", "processed/places", "processed/alerts/replay", "labels", "splits", "heldout", "raw/manual")
PERSONAL_PATH = re.compile(r"[A-Za-z]:[\\/]+Users[\\/]|/Users/|/home/\w")
TEXT_SUFFIXES = {".json", ".txt", ".md", ".yaml", ".yml"}
KIT_DOCUMENTS = ("MANIFEST.json", "README.md", "LICENSES.md")

STATIC_PATTERNS = (
    "processed/hazard/model_v3_live/*",
    "processed/hazard/model_v4_live/*",
    "processed/hazard/model_v4_static_live/*",
    "processed/integrity/model/*",
    "processed/alerts/alert_config_v3.json",
    "processed/alerts/post_rules_v3.json",
    "processed/alerts/year_round/levels_year_round.json",
    "processed/features/cell_regions.parquet",
    "processed/features/samples/samples_manifest.json",
    STATIC_TABLE,
    "processed/terrain/cell_terrain.parquet",
    "processed/basemap/india_basemap.npz",
    "processed/basemap/india_basemap.json",
    "processed/rain/forecast_maps.json",
    "raw/ghcnd/ghcnd-stations.txt",
    "raw/ghcnd/ghcnd-inventory.txt",
    "live/cache/imerg_climatology.npz",
    "live/cache/station_climatology.parquet",
)
OPTIONAL = ("processed/basemap/india_basemap.json",)     # and the Early store of the year before: the laptop never built one for 2025

LICENCES = """# Licences and attribution

Every file of this kit comes from a public source or is derived from one. The column "Read from" says where the licence
line was read in the AetherGuard repository; "unverified" marks a statement the repository does not make, which has to
be checked against the source before the file is redistributed or cited.

| Files | Source | Licence | Required attribution | Read from |
|---|---|---|---|---|
| `processed/hazard/model_v3_live`, `model_v4_live`, `model_v4_static_live`, `processed/integrity/model`, `processed/alerts/*.json`, `processed/features/cell_regions.parquet`, `processed/features/samples/samples_manifest.json` | AetherGuard (this project) | MIT | The copyright notice of the repository `LICENSE` | `LICENSE` |
| `processed/terrain/cell_terrain.parquet`; `ter_steep25`, `ter_steep35` of `cell_static.parquet` | Copernicus DEM GLO-90 (ESA / Copernicus) | Free with attribution | Credit ESA / Copernicus; the exact wording is unverified | `docs/data.md`, `static_w5.LICENCES` |
| `lc_*` columns of `cell_static.parquet` | ESA WorldCover 2021 v200 | CC BY 4.0 | Credit ESA WorldCover; the exact wording is unverified | `docs/data.md`, `static_w5.LICENCES` |
| `soil_*` columns of `cell_static.parquet` | ISRIC SoilGrids 2.0 | CC BY 4.0 | Credit ISRIC SoilGrids; the exact wording is unverified | `docs/data.md`, `static_w5.LICENCES` |
| `road_density` column of `cell_static.parquet` | GRIP4 total road density | Not redistributed: the column is NaN in this kit. The repository records GRIP4 as CC0 in `static_w5.LICENCES` but lists roads as OpenStreetMap, ODbL, in `docs/data.md`; the two disagree | none | `docs/data.md`, `static_w5.LICENCES` |
| `processed/basemap/india_basemap.npz`, `.json` | NOAA NCEI ETOPO 2022 (elevation), Natural Earth (country outlines) | NOAA NCEI open data, public domain; Natural Earth, public domain | none stated | `india_basemap.json` (ETOPO), `samples_manifest.json` (Natural Earth) |
| `processed/rain/imerg_late_*.npy`, `imerg_early_*.npy`, their `*_index.json`, `processed/imerg_intensity/late/**`, `live/cache/imerg_climatology.npz` | NASA GPM IMERG V07 (Late and Early runs) | NASA open data (a free Earthdata login is needed to download more of it) | Required wording unverified; cite NASA GPM IMERG V07 | `docs/data.md` |
| `processed/rain/forecast_maps.json` | Quantile maps fitted from NOAA GFS and ECMWF IFS open-data forecasts against IMERG | GFS: public domain; ECMWF IFS open data: CC BY 4.0; IMERG as above | Credit ECMWF; the exact wording is unverified | `docs/data.md` |
| `raw/ghcnd/ghcnd-stations.txt`, `ghcnd-inventory.txt`, `live/cache/station_climatology.parquet` | NOAA GHCN-Daily (the climatology is derived from its gauge records) | Public domain | none stated | `docs/data.md` |

The three models were trained on the same 789 development positives (2007-2017 catalogue records, terms in
`docs/data.md`); their cards were written on 2026-10-15 and 2026-11-11, before the BIPAD and GFLD records were loaded, so
neither is in their training. No landslide record is in this kit. Whether the catalogue terms reach trained weights is
not stated by those sources.

## Not in this kit

IMD gridded and real-time rainfall (the terms say to verify before redistribution; the run downloads the real-time grids
from IMD itself), the outputs of any daily run, place names (GeoNames, OpenStreetMap), the Nepal BIPAD register,
landslide labels, splits and held-out data.
"""

README = """# AetherGuard run kit

The data a fresh clone of [AetherGuard](https://github.com/BSujanK/AtherGuard) needs to run the daily live chain,
as of {day}: the frozen models, the static tables, the IMERG rain stores for {previous} and {year}, the half-hourly rain
days up to {day}, and two caches. It holds no daily output and no IMD data. `LICENSES.md` lists the source and licence of
every file, `MANIFEST.json` the size and SHA-256 of each.

## Run it

```bash
git clone https://github.com/BSujanK/AtherGuard && cd AtherGuard
python -m pip install -e ".[live,cloud]"
python scripts/run_kit.py fetch                     # no token needed; unpacks into data/ and checks every checksum
# an Earthdata login (free) in ~/.netrc:  machine urs.earthdata.nasa.gov login <user> password <password>
python -m aetherguard.live run
```

The run brings the IMERG stores up to date from NASA, so it needs the Earthdata login, and the further the date is from
{day} the more it downloads. The `road_density` column of the static table is blank (see `LICENSES.md`); no model of the
kit reads it.
"""


def kit_patterns(day: date) -> list[str]:
    """The files of the kit for the run of `day`, relative to the data directory: single files, or `<folder>/*`."""
    patterns = list(STATIC_PATTERNS)
    for run in ("late", "early"):
        patterns.append(f"processed/rain/imerg_{run}_index.json")
        patterns += [f"processed/rain/imerg_{run}_{year}.npy" for year in (day.year - 1, day.year)]
    patterns += [f"{INTENSITY_DIR}/{d.year}/{d:%Y%m%d}.npz"
                 for d in (day - timedelta(days=k) for k in range(INTENSITY_DAYS, -1, -1))]
    return patterns


def forbidden(path: str) -> bool:
    """True for a path that must never be in the kit: a daily run's folder, IMD data, the BIPAD register, place names,
    the replay store, labels, splits, held-out data."""
    lowered = path.lower()
    return bool(re.match(r"live/\d{4}-\d{2}-\d{2}/", lowered)) or any(text in lowered for text in FORBIDDEN_TEXT)


def missing_files(day: date, data: Path, patterns: list[str]) -> list[str]:
    """Patterns without any file, except the day files of the intensity window and the optional ones."""
    optional = (*OPTIONAL, f"processed/rain/imerg_early_{day.year - 1}.npy")
    absent = []
    for pattern in patterns:
        if pattern.startswith(INTENSITY_DIR) or pattern in optional:
            continue
        found = (data / pattern[:-2]).is_dir() and any(p.is_file() for p in (data / pattern[:-2]).rglob("*")) \
            if pattern.endswith("/*") else (data / pattern).is_file()
        if not found:
            absent.append(pattern)
    return absent


def blank_roads(source: Path, target: Path) -> None:
    """The static table without its road-density values (same columns, same dtypes): GRIP4 is not redistributed."""
    table = pd.read_parquet(source)
    table["road_density"] = pd.Series(np.nan, index=table.index, dtype=table["road_density"].dtype)
    table.to_parquet(target, index=False)


def build(day: date, data: Path, out: Path) -> list[dict]:
    """Stage the kit of `day` from `data` into `out` (which must be empty or absent); returns the manifest entries."""
    patterns = kit_patterns(day)
    absent = missing_files(day, data, patterns)
    if absent:
        raise SystemExit(f"not in {data}: {', '.join(absent)}")
    paths = local_files(data, patterns)
    refused = [p for p in paths if forbidden(p)]
    if refused:
        raise SystemExit(f"the kit must not hold: {', '.join(refused)}")
    personal = [p for p in paths if Path(p).suffix in TEXT_SUFFIXES and PERSONAL_PATH.search(
        (data / p).read_text(encoding="utf-8", errors="replace"))]
    if personal:
        raise SystemExit(f"a personal path is written in: {', '.join(personal)}")
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f"{out} is not empty")
    for path in paths:
        target = out / path
        target.parent.mkdir(parents=True, exist_ok=True)
        if path == STATIC_TABLE:
            blank_roads(data / path, target)
        else:
            shutil.copyfile(data / path, target)
    entries = [{"path": p, "bytes": (out / p).stat().st_size, "sha256": sha256_of(out / p)} for p in paths]
    (out / "MANIFEST.json").write_text(json.dumps({"schema": 1, "day": day.isoformat(), "files": entries}, indent=1) + "\n",
                                       encoding="utf-8")
    (out / "README.md").write_text(README.format(day=day.isoformat(), year=day.year, previous=day.year - 1), encoding="utf-8")
    (out / "LICENSES.md").write_text(LICENCES, encoding="utf-8")
    return entries


def verify_manifest(folder: Path) -> int:
    """Check every file of `folder/MANIFEST.json` for presence, size and SHA-256; returns the file count."""
    manifest = json.loads((folder / "MANIFEST.json").read_text(encoding="utf-8"))
    bad = [e["path"] for e in manifest["files"]
           if not (folder / e["path"]).is_file() or (folder / e["path"]).stat().st_size != e["bytes"]
           or sha256_of(folder / e["path"]) != e["sha256"]]
    if bad:
        raise SystemExit(f"{len(bad)} file(s) differ from MANIFEST.json: {', '.join(bad)}")
    return len(manifest["files"])


def fetch(root: Path, repo: str) -> int:
    data = root / "data"
    snapshot_download(repo, repo_type=REPO_TYPE, local_dir=data, token=False)
    print(f"fetched and verified {verify_manifest(data)} files into data/")
    return 0


def publish(folder: Path, repo: str) -> int:
    token = os.environ.get("HF_TOKEN", "")
    if not token:
        raise SystemExit("set the environment variable HF_TOKEN")
    count = verify_manifest(folder)
    api = HfApi()
    api.create_repo(repo, repo_type=REPO_TYPE, private=False, exist_ok=True, token=token)
    api.upload_folder(repo_id=repo, folder_path=folder, repo_type=REPO_TYPE, token=token,
                      commit_message=f"Run kit of {json.loads((folder / 'MANIFEST.json').read_text(encoding='utf-8'))['day']}")
    print(f"published {count} files to {repo}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    build_cmd = sub.add_parser("build")
    build_cmd.add_argument("--day", type=date.fromisoformat, required=True)
    build_cmd.add_argument("--data", type=Path, required=True)
    build_cmd.add_argument("--out", type=Path, required=True)
    publish_cmd = sub.add_parser("publish")
    publish_cmd.add_argument("--dir", type=Path, required=True)
    publish_cmd.add_argument("--repo", default=KIT_REPO)
    fetch_cmd = sub.add_parser("fetch")
    fetch_cmd.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    fetch_cmd.add_argument("--repo", default=KIT_REPO)
    args = parser.parse_args(argv)
    if args.command == "build":
        entries = build(args.day, args.data, args.out)
        print(f"staged {len(entries)} files, {sum(e['bytes'] for e in entries) / 1e6:.1f} MB")
        return 0
    try:
        return publish(args.dir, args.repo) if args.command == "publish" else fetch(args.root, args.repo)
    except Exception as exc:
        # The text of a Hub error can name the repository and echo a request: print the class only.
        print(f"run_kit {args.command} failed: {type(exc).__name__}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
