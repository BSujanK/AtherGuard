# The paper's numbers, computed again

`python -m aetherguard.verify.reproduce` computes every report behind the paper from the stored out-of-fold scores and compares it with the committed file. `--fit-seed N` trains the models of seed N again first.

| Study | Committed file | Numbers compared | Largest relative difference | Differ |
|---|---|---|---|---|
| right day | `reports/phase11_right_day.json` | 892 | 0.0e+00 | 0 |
| alerts and running score | `configs/storm_calendar.json` | 865 | 0.0e+00 | 0 |
| alerts and running score | `reports/phase11_right_day_alerts.json` | 3,425 | 0.0e+00 | 0 |
| what limits the day | `reports/phase11_right_day_limits.json` | 23 | 0.0e+00 | 0 |
| NASA LHASA | `reports/phase11_right_day_lhasa.json` | 58 | 0.0e+00 | 0 |
| alert evidence | `reports/phase12_alert_evidence.json` | 31,348 | 0.0e+00 | 0 |

| Seed trained again | Scores compared | Largest difference |
|---|---|---|
| 0 | 3,324,820 | 0.0e+00 |
| 1 | 3,324,820 | 0.0e+00 |
| 2 | 3,324,820 | 0.0e+00 |
| 3 | 3,324,820 | 0.0e+00 |
| 4 | 3,324,820 | 0.0e+00 |

Computed with python 3.13.5, system Windows AMD64, numpy 2.5.3, pandas 3.0.6, lightgbm 4.7.0, scikit-learn 1.9.1.
