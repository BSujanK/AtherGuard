# Alerts, a known hazard and a running score

Stage two of `docs/superpowers/specs/2026-12-27-aetherguard-right-day.md`. 2007-2017, out-of-fold scores, 1153 landslide cell-days (a cell and day with a reported slide, called a slide below), every day at 2000 sampled places. Intervals resample storm clusters.

## One alert or two statements

D1: standing notices on 16.44% of place-days with day alerts on the top third of a place's usual days cover 5.57% of place-days and hit 705; the pooled alert on as many place-days hits 903. Difference in hit share -0.172 [-0.199, -0.147]: **pooled alert better**.

The last three columns were added after D1 was read and test nothing. The spec named the burdens 2, 5, 10 and 16.44% as totals; the table sets the notice to these shares, so the totals of the two-part rules are lower.

| rule | notice | day share | place-days | hits | at a random date | excess share | days a year at hit places | pooled hits, same place-days | excess minus pooled excess | pooled days a year at hit places |
|---|---|---|---|---|---|---|---|---|---|---|
| pooled alert |  |  | 2.00% | 675 | 425 | +0.217 [+0.192, +0.242] | 81 | | | |
| pooled alert |  |  | 5.00% | 883 | 659 | +0.194 [+0.171, +0.217] | 120 | | | |
| pooled alert |  |  | 10.00% | 993 | 847 | +0.127 [+0.107, +0.146] | 167 | | | |
| pooled alert |  |  | 16.44% | 1053 | 969 | +0.073 [+0.058, +0.088] | 212 | | | |
| notice and day | 2.0% | 0.10 | 0.21% | 226 | 79 | +0.128 [+0.105, +0.152] | 23 | 253 | +0.003 [-0.019, +0.023] | 36 |
| notice and day | 2.0% | 0.20 | 0.41% | 306 | 141 | +0.143 [+0.120, +0.167] | 42 | 347 | -0.013 [-0.036, +0.011] | 45 |
| notice and day | 2.0% | 0.33 | 0.68% | 388 | 217 | +0.149 [+0.128, +0.170] | 67 | 441 | -0.038 [-0.062, -0.014] | 52 |
| notice and day | 2.0% | 0.50 | 1.01% | 442 | 306 | +0.118 [+0.101, +0.136] | 98 | 525 | -0.087 [-0.110, -0.063] | 60 |
| notice and day | 2.0% | 1.00 | 2.00% | 530 | 530 | +0.000 [+0.000, +0.000] | 183 | 677 | -0.218 [-0.243, -0.194] | 81 |
| notice and day | 5.0% | 0.10 | 0.53% | 298 | 105 | +0.167 [+0.142, +0.193] | 28 | 389 | +0.001 [-0.024, +0.024] | 49 |
| notice and day | 5.0% | 0.20 | 1.03% | 412 | 190 | +0.193 [+0.166, +0.219] | 50 | 529 | -0.013 [-0.039, +0.013] | 60 |
| notice and day | 5.0% | 0.33 | 1.69% | 520 | 291 | +0.199 [+0.173, +0.223] | 78 | 636 | -0.017 [-0.044, +0.011] | 75 |
| notice and day | 5.0% | 0.50 | 2.52% | 601 | 412 | +0.164 [+0.143, +0.183] | 113 | 733 | -0.055 [-0.083, -0.028] | 88 |
| notice and day | 5.0% | 1.00 | 5.00% | 719 | 719 | +0.000 [+0.000, +0.000] | 212 | 883 | -0.194 [-0.217, -0.171] | 120 |
| notice and day | 10.0% | 0.10 | 1.06% | 364 | 129 | +0.204 [+0.175, +0.235] | 31 | 535 | -0.002 [-0.028, +0.023] | 62 |
| notice and day | 10.0% | 0.20 | 2.06% | 498 | 230 | +0.232 [+0.203, +0.259] | 56 | 682 | +0.017 [-0.010, +0.045] | 82 |
| notice and day | 10.0% | 0.33 | 3.39% | 622 | 351 | +0.235 [+0.208, +0.260] | 89 | 805 | +0.019 [-0.010, +0.047] | 99 |
| notice and day | 10.0% | 0.50 | 5.04% | 725 | 501 | +0.194 [+0.173, +0.215] | 130 | 883 | +0.002 [-0.025, +0.030] | 120 |
| notice and day | 10.0% | 1.00 | 10.00% | 869 | 869 | +0.000 [+0.000, +0.000] | 244 | 993 | -0.127 [-0.146, -0.107] | 167 |
| notice and day | 16.4% | 0.10 | 1.75% | 423 | 146 | +0.240 [+0.210, +0.273] | 35 | 644 | +0.025 [-0.001, +0.051] | 77 |
| notice and day | 16.4% | 0.20 | 3.39% | 572 | 260 | +0.270 [+0.239, +0.299] | 64 | 806 | +0.053 [+0.027, +0.080] | 99 |
| notice and day | 16.4% | 0.33 | 5.57% | 705 | 398 | +0.267 [+0.238, +0.293] | 102 | 903 | +0.081 [+0.054, +0.109] | 126 |
| notice and day | 16.4% | 0.50 | 8.33% | 819 | 570 | +0.216 [+0.193, +0.237] | 150 | 970 | +0.067 [+0.041, +0.093] | 153 |
| notice and day | 16.4% | 1.00 | 16.44% | 987 | 987 | +0.000 [+0.000, +0.000] | 281 | 1053 | -0.073 [-0.088, -0.058] | 212 |

