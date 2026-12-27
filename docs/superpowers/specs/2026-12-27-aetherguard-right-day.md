# Does AetherGuard know the day? Case-crossover evaluation and training

Written 2026-12-27, before any number below was computed. Development data only (2007-2017). The held-out years 2018-2025 are not
read; a held-out look needs the owner's yes and its own amendment here.

## 1. Problem

Landslide records list slides that somebody reported. They follow roads and towns, and they list no quiet days. A model trained and
scored on such records can do well by learning where reports come from. The held-out study already hints at this: between v4-int and
v4 the spatial percentile rose from 85.0 to 89.8 and the temporal percentile went from 73.7 to 73.3. A public alert is a statement
about a day. The questions are how much of the measured skill concerns the day, and whether training can be aimed at it.

Observation model. For cell s, day t, calendar month m(t) of a given year: a slide is reported with intensity
`rho(s, m) * exp(a(s, m) + g(x(s, t)))`, where rho is the unknown reporting rate and a the unknown standing hazard of the place in
that month. Given one report in the stratum (s, year-month), the probability that it falls on day t is
`exp(g(x_t)) / sum_u exp(g(x_u))`. Both rho and a cancel. This is the time-stratified case-crossover design of epidemiology. What
does not cancel: reporting that changes inside the month with the weather (a big storm draws reporters), and wrong dates.

## 2. Data

- Events: in-domain positives of the frozen 2007-2017 samples (789) plus the GFLD records of `labels_dev_v2` (364), which carry no
  licence restriction. The 142 BIPAD records are run once as a sensitivity set and reported apart; they decide nothing.
- Stratum: the event's cell and calendar month. Referents: every other day of that month. Other event days of the same cell and
  month are neither cases nor referents of each other. One stratum per event cell-day.
- Inputs: the 41 inputs of v4, intensity at the declared one-day lag, built by the same code as training. The rows of the frozen
  positives must reproduce the stored features exactly; otherwise the study stops.
- Folds: v4's seven year blocks. Every score of an event comes from a model that saw no row of its fold's years.
- Independent unit for intervals: the storm cluster (1-degree tile, five-day episode). 2,000 paired resamples.

## 3. Scores

- `T-AUC`: mean share of referent days scored below the event day, ties half. Chance 0.5.
- `hit@k`: share of events whose day is among the k highest-scored days of its place-month, k = 1, 3, 5, with ties shared. Chance
  k / days in month. This is the skill left when each place may be warned on at most k days a month.
- `S-AUC`: the same share over 200 random cells of the same region on the same day.
- `P-AUC`: the usual pooled ROC area against the weighted universe sample of all cells and days.

T-AUC with storm-cluster intervals decides; the rest describe.

## 4. Models

1. `rain1`, `rain3`, `rain7`, `rain3_clim`: one rainfall input each.
2. `calendar_map`: LightGBM on the static inputs and the calendar month. It never sees weather. T-AUC is 0.5 by construction.
3. `pooled`: v4's recipe (positives against matched and universe negatives, log-loss) refitted on the same events.
4. `within_bce`: v4's recipe with the place-month referents as the negatives.
5. `conditional`: LightGBM with the stratum softmax loss, same inputs, constraints and tree settings; trees by early stopping on an
   inner year block of the training folds, never on the scored fold.
6. `clogit`: linear conditional logistic regression on log rain inputs, ridge chosen on the same inner block.
7. `two_part`: the logit of `calendar_map` plus the `conditional` score, for S-AUC and P-AUC.

Five seeds for the boosted models; scores are averaged over seeds and the spread is reported.

## 5. Claims, declared

- C1, "most measured skill is about place and season": supported if (P-AUC of calendar_map - 0.5) is at least 0.8 of
  (P-AUC of pooled - 0.5).
- C2, "aiming the loss at the day helps": supported if T-AUC(conditional) - T-AUC(pooled) has a 95% interval above 0.
- C3, "the model beats plain rain on the day": supported if T-AUC(conditional) minus the best single-rain T-AUC has a 95% interval
  above 0. The best rain rule is picked on the same events, which favours rain.
- C4, "the scores hold when reporting changes": known-truth simulation. Slides drawn from a fixed hazard on the real rain; reporting
  thinned by place with odds from equal to 50:1. Supported if T-AUC moves by less than 0.01 while P-AUC changes the order of at least
  one pair of models whose true order is known.
- C5, "a valid running score": the e-process of section 6 crosses 20 in at most 5% of 2,000 simulated no-skill histories that keep
  the real clustering of slides in storms.

