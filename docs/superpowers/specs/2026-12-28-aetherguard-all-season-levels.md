# Levels that mean the same in every season (declared before any number of this study)

Date: 28 December 2026. Request: resolve the three limits behind the notice "Outside the tested season" (levels built on June to
September, three held-out landslides from October to December, no rain gauge near the alert). The notice goes when its cause is gone,
period by period, by the rule in section 5. Deleting the text is not an option of this plan.

## 1. What is known

- Outside June to September a warning is followed by a recorded landslide less often. At Emergency a Himalayan district had one on 1 in
  228 days in June to September and on 1 in 1,111 in October to December (`reports/phase12_alert_evidence.md`).
- The summed risk of the alert cell-days exceeds the recorded landslides by 2.6 times in the Himalayan monsoon and by 6 to 7 times outside
  it (`reports/phase8_year_round.md`). The table of uniform threshold scales in that report has been read, so the size of the
  correction found here is no surprise.
- Snow counts as rain. Two treatments failed (`reports/phase9_*`) because each lost landslides that today's Watch finds.
- GHCN-Daily arrives five or more days late, so every live alert has shown "No rain gauge reported within 100 km", wherever it was.
- Searched again on 28 December 2026. The Indian inventory of Tiwari 2026 (Zenodo 25238315) has no dated record outside June to September after
  2018 that the project lacks. A Himalayan inventory (Zenodo 20084989, CC BY 4.0) has 1,589 dated points from 2007 to 2020, 887 of them more than
  10 km or 1 day from any record held; 18 of those are from October to May of 2018 (five in December) and one from March 2019. It states no trigger,
  no source and no location accuracy, so a slide set off by an earthquake or a road cut cannot be told from one set off by rain. It is shown beside
  the results as a supporting set, enters no factor and decides nothing.

## 2. Treatment

Periods: monsoon (June to September), October, cold months (November to February), pre-monsoon (March to May). October is the end of the
monsoon; the cold months get their rain and snow from western disturbances.

- **Watch does not change.** No cell that is at Watch or above today drops to Normal.
- **Warning and Emergency are held to the rate they have in the monsoon.** The risk is multiplied by a factor `c` before it is compared with
  the Warning and Emergency thresholds. Strata: each period outside the monsoon where most of the 7-day precipitation was liquid, and one
  stratum for all of them together where less than half was (`mostly_snow_liquid_share_below`). A cell-day with no liquid share counts as rain.
- `c = min(1, (O + 5 p) / (X + 5))`. `O`: landslide cell-days of the stratum with risk at or above the Warning threshold. `X`: the number
  expected there if the stratum verified as the monsoon does, the sum over the regions of the stratum's summed risk times the region's
  monsoon ratio of landslides to summed risk, on the same cut. `p`: O / X of all strata together. No grid is searched.
- Landslides: the development positives and the licence-clean records of `labels_dev_v2` (never used in training). The monsoon ratio uses the
  same sources. Nepal's register is shown beside and enters no factor.
- June to September is unchanged, cell-day by cell-day. The risk that is published does not change either; only the level does.

### 2b. Second treatment (28 December 2026, written after the first one's development result)

The factors of section 2 failed D3: 114 of the 147 slides found at Warning or above were kept (77.6%). The losses were in March to May (21) and in
mostly-snow weather (7), where one number treats a day of drizzle and a day of heavy rain alike. The second treatment replaces the number by a function of the
day's weather. Everything else is unchanged, the checks of section 3 included. There is no third treatment on these data.

- `c = min(1, exp(a + b . z))`, `a` one constant per period, `z` = log of risk over the region's Warning threshold, log(1 + mm) of the last day, 3 days
  and 7 days, and the liquid share (1 where it is not defined).
- Poisson regression of the landslide cell-days on the number the monsoon ratio gives for the risk (offset), over the scored cell-days outside the monsoon
  at or above the Watch threshold: every landslide and one in 40 of the rest at weight 40, drawn with a fixed seed. `z` is standardised and `b` has a ridge
  penalty of 4. No setting is searched.
- Amended the same day, after a first fit and before any check was computed: every risk above the highest chance the model's calibration has measured in the
  region counts as that chance, in the offset, in `z` and in the monsoon ratio. The calibration's last step is exactly 1; in January to May of four
  development years 172 cell-days on that step added 166 expected landslides, with one recorded. They had swamped the fit. The same step inflates the summed
  risks of section 1 and of `reports/phase8_year_round.md` (2.6 times, 6 to 7 times), and the factors of the first treatment, whose result stands as declared.
- Height, position and population are left out on purpose. Fewer slides are recorded where few people live, and a correction that knew the place would learn that
  as safety.