## C4: a known hazard under uneven reporting

200 histories of 1000 reports. Largest move of a T-AUC 0.0118 (declared limit 0.01). P-AUC order at even reporting: true hazard, rain and place, place alone, roads and wet month; at 50 to 1: true hazard, rain and place, place alone, roads and wet month. **Not supported**.

| scorer | T-AUC, 1:1 | T-AUC, 3:1 | T-AUC, 10:1 | T-AUC, 50:1 | P-AUC, 1:1 | P-AUC, 3:1 | P-AUC, 10:1 | P-AUC, 50:1 |
|---|---|---|---|---|---|---|---|---|
| true hazard | 0.719 | 0.722 | 0.726 | 0.731 | 0.938 | 0.928 | 0.915 | 0.898 |
| rain and place | 0.717 | 0.720 | 0.724 | 0.729 | 0.935 | 0.924 | 0.909 | 0.891 |
| roads and wet month | 0.568 | 0.568 | 0.570 | 0.571 | 0.379 | 0.454 | 0.551 | 0.680 |
| place alone | 0.500 | 0.500 | 0.500 | 0.500 | 0.897 | 0.880 | 0.857 | 0.826 |

## C5: the running score

Bet 0.5; limit 20; 2,000 histories without skill, whose dates come from the uniform law the score assumes, so the bound holds by construction; see the second form below. **Supported**.

| region | months with a slide | storms | histories without skill that reach the limit | evidence at the end of 2017 | months needed to reach the limit |
|---|---|---|---|---|---|
| himalaya | 96 | 752 | 2.20% | 20 | 86 |
| western_ghats | 55 | 111 | 2.60% | 1.76e+03 | 22 |

The same score for pooled alerts on fewer place-days (added after C5 was read):

| place-days | region | histories without skill that reach the limit | evidence at the end of 2017 | months needed to reach the limit |
|---|---|---|---|---|
| 2.00% | himalaya | 2.35% | 9.02e+08 | 22 |
| 2.00% | western_ghats | 2.75% | 2.25e+11 | 11 |
| 5.00% | himalaya | 2.05% | 2.71e+08 | 16 |
| 5.00% | western_ghats | 2.90% | 2.47e+11 | 8 |
| 10.00% | himalaya | 2.45% | 3.25e+04 | 23 |
| 10.00% | western_ghats | 3.45% | 6.66e+07 | 12 |
| 16.44% | himalaya | 2.20% | 20 | 86 |
| 16.44% | western_ghats | 2.60% | 1.76e+03 | 22 |

## The pooled alert on a share of season days (added 2026-12-27, a correction)

The 16.44% of the published comparison is a share of the place-days of April to October. The tables above took it of all days of the year, which is a heavier alert. Here every share is of the 214 season days, for the 1097 slides of those months.

| season place-days | hits | at a random date | excess share | days a season at hit places | region | months with a slide needed to reach the limit | reached in | false crossings |
|---|---|---|---|---|---|---|---|---|
| 2.00% | 557 | 319 | +0.217 [+0.192, +0.245] | 60 | himalaya | 11 of 74 | 2008-09 | 3.20% |
| 2.00% | 557 | 319 | +0.217 [+0.192, +0.245] | 60 | western_ghats | 15 of 47 | 2010-09 | 2.20% |
| 5.00% | 774 | 527 | +0.226 [+0.199, +0.252] | 85 | himalaya | 19 of 74 | 2009-10 | 2.20% |
| 5.00% | 774 | 527 | +0.226 [+0.199, +0.252] | 85 | western_ghats | 6 of 47 | 2008-09 | 3.30% |
| 10.00% | 898 | 709 | +0.172 [+0.151, +0.194] | 115 | himalaya | 31 of 74 | 2011-09 | 2.40% |
| 10.00% | 898 | 709 | +0.172 [+0.151, +0.194] | 115 | western_ghats | 11 of 47 | 2009-10 | 3.00% |
| 16.44% | 966 | 841 | +0.114 [+0.096, +0.132] | 141 | himalaya | 47 of 74 | 2014-04 | 2.40% |
| 16.44% | 966 | 841 | +0.114 [+0.096, +0.132] | 141 | western_ghats | 15 of 47 | 2010-09 | 2.65% |

