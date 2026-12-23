# Ledger: accountability programme (branch `accountability`)

Spec: docs/superpowers/specs/2026-12-23-aetherguard-accountability.md

## Background jobs
- 2026-12-23 landslide report harvest for the live period, resumable (GDELT answers are cached under `<out>/gdelt/`):
  `python -m aetherguard.verify harvest --start 2026-10-09 --end 2026-12-22 --out <data>/raw/manual/harvest_2026`
  with AETHERGUARD_DATA_DIR = the main data tree, PYTHONPATH=src; log `<data>/live/logs/harvest_2026.log`.
- 2026-12-23 full suite: `PYTHONPATH=src <main>/.venv/Scripts/python -m pytest -W error -q -p no:cacheprovider` (restart from the top).
- Branch `accountability-v2` replaces `accountability`, whose commits 98bca29 and later hold compiled files.
- Review 2026-12-23: 16 findings, all fixed in the commit "Review fixes".
