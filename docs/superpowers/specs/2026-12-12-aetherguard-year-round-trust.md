# Year-round trust: snow, out-of-season calibration and evidence (pre-declared)

Status 2026-12-12: stage 1 done (Late store complete, 7,376 days). Stage 2 failed its declared criteria on
development data and is not adopted; its held-out look was not taken. Stage 3 amended before any stage-3 number, then failed
its declared criteria on development data (3 of 6) and is not adopted. Two treatments of the snow error have now failed;
the programme stopped for the user's direction (section 8). On 2026-12-13 the user asked for stage 6 (statement and snow share, no level change); it is built on this branch and reaches the live run only on merge, with the user's yes. Nothing here changes a published level until its stage passes and the user says yes to the wiring.

## 1. Why

Every live run outside June-September carries `outside_validated_season`. That flag is correct (`reports/phase8_season_validity.md`).
The post-model rules were chosen on June-September panels. Outside those months the development events are few,
and the licence-clean held-out set has 3 slides in October-December and 1 in January-May (`reports/phase8_year_round.md`).

On 2026-12-12 the live run published 505 Emergency, 1,469 Warning and 1,931 Watch cells, almost all of them in the
western Himalaya. That is 1.4% of cells at Emergency, against 0.14% for December in development and in the held-out
season panels. A measurement made the same day (IMERG Early daily, 5-11 Dec, `probabilityLiquidPrecipitation`) shows
what the model reads as rain:

| alert cells | cells | median 7-day precipitation | median liquid share | cells with less than half liquid |
|---|---|---|---|---|
| Emergency | 505 | 44.0 mm | 0.74 | 222 |
| Warning | 1,469 | 34.8 mm | 0.84 | 572 |
| Watch | 1,931 | 23.0 mm | 0.83 | 781 |

By elevation, the median liquid share of alert cells is 1.00 below 1,000 m, 0.98 at 1,000-2,000 m, 0.69 at
2,000-3,000 m, 0.05 at 3,000-4,000 m and 0.01 at 4,000 m and above. Of the 1,974 Warning+ cells, 648 would fall
under the 11.5 mm rain minimum if only the liquid part counted. The model and the rain trigger treat snowfall as
rain. Snowfall does not trigger a landslide the day it falls; it can trigger one weeks later when it melts.

Measurement script: `ops/scratch/lead/yearround/` (local, not in the repo). The liquid share uses the daily file's
`probabilityLiquidPrecipitation` (percent) as a weight on that day's precipitation. How GES DISC aggregates the
half-hourly probability into the daily value has not been checked.

## 2. What "trusted all year" can mean here

Trust is a held-out result, and out of season the licence-clean held-out set cannot provide one for detection:
with 3 slides, a loss of up to 63% of slides is consistent with none being lost (one-sided 95%). No model change
alters that. So this programme does three things:

1. Removes the known physical error (snow counted as rain).
2. Fixes what development data can fix (calibration and alert burden out of season), each change checked leave-one-year-out and,
   where held-out panels exist, by one held-out look.
3. Replaces the binary flag with a statement per season of what was validated and on how many slides.

More deciding evidence needs more licence-clean out-of-season slides. The ground-truth survey of November 2026
(`docs/superpowers/specs/2026-11-13-aetherguard-w1b-ground-truth.md`) found none beyond those counted. BIPAD Nepal
holds 83 October-December and 86 January-May held-out slides. It states no licence, and by the user's decision of
2026-11-14 its numbers are shown but never decide. Whether BIPAD may decide out-of-season adoptions is the user's call (section 8).

## 3. Decisions (lead) and why

- **Phase source: IMERG's own `probabilityLiquidPrecipitation`**, from the same Early and Late daily granules the
  run already reads. It exists back to 2000, so training and live read the same product with the same latency. ERA5
  temperature would add a source with days of latency (train/serve gap), and the project holds no temperature
  history for 2007-2017.
- **Expected liquid precipitation = precipitation x probability / 100**, per day, at the IMERG pixel of each cell
  (the same mapping as `ingest.imerg.imerg_pixel`).
- **Store**: one `uint8` array per run and year (`imerg_<run>_pliquid_<year>.npy`, percent, 255 = no data) beside
  the existing precipitation arrays, with its own index. About 27 MB a year.
- **Order**: the post-rule change first (stage 2, no retraining, small blast radius), then the model (stage 3).
  Snowmelt (stage 5) waits for stage 3's results, because it needs a temperature source and so reopens the
  train/serve question.

## 4. Stages

### Stage 1: liquid-probability store (data only)

`aetherguard.ingest.imerg_phase`: fetch `probabilityLiquidPrecipitation` for the Late run 2006-10-01 onwards and
the Early run's live and backtest windows, resumable, into the store above, with a manifest entry and tests on small
fixtures (orientation, fill handling, day check, resume). It must not change `ingest.imerg` or any live code.

Done when the Late history is complete, the index lists every day the precipitation store has, and a spot check
matches the 2026-12-05..11 Early values of section 1.

### Stage 2: rain trigger on liquid precipitation (post-rule)