## 3. Development checks (2007-2017, factors of a year fitted without it)

"Rate" is landslide cell-days per published cell-day at the level, on the cell and day. The rate ratio is the landslides found outside the monsoon
over the number the monsoon rates of the same regions give. Intervals: 95%, bootstrap over storm clusters (1 degree, 5 days), 2,000 draws.

- D1. Rate ratio at Warning or above, and at Emergency, at least 0.5 in each of the three periods; and the lower end of the
  interval for the three together at least 0.5 at both levels.
- D2. Watch or above identical to today on every cell-day; June to September identical at every level.
- D3. Of the independent slides outside the monsoon that today's chain finds at Warning or above (10 km, 1 day), at least 80% are still found there.
- D4. Landslide cell-days at Warning or above exceed the number expected from the same cells' share of such days in the same period
  (interval of the ratio above 1), for the three periods together.

All four must hold for a treatment to be adopted. If none passes, the notice stays.

## 4. The one test on 2018-2025

Not run before the user says yes to it. January to May 2018-2025 has never been scored (half-hourly rain is being fetched). October to December has
been read before: the detection of today's levels on 83 slides, 80 of them Nepal's, is in `reports/phase8_year_round.md`. The factors are those of all
eleven development years, frozen by hash before the test.

Reported four ways: licence-clean, with Nepal's register, Nepal alone, and the Himalayan supporting set alone. Which one decides is the user's decision; the standing rule is the licence-clean
set, and it cannot decide (4 landslides outside the monsoon).

## 5. When the notice goes

For a period, when all of these hold in the test on the deciding set:

1. at least 20 storm clusters in the period;
2. rate ratio to the monsoon at Warning or above: lower end of the 95% interval at least 0.5, and at Emergency the ratio itself at least 0.5;
3. more landslides at Warning or above than the same cells' usual share of such days gives (interval above 1).

A period that passes loses the notice. In its place stands what was tested, where the evidence is shown. A period that fails keeps a
notice that names what failed. A second try on these years is not taken.

Whatever the result, two things stay true and are said where the evidence is shown: a landslide in an empty valley is not recorded, and fewer
people may report slides in winter, which no record here can separate from fewer slides.

## 6. Gauges on the day

A second, direct check beside the level. It changes no level, risk or confidence, and does not pass through the integrity engine, which marked
58% of same-day readings as faults when it was fed them (`sota-gauges-isd`, `reports/phase8_same_day_gauges.md`).

- Source: SYNOP bulletins of the national services as republished by the US National Weather Service, with the decoder of that branch. Any station
  with a total for the IMD day, not only the 140 of the engine. The decoder's own check against GHCN-Daily (V1) failed as declared (r 0.92, bias
  1.2 mm); a later diagnosis traced part of it to GHCN zeros for missing reports. That stays on record.
- For each cell: the nearest stations with a total, their distance and height difference, what each measured, and what the satellite gave at the
  station itself. Comparing at the station asks whether the satellite was right where it can be checked.
- How far a gauge says anything is measured first: agreement of gauge and satellite by distance and height difference on the stored
  reports of July to November 2026. The radius shown is the largest at which a gauge still tells more than the season's average.
- No total means "no report", never zero.

## 7. Out of scope

Retraining v4, forecast-day thresholds of their own (section 4 tests the day itself), snowmelt.

## 8. Results

Both treatments failed as declared, so neither was adopted, no test on 2018-2025 was taken and the live levels are unchanged.

| check | first treatment (`reports/phase13_all_season_levels.json`) | second treatment (`reports/phase13_all_season_levels_weather.json`) |
|---|---|---|
| D1 rate at Warning, three periods together | 0.86 [0.62, 1.18], pass | 0.60 [0.43, 0.80], **fail** (lower end below 0.5) |
| D1 rate at Warning: October, November-February, March-May | 1.10, 0.62, 0.83 | 0.80, 0.52, 0.51 |
| D2 Watch and June-September unchanged | pass | pass |
| D3 landslides kept at Warning or above | 114 of 147 (77.6%), **fail** (below 80%) | 130 of 147 (88%), pass |
| D4 timing better than chance | pass | pass |

What the published levels did in October to May of 2007-2017 is now measured on 195 licence-clean landslide records: per alert at Warning or above a landslide
was recorded 0.34 [0.26, 0.44] times as often as in June to September (October 0.58, November-February 0.30, March-May 0.27), and those alerts
held 1.6 [1.4, 1.9] times the landslides that the same places' usual share of alert days would. The notice stays and gives these numbers for the
period of the alert instead of "too few to judge".

Gauges on the day (section 6) are live code: `live/station_check.py`, 25 km, no effect on any level.
