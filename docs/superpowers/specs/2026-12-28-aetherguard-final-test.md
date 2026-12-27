# The final test of the right-day study: June-December 2018-2025

Written 2026-12-28, before this program scored a slide of 2018 or later. The owner approved one look on 28 December 2026.
Corrected the same day after an independent review and before the look: section 2 had left out earlier uses, among them one that answers F1.
Code: `src/aetherguard/hazard/final_test.py`. Definitions of the scores: `2026-12-27-aetherguard-right-day.md`.

## 1. Question

The right-day study used 2007-2017 only, out of fold. Its findings about the live system are tested here on later years: does the score know
the day, how much of the skill is place and season, does the model add to one day of rain, and do the alerts fall on the right days.

## 2. What was already known about these slides

The slides are not unseen. The 92 licence-clean records of 87 independent slides, or a part of them, were used for:

- 2018 alone, since phase 3: two protocols of the first model, the second adopted partly because of the first one's result
  (`phase3_hazard_report`), and the mapping of early to late rain. 2018 supplies 39 of the 72 storm clusters;
- the comparison of v3 with rain, a static map, LHASA and a rain threshold (`phase7_heldout_expanded`);
- operating point C1, not adopted (`phase7_operating_point`);
- the adoption of v4-int, whose six rain-intensity inputs v4 kept (`phase7_rain_intensity`);
- the adoption of v4 over v4-int (`phase7_static_susceptibility`);
- a soil water balance, rejected (listed in the earlier manuscript, Table S3; no report was found in `reports/`);
- the alert levels B_balanced, not confirmed, the district rule and the October-December rule (phase 8);
- the forecast leads, on 2021-2025 (phase 8). `phase8_leads_v4_heldout` also scored records of Nepal's register;
- an earlier manuscript (December 2026, not published), which compared v4 with v4-int on 87 clusters.

Numbers from those uses that bear on the claims:

- **F1 is a repeat.** The manuscript computed the same quantity for v4 on the same panels: the event day against the other days of the month at
  the cell, ties half. The mean over 86 cluster means was 73.3 of 100. Here the mean is over slides. F1 is expected to pass and is no new evidence.
- **F4 is known in part.** At the levels in use, Warning or above hit 61 of 87 slides at their own cell and day (70%, against 82% in 2007-2017;
  `phase8_operating_point_options`). The manuscript compared hits with other dates of the month at v3's larger alert volume: 74 against 65.3.
  The comparison at the published levels is new.
- **F5 is known in part.** Emergency hit 40 of 87 (46%, against 57% in 2007-2017). Emergency was chosen for F5 with that count on record.
- **F2 and F3 were not computed on these slides.** The manuscript's mean rank of the slide's cell within its region, 89.8, concerns place only.
- v4 was chosen partly because it detected more of these slides. That favours it in F1, F3, F4 and F5, and works against F2.

Because the hit rates were lower than in 2007-2017, the chances of support in section 4, which assume no change, are too high for F4 and F5.
No number of this test changes the live model, a threshold or an alert level.

## 3. Data

- Slides: cell-days with a reported slide in a scored cell, June to December 2018-2025, the days of the stored season panels.
  The **licence-clean** records decide. All records with Nepal's register (no licence, 1,331 of 1,422 records) are scored the same way and
  shown beside, and decide nothing. A disagreement between the two is reported.
- Live model: the frozen v4 on every one of the 36,792 scored cells and every day, from `alerts/v4_seasons`, scored in November before this study.
  Alerts: the levels after the whole published chain with the thresholds in use.
- Rain: one day of IMERG Late at the same cell-days. This is the archived Late run, for the model as well, and not what had arrived by the hour of issue.
- The map (`calendar_map`) and the `conditional` model: fitted once on all of 2007-2017, five seeds, each with the median tree count of its seven folds.
  They learn from 1,153 slides and the live v4 from 789, which slightly favours the map in F2.
- Independent unit: the storm cluster (1-degree tile, five-day episode). 10,000 resamples.

## 4. Claims and pass marks

F1 to F4 use 98.75% intervals, 95% for the four together. F5 has its own error rate of 5%.

| claim | supported if | 2007-2017 | chance of support |
|---|---|---|---|
| F1. The score knows the day (a repeat) | T-AUC(v4) interval above 0.5 | 0.737 | 100% |
| F2. Place and month alone reach most of the skill | the map's share of v4's P-AUC gain over 0.5: interval above 0.8, and v4's P-AUC interval above 0.5 | 0.935 | 95.7% |
| F3. On the day the model equals one day of rain | T-AUC(v4) - T-AUC(rain1): interval inside -0.05 to +0.05, and F1 supported | -0.001 | 66.5% |
| F4. Warnings fall on the right days | hits of Warning or above minus the hits the same places' alert days give at a random date of the month: interval above 0 | +0.146 | 97.6% |
| F5. The running score finds the skill | Emergency alerts, third form (right-day spec, section 14), both regions together, calendar law of `configs/storm_calendar.json`: 20 reached | reached | 50.9% |

- "Contradicted": the whole interval lies outside the allowed range. "Not supported": anything else. For F5 not reaching 20 is no evidence of no skill.
- The last column: 1,000 draws of 72 storm clusters from 2007-2017 (39 from one year, 33 from seven others, as in the licence-clean set). It is the chance
  if nothing changed. F5 uses Emergency because it had a better chance on 2007-2017 than Warning or above (26%).
- F3 is a claim that a difference is small. The margin of 0.05 is about the gain of one day of rain over three days of rain in the first study (0.035),
  rounded up. A difference of the size found there (0.008) cannot be resolved with 72 storms.

- F2 does not say that weather adds only the rest. One day of rain alone reaches 0.823 [0.800, 0.844] (95%) of the same gain in 2007-2017. The shares
  overlap and do not add up, so rain's share is always printed beside the map's. The ratio also rises when v4 gets worse, so v4's P-AUC is printed too.
- F5 departs from section 14 of the right-day spec in one point: the recent alert rate starts on 1 June and not on 1 April, because the panels do.
  In 2007-2017 the calendar law came from June-December storms of the other years; the frozen file used here holds storms of the whole year.

Described, without a test: S-AUC and P-AUC, both alert levels, the regions, 2018 against later years, and `conditional` against v4 and rain. C2 and C3 of the
first study rest on differences below 0.01, so this set can neither confirm nor refute them.

## 5. Rules of the look

1. `development` (done, the numbers above), `fit`, and `rehearse`: the whole program on 90 made-up slides at random places and dates, where nothing should be found.
   The report is written from them too.
2. An independent review of this page and the code.
3. `preflight`: the held-out slides are read, their inputs built and v4 on them compared with the stored panel. It shows counts and that difference, no score,
   and stops if the difference exceeds 0.000001. It records the commit, which holds the code, the configuration and this page, and checksums of the inputs,
   models, panels, alert configuration, rules, terrain and region tables.
4. `look`: once. It needs the commit and checksums of the preflight, and refuses when it has been started before. If the program stops before it has shown
   or stored a number, the reason is written in the ledger, `look_started.json` is renamed to `look_failed_1.json`, and steps 3 and 4 run again. If a
   number has been stored, only the writing of the report may be repeated.
5. Every claim is reported with its verdict in the repository, the paper and the model card, whatever it is. No second version of a claim is tried on these years.