A claim that fails is reported as failed in the paper.

## 6. The running score for the live service

For each month and region, after the month ends: for a storm cluster of reported slides let S(d) be the share of its places under
Warning+ if the storm had come on day d of that month, S(d*) its real value and M the mean over all days. The bet
`e = 1 - b + b S(d*) / M` with b fixed in advance has mean 1 when alert days carry no information on the day. Clusters of a
month and region are averaged, which stays valid under any dependence, and months multiply. M = 0 gives e = 1: a place never under
alert is not evidence about timing, and is counted as a miss elsewhere. Only alerts in the hash-chained log at issue time count.

## 7. Sensitivities

Referents at least 4 days from the event; event day taken as the better of day and day before (applied to the referents alike);
storm-season months only; Himalaya and Western Ghats apart; frozen positives only; with BIPAD; day-of-month trend (referents within
10 days on both sides).

## 8. What this cannot show

Precision, skill for unreported slides, lead time, and whether a place is more dangerous than another: the last is exactly what
cancels. Rain here is the archived product, not what was available at issue time.

## 9. Amendment of 2026-12-27, before any score was computed

A literature check of the design changed the wording of its claims, not its tests.

- What cancels is the reporting rate inside one stratum. The mean over events is still a mean over reported events: where skill
  differs between places, a well-reported place counts for more. T-AUC is therefore called skill on reported slides, and C4 measures
  how far uneven reporting can move it.
- T-AUC is the covariate-adjusted ROC area of Janes and Pepe (2009) with the place-month as the covariate. Conditional boosting
  exists as a generic method (`clogitboost`; BART in a case-crossover design, arXiv 2311.12016). Steger et al. (2023) drew absences
  from the slide's own location before its date, in a binary additive model. Hash-chained forecast logs exist. None of these is
  claimed as new. What the search did not find is their use to score and train a hazard warning under uneven reporting.
- Referents after the slide are a known objection, because the slope has changed. Added sensitivity: referents before the event only,
  which gives up the protection of the time-stratified design against trends.
- An alert can itself raise reporting. The archive scores of this study were never public, so it cannot act here; it can for the
  live score, and the paper says so.
- All boosted models choose their trees on the inner year block. v4 chose its trees on the scored fold; `pooled` here does not.

## 10. Stage two, declared 2026-12-27 after the results of `reports/phase11_right_day.md` and before any number below

What stage one showed: a map-and-calendar model reaches 94% of the pooled model's P-AUC gain; day skill is about 0.74 for every
model and 0.73 for one day of rain. Zhang et al. (egusphere-2026-6400, 9 November 2026) already use the same-cell, same-month design
to compare rainfall streams for 280 slides in China. The design is cited to them as well; the question here is what share of a
warning system's score is the place.

### 10.1 What limits the day

The conditional model is refitted with one added input group at a time, on the same rows, folds and seeds:

- `after`: rain of the 24 hours after the 08:30 IST observation hour of the slide's date, which no archive input has. It stands for a perfect
  rain forecast and is an upper bound, never a product.
- `intensity`: the intensity inputs of the same day (v4 uses the day before).
- `area`: neighbourhood rain and antecedent index (`inbr`, `iapi`).
- `gauge`: the gauge inputs of v6.

Four differences from `conditional`, each with a 98.75% interval (Bonferroni over four). A group counts as informative when its
interval is above 0.

### 10.2 Two statements instead of one

Place-days come from a sample panel: every day of 2007-2017 at 2,000 random scored cells (the burden, weighted by region) and at every event cell.
Every score is out of fold; a place's normal month is taken from the other years only.

- `standing notice`: the place-months with the highest mean calendar_map score, up to a share of all place-days.
- `day alert`: a day whose conditional score is in the top third of that place's normal days for the calendar month.

D1: with standing notices on 16.44% of place-days, day alerts inside them hit more slides than the pooled score cut to the same number
of place-days in total. Supported if the 95% interval of the difference in hit share is above 0. The reverse, an interval below 0,
is reported as the pooled alert being better.

Described without a test: hits, hits at a random date of the month, and the share of days a hit place spends under alert, for the
pooled alert and for day-alert shares from 1/10 to 1 at total burdens of 2, 5, 10 and 16.44%.

### 10.3 Simulation for C4 and C5

