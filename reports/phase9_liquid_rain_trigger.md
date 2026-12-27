# Rain trigger on liquid precipitation (phase 9, development)

Development years 2007-2017, out of fold, every scored cell (`data/processed/alerts/liquid_trigger/summary.json`, from `python -m aetherguard.verify.liquid_trigger`). Nothing here is wired into the live run.

## Answer

- 2 of 5 declared criteria pass leave one year out; failed: monsoon (Jun-Sep) (observed 1, limit 0); rest of year (Jan-May) (observed 4, limit 2); Western Ghats (observed 2155, limit below 0).
- The rain minimum on liquid rain is 7.30 mm against 11.50 mm on total rain. A cell whose rain is almost all liquid passes a lower bar than today, so burden rises where there is little snow.
- Himalaya above 3,000 m, October-May: Warning+ cell-days 222,311 today, 135,378 with the liquid trigger (39% fewer).
- Live day 2026-12-12: 519 of the 1974 Warning and Emergency cells have a liquid 7-day rain under 7.30 mm and would be capped.

## Declared criteria (spec section 4, stage 2), leave one year out

| criterion | observed | limit | result |
|---|---|---|---|
| monsoon (Jun-Sep): at most 0 development slide(s) lost at any level and tolerance | 1 | 0 | FAIL |
| post-monsoon (Oct-Dec): at most 1 development slide(s) lost at any level and tolerance | 1 | 1 | PASS |
| rest of year (Jan-May): at most 2 development slide(s) lost at any level and tolerance | 4 | 2 | FAIL |
| Himalaya: Warning+ published cell-days fall in October-May | -181974 | below 0 | PASS |
| Western Ghats: Warning+ published cell-days fall in October-May | 2155 | below 0 | FAIL |

The same criteria with the minimum derived on all eleven years (not the deciding estimate):

| criterion | observed | limit | result |
|---|---|---|---|
| monsoon (Jun-Sep): at most 0 development slide(s) lost at any level and tolerance | 1 | 0 | FAIL |
| post-monsoon (Oct-Dec): at most 1 development slide(s) lost at any level and tolerance | 1 | 1 | PASS |
| rest of year (Jan-May): at most 2 development slide(s) lost at any level and tolerance | 3 | 2 | FAIL |
| Himalaya: Warning+ published cell-days fall in October-May | -177774 | below 0 | PASS |
| Western Ghats: Warning+ published cell-days fall in October-May | 2234 | below 0 | FAIL |

## The rain minimum

The live rule is the 5th percentile of the 7-day rain at the 789 in-domain development positives (every month, 2007-2017): 11.5045 mm. Recomputed from the stored feature: 11.5045 mm. The same rule on the liquid 7-day rain: **7.2955 mm**.

| year left out | liquid minimum (mm) | total minimum (mm) |
|---|---|---|
| 2007 | 6.9854 | 11.3750 |
| 2008 | 7.7606 | 11.6987 |
| 2009 | 8.1116 | 11.2694 |
| 2010 | 6.8802 | 11.6502 |
| 2011 | 6.5014 | 10.7046 |
| 2012 | 7.7896 | 11.9249 |
| 2013 | 6.5547 | 10.7304 |
| 2014 | 6.8802 | 10.8081 |
| 2015 | 8.6564 | 11.3912 |
| 2016 | 7.0629 | 12.2206 |
| 2017 | 8.4298 | 12.2364 |

## Reconstruction of the 7-day rain

`liquid_acc` with the probability forced to 100 on 2000 random (cell, day) pairs of the jun_dec_2012 panel: 2000 finite in the panel, largest difference 0.00e+00 mm, 2000 exactly equal. On every panel cell-day of the development years the largest difference was 0.00e+00 mm. Scored cell-days whose 7-day window had a day without probability (counted as fully liquid): 0 of 147,830,256 (0.000%).

## Burden and detection by season (leave one year out)

Published cell-days at the level or above, as a share of scored cell-days; slides are independent slides (records within 10 km and a day merged), detected at the level by the published levels. Lost: detected today and not by the treatment, whatever it gains elsewhere.

| season | region | Watch+ today | Watch+ treatment | Warning+ today | Warning+ treatment | Emergency today | Emergency treatment |
|---|---|---|---|---|---|---|---|
| monsoon (Jun-Sep) | Himalaya | 51.81% | 52.58% | 19.52% | 19.60% | 6.21% | 6.21% |
| monsoon (Jun-Sep) | Western Ghats | 40.29% | 41.29% | 8.25% | 8.27% | 2.20% | 2.20% |
| post-monsoon (Oct-Dec) | Himalaya | 8.39% | 8.50% | 2.52% | 2.44% | 0.58% | 0.56% |
| post-monsoon (Oct-Dec) | Western Ghats | 13.42% | 13.88% | 3.00% | 3.02% | 0.76% | 0.77% |
| rest of year (Jan-May) | Himalaya | 20.01% | 19.28% | 5.02% | 4.69% | 1.15% | 1.07% |
| rest of year (Jan-May) | Western Ghats | 7.85% | 8.48% | 0.86% | 0.87% | 0.18% | 0.18% |

