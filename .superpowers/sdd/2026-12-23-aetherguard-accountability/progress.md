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
- Open: the dashboard server must be restarted to serve `/api/warnings` and `/api/record`.
- `origin/main` 517c840 at 21:33 IST after the user's yes. CI failed: 12 tests expected the issuer `local`, on GitHub's runner it is `cloud`. Fixed in e940200 (conftest); 3467 passed in a fresh environment with GitHub's variables.
- First cloud run on the new code (22:09 IST) skipped the finished day, and its health step failed: the cloud's days had no log. The 17 days the cloud computed (7 to 23 December) imported as issuer `cloud` and uploaded; health on that tree is clean. The record is now 46 full days: on 9 December the cloud's unscored 07:24 run was first.
- Open: a cloud run that computes a day with this code (24 December).

## Cleanup request, 24 Dec 2026 (branch cleanup-2026-12-24)
- Builders' branches cleanup-a and cleanup-b merged (97cbfd8, 48cd8e3) after review; live path split by the lead (f910732, 9b4c7a5, 54d0d0b).
- Proof: 23 Dec rerun with the new code equals the reference run in every table (10 parquet files) and in run.json apart from times and hashes; audit checks equal on real and damaged tables; API answers byte-equal; 10 report renderers equal the committed reports.
- Deleted tests belonged to deleted functions; see the merge diffs. Kept: `geocode_osm.record_cache` (licence record).
- Open: full suite, reviewer, dashboard checks, timing old against new, then fast-forward main before 11:00 IST or after 12:30.
- Final head for merge: 1ea1578 plus this ledger commit. Full suite at 03299a7: 3,448 passed, 2 skipped; after the last change to live/run.py all live tests: 662 passed, 1 skipped. Dashboard: 478 tests, typecheck, lint, build pass.
- Independent review: approve, six minor findings; the three about order of writes and error handling were restored in 1ea1578. The ECMWF fetch was tested on the real server: same fields, no throttling, 59-65 s against 89 s.
- Real day 23 Dec, final code against f629d12: all ten tables equal. Whole run 327 s before, 173 s after (one run each).
- Open: fast-forward main to cleanup-2026-12-24 and the main checkout (`git merge --ff-only`), never during a scheduled run; then watch the next laptop and cloud run.
