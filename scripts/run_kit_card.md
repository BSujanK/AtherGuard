---
pretty_name: AetherGuard run kit
language:
- en
license: other
license_name: aetherguard-run-kit-mixed
license_link: LICENSE
tags:
- geospatial
- landslides
- early-warning
- natural-hazards
- precipitation
- nasa-imerg
- himalaya
- western-ghats
- lightgbm
- tabular
task_categories:
- tabular-classification
configs:
{{configs_yaml}}
---

<p align="center"><img src="https://raw.githubusercontent.com/BSujanK/AtherGuard/main/docs/images/logo.svg" width="96" alt="AetherGuard logo"></p>

<h1 align="center">AetherGuard run kit</h1>

<p align="center"><em>The frozen models, static tables and rain stores a fresh clone of AetherGuard needs to run its daily landslide chain.</em></p>

<p align="center"><a href="https://github.com/BSujanK/AtherGuard">GitHub repository</a> · <a href="LICENSE">LICENSE</a></p>

<p align="center"><img src="https://raw.githubusercontent.com/BSujanK/AtherGuard/main/docs/images/live-map.png" width="720" alt="The AetherGuard live map of 29 November 2026: every scored cell coloured by its alert level"></p>

## Quick start

```bash
git clone https://github.com/BSujanK/AtherGuard && cd AtherGuard
python -m pip install -e ".[live,cloud]"
python scripts/run_kit.py fetch      # no token; unpacks into data/ and checks every SHA-256 in MANIFEST.json
# a free NASA Earthdata login in ~/.netrc (_netrc on Windows):
#   machine urs.earthdata.nasa.gov login <user> password <password>
python -m aetherguard.live run
```

Tested on 2026-12-06 from a fresh clone and this kit, with no token: the run completed with 0 audit violations in under
two minutes on a laptop. A fresh install has no earlier days, so its alert hysteresis starts empty: 343 of the 36,792 cells had a
different level than in the project's own run that day. The run downloads the rain of the days after the kit's from NASA, so
it needs the Earthdata login and fetches more the further the date is from {{day}}.

## Dataset Details

### Dataset Description

AetherGuard scores every 0.05-degree cell of the Indian Himalaya, Nepal, Bhutan and the Western Ghats each morning for the
chance of a rain-triggered landslide, for today and for D+1 to D+3. {{cells_total}} cells are scored: {{cells_himalaya}} in the Himalaya
and {{cells_ghats}} in the Western Ghats (`processed/features/samples/samples_manifest.json`). It is a research prototype and is not
validated for issuing public warnings.

This kit is only what a clone needs to run that daily chain: the frozen models, the sensor-integrity engine, the alert
configuration, the per-cell terrain and static tables, the IMERG rain stores, and two caches. It is as of {{day}}.
It holds no landslide records, no labels and no output of a daily run.

### Dataset Sources

- **Code:** https://github.com/BSujanK/AtherGuard
- **Licences and attribution of each file:** [LICENSE](LICENSE)

## Uses

### Direct Use

Running the daily chain on your own machine, re-deriving a published day, and reading the models, tables and rain stores to
study how the chain works.

### Out-of-Scope Use

- Issuing public warnings. The chain is a research prototype.
- Reading levels outside June to September as validated. They were validated on those months only, and a run outside them is
  marked on every alert.
- Training a model. The kit has no labels.

## Dataset Structure

The kit has {{total_files}} files, {{total_mb}} MB. `MANIFEST.json` lists the path, size and SHA-256 of each.

### What's inside

| Path group | Files | MB | Source |
|---|---|---|---|
{{inside_table}}

### Models

Each folder holds a frozen LightGBM model (`model.txt`), a 20-member ensemble for the uncertainty band, the calibration
(`calibrator.json`, and `calibrator_regions.json` where it is per region), `card.json` (inputs and training summary),
`cv_results.json` and `FROZEN.json` (the checksums the run verifies before it uses the model).

| Folder | Inputs | Ensemble members | Scores |
|---|---|---|---|
{{models_table}}

