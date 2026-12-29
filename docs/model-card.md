# Model card

Two LightGBM models score the live run. **v4** gives the risk of the run day (D) and **v4-static** the risk of the next three
days (D+1 to D+3). Rules on top of the risk give the level a person sees. This page covers both, because a reader of a warning
meets the level and not the model.

## What it is for

A daily chance of a rain-triggered landslide for each of 36,792 cells of 0.05 degrees (about 5 km): 28,744 in the Himalaya and
8,048 in the Western Ghats. It is meant for researchers and for disaster-risk teams who check a warning before acting on it.

It is not an official warning. It says nothing about a single slope, about landslides without rain (earthquakes, road cutting, glacier
lakes) or about places outside the two regions. The district warnings are written as CAP 1.2 files with the status Draft, and
nothing is sent.

## Training data

| | |
|---|---|
| Landslide cell-days | 789, from 2007 to 2017 |
| Matched negatives | 8,240 |
| Random cell-days standing for the whole domain | 20,000, with a total weight of 8,240 |
| Random cell-days its false alarms are measured on | 399,272 |
| Records | NASA Global Landslide Catalog, COOLR, NSIDC High Mountain Asia |
| Inputs | v4: 41 (rain, rain intensity, terrain, land cover, soil); v4-static: 35 (the same without rain intensity) |
| Trees | v4: 438; v4-static: 413; 7 leaves, at least 40 rows in a leaf |
| Constraints | more rain or a steeper slope never lowers the risk |
| Uncertainty | an ensemble of 20 models |
| Calibration | per region |

A landslide cell-day is a cell and a day with at least one reported slide. The 789 cell-days are 720 independent slides
when records within 10 km and a day are merged.

Roads and the built-up share of a cell are left out on purpose. Nearly all of the gain of the first set of static inputs came from the
built-up share, because landslides are recorded where people and roads are. A model that uses it predicts the reporting
([phase7](../reports/phase7_static_susceptibility.md)).

## How it was tested

**Development, 2007-2017, out of fold.** Seven blocks of years (2007-08, 2009-10, 2011-12, 2013-14, 2015, 2016, 2017); each block is
scored by models that never saw it. When 90% of the landslide cell-days are caught, the share of the other cell-days on alert is 0.1773
(95% interval 0.1467 to 0.2014) for v4 and 0.1955 for v3, an earlier model. The interval of the difference includes zero, so this was
only the entry check. v4 was adopted on the held-out years, where it caught no fewer slides than the model then live at any level that
counted, and more at one.

**Held out, 2018-2025, looked at once per declared decision.** 92 records of 87 independent slides. A slide is caught when an alert lies
within 10 km and a day of it (tolerant) or on its cell and day (exact).

| Published level | Tolerant | Exact |
|---|---|---|
| Watch or above | 87 of 87 | 81 of 87 |
| Warning or above | 79 of 87 | 61 of 87 |
| Emergency | 67 of 87 | 40 of 87 |

Source: [phase8, option A](../reports/phase8_operating_point_options.md). An alert placed at random at the same burden would often
be within 10 km too, so read the exact column as the stricter one. The 83 and 78 of 87 in the phase 7 report belong to a
different question: v4 cut to the alert burden of v3, to compare the two models.

**Does it know the day, or only the place and the season?** A model can reach a high score by knowing where and in which months
landslides are reported. The [right-day study](../reports/phase11_right_day.md) compares each of 1,153 landslide cell-days with
the other days of the same month at the same place.

| Score | Right day (T-AUC) | Right place (S-AUC) | Ordinary AUC |
|---|---|---|---|
| v4's inputs, trained the ordinary way | 0.734 (0.714 to 0.754) | 0.908 | 0.950 |
| The same inputs, trained to tell the day | 0.741 (0.721 to 0.759) | 0.776 | 0.874 |
| Rain of the day alone | 0.732 (0.713 to 0.750) | 0.771 | 0.878 |
| Place and month alone, no weather | 0.500 | 0.881 | 0.921 |

A map with a calendar reaches 94% of the model's gain in ordinary AUC. For the day itself the model is about as good as the day's
rain. NASA's LHASA v2 scores 0.736 on the days it covers, against 0.731 for the day-trained model and 0.727 for the ordinary one, and
the intervals of the differences include zero ([report](../reports/phase11_right_day_lhasa.md)).

**The final test, June to December 2018-2025, taken once on 28 December 2026.** 91 licence-clean landslide cell-days in 71 storm clusters. Earlier
model decisions had used them, and the first claim repeats a known result ([plan](superpowers/specs/2026-12-28-aetherguard-final-test.md),
[report](../reports/phase14_final_test.md)). Intervals are 98.75%.

| Declared claim | Result | Verdict |
|---|---|---|
| The score knows the day (T-AUC above 0.5) | 0.738 (0.647 to 0.815) | supported, a repeat |
| Place and month alone reach at least 80% of the gain in ordinary AUC | 86% (77% to 96%) | not supported |
| On the day the model equals one day of rain, within 0.05 | -0.026 (-0.060 to +0.006) | not supported |
| Warnings hit more landslides than the same alert days at a random date | 65 against 49.2 of 91 | supported, partly known before |
| The running score of the Emergency alerts reaches 20 | highest 307, last 20.1 | supported, partly known before |

