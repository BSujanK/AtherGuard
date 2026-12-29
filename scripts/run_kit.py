"""The public run kit: the files a fresh clone needs to run `python -m aetherguard.live run`, in a public Hugging Face dataset.

    python scripts/run_kit.py build --day YYYY-MM-DD --data DATA_DIR --out STAGING_DIR
    python scripts/run_kit.py publish --dir STAGING_DIR [--repo ID]     needs HF_TOKEN; creates the dataset PUBLIC
    python scripts/run_kit.py fetch [--root REPO_ROOT] [--repo ID]      anonymous; unpacks into <root>/data and verifies

`build` copies the state set of one run date (the models, static tables, rain stores and caches the run reads) and
writes MANIFEST.json, the dataset card README.md (from scripts/run_kit_card.md) and LICENSE beside it. It leaves out everything whose terms do not allow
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
REPO_ROOT = Path(__file__).resolve().parents[1]
CARD_TEMPLATE = Path(__file__).with_name("run_kit_card.md")

STATIC_PATTERNS = (
    "processed/hazard/model_v3_live/*",
    "processed/hazard/model_v4_live/*",
    "processed/hazard/model_v4_static_live/*",
    "processed/integrity/model/*",
    "processed/alerts/alert_config_v3.json",
    "processed/alerts/district_cap/rule_alternative.json",
    "processed/alerts/post_rules_v3.json",
    "processed/alerts/year_round/levels_year_round.json",
    "processed/districts/cell_districts.parquet",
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

LICENCE_TABLE = """# Licences of the AetherGuard run kit

Every file of this kit comes from a public source or is derived from one. The column "Read from" says where the licence
line was read in the AetherGuard repository; "unverified" marks a statement the repository does not make, which has to
be checked against the source before the file is redistributed or cited.

| Files | Source | Licence | Required attribution | Read from |
|---|---|---|---|---|
| `processed/hazard/model_v3_live`, `model_v4_live`, `model_v4_static_live`, `processed/integrity/model`, `processed/alerts/**.json` except `district_cap/`, `processed/features/cell_regions.parquet`, `processed/features/samples/samples_manifest.json` | AetherGuard (this project) | MIT, the text below | The copyright notice below | `LICENSE` of the repository |
| `processed/terrain/cell_terrain.parquet`; `ter_steep25`, `ter_steep35` of `cell_static.parquet` | Copernicus DEM GLO-90 (ESA / Copernicus) | Free with attribution | Credit ESA / Copernicus; the exact wording is unverified | `docs/data.md`, `static_w5.LICENCES` |
| `lc_*` columns of `cell_static.parquet` | ESA WorldCover 2021 v200 | CC BY 4.0 | Credit ESA WorldCover; the exact wording is unverified | `docs/data.md`, `static_w5.LICENCES` |
| `soil_*` columns of `cell_static.parquet` | ISRIC SoilGrids 2.0 | CC BY 4.0 | Credit ISRIC SoilGrids; the exact wording is unverified | `docs/data.md`, `static_w5.LICENCES` |
| `road_density` column of `cell_static.parquet` | GRIP4 total road density | Not redistributed: the column is NaN in this kit. Public listings name different licences for it (CC0, CC BY 4.0) | none | `docs/data.md`, `static_w5.LICENCES` |
| `processed/districts/cell_districts.parquet`, `processed/alerts/district_cap/rule_alternative.json` | geoBoundaries (gbOpen) district polygons: India (Pathways Data, lgdirectory.gov.in), Nepal and Bhutan (Wikimedia Commons) | ODbL 1.0; the boundaries of Nepal are in the public domain and those of Bhutan CC BY 3.0 | Contains information from geoBoundaries (gbOpen) and OpenStreetMap contributors, made available under the ODbL 1.0; Bhutan: credit to author 'Babbage' | `docs/data.md`, the `attribution` line of the rule file |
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

CONFIGS = (
    ("terrain", "processed/terrain/cell_terrain.parquet", "Terrain statistics of every 0.05-degree cell of the domain boxes; 36,792 of them are scored."),
    ("static", STATIC_TABLE, "Land-cover and soil shares and steep-slope shares of every cell."),
    ("regions", "processed/features/cell_regions.parquet", "The country and the region (Himalaya, Western Ghats or neither) of every cell."),
    ("station_climatology", "live/cache/station_climatology.parquet",
     "Wet-day (at least 1 mm) rain percentiles of each rain gauge in the integrity engine's training years."),
)
MODELS = (
    ("model_v3_live", "The incumbent: every lead while an input of another model is missing."),
    ("model_v4_live", "Today's alerts (lead 0)."),
    ("model_v4_static_live", "The forecast leads D+1 to D+3."),
)
GROUPS = (
    ("Models: v3-live, v4-live, v4-static-live", ("processed/hazard/",), "AetherGuard, MIT"),
    ("Sensor-integrity engine", ("processed/integrity/",), "AetherGuard, MIT"),
    ("Districts: cell table and warning rule", ("processed/districts/", "processed/alerts/district_cap/"),
     "geoBoundaries (gbOpen) and OpenStreetMap contributors, ODbL 1.0"),
    ("Alert configuration", ("processed/alerts/",), "AetherGuard, MIT"),
    ("Cell regions and samples manifest", ("processed/features/cell_regions", "processed/features/samples/"),
     "AetherGuard, MIT"),
    ("Static layers per cell", ("processed/features/static_w5/",), "ESA WorldCover, ISRIC SoilGrids, Copernicus DEM"),
    ("Terrain per cell", ("processed/terrain/",), "Copernicus DEM GLO-90"),
    ("Base map", ("processed/basemap/",), "NOAA ETOPO 2022, Natural Earth"),
    ("IMERG daily rain stores", ("processed/rain/imerg_",), "NASA GPM IMERG V07"),
    ("Forecast bias-correction maps", ("processed/rain/forecast_maps",), "Fitted from NOAA GFS, ECMWF IFS open data and IMERG"),
    ("Half-hourly rain-intensity days", ("processed/imerg_intensity/",), "NASA GPM IMERG V07"),
    ("GHCN-Daily station lists", ("raw/ghcnd/",), "NOAA GHCN-Daily"),
    ("Caches", ("live/cache/",), "Derived from IMERG and GHCN-Daily"),
)
PLACEHOLDER = re.compile(r"\{\{(\w+)\}\}")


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
        if pattern.endswith("/*"):
            found = any(p.is_file() for p in (data / pattern[:-2]).rglob("*"))
        else:
            found = (data / pattern).is_file()
        if not found:
            absent.append(pattern)
    return absent


