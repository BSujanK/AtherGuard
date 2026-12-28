<p align="center">
  <img src="docs/images/logo.svg" width="112" height="112" alt="AetherGuard logo">
</p>

<h1 align="center">AetherGuard</h1>

<p align="center"><em>Daily landslide early-warning maps for the Himalaya and the Western Ghats, at 5 km resolution,
that check their own rain inputs before trusting them.</em></p>

<p align="center">
  <a href="https://github.com/BSujanK/AtherGuard/actions/workflows/tests.yml"><img src="https://github.com/BSujanK/AtherGuard/actions/workflows/tests.yml/badge.svg" alt="tests"></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/BSujanK/AtherGuard" alt="licence"></a>
  <img src="https://img.shields.io/python/required-version-toml?tomlFilePath=https%3A%2F%2Fraw.githubusercontent.com%2FBSujanK%2FAtherGuard%2Fmain%2Fpyproject.toml" alt="Python version from pyproject.toml">
  <a href="https://github.com/BSujanK/AtherGuard/commits/main"><img src="https://img.shields.io/github/last-commit/BSujanK/AtherGuard" alt="last commit"></a>
</p>

AetherGuard scores every 5 km cell of the Himalaya and the Western Ghats each morning for the chance of a rain-triggered
landslide, today and for the next three days. It is for researchers and disaster-risk teams who want warnings they can check.

- **Checks its rain before using it.** Gauge readings get a trust score, and missing or contradictory data escalate an alert
  instead of staying quiet ([how it works](docs/architecture.md)).