Candidate: the rain minimum applied to the expected liquid 7-day total, with its threshold re-derived by the
existing rule (5th percentile of development events' 7-day value) on liquid totals. Every other parameter stays.

Declared before any number:

- Development 2007-2017, all months, today's chain otherwise unchanged, leave one year out.
- June-September: no development slide lost at any level and tolerance against today's chain.
- October-December: at most 1 slide lost; January-May: at most 2 (the limits of the year-round study).
- Adopt only if Warning+ published cell-days fall in October-May in both regions.
- Held-out look, once, on `alerts/v4_seasons` (June-December 2018-2025): no W1 slide lost at any level and tolerance.
  The BIPAD numbers are printed beside it and do not decide.
- Wiring into the live run (fetching the variable each day, the audit re-deriving it, the dashboard showing the
  liquid and snow parts) is a separate reviewed step and needs the user's yes.

**Result (development, leave one year out; `reports/phase9_liquid_rain_trigger.md`): not adopted.** 2 of 5 criteria
pass. June-September loses 1 slide (limit 0) and January-May loses 4 (limit 2). Western Ghats Warning+ rises by 2,155
cell-days in October-May. The Himalaya falls by 181,974, 39% fewer above 3,000 m. The liquid minimum (7.30 mm against
11.50 mm) is lower, so mostly-liquid cells pass more easily. The slides lost are high-elevation spring and early-monsoon
slides with large totals and little liquid (for example 2017-04-06: 80 mm total, 1 mm liquid). Snow
that falls before a slide is a signal, not noise, so a rule that discards it loses slides. The held-out look was not
taken, so the held-out set stays unspent.

### Stage 3: model with phase-split inputs and per-season calibration

Candidate `v5`: the v4 inputs with every accumulated-rain input replaced by its liquid part. It adds solid accumulations
over 7, 30 and 90 days as separate inputs (monotone constraint: none; their sign is not known in advance). The 90-day
window was added after stage 2 showed spring slides on snow fallen weeks earlier; it was added before any stage-3
number. It also adds per-region, per-season isotonic calibration (June-September, October-December, January-May).
The calibration is fitted on out-of-fold development predictions and evaluated leave one year out: the calibration
applied to a year is fitted without that year. The post-model rules, including the rain minimum on total
7-day rain, stay as published. Half-hourly intensity inputs stay as they are; their phase split needs the half-hourly probability,
which is not in the store.

Declared before any number:

- Year-blocked cross-validation 2007-2017 with the frozen splits, 20 seeds, the same metric code as v4.
- June-September: precision at the v4 alert burden not lower than v4's beyond the seed spread, per region.
- Out of season: E/O at Watch+ closer to 1 than v4 in both regions and both out-of-season periods.
- Held-out look, once, with the v4 adoption criterion on the June-December panels; detection veto on W1 slides.
- Adoption is a model change: it needs a freeze record, the integrity audit and the user's yes.

**Result (development, 20 seeds; `reports/phase9_v5_phase_split.md`): not adopted.** 3 of 6 criteria pass.
June-September precision ties v4 at the v4 burden (Himalaya 3.14 against 3.16 hits per 100k, seed sd 0.31; Western
Ghats 2.10 against 2.11). Out-of-season E/O at Watch+ moves away from 1 in the Himalaya (Oct-Dec 12.1 against 7.8;
Jan-May 9.4 against 6.2) and in Western Ghats Jan-May (1.68 against 1.60). It moves closer only in Western Ghats Oct-Dec (1.87
against 1.99). Out-of-season development slides detected at v4's burden fall in the Himalaya (Oct-Dec 21.2 against
22.6, Jan-May 59.4 against 64.8). The solid inputs carry 4.5% of the gain. Under leave-one-year-out calibration, one
left-out year carries 30-66% of a stratum's expected events, so this E/O separates years more than models. That is a
property of the measure on so few out-of-season events, recorded here and not used to reverse the verdict. The output
directory is `hazard/v5_phase`, because `hazard/v5` belongs to the closed leads-v5 study.

### Stage 4: January-May held-out panels

