# Accountability: a system that can be held to what it said

Date: 2026-12-23. Branch `accountability`, from `main` a2a9c77. Criteria in sections 4 and 6 are declared before any number
they judge was computed.

## 1. What the audit of the build found

| # | Finding | Evidence |
|---|---|---|
| F1 | What was issued is not kept. A forced or retried run overwrites the day. The stored alerts of 9-24 October 2026 were all computed on 25 October, and 1 November's on 2 November. | `finished_utc` in the 66 `run.json` files |
| F2 | The verification ledger scores those recomputed days as if they had been published in time. | `verify/ledger.py::live_levels` reads the day's files and never the time they were written |
| F3 | The ledger was last run on 2 November 2026 with 0 reported events from the live period. | `reports/live_verification.md` |
| F4 | A run that loses its forecast leads is `complete` and not `retry_recommended`, so the hourly catch-up starts skip it. On 23 December a name-resolution failure removed D+1 to D+3 for the day. | `run_day`, the 23 December log |
| F5 | On a day when lead 0 falls back to another model, the hysteresis replays the earlier days with the fallback model's thresholds, not their own. This is the whole of the audit's `blind_hold` violations (35 on 23 December, reproduced exactly; 110 on 21 December, 10 on 17 November). In the stored record 13 cells carry a wrong level from it, none at Warning or above. | replay of the stored days with each day's own thresholds: 0 violations |
| F6 | A run whose own audit fails is published like any other. | `audit_run` logs and continues |
| F7 | Alerts exist per 5 km cell only. The district rule confirmed on held-out slides on 17 November 2026 was never wired. | branch `sota-district-cap`, `reports/phase8_district_cap.md` |
| F8 | 10 of 76 days have no run. The cloud run has published every day since 13 December, but the laptop never fills its own gaps from it, and a gap also cuts the hysteresis history. | `data/live`, the state dataset |

The hazard model is not where the system falls short. It leads NASA's LHASA v2, a published rainfall threshold and a static
map at the same alert burden on 87 held-out slides (`reports/phase7_heldout_expanded.md`), and four later attempts to
improve it were tested and rejected. One declared idea was never run: gauge rain as a model input (section 6).

## 2. What the literature asks for

Read for this spec (full text unless noted):

- Guzzetti et al. 2020, Earth-Science Reviews 200, 102973, reviews 26 geographical landslide warning systems and gives 30
  recommendations. Those that apply here: 22 "Log LEWS system activity and events systematically"; 18 clear and open criteria
  to evaluate skill; 16 and 17 uncertainty and missing landslide information in the evaluation; 14 probabilistic forecasts and
  advisories. It also reports finding no information on how long before a landslide the systems warn. (The table's numbers
  and texts are offset by a line in the extracted text, so a number may be one off.)
- Calvello and Piciullo 2016, NHESS 16, 103-122 (EDuMaP): judge warnings per warning zone and by level, not with one 2 x 2
  table.
- Kroegli et al. 2018, NHESS 18, 1427-1450 (abstract and first third read; the rest through a summary): Norway issues levels
  per region, twice a day, for three days ahead, by a forecaster, and compares issued levels with reported events each week.
- Stanley et al. 2021, Frontiers in Earth Science 9, 640043 (LHASA v2; read in part): the frequency of nowcasts stands in for
  the false alarm rate, because unreported landslides make the true one unknowable.
- Zechar and Jordan 2008, Geophysical Journal International 172, 715-724 (abstract only): test an alarm-based forecast by its
  hits against the share of space-time under alarm.
- OASIS Common Alerting Protocol 1.2: Alert, Update and Cancel messages with references; status Draft is "a preliminary
  template or draft, not actionable in its current form".

## 3. What is built

**A. Issue log** (`live/issue_log.py`, F1). Every publication appends one line to `<live_dir>/issued/<issuer>/log.jsonl` and
writes its levels, risks and confidence for every cell and lead to a new file that is never overwritten. A line holds the time of issue,
the code commit, the model cards, the file checksums, the audit result and the hash of the line before it. `verify` recomputes
the chain. The chain shows a later edit only against a copy of its last hash kept elsewhere, so the bulletin and the public
GitHub Actions log print that hash.

Timing of a lead with target day T (IST), issued at t: `advance` when t is before T starts, `same_day` when t falls on T,
`after` otherwise. A backtest is never a warning.

The days before the log existed are imported once, marked `imported`, with `finished_utc` as their time of issue.

**B. Retry and never go backwards** (F4, F6). `retry_recommended` is also set when a forecast lead is missing or the run's
audit found a violation. A retry that comes out less complete than what is already published is discarded, and the earlier
publication stays. Completeness, in order: lead 0 rain assembled, scores for lead 0, no violation, number of leads with scores, lead 0 scored by
its own model. A run that is killed is undone by the next start of any day (`live restore` does it at once), and one process at a
time writes to a live directory (`live/lock.py`).

**C. Thresholds of the day** (F5). The hysteresis judges every history day with the thresholds of the model that scored it.

