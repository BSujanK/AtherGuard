# Ledger: alert evidence (spec 2026-12-27-aetherguard-alert-evidence)

- e7d8276: spec with checks A1-A4, before any number.
- 9c74155, 5f80a84: record (`python -m aetherguard.verify.alert_evidence`), residents (`python -m aetherguard.serve.population <folder>`), live evidence,
  bulletin, CAP sentences, health, outage figures, dashboard. A1, A2, A4 passed; A3 failed (6 of 11 years), so counts are printed and no chance.
- Held-out years 2018-2025: not read. No level, risk or threshold changed.
- Full suite (resumable, two workers): `ls -S tests/test_*.py | xargs -P 2 -n 4 python -m pytest -W error -q`.
