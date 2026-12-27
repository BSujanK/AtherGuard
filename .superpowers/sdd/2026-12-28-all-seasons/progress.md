# All-season levels: ledger

Request (user, 28 December 2026): resolve the out-of-season limits behind the notice "Outside the tested season".

- 2026-12-28 02:4x IST, background: IMERG Late half-hourly, January to May 2018-2025 (data only, no landslide read). Resumable; rerun the same command:
  `PYTHONPATH=src AETHERGUARD_DATA_DIR=<data> python -m aetherguard.ingest.imerg_hh --run late --start 2018-01-01 --end 2025-05-31 --days 01-01:05-31 --workers 4`
  Log: `<data>/logs/imerg_hh_jan_may.log`

## Rulings
- 28 Dec: spec docs/superpowers/specs/2026-12-28-aetherguard-all-season-levels.md committed before any number of the study was computed. The uniform
  scales of reports/phase8_year_round.md had been read before.
- 28 Dec: Zenodo 20084989 (Himalaya) is a supporting set only: no trigger, source or accuracy stated.
