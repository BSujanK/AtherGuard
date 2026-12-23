# Ledger: accountability programme (branch `accountability`)

Spec: docs/superpowers/specs/2026-12-23-aetherguard-accountability.md

## Background jobs
- 2026-12-23 landslide report harvest for the live period, resumable (GDELT answers are cached under `<out>/gdelt/`):
  `python -m aetherguard.verify harvest --start 2026-10-09 --end 2026-12-22 --out data/raw/manual/reported_events/queue_2026`
  run from the main checkout; log `logs/harvest_2026.log`.
