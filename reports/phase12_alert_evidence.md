# What a district warning has been worth, 2007-2017

Written by `python -m aetherguard.verify.alert_evidence`. Development years only: the model of each year was trained without it, and so was the district rule. The levels are those of the published chain on satellite rain, for the day itself and not for a forecast. Most landslides are never recorded, so every rate is a lower bound. The years 2018-2025 were not read.

## Declared checks

| Check | What must hold | Found | Result |
|---|---|---|---|
| A1 | the landslide rate rises from below Warning to Warning to Emergency, in every region and season with at least 20 landslide days | 4 of 4 | passed |
| A2 | June to September, both regions: more landslide days fell under a warning than the same places' usual share of warned days explains (interval above 1) | 2 of 2 | passed |
| A3 | landslide days at Warning or above within a factor of 2 of what the other years' rates give, in at least 8 years | 6 of 11 years | **failed** |
| A4 | at most 5% of days marked as outside the tested range when each year is judged by the others | 2.3% | passed |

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

| Region and season | At Warning or above | Expected | Ratio (95% interval) |
|---|---|---|---|
| himalaya, monsoon | 393 of 498 | 316 | 1.25 (1.16 to 1.34) |
| himalaya, post_monsoon | 22 of 29 | 19 | 1.17 (0.95 to 1.31) |
| himalaya, rest | 67 of 78 | 58 | 1.16 (1.03 to 1.23) |
| western_ghats, monsoon | 68 of 75 | 57 | 1.20 (1.09 to 1.30) |

## Years the rates had not seen

| Year | Landslide days expected at Warning or above | Recorded | Days outside the range of the other years |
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

The number recorded depends on how many landslides were reported that year, so the rates above are no forecast of how many will be recorded, and the daily bulletin gives the counts instead of a chance.

District boundaries: ODbL 1.0; contains information from geoBoundaries (gbOpen) and OpenStreetMap contributors.
