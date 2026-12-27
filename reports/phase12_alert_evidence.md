# What a district warning has been worth, 2007-2017

Written by `python -m aetherguard.verify.alert_evidence`. Development years only: the model of each year was trained without it, and so was the district rule. The levels are those of the published chain on satellite rain, for the day itself and not for a forecast. Most landslides are never recorded, so every rate is a lower bound. The years 2018-2025 were not read.

## Declared checks

| Check | What must hold | Found | Result |
|---|---|---|---|
| A1 | the landslide rate rises from below Warning to Warning to Emergency, in every region and season with at least 20 landslide days | 4 of 4 | passed |
| A2 | June to September, both regions: more landslide days fell under a warning than the same places' usual share of warned days explains (interval above 1) | 2 of 2 | passed |
| A3 | landslide days at Warning or above within a factor of 2 of what the other years' rates give, in at least 8 years | 6 of 11 years | **failed** |
| A4 | at most 5% of days marked as unusually large when each year is judged by the others | 2.3% | passed |

## A recorded landslide in a district, per day at the level

| Region and season | Level | District-days | With a landslide | Rate (95% interval) |
|---|---|---|---|---|
| himalaya, monsoon | below Warning | 433,568 | 105 | 1 in 4,129 (0.014% to 0.035%) |
| himalaya, monsoon | Warning | 87,268 | 141 | 1 in 619 (0.089% to 0.235%) |
| himalaya, monsoon | Emergency | 57,566 | 252 | 1 in 228 (0.284% to 0.607%) |
| himalaya, post_monsoon | below Warning | 379,269 | 7 | 1 in 54,180 (0.001% to 0.003%) |
| himalaya, post_monsoon | Warning | 34,675 | 2 | 1 in 17,338 (0.000% to 0.014%) |
| himalaya, post_monsoon | Emergency | 22,228 | 20 | 1 in 1,111 (0.035% to 0.171%) |
| himalaya, rest | below Warning | 556,261 | 11 | 1 in 50,569 (0.001% to 0.003%) |
| himalaya, rest | Warning | 89,123 | 11 | 1 in 8,102 (0.001% to 0.026%) |
| himalaya, rest | Emergency | 71,800 | 56 | 1 in 1,282 (0.032% to 0.137%) |
| western_ghats, monsoon | below Warning | 124,763 | 7 | 1 in 17,823 (0.000% to 0.013%) |
| western_ghats, monsoon | Warning | 24,894 | 18 | 1 in 1,383 (0.043% to 0.103%) |
| western_ghats, monsoon | Emergency | 16,751 | 50 | 1 in 335 (0.161% to 0.434%) |
| western_ghats, post_monsoon | below Warning | 106,507 | 2 | too few to say |
| western_ghats, post_monsoon | Warning | 9,488 | 1 | too few to say |
| western_ghats, post_monsoon | Emergency | 9,493 | 9 | too few to say |
| western_ghats, rest | below Warning | 192,913 | 1 | too few to say |
| western_ghats, rest | Warning | 8,281 | 2 | too few to say |
| western_ghats, rest | Emergency | 5,142 | 2 | too few to say |

## Is it the day, or only the place?

Landslide days at Warning or above, against the number expected from how often the same districts are at that level at that time of year.

The last column counts only days of the same season, because the district rule changes with the season; check A2 was declared on the one before.

| Region and season | At Warning or above | Expected | Ratio (95% interval) | Within the season |
|---|---|---|---|---|
| himalaya, monsoon | 393 of 498 | 316 | 1.25 (1.16 to 1.34) | 1.26 (1.17 to 1.36) |
| himalaya, post_monsoon | 22 of 29 | 19 | 1.17 (0.95 to 1.31) | 1.08 (0.86 to 1.26) |
| himalaya, rest | 67 of 78 | 58 | 1.16 (1.03 to 1.23) | 1.13 (1.00 to 1.20) |
| western_ghats, monsoon | 68 of 75 | 57 | 1.20 (1.09 to 1.30) | 1.19 (1.08 to 1.29) |

## Month by month

Landslide days of district-days. A season can owe its record to one month, so the daily bulletin prints the month.

| Region | Month | below Warning | Warning | Emergency |
|---|---|---|---|---|
| himalaya | January | 1 of 135,143 | 1 of 7,206 | 2 of 4,622 |
| himalaya | February | 1 of 116,730 | 1 of 10,202 | 9 of 7,109 |
| himalaya | March | 1 of 122,222 | 2 of 15,326 | 6 of 9,423 |
| himalaya | April | 6 of 97,029 | 5 of 24,903 | 25 of 20,298 |
| himalaya | May | 2 of 85,137 | 2 of 31,486 | 14 of 30,348 |
| himalaya | June | 24 of 111,907 | 28 of 19,310 | 50 of 11,013 |
| himalaya | July | 28 of 102,532 | 55 of 25,047 | 87 of 19,392 |
| himalaya | August | 39 of 105,058 | 40 of 24,940 | 71 of 16,973 |
| himalaya | September | 14 of 114,071 | 18 of 17,971 | 44 of 10,188 |
| himalaya | October | 5 of 106,186 | 2 of 23,591 | 20 of 17,194 |
| himalaya | November | 2 of 132,416 | 0 of 7,086 | 0 of 2,728 |
| himalaya | December | 0 of 140,667 | 0 of 3,998 | 0 of 2,306 |
| western_ghats | January | 0 of 41,906 | 0 of 281 | 0 of 97 |
| western_ghats | February | 0 of 38,241 | 0 of 237 | 0 of 86 |
| western_ghats | March | 0 of 40,622 | 0 of 1,091 | 0 of 571 |
| western_ghats | April | 1 of 36,745 | 1 of 2,693 | 1 of 1,482 |
| western_ghats | May | 0 of 35,399 | 1 of 3,979 | 1 of 2,906 |
| western_ghats | June | 1 of 30,100 | 9 of 6,281 | 18 of 4,539 |
| western_ghats | July | 3 of 30,146 | 3 of 6,745 | 13 of 5,393 |
| western_ghats | August | 2 of 32,210 | 5 of 6,285 | 13 of 3,789 |
| western_ghats | September | 1 of 32,307 | 1 of 5,583 | 6 of 3,030 |
| western_ghats | October | 0 of 32,477 | 0 of 4,669 | 4 of 5,138 |
| western_ghats | November | 2 of 34,411 | 0 of 3,206 | 4 of 3,303 |
| western_ghats | December | 0 of 39,619 | 1 of 1,613 | 1 of 1,052 |

## Years the rates had not seen

| Year | Landslide days expected at Warning or above | Recorded | Days unusually large by the other years |
|---|---|---|---|
| 2007 | 69 | 6 (outside) | 3.7% |
| 2008 | 64 | 7 (outside) | 6.4% |
| 2009 | 45 | 19 (outside) | 3.8% |
| 2010 | 60 | 80 | 4.9% |
| 2011 | 54 | 66 | 1.1% |
| 2012 | 49 | 34 | 1.4% |
| 2013 | 53 | 64 | 1.0% |
| 2014 | 42 | 36 | 0.5% |
| 2015 | 41 | 86 (outside) | 0.8% |
| 2016 | 41 | 67 | 0.5% |
| 2017 | 49 | 99 (outside) | 1.5% |

The recorded rate is not stable from year to year, so the rates above are no forecast, and the daily bulletin gives counts instead of a chance. More complete reporting in later years would fit the rise; nothing here tests that.

District boundaries: ODbL 1.0; contains information from geoBoundaries (gbOpen) and OpenStreetMap contributors.
