# Running AetherGuard

Commands assume Git Bash on Windows and the virtual environment in `.venv` (on Linux or macOS use `.venv/bin/python`).
Dates are IST.

## The pipeline

Every stage is a module CLI; their order and module names live in `configs/pipeline.yaml`.

```bash
.venv/Scripts/python -m aetherguard.pipeline status                 # outputs present, frozen-manifest check, last run per stage
.venv/Scripts/python -m aetherguard.pipeline run --dry-run          # what would run, be reused or be skipped
.venv/Scripts/python -m aetherguard.pipeline run                    # everything, stopping at the first failure
.venv/Scripts/python -m aetherguard.pipeline run --from features --to integrity_engine
.venv/Scripts/python -m aetherguard.pipeline run --only corrector --force
.venv/Scripts/python -m aetherguard.pipeline run --offline          # skip network stages unless their outputs exist
.venv/Scripts/python -m aetherguard.finalreport                     # reports/FINAL_REPORT.md from the phase reports
```

Each stage runs as a subprocess with its log in `logs/pipeline/<stage>.log`, and every run is recorded in
`logs/pipeline/run_<timestamp>.json`. Frozen outputs (splits, samples, feature stores, integrity and corrector tables,
models) are checksummed; a stage whose frozen outputs verify is reported as reused, and only its own `--force` replaces
them.

## The daily live run

```bash
.venv/Scripts/python -m aetherguard.live run                        # today's run into data/live/<date>/
.venv/Scripts/python -m aetherguard.live run --date 2026-11-28 --backtest --force   # recompute a past day (rewrites it; use --config to write elsewhere)
powershell -File scripts/install_daily_task.ps1                     # the Windows task that runs it at 11:00 IST
```

A run writes `run.json`, the alert tables per lead (`alerts.parquet`, `risk_D1..3.parquet`), the feature tables, a
freshness record per source and a bulletin, and re-derives the day in an independent audit before it counts as
published. Its settings are in `configs/live_run.yaml`: the lead-0 model (`lead0_model_config`), the forecast-lead model
(`lead_model_config`) and the October-December treatment (`year_round`).

## The daily run on GitHub Actions

The workflow `.github/workflows/live-daily.yml` runs the same command. GitHub starts
scheduled runs up to nine hours late or drops them, so there are 13 schedules a day and each does what the clock asks for (`scripts/cloud_gate.py`):

- Before 11:00 IST one run waits for the run time, in steps of an hour. The environment `wait-one-hour` holds each step; no
  runner is in use meanwhile. Without its timer the early runs end at once and the day is computed when a later one starts.
- After 11:00 a run computes the day, or ends in about a minute when the day is finished.
- Every run first computes any of the three days before that have no finished run. The issue log records that such a day was made late, and it sends no CAP message.
- The install, the copies of the state and the run itself are tried again when they fail. From 18:00 IST a day without a
  result fails the job, and GitHub mails the owner.
- Package versions are fixed in `deploy/cloud/constraints.txt`, which the tests on GitHub use too.

The data state (models, static tables, rain stores, the last 30 days of `data/live`, caches) lives in a
private Hugging Face dataset, `<hf-user>/aetherguard-state`; `scripts/cloud_state.py` copies it to the runner before the
run and the changes back afterwards. The design is in `docs/superpowers/specs/2026-12-06-aetherguard-cloud-daily-run.md`.

Set once, in the repository settings: under Environments, a new environment `wait-one-hour` with a wait timer of 60 minutes; and
under Secrets and variables, Actions:

| Name | Kind | Holds |
|---|---|---|
| `EARTHDATA_USERNAME`, `EARTHDATA_PASSWORD` | secrets | the NASA Earthdata login (IMERG half-hourly days) |
| `HF_TOKEN` | secret | a Hugging Face token that can write to the dataset |
| `AETHERGUARD_STATE_REPO` | variable | `<hf-user>/aetherguard-state` |
| `CLOUD_SCHEDULE_ENABLED` | variable | `true` to let the schedules run |
| `VERCEL_TOKEN` | secret | a Vercel token for the public dashboard; without it the site is not updated |

Seed the dataset once from the machine that holds the data tree, with `HF_TOKEN` and `AETHERGUARD_STATE_REPO` set in the
shell and the `cloud` extra installed (`pip install -e ".[cloud]"`). Use the newest day the laptop has run:

```bash
.venv/Scripts/python scripts/cloud_state.py seed --date 2026-12-05    # creates the private dataset, one commit
```

Dispatch a run by hand from the Actions tab (workflow `live-daily`, Run workflow), or with
`gh workflow run live-daily.yml -f date=2026-12-05 -f backtest=true`. `date` is the IST date (empty: today). A backtest
takes only inputs issued before the data cut-off of the date and writes to `data/live_backtest` and
`reports/live_backtest`, which are uploaded to the dataset next to the live days, so it never touches a published day.

