# Does the model know the day? Same-place scores on 2007-2017

1153 landslide cell-days (a cell and day with a reported slide, called a slide below) in 863 storm clusters, 5 seeds, year-blocked out-of-fold scores. Design declared first: `docs/superpowers/specs/2026-12-27-aetherguard-right-day.md`. Intervals resample storm clusters.

T-AUC: share of the other days of the month at the same place scored below the slide's day. S-AUC: share of 200 places of the region scored below it on that day. P-AUC: ordinary ROC area over all places and days. hit@k: the slide's day is among the k highest days of the month at its place.

| model | T-AUC | S-AUC | P-AUC | hit@1 | hit@3 | hit@5 |
|---|---|---|---|---|---|---|
| rain1 | 0.732 [0.713, 0.750] | 0.771 [0.754, 0.786] | 0.878 | 0.154 | 0.341 | 0.468 |
| rain3 | 0.697 [0.678, 0.716] | 0.758 [0.741, 0.774] | 0.874 | 0.097 | 0.282 | 0.404 |
| rain7 | 0.656 [0.636, 0.675] | 0.745 [0.729, 0.760] | 0.870 | 0.072 | 0.180 | 0.298 |
| rain3_clim | 0.697 [0.678, 0.716] | 0.712 [0.694, 0.728] | 0.799 | 0.097 | 0.282 | 0.404 |
| calendar_map | 0.500 [0.500, 0.500] | 0.881 [0.870, 0.891] | 0.921 | 0.033 | 0.098 | 0.164 |
| pooled | 0.734 [0.714, 0.754] | 0.908 [0.899, 0.915] | 0.950 | 0.158 | 0.346 | 0.479 |
| within_bce | 0.738 [0.719, 0.757] | 0.759 [0.743, 0.775] | 0.856 | 0.156 | 0.352 | 0.485 |
| conditional | 0.741 [0.721, 0.759] | 0.776 [0.760, 0.790] | 0.874 | 0.160 | 0.353 | 0.481 |
| clogit | 0.739 [0.719, 0.759] | 0.773 [0.758, 0.788] | 0.871 | 0.154 | 0.371 | 0.490 |
| two_part | 0.741 [0.721, 0.759] | 0.910 [0.901, 0.917] | 0.951 | 0.160 | 0.353 | 0.481 |
| chance | 0.500 | 0.500 | 0.500 | 0.033 | 0.098 | 0.164 |

## Declared claims

- C1, most measured skill is place and season: calendar_map reaches 94% of the pooled model's P-AUC gain over chance (declared 80%): **supported**.
  Gains do not add up: rain1, which knows neither place nor month, reaches 84% of the same gain (comparison added after review).
- C2, training at the day helps: T-AUC conditional - pooled +0.006 [+0.001, +0.012]: **supported**.
- C3, the model beats rain on the day: conditional - rain1 +0.008 [+0.002, +0.015]: **supported**.
- Described, not declared: pooled - best rain +0.002 [-0.006, +0.010].
- Described, not declared: conditional - within_bce +0.003 [-0.001, +0.006].
- Described, not declared: conditional - clogit +0.001 [-0.004, +0.007].

## With the 142 BIPAD records (declared sensitivity, decides nothing)

1295 slides, 5 seeds. C2 +0.004 [-0.001, +0.009]: not supported. C3 +0.005 [-0.001, +0.012]: not supported. C1: 94%.

## Other referents and subsets

`added records only` was not declared.

| case | events | pooled | conditional | rain1 | conditional - pooled | conditional - rain1 |
|---|---|---|---|---|---|---|
| at least 4 days away | 1153 | 0.753 [0.731, 0.773] | 0.759 [0.738, 0.778] | 0.747 [0.728, 0.766] | +0.006 [+0.000, +0.012] | +0.011 [+0.004, +0.019] |
| within 10 days | 1153 | 0.707 [0.686, 0.727] | 0.713 [0.693, 0.732] | 0.711 [0.691, 0.730] | +0.006 [-0.000, +0.012] | +0.001 [-0.006, +0.009] |
| before the slide only | 1105 | 0.720 [0.696, 0.743] | 0.720 [0.698, 0.743] | 0.707 [0.685, 0.729] | +0.000 [-0.008, +0.009] | +0.013 [+0.004, +0.022] |
| June to September | 955 | 0.739 [0.717, 0.759] | 0.743 [0.721, 0.763] | 0.737 [0.717, 0.757] | +0.004 [-0.001, +0.009] | +0.005 [-0.001, +0.012] |
| Himalaya | 1026 | 0.733 [0.712, 0.752] | 0.738 [0.717, 0.757] | 0.729 [0.708, 0.748] | +0.005 [-0.000, +0.011] | +0.009 [+0.003, +0.016] |
| Western Ghats | 127 | 0.749 [0.687, 0.802] | 0.764 [0.710, 0.812] | 0.761 [0.706, 0.808] | +0.015 [-0.005, +0.044] | +0.003 [-0.014, +0.020] |
| frozen records only | 789 | 0.733 [0.709, 0.756] | 0.740 [0.717, 0.761] | 0.728 [0.705, 0.750] | +0.006 [-0.000, +0.014] | +0.012 [+0.004, +0.020] |
| added records only | 364 | 0.737 [0.703, 0.769] | 0.743 [0.711, 0.774] | 0.741 [0.712, 0.771] | +0.006 [-0.003, +0.015] | +0.001 [-0.010, +0.013] |
| best of the day and the day before | 1153 | 0.706 [0.686, 0.726] | 0.712 [0.692, 0.731] | 0.704 [0.685, 0.724] | +0.006 [+0.001, +0.012] | +0.008 [+0.001, +0.015] |

## Alerts on 16.4% of all place-days of the year (not declared)

The published comparison takes this share of April to October only, so the alert here is heavier; see the season table of `phase11_right_day_alerts.md`.

| model | slides hit | hits its own alert days would give a random date in the month | excess share |
|---|---|---|---|
| calendar_map | 976 of 1153 | 976 | +0.000 [+0.000, +0.000] |
| pooled | 1048 of 1153 | 963 | +0.074 [+0.059, +0.089] |
| two_part | 1050 of 1153 | 979 | +0.061 [+0.046, +0.077] |
| rain1 | 874 of 1153 | 548 | +0.282 [+0.253, +0.310] |

## Roads (added after the first results)

77% of the slides lie in the half of the scored cells with more roads. T-AUC by third of the slides:

| third | pooled | conditional | rain1 |
|---|---|---|---|
| fewest roads | 0.709 [0.674, 0.740] | 0.728 [0.696, 0.757] | 0.719 [0.686, 0.749] |
| middle | 0.749 [0.717, 0.778] | 0.747 [0.715, 0.776] | 0.733 [0.701, 0.762] |
| most roads | 0.745 [0.717, 0.772] | 0.747 [0.719, 0.773] | 0.744 [0.717, 0.771] |

## T-AUC by seed

| seed | calendar_map | pooled | within_bce | conditional | clogit |
|---|---|---|---|---|---|
| 0 | 0.5000 | 0.7321 | 0.7373 | 0.7399 | 0.7392 |
| 1 | 0.5000 | 0.7346 | 0.7358 | 0.7373 | 0.7392 |
| 2 | 0.5000 | 0.7321 | 0.7378 | 0.7378 | 0.7392 |
| 3 | 0.5000 | 0.7325 | 0.7373 | 0.7395 | 0.7392 |
| 4 | 0.5000 | 0.7319 | 0.7374 | 0.7410 | 0.7392 |