def blank_roads(source: Path, target: Path) -> None:
    """The static table without its road-density values (same columns, same dtypes): GRIP4 is not redistributed."""
    table = pd.read_parquet(source)
    table["road_density"] = pd.Series(np.nan, index=table.index, dtype=table["road_density"].dtype)
    table.to_parquet(target, index=False)


def group_of(path: str) -> int:
    for index, (_, prefixes, _) in enumerate(GROUPS):
        if path.startswith(prefixes):
            return index
    raise SystemExit(f"no row of the card's table holds {path}")


def inside_table(entries: list[dict]) -> str:
    totals = [[0, 0] for _ in GROUPS]
    for entry in entries:
        group = totals[group_of(entry["path"])]
        group[0] += 1
        group[1] += entry["bytes"]
    return "\n".join(f"| {label} | {files} | {f'{size / 1e6:.1f}' if size >= 50_000 else '<0.1'} | {source} |"
                     for (label, _, source), (files, size) in zip(GROUPS, totals) if files)


def models_table(out: Path) -> str:
    rows = []
    for name, use in MODELS:
        folder = out / "processed" / "hazard" / name
        inputs = len(json.loads((folder / "card.json").read_text(encoding="utf-8"))["columns"])
        members = len(list((folder / "ensemble").glob("member_*.txt")))
        rows.append(f"| `{name}` | {inputs} | {members} | {use} |")
    return "\n".join(rows)


def config_tables(out: Path) -> str:
    sections = []
    for name, path, description in CONFIGS:
        table = pd.read_parquet(out / path)
        if not isinstance(table.index, pd.RangeIndex):
            table = table.rename_axis("station_id").reset_index()
        fields = "\n".join(f"| `{column}` | {dtype} |" for column, dtype in table.dtypes.items())
        sections.append(f"#### `{name}`\n\n`{path}`: {len(table):,} rows. {description}"
                        + (" `station_id` is the index of the file." if name == "station_climatology" else "")
                        + f"\n\n| Column | dtype |\n|---|---|\n{fields}")
    return "\n\n".join(sections)


def configs_yaml() -> str:
    return "\n".join(f'- config_name: {name}\n' + ("  default: true\n" if index == 0 else "")
                     + f'  data_files:\n  - split: train\n    path: "{path}"'
                     for index, (name, path, _) in enumerate(CONFIGS))


def render_card(day: date, out: Path, entries: list[dict]) -> str:
    """The dataset card: scripts/run_kit_card.md with every `{{name}}` filled from the staged kit."""
    report = json.loads((out / "processed/features/samples/samples_manifest.json").read_text(encoding="utf-8")
                        )["report"]["slope_floor"]["candidate_cells"]["after_floor"]
    rain_shape = np.load(out / f"processed/rain/imerg_late_{day.year}.npy", mmap_mode="r").shape
    last = {run: json.loads((out / f"processed/rain/imerg_{run}_index.json").read_text(encoding="utf-8"))["last_day"]
            for run in ("late", "early")}
    values = {
        "day": day.isoformat(), "configs_yaml": configs_yaml(), "inside_table": inside_table(entries),
        "models_table": models_table(out), "tables": config_tables(out),
        "total_files": str(len(entries)), "total_mb": f"{sum(e['bytes'] for e in entries) / 1e6:.1f}",
        "cells_total": f"{report['total']:,}", "cells_himalaya": f"{report['himalaya']:,}",
        "cells_ghats": f"{report['western_ghats']:,}", "rain_rows": str(rain_shape[1]), "rain_cols": str(rain_shape[2]),
        "late_last": last["late"], "early_last": last["early"]}
    return PLACEHOLDER.sub(lambda match: values[match.group(1)], CARD_TEMPLATE.read_text(encoding="utf-8"))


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
    (out / "README.md").write_text(render_card(day, out, entries), encoding="utf-8")
    (out / "LICENSE").write_text(f"{LICENCE_TABLE}\n## MIT License, for the project's own files\n\n"
                                 f"{(REPO_ROOT / 'LICENSE').read_text(encoding='utf-8')}", encoding="utf-8")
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
    revision = HfApi().repo_info(repo, repo_type=REPO_TYPE, token=False).sha      # an unreachable Hub is an error here; in the next line it is not
    snapshot_download(repo, repo_type=REPO_TYPE, local_dir=data, token=False, revision=revision)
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
