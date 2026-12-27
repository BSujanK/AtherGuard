# Ledger: alert evidence (spec 2026-12-27-aetherguard-alert-evidence)

- e7d8276: spec with checks A1-A4, before any number.
- 9c74155, 5f80a84: record (`python -m aetherguard.verify.alert_evidence`), residents (`python -m aetherguard.serve.population <folder>`), live evidence,
  bulletin, CAP sentences, health, outage figures, dashboard. A1, A2, A4 passed; A3 failed (6 of 11 years), so counts are printed and no chance.
- Held-out years 2018-2025: not read. No level, risk or threshold changed.
- Full suite (resumable, two workers): `ls -S tests/test_*.py | xargs -P 2 -n 4 python -m pytest -W error -q`.

## After the independent review (2026-12-27)

Verdict: approve with fixes, 12 findings, all taken (spec section 5). Declared checks unchanged: A1, A2, A4 pass, A3 fails.
Full suite, resumable: `ls -S tests/test_*.py | xargs -P 2 -n 4 python -m pytest -q -W error -p no:cacheprovider`
Full suite on `3ab67de`: 3,544 passed, 2 skipped, 1 failed. The failure was the exact response of `/api/warnings`, which now has the declared field
`evidence`; the test states it, and that file passes (175). Later commits touch only the dashboard and that test; dashboard tests 479 passed.
Not merged: needs the user's yes.