The panel's real rain from June to September carries a known hazard `log lambda = a(place) + 1.0 z(log rain1) + 0.5 z(log rain30)`, with a(place)
from relief and slope. Reports are thinned by the place's road density rank, odds 1, 3, 10 and 50 from the lowest to the highest
place. Four scorers with a known order of day skill: the true hazard, rain1 with the place term, the place term alone, and the road
map plus rain30. 200 histories of 1,000 reports each. C5 uses the real storms and the pooled alert, with each month's storms moved
to a random date together.

## 11. NASA LHASA v2 under the same scores, declared 2026-12-27 before any LHASA file of these days was fetched

LHASA v2.0.0 (3 April 2015 onward) is scored on the events of April 2015 to December 2017 in the licence-clean set, on every day of a
month that has an event. A cell takes its highest pixel probability, as in the published comparison. Two facts are stated beside every number:
LHASA was trained on 2015-2018 records of the same global catalogue, so these are partly its training events; and its day D may hold
rain that falls after our 08:30 IST cut. Both favour LHASA.

- L1: LHASA's own place map (its mean at the cell over the fetched days of the other years) reaches at least 0.8 of LHASA's P-AUC gain over 0.5.
- L2: T-AUC of LHASA minus T-AUC of `conditional`, and minus `rain1`, with 95% intervals; the sign of an interval off 0 is the finding.

P-AUC uses the same sampled places and the same days for every scorer. LHASA one day earlier and one day later are described.

## 12. Amendment of 2026-12-27 after an independent review of stage two

Corrections of what was already computed:

- The 16.44% of the published comparison is a share of the place-days of April to October (214 days). Section 10.2 took it of all days
  of the year, a heavier alert. D1 stays as declared and computed; the operating point is described on season days.
- C1 compares P-AUC gains, and gains do not add up: `rain1`, which knows no place, reaches 84% of the pooled model's gain. The 94% of the map
  is always shown beside it. The same holds for L1, which is shown beside the gain of `rain1`.
- With the 142 BIPAD records C2 and C3 lose their support (one seed). The run is repeated with the five seeds and stated beside C2 and C3.
- C5 holds by construction: its histories draw the date from the same uniform law that the score assumes. Slides and alerts both lean to the
  same part of some months (June: 53 slides before the 16th, 135 after), and a review test that swaps the alerts between years crossed the
  limit in 6 to 10% of histories at 16.44%. C5 as declared stays reported, with this beside it.
- The tree settings and the input list were chosen for the pooled recipe on all seven year blocks; folds are clean for rows, labels,
  tree counts and cuts. `after` is a perfect forecast of the next day's total, not of its intensity.

New, declared before any number below:

- The running score, second form. A storm is the set of places with a slide on its first day; later slides of the storm are not used. Under the
  null the storm's date within its month follows a calendar law w, not a uniform one. w for a region is the density of the first days of the
  storms of the other years over the day of the year, Gaussian kernel with a standard deviation of 7 days, plus a uniform part worth 5 storms a
  month, normalised within the month. For a live service w comes from records older than the service. The month's bet pays
  `1 - b + b S(d*) / sum_d w(d) S(d)`, averaged over the month's storms, b = 0.5, limit 20.
- C6: under the year-swap null (real slides; the alerts of a month and its places are taken from the same calendar month of another year drawn at
  random, all places together), the second form reaches 20 in at most 5% of 2,000 histories, in both regions, at 2, 5, 10 and 16.44% of
  season place-days. The first form is put through the same null for comparison.
- An alert that knows only the calendar (at each place, the share of the other years on alert within 7 days of the date, cut to the same season
  place-days) must end below 20 in both regions.

## 13. The running score of the live service (declared 2026-12-27, before it was computed on the live record)

- Read from the issue log by the rules of the accountability report: the first publication of a run day, issued before the target day began.
- Alert: Warning or above at D+1, at any assessed cell within 10 km. A day without a statement in time counts as no alert.
- Storm: one independent landslide of the accountability report. Its month is reduced to the days since the log began.
- Calendar law: section 12, second form, from the 2007-2017 storms of the region (`configs/storm_calendar.json`, day of the year of each storm's
  first day, written by `right_day_alerts`). It is older than the service and does not change while the service runs.
- One e-value a region and month, bet 0.5, limit 20. A month enters 30 days after it ends, so that late reports are in.
- The score is reported with the number of storms behind it. It triggers nothing: no alert level depends on it.

## 14. Amendment of 2026-12-27 after the review of the running score (declared before any number below)