### Tables

{{tables}}

`road_density` in the static table is blank on purpose: GRIP4 road density is not redistributed. No model in the kit reads it.

### Rain stores and day files

- `processed/rain/imerg_<run>_<year>.npy` (`late` and `early`): float32 array of daily rain in mm, shape (days of the year,
  {{rain_rows}}, {{rain_cols}}) on the IMERG domain grid, UTC days, NaN where a day is missing. `imerg_<run>_index.json` lists the days
  present.
- `processed/imerg_intensity/late/<year>/<yyyymmdd>.npz`: four maps of one IMD day from the half-hourly Late run, `max1h`,
  `max3h`, `max6h` and `wet_hours`.
- `processed/rain/forecast_maps.json`: the quantile maps that bias-correct the GFS and ECMWF forecast rain.

## Dataset Creation

### Curation Rationale

The project's data tree is built by a long pipeline from many downloads. A reader who only wants to run the daily chain
should not have to rebuild it, so this kit holds exactly the files that run reads.

### Source Data

#### Data Collection and Processing

`scripts/run_kit.py build` copies the files from the project's data tree, blanks the road-density column and writes
`MANIFEST.json`, this card and `LICENSE`. `fetch` verifies every file against the manifest and fails on a mismatch.

The kit holds none of these, and the build stops if one would be copied: IMD gridded and real-time rain (its terms say to
verify before redistribution; the run downloads the real-time grids from IMD itself), the output of any daily run, the Nepal
BIPAD register, landslide labels, train and test splits, held-out data, and place names (GeoNames, OpenStreetMap).

#### Who are the source data producers?

NASA (GPM IMERG), NOAA (GFS forecasts, GHCN-Daily, ETOPO 2022), ECMWF (IFS open data), ESA and Copernicus (DEM GLO-90,
WorldCover), ISRIC (SoilGrids) and Natural Earth. The models, the integrity engine, the alert configuration and the
region table are the project's own. [LICENSE](LICENSE) gives each file's licence.

### Annotations

None. The kit has no human annotation and no labels.

## Bias, Risks, and Limitations

These come from the Limitations section of the repository README.

- **Little ground truth.** The held-out set is 92 records of 87 independent slides, 63 short of the project's target of 150,
  so detection rates carry wide intervals.
- **Reported landslides are biased** toward roads and towns. Precision is relative between models at the same alert burden,
  not an absolute false-alarm rate.
- **Validated season.** Levels were validated on June to September.
- **Thin gauge coverage and satellite under-reading.** On 30 July 2024, the day of the Wayanad landslides, the IMD gauge grid
  recorded 179.2 mm at Wayanad, the nearest trusted gauge 154.9 mm, CHIRPS 43.5 mm (0 mm on the UTC day) and ERA5 66.9 mm.
- **The rain stores stop before the run date.** The Late store ends on {{late_last}} and the Early store on {{early_last}}; a run
  on a later date downloads the missing days first.
- **Hysteresis starts empty** in a fresh install (see the quick start).

### Recommendations

Treat a published level as a research output to compare and audit, not as a warning. Read the confidence and the reasons
that come with every alert.

## Citation

```bibtex
@software{aetherguard2026,
  author  = {B, Sujan Kumar and Hudali, Apeksha Sanjay},
  title   = {AetherGuard: sensor-integrity and landslide early-warning prototype for the Himalaya and the Western Ghats},
  year    = {2026},
  version = {0.1.0},
  url     = {https://github.com/BSujanK/AtherGuard}
}
```

APA: B, S. K., & Hudali, A. S. (2026). *AetherGuard: sensor-integrity and landslide early-warning prototype for the Himalaya
and the Western Ghats* (Version 0.1.0) [Computer software]. https://github.com/BSujanK/AtherGuard

## Dataset Card Authors

B Sujan Kumar, Apeksha Sanjay Hudali.

## Dataset Card Contact

Open an issue at https://github.com/BSujanK/AtherGuard/issues.
