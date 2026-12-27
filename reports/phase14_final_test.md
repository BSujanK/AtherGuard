# The final test: June-December 2018-2025

Taken once, 2026-12-27T19:12:48Z, from commit `c2a3688`. The claims, pass marks and earlier uses of these slides were written first: `docs/superpowers/specs/2026-12-28-aetherguard-final-test.md`.

The slides are not new: earlier model decisions and an earlier manuscript used them (section 2 of the spec), and the table says what was known. A slide is a cell and day with a reported slide.

## Claims

F1 to F4 have 98.75% intervals (95% for the four together) over storm clusters. The licence-clean records decide.

| claim | licence-clean records (decides) | with Nepal's register, which has no licence (decides nothing) | 2007-2017, out of fold | chance of support, declared | known before |
|---|---|---|---|---|---|
| F1. The live model's score knows the day: T-AUC above 0.5 | 0.738 [0.647, 0.815]: **supported** | 0.727 [0.703, 0.751]: **supported** | 0.737 [0.712, 0.761] | 100.0% | yes, a repeat: 73.3 of 100 as the mean of 86 storm-cluster percentiles |
| F2. Place and month alone reach at least 80% of the live model's P-AUC gain | 0.860 [0.774, 0.956]: **not supported** | 0.982 [0.968, 0.996]: **supported** | 0.935 [0.914, 0.956] | 95.7% | no |
| F3. On the day the live model equals one day of rain: T-AUC difference within 0.05 | -0.026 [-0.060, +0.006]: **not supported** | -0.009 [-0.019, +0.001]: **supported** | -0.001 [-0.012, +0.010] | 66.5% | no |
| F4. Warning alerts hit more slides than the same alert days would at a random date of the month | +0.174 [+0.054, +0.292]; 65 of 91 hit, 49.2 at a random date: **supported** | +0.127 [+0.098, +0.159]; 1279 of 1421 hit, 1099.0 at a random date: **supported** | +0.146 [+0.118, +0.173]; 829 of 1015 hit, 681.1 at a random date | 97.6% | in part: 61 of 87 slides hit at these levels; 74 against 65.3 by date at a larger alert volume |
| F5. The running score of the Emergency alerts reaches 20 | highest 307, end 20.1 (71 storms, 23 months): **supported** | highest 1.19e+03, end 974 (703 storms, 44 months): **supported** | highest 1.1e+06, end 1.1e+06 (748 storms, 68 months) | 50.9% | in part: 40 of 87 slides hit at Emergency |

## Described: licence-clean records (decides)

91 slides in 71 storm clusters. 95% intervals; no test.

| score | T-AUC | S-AUC | P-AUC |
|---|---|---|---|
| v4 | 0.738 [0.668, 0.801] | 0.896 [0.872, 0.920] | 0.920 [0.891, 0.944] |
| rain1 | 0.763 [0.694, 0.826] | 0.789 [0.731, 0.841] | 0.835 [0.782, 0.883] |
| conditional | 0.741 [0.673, 0.804] |  |  |
| calendar_map |  | 0.865 [0.838, 0.892] | 0.861 [0.831, 0.892] |

Share of v4's P-AUC gain over 0.5 reached alone (the shares overlap and do not add up): `calendar_map` 0.860 [0.791, 0.935], `rain1` 0.798 [0.687, 0.897].

T-AUC of `conditional` minus `v4`: +0.004 [-0.014, +0.021].

T-AUC of `conditional` minus `rain1`: -0.022 [-0.043, -0.003].

| alert | slides hit | at a random date | excess share |
|---|---|---|---|
| Warning or above | 65 | 49.2 | +0.174 [+0.078, +0.267] |
| Emergency | 41 | 24.5 | +0.181 [+0.092, +0.276] |

| running score | part | storms | months | highest | end |
|---|---|---|---|---|---|
| Warning or above | both regions | 71 | 23 | 4.59 | 1.41 |
| Warning or above | himalaya | 43 | 19 | 1.23 | 0.48 |
| Warning or above | western_ghats | 28 | 11 | 15 | 15 |
| Emergency | both regions | 71 | 23 | 307 | 20.1 |
| Emergency | himalaya | 43 | 19 | 22.6 | 4.32 |
| Emergency | western_ghats | 28 | 11 | 172 | 52.2 |

| part of the slides | n | T-AUC v4 | T-AUC rain1 | T-AUC conditional |
|---|---|---|---|---|
| himalaya | 48 | 0.666 [0.572, 0.763] | 0.693 [0.598, 0.789] | 0.681 [0.589, 0.777] |
| western_ghats | 43 | 0.818 [0.740, 0.881] | 0.841 [0.773, 0.902] | 0.808 [0.725, 0.875] |
| 2018 | 56 | 0.702 [0.603, 0.792] | 0.735 [0.638, 0.824] | 0.711 [0.615, 0.801] |
| 2019 and later | 35 | 0.795 [0.714, 0.866] | 0.809 [0.727, 0.880] | 0.790 [0.706, 0.862] |