What the review found: the first and second form compare the day of a storm with the whole month, so they need the month's alerts not to
depend on the storm's date. A service that withdraws its alert once a slide is reported breaks that and gains without skill. The live
version also read lines imported into the log afterwards, and recomputed closed months. The Himalaya at 2% (4.95% of 2,000 year swaps)
lies above 5% with 100,000. C6 stays failed; the 100,000-history values are printed beside the declared ones.

Third form, a bet settled day by day:

- Unit, storm and calendar law w as in section 12. On day d of the month, given that the storm has not come, its chance under the
  null is h(d) = w(d) / sum of w from d to the end of the month.
- S(d) is the share of the storm's places under alert for day d, a(d) the mean of S over d and the 30 days before it (in the archive: those since 1 April of
  the year; live: those with a statement). The bet multiplies the odds of day d by g(d) = 1 - b + b S(d)/a(d), g = 1 when a(d) = 0, b = 0.5.
- The storm on day d* pays g(d*) / product over d <= d* of (1 - h(d) + h(d) g(d)). Nothing after d* enters. The month's e-value is the mean over its
  storms, the score the product over months, the limit 20.
- The null: given everything known when the alert for a day is issued, the storm comes that day with the calendar's chance.
- C7: under the year-swap null of section 12, with 100,000 histories, the third form reaches 20 in at most 5% in both regions at 2, 5, 10 and 16.44%.
- C8: with the real alerts the third form reaches 20 by the end of 2017 in both regions at all four burdens.
- Shown, no claim since it holds by construction: dates drawn from w and an alert that stands until the storm comes and is then withdrawn, or
  that is raised only after it; share of 2,000 histories that reach 20 under the second and the third form.
- No further form is tried on these years. If C7 or C8 fails, it is reported as failed.

Live version, replaces section 13 where they differ:

- Third form. Only lines written at the time of issue (`kind` live) count, the score starts with the first of them, and no score is given when a chain does not verify.
- The date of a landslide is the earliest of its reports. A landslide with no assessed cell within 10 km is no bet.
- When a month closes, its landslides, e-values and the checksums of the event files and the calendar are appended to a chained file and never computed
  again. Reports that arrive later are counted beside the score and do not change it.
- The page states the assumption, that an alert can itself lead to a report, that two regions give two chances, the result of C7, and the
  highest value reached.
- `configs/storm_calendar.json` is written once; a different recomputation stops the program.

## 15. Amendment of 2026-12-27 after the second review: rules of the live score

The third form, C7 and C8 stand as reported. No live month has closed, so no live value was seen before these rules.

- Only the logs of the two known hosts, `local` and `cloud`, count.
- A month is closed only by `write` run on the real day. A report made for another day (`--today`) or a call of `build` closes nothing.
- A closed line keeps every report of its month as it was on file at that moment. The landslides of an open month are grouped against those copies:
  a report added to a closed month later, or corrected, re-dated or moved there, changes nothing. A kept report whose date is later moved into an
  open month does not count there again; another landslide with the same source and place name does. (Third review, before any month closed.)
- A closed line names the heads of the issue logs. No score is given when such a head is no longer in its log.
- Closed lines are written like lines of the issue log: flushed to disk, and a torn last line is completed or set aside.
- The daily bulletin prints the hash of the last closed month; the page prints the date on which each month was closed.
- Not prevented, and stated on the page: the service collects the reports itself, so before a month closes it can add or re-date a report with the
  alerts known. A copy of `closed.jsonl` or its last hash kept elsewhere is what shows a later change.

## 16. Amendment of 2026-12-28: the held-out look

The owner approved one look at June-December 2018-2025. Its claims, pass marks and earlier uses of those slides are in
`2026-12-28-aetherguard-final-test.md`, written before the look; the result is `reports/phase14_final_test.md`. The years are spent for these questions.

Notes added after the look, 28 December 2026:

- The plan said 72 storm clusters. 71 were scored: one record of 2024, alone in its cluster, lies in a cell that is not scored.
- After the plan was committed (`a52d826`) the loader of the slides was changed to read from the data directory (`c2a3688`), before any slide was scored. Its table is
  identical to that of `heldout.load_event_table`.
- The plan's list of earlier uses leaves out phase 6, which used 2018 more than once (`phase6_live_model_report`, `phase6_backtest`, `phase6_alert_burden`,
  `phase6_accuracy_hardening`, `phase6_precision_rules`).
- C3 (the day-trained model beats rain on the day, +0.008 on 2007-2017) was described, not tested. On these slides the difference is -0.022 [-0.043, -0.003] at 95%.