## The running score, second form (section 12)

The storm's date is drawn from the calendar law of the other years' storms. C6, at most 5% of year-swap histories reach the limit: **not supported**. An alert that knows only the calendar ends below the limit: **yes**.

| season place-days | region | months to the limit | reached in | evidence, end of 2017 | year swaps that end as high (not declared) | year-swap crossings, 2,000 histories | the same, 100,000 (after review) | first form, year-swap crossings | calendar alert, second form: highest evidence | calendar alert, evidence at the end |
|---|---|---|---|---|---|---|---|---|---|---|
| 2.00% | himalaya | 11 of 74 | 2008-09 | 6.64e+09 | 0 of 2000 | 4.95% | 5.87% | 11.00% | 1.19 | 0.18 |
| 2.00% | western_ghats | 15 of 47 | 2010-09 | 1.1e+05 | 0 of 2000 | 0.70% | 0.64% | 1.20% | 7.77 | 2.77 |
| 5.00% | himalaya | 19 of 74 | 2009-10 | 1.9e+08 | 0 of 2000 | 1.60% | 1.19% | 4.80% | 1.02 | 0.41 |
| 5.00% | western_ghats | 6 of 47 | 2008-09 | 1e+10 | 0 of 2000 | 5.70% | 5.84% | 7.85% | 1.00 | 0.04 |
| 10.00% | himalaya | 31 of 74 | 2011-09 | 7.51e+04 | 0 of 2000 | 1.10% | 0.95% | 6.85% | 2.59 | 1.94 |
| 10.00% | western_ghats | 11 of 47 | 2009-10 | 2.77e+08 | 0 of 2000 | 6.50% | 7.11% | 8.25% | 1.85 | 1.06 |
| 16.44% | himalaya | 52 of 74 | 2014-09 | 135 | 2 of 2000 | 3.40% | 2.61% | 7.80% | 1.51 | 1.41 |
| 16.44% | western_ghats | 18 of 47 | 2011-07 | 6.1e+05 | 0 of 2000 | 4.05% | 3.99% | 5.85% | 1.65 | 0.36 |

## The running score, third form: a bet settled day by day (section 14)

Only alerts issued up to the day of the storm enter. C7, at most 5% of 100,000 year-swap histories reach the limit: **supported**. C8, the real alerts reach it everywhere by the end of 2017: **not supported**.

| season place-days | region | months to the limit | reached in | evidence, end of 2017 | highest evidence | year-swap crossings | calendar alert: highest evidence | calendar alert, evidence at the end |
|---|---|---|---|---|---|---|---|---|
| 2.00% | himalaya | 15 of 74 | 2009-06 | 3.21e+06 | 3.33e+06 | 1.00% | 1.00 | 0.01 |
| 2.00% | western_ghats | 15 of 47 | 2010-09 | 1.73e+04 | 1.73e+04 | 0.10% | 1.00 | 0.11 |
| 5.00% | himalaya | 36 of 74 | 2012-07 | 2.21e+05 | 2.21e+05 | 0.09% | 1.11 | 0.10 |
| 5.00% | western_ghats | 27 of 47 | 2013-08 | 6.4e+03 | 6.4e+03 | 0.53% | 1.00 | 0.01 |
| 10.00% | himalaya | 43 of 74 | 2013-07 | 692 | 692 | 0.04% | 1.06 | 0.07 |
| 10.00% | western_ghats | 45 of 47 | 2017-08 | 326 | 326 | 0.89% | 1.00 | 0.06 |
| 16.44% | himalaya | 69 of 74 | 2017-05 | 54.2 | 54.2 | 0.24% | 1.00 | 0.15 |
| 16.44% | western_ghats | not reached of 47 |  | 4.96 | 4.96 | 0.76% | 1.00 | 0.06 |

What a service does after a slide. Share of 2,000 histories without skill that reach the limit, dates drawn from the calendar law (the third form holds by construction):

| region | alert | second form | third form |
|---|---|---|---|
| himalaya | withdrawn after the slide | 100.00% | 0.00% |
| himalaya | raised after the slide | 0.00% | 0.00% |
| western_ghats | withdrawn after the slide | 100.00% | 0.00% |
| western_ghats | raised after the slide | 0.00% | 0.00% |