## Described: with Nepal's register, which has no licence (decides nothing)

1421 slides in 703 storm clusters. 95% intervals; no test.

| score | T-AUC | S-AUC | P-AUC |
|---|---|---|---|
| v4 | 0.727 [0.708, 0.746] | 0.931 [0.925, 0.937] | 0.959 [0.955, 0.964] |
| rain1 | 0.736 [0.718, 0.754] | 0.812 [0.797, 0.826] | 0.874 [0.863, 0.884] |
| conditional | 0.734 [0.715, 0.753] |  |  |
| calendar_map |  | 0.924 [0.919, 0.929] | 0.951 [0.947, 0.955] |

Share of v4's P-AUC gain over 0.5 reached alone (the shares overlap and do not add up): `calendar_map` 0.982 [0.971, 0.993], `rain1` 0.814 [0.796, 0.831].

T-AUC of `conditional` minus `v4`: +0.007 [+0.002, +0.012].

T-AUC of `conditional` minus `rain1`: -0.002 [-0.008, +0.004].

| alert | slides hit | at a random date | excess share |
|---|---|---|---|
| Warning or above | 1279 | 1099.0 | +0.127 [+0.103, +0.151] |
| Emergency | 953 | 691.7 | +0.184 [+0.155, +0.213] |

| running score | part | storms | months | highest | end |
|---|---|---|---|---|---|
| Warning or above | both regions | 703 | 44 | 10.2 | 8.1 |
| Warning or above | himalaya | 675 | 44 | 7.46 | 5.86 |
| Warning or above | western_ghats | 28 | 11 | 15 | 15 |
| Emergency | both regions | 703 | 44 | 1.19e+03 | 974 |
| Emergency | himalaya | 675 | 44 | 591 | 485 |
| Emergency | western_ghats | 28 | 11 | 172 | 52.2 |

| part of the slides | n | T-AUC v4 | T-AUC rain1 | T-AUC conditional |
|---|---|---|---|---|
| himalaya | 1379 | 0.725 [0.705, 0.744] | 0.733 [0.714, 0.752] | 0.732 [0.713, 0.751] |
| western_ghats | 42 | 0.812 [0.734, 0.875] | 0.839 [0.768, 0.902] | 0.804 [0.722, 0.872] |
| 2018 | 189 | 0.693 [0.641, 0.740] | 0.697 [0.647, 0.743] | 0.693 [0.641, 0.741] |
| 2019 and later | 1232 | 0.733 [0.712, 0.752] | 0.743 [0.722, 0.762] | 0.741 [0.720, 0.761] |

## Described: 2007-2017, out of fold

1015 slides in 748 storm clusters. 95% intervals; no test.

| score | T-AUC | S-AUC | P-AUC |
|---|---|---|---|
| v4 | 0.737 [0.717, 0.756] | 0.901 [0.891, 0.910] | 0.938 [0.931, 0.945] |
| rain1 | 0.738 [0.719, 0.757] | 0.772 [0.755, 0.788] | 0.861 [0.848, 0.872] |
| calendar_map |  | 0.882 [0.871, 0.891] | 0.910 [0.901, 0.918] |

Share of v4's P-AUC gain over 0.5 reached alone (the shares overlap and do not add up): `calendar_map` 0.935 [0.918, 0.951], `rain1` 0.823 [0.800, 0.844].

| alert | slides hit | at a random date | excess share |
|---|---|---|---|
| Warning or above | 829 | 681.1 | +0.146 [+0.124, +0.168] |
| Emergency | 581 | 400.7 | +0.178 [+0.152, +0.204] |

| running score | part | storms | months | highest | end |
|---|---|---|---|---|---|
| Warning or above | both regions | 748 | 68 | 9.39e+03 | 9.39e+03 |
| Warning or above | himalaya | 654 | 60 | 75.6 | 75.6 |
| Warning or above | western_ghats | 94 | 47 | 25.6 | 25.6 |
| Emergency | both regions | 748 | 68 | 1.1e+06 | 1.1e+06 |
| Emergency | himalaya | 654 | 60 | 3.25e+03 | 2.97e+03 |
| Emergency | western_ghats | 94 | 47 | 4.88e+05 | 4.88e+05 |

| part of the slides | n | T-AUC v4 | T-AUC rain1 |
|---|---|---|---|
| himalaya | 905 | 0.734 [0.712, 0.754] | 0.735 [0.714, 0.755] |
| western_ghats | 110 | 0.766 [0.709, 0.817] | 0.764 [0.707, 0.814] |