Read a run in the job summary: status (and whether a retry is recommended), failed and late sources, audit violations,
the lead-0 level counts, run time and peak memory. It holds no data rows, since the log of a public repository is public.
A run that publishes with `retry_recommended` ends green with a warning annotation; the next schedule recomputes it.
The first day of each month, after the push, the workflow squashes the dataset history so the rewritten year files do
not pile up.

To show the cloud's days in the local dashboard, run `powershell -File scripts/pull_live.ps1`. It copies every finished
day the local `data/live` lacks and continues the local copy of the cloud's issue log; it stops if that log was rewritten. `HF_TOKEN` and `AETHERGUARD_STATE_REPO` must be set in the user
environment.

## What was issued, and when

Every publication adds one line to an append-only log, `data/live/issued/<local|cloud>/log.jsonl`. A line holds the run
day, the time of issue, the leads, the SHA-256 of the published files and the hash of the line before it, so a later change
to a line or a file shows. The levels as issued are kept beside it, as are the district warnings as CAP 1.2 files (status
Draft; nothing is sent, and the code refuses `Actual`).

```bash
.venv/Scripts/python -m aetherguard.live log verify                 # recompute the chain and the files' hashes
.venv/Scripts/python -m aetherguard.live log import                 # once: the days from before the log existed
.venv/Scripts/python -m aetherguard.live health --deadline 18:00    # what is wrong today; exit 1 when something is
.venv/Scripts/python -m aetherguard.verify accountability           # reports/accountability.{json,md}
```

A rerun of a published day replaces it only when it is at least as complete. A day that lacks a forecast, its rain or a
clean audit is tried again by the next start. `verify accountability` counts the first publication of each day, and only
what was said before the day (D+1 to D+3) or on it (D); a day without a run is a miss for every landslide on it. Reported
landslides come from `data/raw/manual/live_events/*.csv`, with the header given under Verification. To add one, put the
report in `live_events/raw/<year>.csv` and run
`python -m aetherguard.verify inventory --dir data/raw/manual/live_events`.

On GitHub the job `record` of `live-daily` runs this check after every daily run. It reads the issue logs, the levels and the
landslides from the private dataset and writes `data/live/accountability.{json,md}` and the closed months of the running
score back to it; the job summary shows the counts and the score. Nothing collects landslides by itself: a new report counts once its file is in
the dataset, and for the running score that must be within 30 days after the end of its month.

```bash
hf download <hf-user>/aetherguard-state --repo-type dataset --include "data/raw/manual/live_events/*" --local-dir .
hf upload <hf-user>/aetherguard-state data/raw/manual/live_events data/raw/manual/live_events --repo-type dataset
```

On a machine that already holds published days, run `live log import` once before the first run with the log: it refuses a log
that has lines. A state dataset that already holds days the cloud run computed needs the same, with those days only, under the
issuer `cloud`; without it the health step fails until the next day is run (2026-12-23). A new state dataset needs the two files of the `district_warnings` block of `configs/live_run.yaml`
(`cloud_state.py seed` uploads them with the rest). A run that was killed is undone by the next start, or at once with
`python -m aetherguard.live restore`.

The laptop task first copies the days it missed from the cloud run, and takes over the cloud's run of the day when its own
fails; it needs `HF_TOKEN` and `AETHERGUARD_STATE_REPO` in the user environment for that. The cloud workflow prints the hash of
its newest log line in the public job summary and fails after 18:00 IST when a run or lead is missing, so GitHub
notifies the owner.

## The run kit

`scripts/run_kit.py` packs what a run reads into a public Hugging Face dataset, `BSujanK/aetherguard-run-kit`, so
someone with a clone and an Earthdata login can run the chain without the pipeline's data tree.

```bash
python scripts/run_kit.py fetch                  # anonymous; unpacks into data/ and checks every SHA-256 in MANIFEST.json
python -m aetherguard.live run                   # needs ~/.netrc for urs.earthdata.nasa.gov
```

The kit holds the frozen models and integrity engine, the alert configuration, the static tables, the IMERG daily stores
of the run year and the one before, the half-hourly rain days of the last two weeks, the GHCN station lists and two
caches, 0.4 GB in all, as of the day named in its `MANIFEST.json`. The run brings the rain stores up to date from NASA, so
it downloads more the further the date is from the kit's. It holds no output of a daily run and no IMD data (the run
downloads IMD's real-time grids itself), no place names, no landslide labels or splits, and the road-density column of
the static table is blank because GRIP4 is not redistributed (no model reads it). `LICENSE` in the kit lists the
source, licence and attribution of every file; the lines it marks "unverified" are not stated in this repository.

