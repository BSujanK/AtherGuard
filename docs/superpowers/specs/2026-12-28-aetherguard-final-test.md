# The final test of the right-day study: June-December 2018-2025

Written 2026-12-28, before any number below was computed on a slide of 2018 or later. The owner approved one look on 28 December 2026.
Code: `src/aetherguard/hazard/final_test.py`. Definitions of the scores: `2026-12-27-aetherguard-right-day.md`.

## 1. Question

The right-day study used 2007-2017 only, out of fold. Its findings about the live system are tested here on later years: does the score know
the day, how much of the skill is place and season, does the model add to one day of rain, and do the alerts fall on the right days.

## 2. What was already known about these slides

The slides are not unseen. Each of these used the 92 licence-clean records of 87 independent slides, or a part of them:

- the comparison of v3 with rain, a static map, LHASA and a rain threshold (`phase7_heldout_expanded`);
- the adoption of v4 over v4-int, which looked at detections at equal burden (`phase7_static_susceptibility`);
- the alert levels, the district rule and the October-December rule (phase 8), and the liquid rain trigger (phase 9);
- the forecast leads of v4 and v4-static, on 2021-2025 (phase 8).

A spatial percentile of 89.8 and a temporal percentile of 73.3 were also computed for v4 on held-out slides; the right-day spec quotes them, and
no report defines them. So:

- **F1 and F4 repeat what was partly known** and are not independent evidence. v4 was chosen partly because it detected more of these slides,
  which favours it in both.
- **F2, F3 and F5 were never computed on them.** The choice of v4 raises its P-AUC, which works against F2.
- No number of this test changes the live model, a threshold or an alert level.

## 3. Data

- Slides: cell-days with a reported slide in a scored cell, June to December 2018-2025, the days of the stored season panels.
  The **licence-clean** records decide. All records with Nepal's register (no licence, 1,331 of 1,422 records) are scored the same way and
  shown beside, and decide nothing. A disagreement between the two is reported.
- Live model: the frozen v4 on every one of the 36,792 scored cells and every day, from `alerts/v4_seasons`, scored in November before this study.
  Alerts: the levels after the whole published chain with the thresholds in use.
- Rain: one day of IMERG Late at the same cell-days.
- The map (`calendar_map`) and the `conditional` model: fitted once on all of 2007-2017, five seeds, each with the median tree count of its seven folds.
- Independent unit: the storm cluster (1-degree tile, five-day episode). 10,000 resamples.

## 4. Claims and pass marks

F1 to F4 use 98.75% intervals, 95% for the four together. F5 has its own error rate of 5%.

| claim | supported if | 2007-2017 | chance of support |
|---|---|---|---|
| F1. The score knows the day | T-AUC(v4) interval above 0.5 | 0.737 | 100% |
| F2. Most of the skill is place and season | the map's share of v4's P-AUC gain over 0.5: interval above 0.8 | 0.935 | 96% |
| F3. On the day the model equals one day of rain | T-AUC(v4) - T-AUC(rain1): interval inside -0.05 to +0.05 | -0.001 | 67% |
| F4. Warnings fall on the right days | hits of Warning or above minus the hits the same places' alert days give at a random date of the month: interval above 0 | +0.146 | 98% |
| F5. The running score finds the skill | Emergency alerts, third form (right-day spec, section 14), both regions together, calendar law of `configs/storm_calendar.json`: 20 reached | reached | 51% |

- "Contradicted": the whole interval lies outside the allowed range. "Not supported": anything else. For F5 not reaching 20 is no evidence of no skill.
- The last column: 1,000 draws of 72 storm clusters from 2007-2017 (39 from one year, 33 from seven others, as in the licence-clean set). It is the chance
  if nothing changed. F5 uses Emergency because it had a better chance on 2007-2017 than Warning or above (26%).
- F3 is a claim that a difference is small. The margin of 0.05 is about the gain of one day of rain over three days of rain in the first study (0.035),
  rounded up. A difference of the size found there (0.008) cannot be resolved with 72 storms.

Described, without a test: S-AUC and P-AUC, both alert levels, the regions, 2018 against later years, and `conditional` against v4 and rain. C2 and C3 of the
first study rest on differences below 0.01, so this set can neither confirm nor refute them.

## 5. Rules of the look

1. `development` (done, the numbers above), `fit`, and `rehearse`: the whole program on 90 made-up slides at random places and dates, where nothing should be found.
2. An independent review of this page and the code.
3. `preflight`: the held-out slides are read, their inputs built and v4 on them compared with the stored panel. It shows counts and that difference, no score.
   It records checksums of the inputs, models, panels, code and this page.
4. `look`: once. It needs committed code and unchanged checksums, and refuses when it has been started before. If the program stops before it has shown a
   number, it may be started again after the reason is written in the ledger.
5. Every claim is reported with its verdict in the repository, the paper and the model card, whatever it is. No second version of a claim is tried on these years.
