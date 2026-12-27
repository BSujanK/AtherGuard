# Alert evidence: what each warning is worth, said with the warning

Date: 2026-12-27. Branch `paper-case-crossover`. Section 3 is declared before any number it judges was computed. Known beforehand, from
`reports/phase8_district_cap.md`: the share of development events inside a warned district and its chance floor. So criterion A2 is not blind.

## 1. Gaps, from the papers

Read in full text for the passages used; Eos through a page reader.

| # | What is asked | Source | AetherGuard before this |
|---|---|---|---|
| G1 | "Use sound probabilistic approaches for landslide models, forecasts and advisories"; a warning should "specify the potential hazard, timing, impacts, uncertainty" | Guzzetti et al. 2020, Table 2 no. 14 and 16; Salam et al. 2026, section 3.4.3 | a risk of the order of 0.00001 per cell, which no reader can use |
| G2 | "frequent wrong advisories [...] can destroy trust in a LEWS" | Guzzetti et al. 2020, section 6.3 | nothing says whether a level is routine for that district and time of year |
| G3 | human oversight and fail-safes; limits of applicability said to users | Kuglitsch et al. 2024 (Eos) | the season flag only; no check of a day's alert volume |
| G4 | "A key gap in existing LEWS is the limited use of impact-based modelling" | Salam et al. 2026, section 3.4.2 | no population data |
| G5 | "mean time between failures, total up/down time, mean down time, time to recovery"; "in the literature no information is given" | Guzzetti et al. 2020, section 6.4 | days missing are listed, no such measure |

Not closed here, because they need an authority or people on the ground: sending warnings, local languages, drills, a forecaster on duty. Snow
counted as rain stays open: two treatments failed their criteria (spec 2026-12-12).

## 2. What is added

No level, risk, threshold or existing file changes. The evidence is a new file per run (`alert_evidence.json`), new lines in the bulletin and the
accountability page. If it fails, the run is published as before and says so.

Reference: the stored district counts of 2007-2017 (`alerts/district_cap/counts_*`, out-of-fold v4, the published chain on IMERG Late), with the
live district rule. In the reference each year is levelled with shares fitted without it. Only Warning and Emergency are described: the stored
counts were made before the October-December change of the Watch level. Calendar window: the days within 15 days of the date, all eleven years.

- **E1 track record (G1).** Per region, season and level (below Warning, Warning, Emergency): district-days, those with a recorded landslide in the
  district that day, the rate, and its 95% interval (years resampled, 2,000 times). Beside it the **same-place ratio**: landslide days at Warning or
  above over the number expected if the same districts had been warned as often on days unrelated to the landslides. A stratum with fewer than 20
  landslide days says "too few to say" and gives counts only. The rate is a lower bound, because most landslides are not recorded.
- **E2 how routine (G2).** Per district and half-month: the share of days in the window at the level or above.
- **E3 volume check (G3).** Per region: the share of scored cells at Warning or above and at Emergency, against the same window. Above the 99th
  percentile the day is marked `outside_tested_range`, and the bulletin says the levels may be less reliable than the record suggests.
- **E4 people (G4).** Inhabitants of a warned district's cells at Warning or above. Residents, not people in danger: a 0.05 degree cell is not a slope.
- **E5 service (G5).** From the issue log: share of days with all four days issued in time, number of outages, mean days between them, mean and longest
  length.

## 3. Declared checks

- **A1 order.** In every region and season with at least 20 landslide days, the rate rises from below Warning to Warning to Emergency.
- **A2 timing.** June-September, both regions: the 95% interval of the same-place ratio lies above 1.
- **A3 the stated rate holds in an unseen year.** For each year, landslide days at Warning or above expected from the other ten years' rates, against
  those recorded: within a factor of 2 in at least 8 of 11 years. Regions and seasons pooled.
- **A4 the volume check does not cry wolf.** With each year judged against the other ten, at most 5% of its region-days are marked, on average.

A failed check is printed with the evidence and in the report. No second version of a check is tried on these years. 2018-2025 is not read.

## 4. Result, and what it changed (2026-12-27, after the checks ran)

A1 4 of 4, A2 2 of 2 and A4 2.3% passed. **A3 failed: 6 of 11 years.** 2007 had 6 recorded landslide days at Warning or above where the other years'
rates give 69; 2017 had 99 against 49. The recorded rate is not stable, so it is no chance of a landslide today (more complete reporting in later years
would fit; not tested). Therefore:

- The bulletin prints counts, not a chance ("20 of 22,228 district-days at Emergency"), and names the failed check beside them.
- The place's share is printed with it: June to September 393 of 498 landslide days in the Himalaya fell at Warning or above, and the same districts'
  usual share of such days explains 316 (ratio 1.25). Most of the skill is the place, some of it the day.
- The people in a cell come from WorldPop 2020 (1 km, UN adjusted, CC BY 4.0), summed per cell and kept in `configs/cell_population.csv`.
- The CAP drafts of a district get two sentences, on its usual share of days and on residents.

## 5. Changes after an independent review (2026-12-27)

The checks, their definitions and their results are unchanged. What a reader is told was wrong in places:

- **Month, not season.** 20 of the 22 October-December landslide days at Warning or above in the Himalaya fell in October at Emergency, 2 at Warning, and
  none in November or December. A December warning now stands beside the December counts.
- **E3 wording.** "Less reliable" had no evidence: on marked days in the Himalaya landslides were recorded at least as often, and 17-19 June 2013 are
  among them. A day is now called unusually large above the 99th percentile, and untested only above every reference day. Forecast days are judged too.
- **Season boundary.** The district rule has other shares in each season, so E2 counts only days of the same season. The same-place ratio shown to
  readers does the same; within the season it is 1.08 (0.86 to 1.26) for October-December and 1.13 (1.00 to 1.20) for January-May. A2 keeps its
  declared form (June-September: 1.25 and 1.20; within the season 1.26 and 1.19).
- Residents are rounded to two digits, called residents and not people in danger, credited to WorldPop, and "not known" where a cell has no figure.
- A failed evidence step removes the file of an earlier run of the day. The failed check A3 is on the dashboard too.
