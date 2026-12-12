# Stage 3: v5, phase-split inputs and per-season calibration (phase 9, development)

Resume: `python -m aetherguard.hazard.v5_phase dev` (skips every finished seed; then `summarise` and `report`). Log: `data/processed/hazard/v5_phase/run.log`. Spec: `docs/superpowers/specs/2026-12-12-aetherguard-year-round-trust.md`, stage 3. Development years 2007-2017 only; no held-out year, no 2018-2025 panel is read or scored.

## Answer

Not all declared criteria pass (3 of 6). No held-out look was taken.

| criterion | region | season | v4 | v5 | verdict |
|---|---|---|---|---|---|
| precision at v4's Watch+ burden (hits per 100k) | Himalaya | Jun-Sep | 3.161 (sd 0.306) | 3.141 (sd 0.283) | PASS |
| precision at v4's Watch+ burden (hits per 100k) | Western Ghats | Jun-Sep | 2.109 (sd 0.276) | 2.096 (sd 0.281) | PASS |
| E/O at Watch+ | Himalaya | Oct-Dec | 7.77 | 12.06 | FAIL |
| E/O at Watch+ | Himalaya | Jan-May | 6.23 | 9.36 | FAIL |
| E/O at Watch+ | Western Ghats | Oct-Dec | 1.99 | 1.87 | PASS |
| E/O at Watch+ | Western Ghats | Jan-May | 1.60 | 1.68 | FAIL |

Both models carry the per-season leave-one-year-out calibration, so the comparison isolates the inputs. Beside it, E/O of v4 as published (one isotonic map per region over all months, in-sample): Himalaya Oct-Dec 2.05 (v5 not closer), Himalaya Jan-May 1.79 (v5 not closer), Western Ghats Oct-Dec 1.46 (v5 not closer), Western Ghats Jan-May 1.94 (v5 closer).

## What was run

20 seeds of year-blocked cross-validation 2007-2017 per model (base seed 20261001 plus 1000 per seed; seed 0 of v4 reproduces its development run), v4's frozen folds, hyper-parameters, negative mix and tree rule, `hazard.cv.run_cv`, the pooled-OOF metrics of `hazard.metrics`. Per seed and model the raw out-of-fold scores are calibrated two ways:

- as published: per-region isotonic on all months, fitted on all development years (in-sample); the alert thresholds are that model's published ones.
- per season: isotonic per region and season (Jun-Sep, Oct-Dec, Jan-May), the map applied to a year fitted without that year; the alert thresholds are the model's published risk thresholds (`risk_by_region`).

Metrics. Burden of an alert = the weighted universe share it covers in the stratum. Precision = hits per 100,000 alert cell-days. E/O = the summed calibrated risk of the alert cell-days over the hits (1 = calibrated). Hits are development positive cell-days (every month, 789 in all). June-September precision is taken at the Watch+ burden of v4 under the per-season calibration: each model's rows of the stratum are ranked by its calibrated risk, ties by raw score, and cut to that weighted universe share. "Beyond the seed spread" is read as: v5's seed mean is below v4's by more than the seed standard deviation of v4. The E/O of a model is its summed expected over its summed hits across the seeds.

## Cross-validation (pooled OOF, all months)

| model | FA@90 mean (sd) over seeds | PR-AUC mean | trees mean |
|---|---|---|---|
| v4 | 0.1691 (0.0039) | 0.0116 | 404 |
| v5 | 0.1657 (0.0046) | 0.0097 | 390 |

FA@90 is a false-alarm share (lower is better). v5 minus v4 per seed: mean -0.0034, sd 0.0041; v5 lower in 17 of 20 seeds. This is not one of the declared criteria.

## Input mapping (v4 input, v5 input, monotone constraint)

| v4 input | v5 input | constraint |
|---|---|---|
| irain_acc_1 | lrain_acc_1 | non-decreasing |
| irain_acc_3 | lrain_acc_3 | non-decreasing |
| irain_acc_5 | lrain_acc_5 | non-decreasing |
| irain_acc_7 | lrain_acc_7 | non-decreasing |
| irain_acc_14 | lrain_acc_14 | non-decreasing |
| irain_acc_30 | lrain_acc_30 | non-decreasing |
| irain_acc_60 | lrain_acc_60 | non-decreasing |
| irain_acc_90 | lrain_acc_90 | non-decreasing |
| irain_max1d_7 | lrain_max1d_7 | non-decreasing |
| irain_max1d_30 | lrain_max1d_30 | non-decreasing |
| irain_wetdays_30 | lrain_wetdays_30 | non-decreasing |
| irain_days_since_10mm | lrain_days_since_10mm | non-increasing |
| irain_share1_3 | lrain_share1_3 | none |
| irain_acc3_vs_clim | lrain_acc3_vs_clim | non-decreasing |
| irain_acc7_vs_clim | lrain_acc7_vs_clim | non-decreasing |
| irain_acc30_vs_clim | lrain_acc30_vs_clim | non-decreasing |
| (new) | isol_acc_7 | none |
| (new) | isol_acc_30 | none |
| (new) | isol_acc_90 | none |