- **Today and three days ahead.** 36,792 cells from NASA IMERG satellite rain, plus GFS and ECMWF forecast rain for D+1 to D+3.
- **Decided on landslides it never saw.** Each model change passed a rule written before its one held-out look ([results](#results)).
- **Every alert says why.** A level, a data confidence, the top model inputs and the rain sources side by side.

## Results

![The live map on 29 Nov 2026: 36,792 cells scored, Emergency cells in the Nilgiris and the Western Ghats](docs/images/live-map.png)

Each change was compared with the model it would replace at the same alert burden, on held-out landslides:

| Change | Compared with | Held-out test | Outcome | Report |
|---|---|---|---|---|
| v4 model for today's alerts | v4-int, the model then live | 2018–2025, 87 independent slides | Adopted: no detection lower, one higher | [phase7](reports/phase7_static_susceptibility.md) |
| v4-static for the D+1 to D+3 forecasts | v3 forecast leads | 2025, after a 2022–2024 gate | Adopted: gate passed, no-harm veto not triggered | [phase8 leads](reports/phase8_leads_v5_heldout.md) |
| No uncertain-high raise in October–December | Current levels, raise on all year | Oct–Dec 2018–2025 | Adopted: Watch cut 26% (Himalaya), 25% (Western Ghats), 0 of 3 slides lost | [phase8 year-round](reports/phase8_year_round.md) |
| Forecast leads with rain intensity (v4) | v3 forecast leads | 2021–2024 | Not adopted: 9 of 12 rows higher, 2 lower | [phase8 leads v4](reports/phase8_leads_v4_heldout.md) |

The levels as published today, on the same 87 slides ([phase8 options](reports/phase8_operating_point_options.md)):

| Level | Alert within 10 km and a day | Alert on the slide's own cell and day |
|---|---|---|
| Watch or above | 87 | 81 |
| Warning or above | 79 | 61 |
| Emergency | 67 | 40 |

**Does it know the day?** Most of a landslide model's score can come from knowing where and in which months slides are
reported. On 2007–2017, a map with a calendar and no weather reaches 94% of the model's gain in ordinary AUC over chance. Compared
only with other days of the same month at the same place, the model ranks the landslide day above 73% of them, about as well
as the day's rain alone (73%) and NASA's LHASA v2 (74% on the days it covers) ([right-day study](reports/phase11_right_day.md)).

**Does that hold in later years?** One final test on June–December 2018–2025, declared first, on 91 landslide cell-days in 71 storm
clusters. Earlier model decisions had already used them, so these are not unseen events. Three of five claims were supported. The model ranks the
landslide day above 74% of the month's other days, which repeats a result known before. Warning alerts hit 65 of the 91 cell-days, where the
same alert days at a random date would hit 49, and the running score of the Emergency alerts passed its limit of 20; the hit counts behind
these two were partly known. Two claims were not supported: that the map alone reaches at least 80% of the gain (86%, 98.75% interval 77% to 96%), and
that the model equals one day of rain (0.026 lower, −0.060 to +0.006). The rain is the archived satellite record, not what had arrived by
11:00 ([final test](reports/phase14_final_test.md)).

**What is a warning worth?** In the Himalaya from June to September, a landslide was recorded on 1 in 4,129 district-days below
Warning, 1 in 619 at Warning and 1 in 228 at Emergency. Each bulletin prints the record behind its warnings
([alert evidence](reports/phase12_alert_evidence.md)).

The numbers of the right-day study and the alert evidence are computed again by one command, and none of 36,611 differed
([how to repeat it](docs/reproducing.md)). The [model card](docs/model-card.md) lists the training data, the limits and the
declared claims that failed.

## Quick start

Python 3.13. Tested on Windows in a fresh clone with no data; on Linux or macOS use `.venv/bin/python`.

```bash
git clone https://github.com/BSujanK/AtherGuard.git && cd AtherGuard
py -3.13 -m venv .venv                     # Linux/macOS: python3.13 -m venv .venv
.venv/Scripts/python -m pip install -e ".[serve,audit,live,challengers,cloud,dev]"
.venv/Scripts/python -m pytest -q tests/test_live_run_scenarios.py
```

That last command runs the whole daily chain (ingest, scoring, forecast scenarios, alerts, audit) on synthetic sources:

```text
..............                                                           [100%]
14 passed in 10.42s
```

The full suite is `.venv/Scripts/python -m pytest -W error` (3,588 tests, offline, no data needed; about 12 minutes on the test laptop with the test files split over two processes).

## Usage

The commands below need the data tree under `data/` (git-ignored, built by the pipeline) and, for the IMERG downloads, a
NASA Earthdata login in `~/_netrc` (Windows) or `~/.netrc`. They were not run in the clean environment above.

### Run it yourself

The frozen models, static tables and rain stores are in a public dataset, so a clone can run the daily chain without
rebuilding the pipeline:

```bash
python -m pip install -e ".[live,cloud]"
python scripts/run_kit.py fetch          # about 0.4 GB from BSujanK/aetherguard-run-kit into data/, checksums verified
# put your NASA Earthdata login in ~/.netrc:  machine urs.earthdata.nasa.gov login <user> password <password>
python -m aetherguard.live run
```

Tested on 2026-12-06 from a fresh clone with no token: the run completed with 0 audit violations in under two minutes.
A new install has no earlier days, so for its first few days the hysteresis holds nothing and its levels can differ from
the project's own run (343 of 36,792 cells on that day). `docs/running.md` has the details and the licence note.

### Run the daily alerts

```bash
.venv/Scripts/python -m aetherguard.live run                        # today's run into data/live/<date>/
.venv/Scripts/python -m aetherguard.live run --date 2026-11-28 --backtest --force   # recompute a past day
```

A run writes `run.json`, alert tables for each lead, a bulletin, and an independent audit of the day.
`scripts/install_daily_task.ps1` schedules it for 11:00 IST.

### Open the dashboard and the API

```bash
powershell -File scripts/start_dashboard.ps1                        # build if needed, start the API, open the browser
.venv/Scripts/python -m aetherguard.serve.api --port 8790           # the API alone, on http://127.0.0.1:8790
```

The dashboard shows a 3D map, an alert feed with explanations, district warnings with the record of earlier ones, and
sensor and source health. The API is read-only and
binds to `127.0.0.1`; its routes are listed at `/docs`.

![Alert detail for Coonoor on 29 Nov 2026](docs/images/alert-detail.png)

### Rebuild the pipeline

```bash
.venv/Scripts/python -m aetherguard.pipeline status                 # each stage: outputs present, manifest, last run
.venv/Scripts/python -m aetherguard.pipeline run --dry-run          # what would run, be reused or be skipped
.venv/Scripts/python -m aetherguard.pipeline run --only corrector --force
```

Frozen outputs (splits, samples, feature stores, models) are checksummed and replaced only by their stage's `--force`.

### Verify alerts against reported landslides

```bash
.venv/Scripts/python -m aetherguard.verify baseline                 # reports/phase7_verification_baseline.{json,md}
.venv/Scripts/python -m aetherguard.verify ledger                   # reports/live_verification.{json,md}
.venv/Scripts/python -m aetherguard.verify accountability           # reports/accountability.{json,md}
```

Every publication goes into an append-only, hash-chained log. `accountability` judges the live service by what that log shows
was said in time, and counts a day without a run as a miss. See [docs/running.md](docs/running.md#what-was-issued-and-when).

## How it works

```mermaid
flowchart LR
    IMERG[NASA IMERG<br/>Late + Early] --> F[Features per cell and day]
    DEM[Terrain and<br/>static layers] --> F
    GH[Rain gauges] --> I[Sensor integrity<br/>trust per reading]
    I --> C[Data confidence]
    IMD[IMD real-time<br/>gauge grid] --> C
    F --> M0[v4 model<br/>today, 41 inputs]
    FC[GFS + ECMWF<br/>forecast rain] --> M1[v4-static model<br/>D+1 to D+3, 35 inputs]
    F --> M1
    M0 --> A[Alert engine]
    M1 --> A
    C --> A
    A --> AU[Audit]
    AU --> O[Bulletin, API, dashboard]
```

The models are LightGBM with monotone constraints (more rain or a steeper slope never lowers risk), a 20-model ensemble
for the uncertainty band and calibration per region. Rules on top add a rain trigger, hysteresis and a blind-sensor
escalation. Every published day is re-derived by an independent audit. Details: [docs/architecture.md](docs/architecture.md).

## Documentation

- [Model card](docs/model-card.md): what the models are for, how they were tested, which claims failed
- [Reproducing the study](docs/reproducing.md): the commands, their order and the inputs we cannot pass on
- [Architecture](docs/architecture.md): the daily run step by step, the offline pipeline, the code layout
- [Running AetherGuard](docs/running.md): every command for the pipeline, the live run, the dashboard and the tests
- [Data sources and licences](docs/data.md): each input, its use and its terms
- [Final report](reports/FINAL_REPORT.md): the offline phases 0-4 (integrity engine, corrector, first hazard models, alerts), generated from the result files; the live-model decisions are in the reports linked under [Results](#results)
- [Drift report](docs/egm/2026-11-30_DRIFT_REPORT.md): where the code now differs from each design document
- Design: [system design](docs/superpowers/specs/2026-09-30-aetherguard-design.md),
  [accuracy roadmap](docs/superpowers/specs/2026-11-02-aetherguard-accuracy-roadmap.md)

## Limitations

- **Little ground truth.** The held-out set is 92 records of 87 independent slides, 63 short of the project's target of 150
  ([phase7_heldout_expanded](reports/phase7_heldout_expanded.md)), so detection rates carry wide intervals.
- **Reported landslides are biased** toward roads and towns. Precision is relative between models at the same alert
  burden, not an absolute false-alarm rate.
- **Short live record.** Of the 69 days from 16 October to 23 December 2026, 46 were issued in full and in time, and one
  reported landslide is on file, a miss on a day that was computed late ([accountability](reports/accountability.md)). That is
  too few to say how good the live warnings are.
- **Validated season.** Levels were validated on June to September; runs outside it are marked on every alert.
- **Thin gauge coverage and satellite under-reading.** On 30 July 2024, the day of the Wayanad landslides, the IMD gauge
  grid recorded 179.2 mm at Wayanad, CHIRPS 43.5 mm (0 mm on the UTC day) and ERA5 66.9 mm.
- **Data terms.** Inputs keep their own licences ([docs/data.md](docs/data.md)); the Nepal BIPAD register has none and is
  never committed.

## Contributing

Issues and pull requests are welcome. Work on a branch, and keep `pytest -W error` and the dashboard's `npm run test`
passing (the [tests workflow](.github/workflows/tests.yml) runs both). Changes to alert rules or thresholds must come with
a comparison at the same alert burden on development seasons (`aetherguard.verify`).

## Citation

Cite AetherGuard with the metadata in [`CITATION.cff`](CITATION.cff) (GitHub shows it under "Cite this repository"):

```bibtex
@software{aetherguard2026,
  author  = {B, Sujan Kumar and Hudali, Apeksha Sanjay},
  title   = {AetherGuard: sensor-integrity and landslide early-warning prototype for the Himalaya and the Western Ghats},
  year    = {2026},
  version = {0.1.0},
  url     = {https://github.com/BSujanK/AtherGuard}
}
```

## Contributors

| | |
|---|---|
| **B Sujan Kumar** | [@BSujanK](https://github.com/BSujanK) |
| **Apeksha Sanjay Hudali** | [@APEKSHAHUDALI](https://github.com/APEKSHAHUDALI) |

## License

[MIT](LICENSE) © 2026 B Sujan Kumar and Apeksha Sanjay Hudali. The data sources keep their own terms.
