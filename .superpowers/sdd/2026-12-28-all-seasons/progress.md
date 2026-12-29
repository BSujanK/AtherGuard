# All-season levels: ledger

Request (user, 28 December 2026): resolve the out-of-season limits behind the notice "Outside the tested season".

- 2026-12-28 02:4x IST, background: IMERG Late half-hourly, January to May 2018-2025 (data only, no landslide read). Resumable; rerun the same command:
  `PYTHONPATH=src AETHERGUARD_DATA_DIR=<data> python -m aetherguard.ingest.imerg_hh --run late --start 2018-01-01 --end 2025-05-31 --days 01-01:05-31 --workers 4`
  Log: `<data>/logs/imerg_hh_jan_may.log`

## Rulings
- 28 Dec: spec docs/superpowers/specs/2026-12-28-aetherguard-all-season-levels.md committed before any number of the study was computed. The uniform
  scales of reports/phase8_year_round.md had been read before.
- 28 Dec: Zenodo 20084989 (Himalaya) is a supporting set only: no trigger, source or accuracy stated.
- 28 Dec 03:0x: study module src/aetherguard/verify/all_seasons.py. `sums` done (22 files under data/processed/alerts/all_seasons). `levels` resumes from the files
  present: `python <runner> aetherguard.verify.all_seasons levels --workers 2`, log data/logs/all_seasons_levels.log. In a worktree the runner must map
  `data/...` to AETHERGUARD_DATA_DIR (live.sources.project_path does not).
- 28 Dec: first treatment (one factor per period and one for snow) FAILED D3 as declared: 114 of 147 slides kept at Warning or above (77.6%, needed 80%). D1, D2,
  D4 held. Not adopted. reports/phase13_all_season_levels.json holds it. Development years only; no held-out record read.
- 28 Dec: stations (July-November 2026): a gauge tells more than the season's average up to 25 km (reports/phase13_station_agreement.json). 191 stations
  report on most days; 6.5% of the scored cells have one within 25 km.
- 28 Dec: second treatment (`weather`, spec section 2b) declared after the first one's development result and before its own. Run: `sample --workers 2`, then
  `levels --treatment weather --workers 2` (both resume from the files present, log data/logs/all_seasons_weather.log), then `report --treatment weather`.
- 28 Dec: before any check of the second treatment: risk capped at the calibration's measured maximum per region (one step of exactly 1 carried most of the summed risk). sums_* and sample_* recomputed.
- 28 Dec RESULT, second treatment (weather, risk capped): D1 FALSE (pooled Warning ratio 0.60, lower bound 0.434 < 0.5; per period 0.80/0.52/0.51), D2 true, D3 true (130 of 147 = 88%), D4 true. Not adopted. No third treatment. Live levels unchanged; the notice stays, its words become the measured numbers.
- 28 Dec station check wired (display only): live/station_check.py, run.json `station_check`, API field, drawer. Real try on 27 Dec: 177 of 254 stations with a total by 11:10 IST; Srinagar 111.0 mm, Jammu 88.8 mm.
- 28 Dec: review of 8c50ebd running; full suite log scratchpad/full.log; preview served on 8795 from scratchpad/prev. Next: fix review findings, ask the user about main + laptop.
- 28 Dec: all 9 review findings of 8c50ebd fixed (rerun keeps totals, wording, hosted import, trace, time limit, height). Station agreement report unchanged by the decoder fix. Full suite rerun after the fixes: scratchpad/full.log. Waiting on user: main + laptop.
- 28 Dec 07:51 IST: IMERG Jan-May 2018-2025 download done: 1,130 written, 80 already present, 0 failed; all 1,210 day files on disk, readable. No held-out look taken; needs the user's yes and a new declared plan.
- 28 Dec 11:53 IST: user said yes. main fast-forwarded to 75881d8 (CI green); live checkout at fe60f78 (merge into hide-task-windows), dashboard restarted on 8790, smoke 9/9. Today's 11:00 run was made by the old version; first run with station_check and the measured notice: 29 Dec 11:00. Smoke test fix (waits for the history before closing the drawer) is on dashboard-landing only.
- 29 Dec: the lead proposed a test of "count only the rain share" on 2007-2017 and the user said yes. NOT RUN: it exists. `phase9_liquid_rain_trigger.md` (rain minimum on liquid rain, 2 of 5 criteria) and `phase9_v5_phase_split.md` (model on liquid and solid inputs, 3 of 6) both failed, and spec section 2b rules out a third level correction on these years.
  Read from the saved sums (`phase13_all_season_levels_weather.json`, Himalaya, October to May, cell-days with risk at or above the Warning threshold; exact Poisson 95% intervals): mostly snow 11 landslides in 296,431 cell-days, 37 per million [19, 66]; mostly rain in November-February 14, 43 [24, 73]; in March-May 40, 30 [21, 40]; June-September 702, 115 [107, 124]. The slope on the liquid share in the weather fit is -0.05 per standard deviation. So mostly-snow alerts are not shown to be weaker than other out-of-season alerts; the season is what matters. No level change follows.
  Open for the user: the drawer's sentence "Fresh snow rarely triggers a landslide when it falls" suggests a discount these numbers do not show.