Unchanged: the ten `stat_*` terrain inputs, the six `iint_*` intensity inputs (their phase split needs the half-hourly probability, which is not in the store) and the nine static susceptibility inputs. `irain_*` is the whole of v4's IMERG-daily family: v4 holds no `iapi_*`, `inbr_*` or `iclim_*` input.

## Checks before training

- p forced to 100: the 16 liquid inputs equal v4's `irain_*` inputs bit for bit on 9,064 development samples and 20,000 drawn universe rows (NaN mismatches 0 and 0); the solid inputs are zero there.
- liquid + solid = total on the real probabilities (development samples; float32 sums, tolerance 1e-05 relative to max(total, 1 mm)): 7 days max relative difference 1.3e-07, liquid share of the total rain 98.7%; 30 days max relative difference 1.2e-07, liquid share of the total rain 98.5%; 90 days max relative difference 1.2e-07, liquid share of the total rain 97.9%.

## Out-of-season detection at matched burden (not deciding)

Development positives alerted at Watch+ when each model is cut to v4's per-season Watch+ burden of the stratum (seed mean).

| region | season | positives | burden | v4 hits | v5 hits | v4 precision | v5 precision |
|---|---|---|---|---|---|---|---|
| Himalaya | Oct-Dec | 32 | 4.79% | 22.6 | 21.2 | 1.91 | 1.77 |
| Himalaya | Jan-May | 91 | 9.94% | 64.8 | 59.4 | 1.49 | 1.35 |
| Western Ghats | Oct-Dec | 13 | 7.31% | 8.9 | 9.2 | 1.68 | 1.72 |
| Western Ghats | Jan-May | 6 | 0.79% | 2.5 | 2.0 | 10.63 | 9.42 |

## Per region and season (seed means; per-season calibration unless noted)

| region | season | level | v4 burden | v5 burden | v4 E/O | v5 E/O | v4 E/O as published | v5 E/O as published |
|---|---|---|---|---|---|---|---|---|
| Himalaya | Jun-Sep | Watch+ | 44.76% | 44.15% | 2.05 | 2.27 | 0.84 | 0.79 |
| Himalaya | Jun-Sep | Warning+ | 16.52% | 17.60% | 2.24 | 2.48 | 0.85 | 0.80 |
| Himalaya | Jun-Sep | Emergency | 5.04% | 5.18% | 2.72 | 3.16 | 0.86 | 0.80 |
| Himalaya | Oct-Dec | Watch+ | 4.79% | 3.15% | 7.81 | 12.06 | 2.05 | 1.68 |
| Himalaya | Oct-Dec | Warning+ | 0.38% | 0.40% | 11.33 | 17.29 | 2.12 | 1.42 |
| Himalaya | Oct-Dec | Emergency | 0.14% | 0.18% | 13.34 | 20.00 | 1.94 | 1.13 |
| Himalaya | Jan-May | Watch+ | 9.94% | 12.79% | 6.18 | 9.39 | 1.79 | 2.30 |
| Himalaya | Jan-May | Warning+ | 1.97% | 1.61% | 10.66 | 16.08 | 1.88 | 2.63 |
| Himalaya | Jan-May | Emergency | 0.13% | 0.19% | 18.88 | 23.17 | 2.07 | 2.91 |
| Western Ghats | Jun-Sep | Watch+ | 35.05% | 32.23% | 3.36 | 3.68 | 0.91 | 0.91 |
| Western Ghats | Jun-Sep | Warning+ | 8.59% | 8.96% | 4.08 | 4.33 | 0.94 | 0.94 |
| Western Ghats | Jun-Sep | Emergency | 1.65% | 1.65% | 6.68 | 7.00 | 1.02 | 1.01 |
| Western Ghats | Oct-Dec | Watch+ | 7.31% | 6.34% | 2.08 | 1.84 | 1.46 | 1.37 |
| Western Ghats | Oct-Dec | Warning+ | 1.26% | 1.40% | 2.45 | 2.42 | 1.53 | 1.42 |
| Western Ghats | Oct-Dec | Emergency | 0.29% | 0.26% | 2.29 | 1.51 | 1.39 | 1.47 |
| Western Ghats | Jan-May | Watch+ | 0.79% | 0.66% | 1.64 | 1.71 | 1.94 | 1.98 |
| Western Ghats | Jan-May | Warning+ | 0.07% | 0.08% | 1.72 | 1.80 | 1.55 | 1.55 |
| Western Ghats | Jan-May | Emergency | 0.05% | 0.06% | 1.98 | 2.06 | 0.96 | 0.91 |