| season | slides | level and tolerance | detected today | detected treatment | lost |
|---|---|---|---|---|---|
| monsoon (Jun-Sep) | 585 | Watch+, tolerant | 584 | 583 | 1 |
| monsoon (Jun-Sep) | 585 | Warning+, tolerant | 566 | 565 | 1 |
| monsoon (Jun-Sep) | 585 | Emergency, tolerant | 509 | 508 | 1 |
| monsoon (Jun-Sep) | 585 | Watch+, cell_exact | 568 | 570 | 1 |
| monsoon (Jun-Sep) | 585 | Warning+, cell_exact | 485 | 486 | 1 |
| monsoon (Jun-Sep) | 585 | Emergency, cell_exact | 349 | 350 | 0 |
| post-monsoon (Oct-Dec) | 42 | Watch+, tolerant | 37 | 38 | 1 |
| post-monsoon (Oct-Dec) | 42 | Warning+, tolerant | 33 | 33 | 0 |
| post-monsoon (Oct-Dec) | 42 | Emergency, tolerant | 27 | 27 | 0 |
| post-monsoon (Oct-Dec) | 42 | Watch+, cell_exact | 34 | 35 | 0 |
| post-monsoon (Oct-Dec) | 42 | Warning+, cell_exact | 27 | 27 | 0 |
| post-monsoon (Oct-Dec) | 42 | Emergency, cell_exact | 20 | 20 | 0 |
| rest of year (Jan-May) | 93 | Watch+, tolerant | 87 | 87 | 0 |
| rest of year (Jan-May) | 93 | Warning+, tolerant | 77 | 73 | 4 |
| rest of year (Jan-May) | 93 | Emergency, tolerant | 56 | 54 | 2 |
| rest of year (Jan-May) | 93 | Watch+, cell_exact | 75 | 72 | 3 |
| rest of year (Jan-May) | 93 | Warning+, cell_exact | 55 | 53 | 2 |
| rest of year (Jan-May) | 93 | Emergency, cell_exact | 33 | 32 | 1 |

## Warning+ published cell-days by elevation band (leave one year out)

| region | season | band | Warning+ today | Warning+ treatment | reduction |
|---|---|---|---|---|---|
| Himalaya | post-monsoon (Oct-Dec) | below 1,000 m | 265,365 | 268,515 | -1% |
| Himalaya | post-monsoon (Oct-Dec) | 1,000-2,000 m | 320,248 | 322,282 | -1% |
| Himalaya | post-monsoon (Oct-Dec) | 2,000-3,000 m | 100,662 | 87,432 | 13% |
| Himalaya | post-monsoon (Oct-Dec) | 3,000-4,000 m | 39,848 | 27,885 | 30% |
| Himalaya | post-monsoon (Oct-Dec) | 4,000 m and above | 7,405 | 3,755 | 49% |
| Himalaya | rest of year (Jan-May) | below 1,000 m | 690,913 | 695,632 | -1% |
| Himalaya | rest of year (Jan-May) | 1,000-2,000 m | 1,094,421 | 1,074,255 | 2% |
| Himalaya | rest of year (Jan-May) | 2,000-3,000 m | 438,899 | 367,351 | 16% |
| Himalaya | rest of year (Jan-May) | 3,000-4,000 m | 149,337 | 96,238 | 36% |
| Himalaya | rest of year (Jan-May) | 4,000 m and above | 25,721 | 7,500 | 71% |
| Western Ghats | post-monsoon (Oct-Dec) | below 1,000 m | 192,091 | 193,074 | -1% |
| Western Ghats | post-monsoon (Oct-Dec) | 1,000-2,000 m | 46,725 | 46,985 | -1% |
| Western Ghats | post-monsoon (Oct-Dec) | 2,000-3,000 m | 5,712 | 5,788 | -1% |
| Western Ghats | rest of year (Jan-May) | below 1,000 m | 82,537 | 83,003 | -1% |
| Western Ghats | rest of year (Jan-May) | 1,000-2,000 m | 29,451 | 29,742 | -1% |
| Western Ghats | rest of year (Jan-May) | 2,000-3,000 m | 3,666 | 3,745 | -2% |

## The live day 2026-12-12 replayed

Liquid 7-day rain minimum 7.30 mm. Of the published cells, those whose liquid 7-day rain is under it would be capped one level (Warning and Emergency to Watch; their hold window is one day).

| level | published cells | under the total-rain minimum already | liquid rain under the minimum | of those, total rain at or above the live minimum |
|---|---|---|---|---|
| Warning | 1469 | 0 | 380 | 380 |
| Emergency | 505 | 0 | 139 | 139 |

Warning+ cells that would be capped: 519.

## The held-out look

`python -m aetherguard.verify.liquid_trigger heldout` on Jun-Dec 2018-2025 (alerts/v4_seasons), taken once by the lead. It decides by one condition: no W1 slide lost at any level and tolerance against today's chain. The BIPAD records are printed beside it and do not decide.

## Caveats

- The probability is IMERG's own daily value; how GES DISC aggregates it from the half-hourly values has not been checked.
- A day without a probability counts as fully liquid, so a gap can only keep an alert, never remove one.
- The live-day replay keeps the live run's `irain_acc_7` and takes off the snow part from the IMERG Early store; the 0.125 weight of the running UTC day counts as liquid. It is one day, not a validation.
- Detection counts what the catalogues recorded; out of season the counts of slides are small, so a loss of one or two slides is within what the declared limits allow.