The maintainer builds and publishes it from the machine that holds the data tree:

```bash
python scripts/run_kit.py build --day 2026-12-05 --data data --out ../run-kit-staging
HF_TOKEN=... python scripts/run_kit.py publish --dir ../run-kit-staging    # creates the dataset public, one commit
```

`build` stops if a path of an excluded kind (a daily run's folder, anything IMD, BIPAD, places, replay, labels, splits,
held-out) or a personal path in a text file would be copied.

## The API and the dashboard

```bash
powershell -File scripts/start_dashboard.ps1                        # build if needed, start the API, open the browser
powershell -File scripts/start_dashboard.ps1 -Stop                  # stop the API that script started
.venv/Scripts/python -m aetherguard.serve.api --port 8790           # the API alone (binds 127.0.0.1 only)
```

The API serves the built dashboard at `/` next to the JSON routes `/api/*`, `/risk`, `/risk/cell/{id}`, `/sensors`,
`/alerts`, `/health` and `/docs`. It is read-only and bound to localhost. The Windows task **AetherGuard dashboard** runs
`start_dashboard.ps1 -Serve` after logon; it rebuilds `dashboard/dist` when the sources are newer.

Dashboard development: `cd dashboard`, then `npm ci`, `npm run dev` (Vite on `http://localhost:5173`, proxying the API),
`npm run test` (Vitest), `npm run lint`, `npm run build`, and `npm run smoke -- http://127.0.0.1:8790` (headless Chromium
checks every view shows real data with no console error).

### The dashboard on Vercel

The public dashboard is `https://aetherguard-xi.vercel.app`. It has no server: `aetherguard.serve.public_site` writes the answers of the API for the
last three live days to compressed files, and the dashboard built with `npm run build:public` reads those. IMD rain, which
may not be passed on, is left out of the files, with the row and the line that show it. The daily workflow publishes the site after every new
result. To do it by hand, from a machine with the live days:

```bash
cd dashboard && npm ci && npm run build:public && cd ..
python deploy/vercel/stage.py <out dir>                             # about 60 MB; a second call computes only changed days
vercel deploy <out dir> --prod --yes --project aetherguard
```

## Verification

```bash
.venv/Scripts/python -m aetherguard.verify baseline                 # reports/phase7_verification_baseline.{json,md}
.venv/Scripts/python -m aetherguard.verify ledger                   # reports/live_verification.{json,md}
```

The right-day study, the alert evidence and the command that computes both again are in [reproducing.md](reproducing.md).

Alerts are matched to landslide records within 10 km and a day (tolerant) or on the same cell and day (cell-exact), with
bootstrap intervals, and compared with simple models raising the same alert burden. Reported events for the live ledger
are CSV files in `data/raw/manual/reported_events/` with the header
`date,latitude,longitude,location_text,source_url,accuracy_km`.

## Single steps and studies

The pipeline and the live run call most modules themselves. These are run by hand:

| Command (`python -m ...`) | Does |
|---|---|
| `aetherguard.alerts.derive_imerg` | the alert parameters measured on IMERG and the IMD grid (`reports/phase8_alert_config_v4`); not adopted, the live run keeps `alert_config_v3.json` |
| `aetherguard.ingest.gfs_build --archive` | archived GFS runs, one file per issue day; `--live` for the newest |
| `aetherguard.ingest.ecmwf_build --archive` | the same for ECMWF; `--publication` measures when a run becomes available |
| `aetherguard.live.audit_registration` | which rain grid is registered right, judged by the gauges |
| `aetherguard.live.season_validity` | in which months each part of the chain was developed and tested |
| `aetherguard.live.replay_report <replay_root>` | past days replayed side by side |
| `aetherguard.serve.population` | inhabitants per cell from WorldPop (`configs/cell_population.csv`) |
| `aetherguard.verify.alert_evidence` | what a district warning has been worth, 2007-2017 |
| `aetherguard.verify.reproduce` | every number of the study again |

`configs/storm_calendar.json` is written by `aetherguard.hazard.right_day_alerts` and read by the live running score. It must not
change once the score has started, so the module stops when it would.

## Tests

```bash
.venv/Scripts/python -m pip install -e ".[serve,audit,live,challengers,cloud,dev]"   # every extra the tests import
.venv/Scripts/python -m pytest -W error          # default: offline, synthetic fixtures, no data tree
.venv/Scripts/python -m pytest -m realdata       # checks against the real data under data/
.venv/Scripts/python -m pytest -m live           # hits real network sources
cd dashboard && npm run test                     # the dashboard
```