## Where the out-of-season E/O comes from (not deciding)

Summed over the seeds, per left-out year: expected events of the Watch+ cell-days / hits, under the per-season leave-one-year-out calibration. The E/O of the criteria is the column totals' ratio.

Himalaya, Oct-Dec:

| model | 2007 | 2008 | 2009 | 2010 | 2011 | 2012 | 2013 | 2014 | 2015 | 2016 | 2017 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| v4 | 72 / 20 | 96 / 0 | 835 / 26 | 19 / 182 | 12 / 0 | 53 / 20 | 32 / 62 | 42 / 3 | 19 / 20 | 17 / 82 | 2305 / 36 |
| v5 | 51 / 20 | 1071 / 0 | 564 / 20 | 19 / 180 | 9 / 0 | 54 / 20 | 28 / 59 | 42 / 0 | 18 / 20 | 14 / 70 | 3172 / 29 |

Himalaya, Jan-May:

| model | 2007 | 2008 | 2009 | 2010 | 2011 | 2012 | 2013 | 2014 | 2015 | 2016 | 2017 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| v4 | 140 / 6 | 113 / 20 | 2034 / 40 | 163 / 93 | 160 / 100 | 125 / 21 | 147 / 63 | 2060 / 40 | 106 / 252 | 86 / 160 | 2935 / 501 |
| v5 | 146 / 9 | 121 / 19 | 109 / 40 | 6220 / 104 | 4220 / 100 | 107 / 27 | 148 / 68 | 145 / 40 | 92 / 267 | 110 / 160 | 541 / 443 |

Western Ghats, Oct-Dec:

| model | 2007 | 2008 | 2009 | 2010 | 2011 | 2012 | 2013 | 2014 | 2015 | 2016 | 2017 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| v4 | 32 / 0 | 25 / 0 | 26 / 60 | 68 / 3 | 11 / 34 | 15 / 0 | 5 / 21 | 22 / 0 | 17 / 20 | 1 / 20 | 133 / 20 |
| v5 | 31 / 0 | 23 / 0 | 25 / 60 | 70 / 4 | 10 / 35 | 16 / 0 | 6 / 22 | 22 / 0 | 16 / 20 | 1 / 26 | 131 / 20 |

Western Ghats, Jan-May:

| model | 2007 | 2008 | 2009 | 2010 | 2011 | 2012 | 2013 | 2014 | 2015 | 2016 | 2017 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| v4 | 5 / 0 | 14 / 0 | 2 / 0 | 6 / 0 | 3 / 0 | 23 / 0 | 1 / 0 | 4 / 20 | 8 / 18 | 13 / 0 | 1 / 11 |
| v5 | 5 / 0 | 14 / 0 | 1 / 0 | 6 / 0 | 3 / 0 | 26 / 0 | 1 / 0 | 5 / 20 | 7 / 20 | 10 / 0 | 1 / 7 |

In each stratum and model the single largest left-out year carries 30% to 66% of the expected events, so the E/O of these criteria rests on a few years; why those years are large was not diagnosed.


## Solid inputs in v5 (not deciding)

Gain share of a full-data refit at each seed (share of the model's total split gain), mean (sd) and mean rank among 44 inputs.

| input | gain share | rank |
|---|---|---|
| isol_acc_7 | 0.70% (0.16) | 31.9 |
| isol_acc_30 | 1.73% (0.28) | 21.0 |
| isol_acc_90 | 2.08% (0.32) | 17.1 |

## Notes

- Positives per region and season (development): Himalaya Jun-Sep 559; Himalaya Oct-Dec 32; Himalaya Jan-May 91; Western Ghats Jun-Sep 88; Western Ghats Oct-Dec 13; Western Ghats Jan-May 6.
- Calibration fallbacks (a region-season whose other years hold no positive, calibrated by the region's all-season map without that year): v4 0, v5 0.
- The published alert thresholds were derived on all development years, so the per-season treatment is leave-one-year-out in its calibration maps only, for both models alike.
- Runtime: v4's own development run took 97 s for two models at one seed. Here 20 seeds of v4 took 184 s of cross-validation and of v5 195 s.