## 29 December 2026: alert panel shows the final level only (owner's request)

- Removed from the dashboard: the season and snow notices beside the level; the "Firm" / "Depends on rain forecast" tag in the
  alert panel, the hover card and the feed, with the "Firm only" filter; the Warnings & record view.
- Unchanged: levels, the daily run, the API, the issue log. The season wording stays in the run record and the API.
- Checks: 476 dashboard tests, typecheck, lint, build; smoke test 9 of 9 on the new build against the run of 29 December.
- On the laptop's dashboard since 29 December (`4b42acd`); not on `main`.

## 29 December 2026: speed, public dashboard, cloud run (owner's request)

- `c96ece9`, `347bd48`: server answers from memory, cells fetched before they are clicked, no blurs, one fade between views. Click to chart 260-400 ms before, 43-75 ms after.
- `4edebd1`: `aetherguard.serve.public_site` writes three live days as files (2,204 files, 59 MB); `npm run build:public` reads them; `deploy/vercel/stage.py` builds
  the folder. Checked against the API: 12 maps, 144 cells, 48 histories, equal apart from IMD rain, which is left out.
- `1de2557`: `live-daily.yml` waits for 11:00 IST instead of ending an early start (environment `wait-one-hour`, 60 minutes, set by the owner), makes up missed days (D-3..D-1),
  tries again, fixes package versions (`deploy/cloud/constraints.txt`), publishes the site (secret `VERCEL_TOKEN`, set by the owner).
  Measured from the run list: from 17 to 23 December no run started between 05:00 and 16:00 IST; first results came between 16:33 and 19:05. No day was lost.
- Resume: `git log dashboard-landing`; stage with `python deploy/vercel/stage.py <dir>` and `AETHERGUARD_DATA_DIR` at a copy of the state dataset.

### Same day, evening: deployed and rehearsed

- Laptop dashboard on `050a0a7` (branch `hide-task-windows`), restarted, smoke test 9 of 9.
- Public dashboard deployed by hand from the cloud run's results of 27-29 December: https://aetherguard-xi.vercel.app (Vercel project `aetherguard`, build 2b439779d2624219).
  Smoke test 9 of 9 on the live address. It stays at 29 December until `live-daily.yml` is on `main` and `VERCEL_TOKEN` is set, or it is deployed by hand again.
- Missed-day rehearsal: 28 December removed from a copy, then run on 29 December. Published with 4 leads, logged as line 25 with its real issue time, 0 CAP messages.
  Against the day's own run: D0 and D+1 risks identical or nearly, levels equal in 99.87% (D0), 100% (D+1), 97.79% (D+2) and 98.56% (D+3) of cells.
- Not tested: the new workflow on GitHub itself (it has to be on `main` first), the one-hour wait, the site job with a token.
