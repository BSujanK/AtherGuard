# Ledger: accountability programme (branch `accountability`)

Spec: docs/superpowers/specs/2026-12-23-aetherguard-accountability.md

## Background jobs
- 2026-12-23 landslide report harvest for the live period, resumable (GDELT answers are cached under `<out>/gdelt/`):
  `python -m aetherguard.verify harvest --start 2026-10-09 --end 2026-12-22 --out <data>/raw/manual/harvest_2026`
  with AETHERGUARD_DATA_DIR = the main data tree, PYTHONPATH=src; log `<data>/live/logs/harvest_2026.log`.
