# Ledger: accountability programme (branch `accountability`)

Spec: docs/superpowers/specs/2026-12-23-aetherguard-accountability.md

## Background jobs
- 2026-12-23 landslide report harvest for the live period, resumable (GDELT answers are cached under `<out>/gdelt/`):
  `python -m aetherguard.verify harvest --start 2026-10-09 --end 2026-12-22 --out <data>/raw/manual/harvest_2026`
  with AETHERGUARD_DATA_DIR = the main data tree, PYTHONPATH=src; log `<data>/live/logs/harvest_2026.log`.
- 2026-12-23 full suite: `PYTHONPATH=src <main>/.venv/Scripts/python -m pytest -W error -q -p no:cacheprovider` (restart from the top).
- Branch `accountability-v2` replaces `accountability`, whose commits 98bca29 and later hold compiled files.
- Review 2026-12-23: 16 findings, all fixed in the commit "Review fixes".

## Deployment, 2026-12-23 evening

- Full suite on 45d84c1: 3464 passed, 2 failed on counts that the new routes and the lock file change; both assertions updated in 4813168, their files pass (242).
- Private state dataset: `rule_alternative.json` and `cell_districts.parquet` uploaded and read back identical.
- Main checkout fast-forwarded a2a9c77 to 4813168; 59 days imported into the issue log; user variable `AETHERGUARD_STATE_REPO` set.
- Real run at 21:08 IST: leads 0 to 3 (before it: lead 0 only), 0 audit violations, log line 60, health exit 0; the next start skipped in 26 s.
- Open: `origin/main` is still a2a9c77, so CI and the cloud run have not used this code. Resume: `git push origin accountability-v2:main`, watch `tests`, then dispatch `live-daily`.
- Open: the dashboard server must be restarted to serve `/api/warnings` and `/api/record`.
