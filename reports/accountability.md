# What the system said, and what happened

Written by `python -m aetherguard.verify accountability` on 2026-12-23 from the issue log. The rules were declared before the landslides below were collected; those marked as added on 2026-12-23 came after the first one (`docs/superpowers/specs/2026-12-23-aetherguard-accountability.md`, section 4).

## Service

69 days from 2026-10-16 to 2026-12-23: 46 with all four days issued in time, 3 with a day missing or without scores, 10 whose stored files were computed after the day, 10 without a run. First issue of a day: median 11:35 IST, latest 21:42 IST. Days issued more than once: 1.

- Issue log `cloud`: 17 lines, head `e9475ce4ce0e94e699f467f2ac5bacbf590047370213cedd721d4136b1aaf752`, intact.
- Issue log `local`: 60 lines, head `9a90099d09b50735f6742a515051309325283734325a957f3098a5477b6bf8f9`, intact.
- 76 lines were imported from days before the log existed; their time of issue is the time the stored files were computed, and anything said earlier on such a day is lost.

| Day | What was wrong |
|---|---|
| 2026-10-16 | computed after the day |
| 2026-10-17 | computed after the day |
| 2026-10-18 | computed after the day |
| 2026-10-19 | computed after the day |
| 2026-10-20 | computed after the day |
| 2026-10-21 | computed after the day |
| 2026-10-22 | computed after the day |
| 2026-10-23 | computed after the day |
| 2026-10-24 | computed after the day |
| 2026-10-25 | no scored levels for D, D+1, D+2, D+3 |
| 2026-10-27 | no run |
| 2026-10-29 | no run |
| 2026-10-30 | no run |
| 2026-11-01 | computed after the day |
| 2026-11-20 | no run |
| 2026-11-22 | no run |
| 2026-11-23 | no run |
| 2026-11-24 | no run |
| 2026-11-25 | no run |
| 2026-11-26 | no run |
| 2026-11-27 | no run |
| 2026-12-09 | no scored levels for D, D+1, D+2, D+3 |
| 2026-12-23 | no scored levels for D+1, D+2, D+3 |

## Reported landslides

### 2026-10-24, Burliar, Nilgiris, Tamil Nadu

**Missed: nothing on record (computed after the day).** [Report](https://thesouthfirst.com/tamilnadu/tamil-nadu-rains-burliar-landslide-hits-coonoor-coimbatore-bus-girl-killed-in-virudhunagar-hill-districts-battered-by-heavy-rain/), located to 5 km, 9 assessed cells within 10 km.

| Said | Level | Days this place was at Warning or above | At Emergency |
|---|---|---|---|
| on the day | nothing: computed after the day | 60% | 47% |
| 1 day before | nothing: computed after the day | 54% | 41% |
| 2 days before | nothing: computed after the day | 48% | 41% |
| 3 days before | nothing: computed after the day | 43% | 26% |

## Better than chance?

Fewer than 10 landslides: these numbers decide nothing yet.

| Lead | Level | Hits | Expected at this place by chance | p | Expected anywhere in the region | p |
|---|---|---|---|---|---|---|
| D | Watch+ | 0 of 1 | 0.79 | 1.00 | 0.15 | 1.00 |
| D | Warning+ | 0 of 1 | 0.60 | 1.00 | 0.04 | 1.00 |
| D | Emergency | 0 of 1 | 0.47 | 1.00 | 0.02 | 1.00 |
| D+1 | Watch+ | 0 of 1 | 1.00 | 1.00 | 0.14 | 1.00 |
| D+1 | Warning+ | 0 of 1 | 0.54 | 1.00 | 0.05 | 1.00 |
| D+1 | Emergency | 0 of 1 | 0.41 | 1.00 | 0.02 | 1.00 |
| D+2 | Watch+ | 0 of 1 | 0.98 | 1.00 | 0.14 | 1.00 |
| D+2 | Warning+ | 0 of 1 | 0.48 | 1.00 | 0.04 | 1.00 |
| D+2 | Emergency | 0 of 1 | 0.41 | 1.00 | 0.02 | 1.00 |
| D+3 | Watch+ | 0 of 1 | 0.96 | 1.00 | 0.11 | 1.00 |
| D+3 | Warning+ | 0 of 1 | 0.43 | 1.00 | 0.03 | 1.00 |
| D+3 | Emergency | 0 of 1 | 0.26 | 1.00 | 0.01 | 1.00 |

The issued risks add up to 4.3 landslides over the days issued in time; on file for those days: 0. Most landslides are never reported, so the share of alerts followed by a report is a lower bound and is not given as precision.