**D. District warnings** (`live/warnings.py`, F7). The confirmed rule (`F1_stratum`, caps 50 / 25 / 10%) gives each district a
level per target day. The cell levels do not change. The rule loses events that a single cell would catch, so a warning
always states how many cells are at each level, and a district below Warning that holds an Emergency cell is listed too. The
rule was confirmed for lead 0 only; the forecast days are marked so. When a run cannot make a lead, the newest forecast issued earlier for
that target day stands, marked `carried` with its time of issue. A lead or district without a scored cell is no forecast: it
withdraws nothing. For the day of the run a district says how many of its raised cells had mostly snow in the last 7 days,
because the levels count snow as rain.

**E. CAP 1.2 drafts** (`live/cap.py`). One message per district and target day at Warning or above, with Update and Cancel that
reference the earlier message. The status can be Draft, Test or Exercise. `Actual` is refused in code: warning the public is
the authority's decision. A run with an audit violation writes no message. Nothing is sent anywhere.

**F. Accountability report** (`verify/accountability.py`, F2, F3). From the issue log only:
1. service: days issued, on time, with all leads, after the day, missing;
2. a finding for every reported landslide: what was said at each lead, when, and how often that place was at that level
   anyway; a day without a run is a miss with that reason;
3. skill that needs no list of false alarms (section 4);
4. expected against reported number of landslides.

**G. Health** (`python -m aetherguard.live health`). Exit 1 when today is missing, a lead is missing, the audit failed or the
chain is broken. The daily workflow ends with it, so a failure reaches the owner. On the laptop (`--laptop`) it
also expects a recent copy from the cloud run and a record written that day. The API serves the district
warnings, the service day by day and the finding for every landslide (`/api/warnings`, `/api/record`). The dashboard view that
showed them was removed on 29 December 2026 at the owner's request.

**H. Gaps filled from the cloud** (F8). `cloud_state.py pull-live --missing` copies finished cloud days the laptop lacks. They
keep the cloud's own issue log.

## 4. How a live alert is judged (declared 2026-12-23, before the live events were collected)

- Event: a reported rain-triggered landslide in a scored region with a source and a day. Records within 10 km and 1 day of each other
  are one slide. Snow avalanches, glacial lake floods and earthquake slides are left out.
- What counts as said: the first publication of a run day. Later ones that day are updates and do not improve the score.
- Forecast skill uses only leads issued in `advance`. Lead 0 is `same_day`: a report that gives no hour cannot show that the
  alert came first, so lead 0 is shown separately and never called a warning in advance.
- Hit at level L: a cell within 10 km was at L or above, for the event's own day.
- Chance: for each event, the share of the days on record on which its 10 km surroundings were at L or above (`local`), and the share over all
  surroundings and days of its region (`regional`). Expected hits are the sum of those shares. Gain is hits over expected hits. The p-value is the
  Poisson-binomial probability of at least that many hits. `local` tests timing only; `regional` tests place and timing together.
- Added on 2026-12-23 after the review, when one slide (Burliar, 24 October) was on file. None changes that slide's
  finding, which rests on no statement having been made in time. The first two and the last make the count stricter; the third
  removes held levels from the hits and from chance alike, so it can move the gain either way:
  - A slide in a scored region with no assessed cell within 10 km is a miss and stays in the count.
  - A warning in advance is one that still stood in the newest forecast before the day. A Warning that a later forecast took back is
    reported as a miss that was once forecast.
  - A lead without a single scored cell (no rain data) says nothing. Its held levels are not a statement.
  - The chance shares count only the days with a statement at that lead. Counting outage days as days without an alarm would make
    chance, and so the bar, look lower than it is.
- With fewer than 10 slides the report gives the numbers and says they decide nothing.
- Precision is a lower bound, because most landslides are never reported.

## 5. Invariants

- No cell level, risk or threshold changes, except through C on days with a model fallback.
- Every file a published day has today keeps its name and columns. New outputs are new files.
- A failure in A, D or E never stops the alerts from being published. It is recorded in `run.json` and fails G.
- No personal data, no BIPAD row and no IMD grid value in the repository or in a message.

## 6. Model experiment: gauge rain as an input (development only)

Candidate v6r of the limitations spec (branch `limits-programme`, section 2): v4 plus `imd_acc_1`, `imd_acc_3`, `imd_acc_7`,
`imd_acc_30` from IMD days ending D-1, and `imd_vs_irain_30` (NaN under 10 mm of IMERG rain). IMD is read one column west. The accumulations are
constrained non-decreasing, the ratio not at all. Development is 2007-2017, year-blocked, 20 seeds, with v4's folds,
hyper-parameters and calibration, as in the v5 study.

Goes forward only if all three hold:
1. pooled PR-AUC, averaged over seeds, is higher than v4's, and the paired bootstrap over event days has its 95% interval above 0;
2. June-September hits per 100,000 alert cell-days at v4's Warning+ and Emergency burden are not lower than v4's by more than one seed standard
   deviation in either region;
3. June-September development slides detected at v4's Warning+ and Emergency burden are not fewer than v4's in either region (seed mean).

This replaces the panel-based detection of the limitations spec, which needs every cell scored for eleven years. The change was made
before any v6r number existed. If v6r passes, the held-out look still needs the user's yes.

## 7. Out of scope

Sending alerts to anyone; worldwide coverage; a change of alert thresholds; any held-out look.