Download IMERG half-hourly for January-May 2018-2025 (v4's intensity inputs need it), build the panels, and take one
held-out burden look for January-May with stage 2's or 3's adopted chain. Detection there rests on 1 licence-clean
slide and is not decidable; the report says so.

### Stage 5: snowmelt (design only, after stage 3)

Spring Himalaya events (April has 43 development positives) may follow melt, not rain. Candidates: a degree-day melt from
a temperature source with history and live latency that match, or a remote-sensing snow cover change. The spec is
written after stage 3, with the source choice recorded.

### Stage 6: what the published flag says, and how much of the precipitation was snow

Neither part changes a level, a risk or any existing file's content. Both are built on this branch; they reach the
live run (laptop task and GitHub Actions) only when the branch is merged to main, which needs the user's yes. The
user asked for this stage on 2026-12-13 after stages 2 and 3 failed.

**6a. Season statement.** Every lead keeps `outside_validated_season` and run.json `season_of_validity` keeps every
key it has today. `season_of_validity` gains `statement`: per lead (`"0".."3"`) `{season, months_label,
development_slides, heldout_licence_clean_slides, heldout_burden_checked, heldout_detection_decidable, words}`.
Seasons: `monsoon` (6-9), `post_monsoon` (10-12), `rest` (1-5), the keys of the year-round study. The counts are read
at run time from the committed `reports/phase8_year_round.json` (`summary.slide_counts.development` and
`.heldout_w1`, summed over both regions; `summary.power.<season>.has_heldout_panels`), never typed into code or config:
today monsoon 585 / 83, post-monsoon 42 / 3, rest 93 / 1. Detection is decidable only for the monsoon (the season of
the v4 held-out adoption look, 83 slides). Burden was checked on held-out years for the monsoon and post-monsoon
(the year-round held-out look on `alerts/v4_seasons`), not for January-May (no held-out panels). Words, with the counts
filled in:

- monsoon: "June to September: the season the alert levels were built and tested on (585 development and 83 held-out landslides)."
- post-monsoon: "October to December: alert levels were built on June to September. On held-out years the alert volume of these months was checked, but detection rests on 3 held-out landslides, too few to judge (42 development landslides)."
- rest: "January to May: alert levels were built on June to September and were not checked on held-out years for these months (93 development landslides, 1 held-out)."

If the report file is missing or unreadable, `statement` is null and the run goes on; the flag is unaffected. The
bulletin's outside-season line keeps its heading and adds the words of each distinct flagged season. The dashboard
drawer shows the words in place of today's generic sentence when the run has them, and today's sentence otherwise.

**6b. Snow share of the observed precipitation (lead 0 only).** A cell's 7-day precipitation as the model reads it is
`acc_7 = sum_d w_d x_d` over UTC days D-7..D with weights 0.875 (D-7), 1 (D-6..D-1) and 0.125 (D), which is
`irain_acc_7` (IMD day d = 0.875 x[d-1] + 0.125 x[d], summed over IMD days D-6..D). `x` is the run's own
`LiveRainView` series (Late, mapped Early, GFS tail or persistence, as published). The liquid part is
`liquid_7 = sum_d w_d x_d p_d / 100`, `p_d` the IMERG `probabilityLiquidPrecipitation` of the same run (Late or Early)
that supplied `x_d`, from `ingest.imerg_phase.PhaseStore`, fetched for the window days the run lacks. UTC day D (GFS
tail or persistence) has no phase; it takes `p` of D-1, and run.json says so. `liquid_share_7 = liquid_7 / acc_7` when
`acc_7 >= min_acc_mm` (config, 1.0 mm) and every day with `x_d > 0` has a `p_d`; NaN otherwise. Snow share = 1 - liquid
share. A cell is "mostly snow" when its liquid share is below 0.5 (config `mostly_snow_liquid_share_below`).

Output: `<run_dir>/precip_phase.parquet` (`cell_id` int64, `acc_7`, `liquid_7`, `liquid_share_7` float32) and run.json
`precip_phase` `{status: ok|failed|disabled, reason, source, products (UTC day -> run), day_d_phase_from, min_acc_mm,
mostly_snow_liquid_share_below, acc_check_max_abs_mm, cells_with_share, by_level: {Watch|Warning|Emergency: {cells,
with_share, mostly_snow, median_liquid_share}}}`. `acc_check_max_abs_mm` is the largest difference between this
`acc_7` and the run's `irain_acc_7` over cells where both are finite; the run records it and does not stop on it.
Any exception in this step (fetch, store, arithmetic) gives `status: failed` with the reason, no parquet, and the run
publishes as before. The bulletin adds one line when status is ok: of the Warning and Emergency cells with a share,
how many were mostly snow, and that the levels count snow as rain. The dashboard drawer of a lead-0 cell shows "Last 7
days: 46 mm of precipitation, about 74% rain and 26% snow (satellite estimate)", and when the cell is mostly snow at
Warning or Emergency: "Most of it fell as snow. Fresh snow rarely triggers a landslide when it falls; this level counts
it as rain." The cloud run syncs the phase index and year files (`imerg_<run>_pliquid_index.json`,
`imerg_<run>_pliquid_<year>.npy`, this year and last, both runs) like the precipitation store.

Verification: unit tests for the weights, the per-run phase choice, day D, the NaN rules and the failure path; a
backtest run of a December 2026 day on this branch shows `acc_check_max_abs_mm` near 0 and by-level counts consistent
with the section 1 measurement (which used Early only, so they will not match exactly).

## 5. Invariants

- The frozen models, splits, held-out assemblies and every published day stay as they are; new outputs go to new paths.
- June-September published levels change only through a stage that passed its June-September criterion.
- No held-out number is read before its stage's criterion is committed to this file.
- BIPAD rows never enter the repo or a public dataset.

## 6. Out of scope

Avalanches and snow load; glacial lake outbursts; areas outside the 36,792 scored cells.

## 7. Verification commands (filled in as stages land)

- Stage 1: `python -m aetherguard.ingest.imerg_phase status --run late` (and `--run early`); fill or resume with `update --run late`

## 8. Open decisions for the user

1. May BIPAD decide out-of-season adoptions (section 2)? Today: no.
2. Each stage's wiring into the live run (stage 6: merging this branch to main).
