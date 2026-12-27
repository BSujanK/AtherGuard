# Gauge rain as a model input: v6r against v4

Development seasons 2007-2017 only, year-blocked, 20 seeds, criteria declared in `docs/superpowers/specs/2026-12-23-aetherguard-accountability.md` (section 6). No held-out data was read. Written by `python -m aetherguard.hazard.v6_gauge report`.

**Result: v6r is not adopted.**

PR-AUC 0.01689 against 0.01155: difference +0.00533, 95% interval -0.00236 to +0.01152 (789 landslide cell-days on 470 days).

| Criterion | Check | v4 | v6r | Seed SD | Met |
|---|---|---|---|---|---|
| 1 | pooled PR-AUC higher, 95% interval above 0 | 0.01155 | 0.01689 |  | no |
| 2 | hits per 100,000 alert cell-days, himalaya, warning | 7.395 | 7.346 | 0.84 | yes |
| 2 | hits per 100,000 alert cell-days, himalaya, emergency | 17.46 | 17.24 | 2.2 | yes |
| 2 | hits per 100,000 alert cell-days, western_ghats, warning | 6.716 | 6.937 | 1.37 | yes |
| 2 | hits per 100,000 alert cell-days, western_ghats, emergency | 19.93 | 22.07 | 3.5 | yes |
| 3 | slides detected, himalaya, warning (of 559) | 462.1 | 460 |  | no |
| 3 | slides detected, himalaya, emergency (of 559) | 330.9 | 327.4 |  | no |
| 3 | slides detected, western_ghats, warning (of 88) | 59.95 | 61.9 |  | yes |
| 3 | slides detected, western_ghats, emergency (of 88) | 33.95 | 37.35 |  | yes |

The gauge grid covers 77% of the landslides and 90% of the universe rows; Nepal and Bhutan have none. Share of the model's gain: `imd_acc_1` 2.1%, `imd_acc_3` 0.6%, `imd_acc_7` 0.6%, `imd_acc_30` 0.9%, `imd_vs_irain_30` 2.1%.
