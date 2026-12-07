# AetherGuard: the daily live run on GitHub Actions

Date: 2026-12-06. Status: approved by the user in conversation (option "GitHub Actions + private Hugging Face
dataset"; the dashboard stays on the laptop). Nothing replaces the laptop's daily task until the parity check of §6
passes and the user says yes.

## 1. Goal

Run `python -m aetherguard.live run` every day at 11:00 IST without the laptop. Cost: $0. Measured on the laptop
(`data/live/*/run.json`, 2026-11-16 to 11-30): a run takes 3–6 minutes (one took 23).

## 2. Where things live

| What | Where | Why |
|---|---|---|
| Code, configs, tracked reports | this public repository | already there |
| Run state (models, static tables, rain stores, recent outputs, caches) | private Hugging Face dataset `<hf-user>/aetherguard-state` (100 GB free for private repositories) | the data tree is never published; some inputs restrict redistribution |
| Earthdata login, HF token | GitHub Actions secrets `EARTHDATA_USERNAME`, `EARTHDATA_PASSWORD`, `HF_TOKEN`; dataset id in the repository variable `AETHERGUARD_STATE_REPO` | never in code or logs |

Nothing from `data/` and no bulletin is committed to the repository (bulletins are git-ignored today and stay so).

## 3. The state set (from a file-access trace of one run, 2026-12-06)

Paths relative to the repository root. `Y` is the year of the run date, `D` the run date.

Read every run, written never (seeded once from the laptop):
- `data/processed/alerts/alert_config_v3.json`, `post_rules_v3.json`, `year_round/levels_year_round.json`
- `data/processed/basemap/india_basemap.npz`
- `data/processed/features/cell_regions.parquet`, `samples/samples_manifest.json`, `static_w5/cell_static.parquet`
- `data/processed/hazard/model_v3_live/**`, `model_v4_live/**`, `model_v4_static_live/**`
- `data/processed/integrity/model/**`
- `data/processed/places/cell_places.parquet`
- `data/processed/terrain/cell_terrain.parquet`
- `data/processed/rain/forecast_maps.json`
- `data/raw/ghcnd/ghcnd-inventory.txt`, `ghcnd-stations.txt`

Read and written by the run (pulled before, pushed after):
- `data/processed/rain/imerg_late_{Y-1,Y}.npy`, `imerg_early_{Y-1,Y}.npy`, `imerg_late_index.json`,
  `imerg_early_index.json` (the run brings the Late store up to date over 130 days, so January needs year Y−1)
- `data/processed/rain/ecmwf_imdday_*.npz`, `gfs_imdday_*.npz`, `data/processed/imerg_intensity/late/<Y>/*.npz`:
  only the files dated D−14 to D+4 are pulled
- `data/live/cache/**`
- `data/live/<date>/**` for D−3 to D−1 (hysteresis and the blind-hold limit read earlier days), and the new day pushed
- `reports/live/<D>.md` and `reports/live/audit/**` of D (the bulletin and audit, pushed to the dataset only)
- `data/processed/alerts/replay/**` if the run writes it

The exact read set must be re-derived by the builder from the code (`configs/live_run.yaml`, `live/run.py`,
`live/sources.py`, `live/adapter.py`) and checked against the trace summary in this spec; any file the code can read that
is missing above is a bug in this list.

## 4. Components

1. `scripts/cloud_state.py` (no new package; `huggingface_hub` as a new optional extra `cloud`):
   - `pull --date D` downloads the state set for D from the dataset into the working tree;
   - `push --date D` uploads the files the run created or changed (a single commit per run, message with the date and
     run status);
   - `seed` uploads the full state set from the laptop's data tree (first time only);
   - `squash` squashes the dataset history (monthly, so rewritten 106 MB year files do not pile up);
   - the pattern list is one pure function `state_patterns(day)` with unit tests (year boundary, the date windows).
   - Reads `HF_TOKEN` and `AETHERGUARD_STATE_REPO` from the environment; never prints them.
2. `.github/workflows/live-daily.yml`:
   - `schedule` at 05:37 UTC (11:07 IST) plus retries at 06:07, 06:37, 07:07, 09:17, 12:47 and 16:17 UTC (the run is idempotent: a complete
     day is skipped, `retry_recommended` days are recomputed); `workflow_dispatch` with optional `date` and `backtest`
     inputs;
   - `concurrency: live-daily` (no overlap), `timeout-minutes: 60`, `permissions: contents: read, actions: write`;
   - steps: checkout; Python 3.13 with pip cache; `pip install -e ".[live,cloud]"`; write `~/.netrc` for
     `urs.earthdata.nasa.gov` from the secrets with mode 600; `cloud_state.py pull`; `python -m aetherguard.live run`
     (plus `--date/--backtest` when dispatched); `cloud_state.py push` (also on failure, so partial outputs and logs are
     kept); a job summary with run status, failed sources, audit violations and the levels count (no data rows);
   - re-enable this workflow through the REST API on each run, so the 60-day inactivity pause does not stop it
     (unverified that this resets the counter; a monthly check of the workflow state is the fallback);
   - monthly (first day) `cloud_state.py squash`.
3. Laptop: `scripts/pull_live.ps1` downloads new `data/live/<date>/` days from the dataset so the local dashboard shows
   them; a Windows task runs it hourly. The laptop's daily task stays until §6 passes and the user says yes.

## 5. Risks

- IMD real-time (`imdpune.gov.in`) may not answer GitHub's US runners; the run then publishes with IMD missing and
  confidence Degraded. Measured by the first dispatched run (`freshness.json`).
- Earthdata and NOAA/ECMWF downloads from GitHub runners: measured by the first run.
- The runner's memory: measured by the first run (`/usr/bin/time -v` around the live run).
- Linux versus Windows: the CI suite already runs on Windows only; the live run has never run on Linux. The parity
  check (§6) is the test.
- Public logs: Actions logs of a public repository are public. The job prints no data rows, paths under the home
  directory, or secrets.

## 6. Parity check (acceptance)

1. Seed the dataset from the laptop.
2. Dispatch the workflow with `date` = a recent day that the laptop also ran, `backtest: true`, into a scratch
   `live_dir` (config override), and run the same backtest on the laptop.
3. Pass when: both runs are `complete`, audit violations 0 in both, and `alerts.parquet` and `risk_D1..3.parquet` have
   identical levels for every cell (risks equal to 1e-9 relative), and the same failed sources (IMD may differ if the
   runner cannot reach it; then compare with that source excluded on both sides and report it).
4. Then three scheduled cloud days in a row complete with audit 0, and the user says yes before the laptop's daily task
   is disabled (not deleted).