The model scored below plain one-day rain on the day, and the data do not settle whether the difference is real. The same inputs trained to
tell the day, which beat rain by 0.008 (0.002 to 0.015) on 2007-2017, scored 0.022 below it here (-0.043 to -0.003; described, not a declared claim,
95%). With Nepal's register the difference is -0.002 (-0.008 to +0.004). So the gain over rain did not carry over to these years. The rain, for the
models too, is the archived Late record and not what had arrived by the hour of issue. The running score of all
alerts at Warning or above, which was described and not tested, reached 4.6 and not 20. With Nepal's register added (1,421 cell-days, no licence, decides
nothing) all five would have been supported.

**What a district warning has been worth.** In the Himalaya from June to September, a landslide was recorded on 1 in 4,129
district-days below Warning, 1 in 619 at Warning and 1 in 228 at Emergency. Landslide days fell under a warning 1.25 times as
often (1.16 to 1.34) as the same districts' usual share of warned days explains; in the Western Ghats 1.20 times (1.09 to 1.30).
Most landslides are never recorded, so the rates are lower bounds ([alert evidence](../reports/phase12_alert_evidence.md)).

## How each change was decided

Each change was compared with the model it would replace at the same alert burden, on held-out landslides, by a rule written before the look.

| Change | Compared with | Held-out test | Outcome | Report |
|---|---|---|---|---|
| v4 model for today's alerts | v4-int, the model then live | 2018–2025, 87 independent slides | Adopted: no detection lower, one higher | [phase7](../reports/phase7_static_susceptibility.md) |
| v4-static for the D+1 to D+3 forecasts | v3 forecast leads | 2025, after a 2022–2024 gate | Adopted: gate passed, no-harm veto not triggered | [phase8 leads](../reports/phase8_leads_v5_heldout.md) |
| No uncertain-high raise in October–December | Current levels, raise on all year | Oct–Dec 2018–2025 | Adopted: Watch cut 26% (Himalaya), 25% (Western Ghats), 0 of 3 slides lost | [phase8 year-round](../reports/phase8_year_round.md) |
| Forecast leads with rain intensity (v4) | v3 forecast leads | 2021–2024 | Not adopted: 9 of 12 rows higher, 2 lower | [phase8 leads v4](../reports/phase8_leads_v4_heldout.md) |

## Declared claims that failed

They were written down before the results and stay failed.

- In a simulation with a known hazard, uneven reporting should not move a right-day score by more than 0.01. One moved by
  0.0118 (C4).
- Standing notices with day alerts inside them should beat one pooled alert of the same size. The pooled alert was better (D1).
- The running score is meant to reach its limit only for alerts that know the day. With the storms' years swapped at most 5% of
  histories should reach it; in the second form up to 7% did (C6). In the third form the real alerts should reach it everywhere by the
  end of 2017, and they did not (C8).
- LHASA's own map should explain 80% of its gain. It explains 55% (L1).
- The number of landslide days under a warning should be predictable within a factor of 2 in 8 of 11 years. It was in 6 (A3).
- In the final test on 2018-2025, the map alone was to reach at least 80% of the gain with its whole interval (F2), and the model was to equal
  one day of rain within 0.05 (F3). Neither was supported.
- Two ways of counting snow apart from rain failed their criteria, so snow counts as rain
  ([phase 9](../reports/phase9_liquid_rain_trigger.md), [phase split](../reports/phase9_v5_phase_split.md)).

## Limits to know before using it

- **Season.** The levels were validated on June to September. A run outside those months is marked on every alert, with the rate
  measured for its period: in 2007-2017 a landslide was recorded 0.58 times as often per Warning or Emergency in October, 0.30 in
  November to February and 0.27 in March to May as in June to September. Two corrections of the levels were declared, tested and
  not adopted ([spec](superpowers/specs/2026-12-28-aetherguard-all-season-levels.md)).
- **Rain on the ground.** A weather station's day total says something about a place up to about 25 km away. About 8% of the scored
  cells had a reporting station that near on 27 December 2026; elsewhere the rain rests on satellite and gridded data alone.
- **Ground truth.** 87 held-out slides are few, and records cluster near roads and towns: 77% of the 2007-2017 cell-days lie in the
  half of the domain with more roads.
- **Forecast days.** v4-static was adopted after a gate on 2022-2024 and a check on 2025, a season with 3 recorded slides.
- **Forecast intervals are wider than they need to be.** The widening factors were measured on v3. A check with v4-static on 122
  issue days of 2024 found 91% to 92% of the outcomes inside the nominal 80% interval. That check is not in a committed report. The
  levels do not use these intervals.
- **The top of the calibration is not measured.** Above the highest scores every development case was a slide, so the calibrated
  risk there is exactly 1. The highest chance the calibration measured at lead 0 is 1 in 58 in the Himalaya and 1 in 130 in the
  Western Ghats. The dashboard and the bulletin write a risk above that as "more than" it. The stored risk and the levels are unchanged.
- **Live record.** The service started on 16 October 2026. [accountability.md](../reports/accountability.md) says what it
  issued in time and what it missed.

- **Older feature tables look slightly ahead.** In the frozen station tables (`integ_` columns) 244 of 3,374 station-days carry a trust
  value that was only certain a few days later. No live or frozen hazard model reads them.

## Where it lives

The frozen models are in the public run kit (`BSujanK/aetherguard-run-kit` on Hugging Face), each file with its SHA-256. Settings:
`configs/hazard_model_v4_live.yaml` and `configs/live_run.yaml`. [reproducing.md](reproducing.md) says how to compute the study's
numbers again.
