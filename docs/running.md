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

The workflow `.github/workflows/live-daily.yml` runs the same command at 05:37 UTC (11:07 IST), with retries at 06:07, 06:37,
07:07, 09:17, 12:47 and 16:17 UTC (GitHub delays or drops scheduled runs, and off-peak minutes fare better; a scheduled run that starts before 10:45 IST does nothing, so a late retry cannot compute the next day before its rain is out). The data state (models, static tables, rain stores, the last 30 days of `data/live`, caches) lives in a
private Hugging Face dataset, `<hf-user>/aetherguard-state`; `scripts/cloud_state.py` copies it to the runner before the
run and the changes back afterwards. The design is in `docs/superpowers/specs/2026-12-06-aetherguard-cloud-daily-run.md`.

Set once, in the repository settings under Secrets and variables, Actions:

| Name | Kind | Holds |
|---|---|---|
| `EARTHDATA_USERNAME`, `EARTHDATA_PASSWORD` | secrets | the NASA Earthdata login (IMERG half-hourly days) |
| `HF_TOKEN` | secret | a Hugging Face token that can write to the dataset |
| `AETHERGUARD_STATE_REPO` | variable | `<hf-user>/aetherguard-state` |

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

To show the cloud's days in the local dashboard, run `powershell -File scripts/pull_live.ps1`. It copies the finished
days newer than the newest local one into `data/live`; `HF_TOKEN` and `AETHERGUARD_STATE_REPO` must be set in the user
environment.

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

The public dashboard (https://aetherguard-dashboard.vercel.app) is the same API and dashboard as one Python function
(`deploy/vercel`). On a cold start it copies the newest three live runs, the replay store's live set for those days and
the terrain, basemap and place tables from the private state dataset into `/tmp` (about 215 MB, next to the unpacked
libraries), and fetches new days 30 minutes after the last copy. The project's `HF_TOKEN` variable gives it read access
to the state dataset; the token never reaches the browser.

On every push to `main` that touches the code, the dashboard or `deploy/vercel`, the workflow
`.github/workflows/dashboard-deploy.yml` builds the dashboard, stages the folder with `deploy/vercel/stage.py` and
commits it to the branch `vercel-deploy`; Vercel deploys that branch to production. By hand:

```bash
cd dashboard && npm ci && npm run build && cd ..
python deploy/vercel/stage.py <out dir>                             # the folder Vercel deploys
cd <out dir> && vercel deploy --prod
```

## Verification

```bash
.venv/Scripts/python -m aetherguard.verify baseline                 # reports/phase7_verification_baseline.{json,md}
.venv/Scripts/python -m aetherguard.verify ledger                   # reports/live_verification.{json,md}
```

Alerts are matched to landslide records within 10 km and a day (tolerant) or on the same cell and day (cell-exact), with
bootstrap intervals, and compared with simple models raising the same alert burden. Reported events for the live ledger
are CSV files in `data/raw/manual/reported_events/` with the header
`date,latitude,longitude,location_text,source_url,accuracy_km`.

## Tests

```bash
.venv/Scripts/python -m pip install -e ".[serve,audit,live,challengers,cloud,dev]"   # every extra the tests import
.venv/Scripts/python -m pytest -W error          # default: offline, synthetic fixtures, no data tree
.venv/Scripts/python -m pytest -m realdata       # checks against the real data under data/
.venv/Scripts/python -m pytest -m live           # hits real network sources
cd dashboard && npm run test                     # the dashboard
```
