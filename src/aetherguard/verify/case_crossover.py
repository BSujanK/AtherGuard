"""Scores that compare a reported event only with other days at the same place
(docs/superpowers/specs/2026-12-27-aetherguard-right-day.md sections 3 and 6).

Reports of slides follow roads and towns, so any score that compares a reported place with an unreported one is partly a score of
who reports. Within one place and month the unknown reporting rate is the same on every day and drops out.
"""
from __future__ import annotations

import numpy as np

BET, EVIDENCE_LIMIT = 0.5, 20.0
LAW_SD_DAYS, LAW_UNIFORM_STORMS = 7.0, 5.0
RATE_DAYS = 30


def rank_shares(score: np.ndarray, label: np.ndarray, group: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """For each group (one row with label 1): the share of its other rows scored below that row, ties counted half. Returns
    (sorted group ids, shares); a group without other rows gets NaN."""
    score, label, group = np.asarray(score, np.float64), np.asarray(label), np.asarray(group)
    if np.isnan(score).any():
        raise ValueError("a row has no score")
    ids, position = np.unique(group, return_inverse=True)
    if not np.array_equal(np.bincount(position, label == 1), np.ones(len(ids))):
        raise ValueError("every group needs exactly one event row")
    own = np.empty(len(ids))
    own[position[label == 1]] = score[label == 1]
    others = label != 1
    below = np.bincount(position[others], (score[others] < own[position[others]]).astype(float), len(ids))
    level = np.bincount(position[others], (score[others] == own[position[others]]).astype(float), len(ids))
    n = np.bincount(position[others], minlength=len(ids))
    return ids, np.divide(below + level / 2, n, out=np.full(len(ids), np.nan), where=n > 0)


def top_day_hits(score: np.ndarray, label: np.ndarray, group: np.ndarray, k: int) -> np.ndarray:
    """Per group, the probability that the event row is among the k highest rows when ties are broken at random."""
    score, label, group = np.asarray(score, np.float64), np.asarray(label), np.asarray(group)
    ids, position = np.unique(group, return_inverse=True)
    own = np.empty(len(ids))
    own[position[label == 1]] = score[label == 1]
    above = np.bincount(position, (score > own[position]).astype(float), len(ids))
    tied = np.bincount(position, (score == own[position]).astype(float), len(ids))
    return np.clip((k - above) / tied, 0.0, 1.0)


def weighted_auc(positive: np.ndarray, negative: np.ndarray, weight: np.ndarray) -> float:
    """ROC area of the positives against weighted negatives, ties half."""
    order = np.argsort(negative, kind="stable")
    ranked, total = negative[order], np.r_[0.0, np.cumsum(weight[order])]
    low, high = np.searchsorted(ranked, positive, "left"), np.searchsorted(ranked, positive, "right")
    return float((total[low] + total[high]).mean() / 2 / total[-1])


def cluster_draws(cluster: np.ndarray, n_boot: int, seed: int) -> np.ndarray:
    """(n_boot, n) resampling counts: whole clusters drawn with replacement, every member taking its cluster's count."""
    ids, position = np.unique(cluster, return_inverse=True)
    rng = np.random.default_rng(seed)
    return rng.multinomial(len(ids), np.full(len(ids), 1 / len(ids)), size=n_boot)[:, position]


def mean_interval(values: np.ndarray, draws: np.ndarray, level: float = 0.95) -> dict:
    """Mean over events with its percentile interval under the resampling `draws`; events without a value are left out."""
    known = ~np.isnan(values)
    x, w = values[known], draws[:, known].astype(np.float64)
    means = w @ x / w.sum(axis=1)
    tail = (1 - level) / 2
    low, high = np.quantile(means, [tail, 1 - tail])
    return {"mean": float(x.mean()), "low": float(low), "high": float(high), "n": int(known.sum())}


def month_e_value(shares: list[np.ndarray], event_days: list[int], bet: float, law: np.ndarray | None = None) -> float:
    """The e-value of one region and month. `shares[i][d]` is the share of storm i's places that would have been under alert had
    the storm come on day index d of the month; `event_days[i]` is the day it came. `law[d]` is the probability of day d when the
    alerts say nothing about the storm's day (every day alike if not given). Each storm's bet has mean 1 under that law if the alerts
    of the whole month do not depend on the storm's day; averaging keeps it whatever the dependence between the storms. An alert that
    is withdrawn once the storm has come breaks this: see `day_by_day_e_value`."""
    if not 0 <= bet < 1:
        raise ValueError("the bet must be at least 0 and below 1")
    values = []
    for share, day in zip(shares, event_days, strict=True):
        average = float(np.average(share, weights=law))
        values.append(1.0 if average == 0 else 1 - bet + bet * float(share[day]) / average)
    return float(np.mean(values)) if values else 1.0


def calendar_law(days: np.ndarray, storms: np.ndarray) -> np.ndarray:
    """Probability of each of `days` (days of the year, one month) for a storm: a kernel density over the days of the year of past
    `storms`, plus a uniform part worth LAW_UNIFORM_STORMS storms."""
    around = np.concatenate([np.asarray(storms) + shift for shift in (-365, 0, 365)])          # January follows December
    kernel = np.exp(-0.5 * ((np.asarray(days)[:, None] - around) / LAW_SD_DAYS) ** 2)
    weight = kernel.sum(axis=1) / (LAW_SD_DAYS * np.sqrt(2 * np.pi)) + LAW_UNIFORM_STORMS / len(days)
    return weight / weight.sum()


def recent_rate(share: np.ndarray, said: np.ndarray | None = None) -> np.ndarray:
    """For each day the mean of `share` over that day and the RATE_DAYS days before it, of those with a statement (`said`)."""
    said = np.ones(len(share), dtype=bool) if said is None else said
    total, count = np.cumsum(np.where(said, share, 0.0)), np.cumsum(said)
    lag = RATE_DAYS + 1
    total[lag:], count[lag:] = total[lag:] - total[:-lag], count[lag:] - count[:-lag]
    return np.divide(total, count, out=np.zeros(len(share)), where=count > 0)


def day_by_day_e_value(share: np.ndarray, rate: np.ndarray, day: int, bet: float, law: np.ndarray) -> float:
    """The e-value of one storm that came on day index `day` of its month, betting each day on what was known when that day's alert
    was issued. `share[d]`: the share of its places under alert for day d; `rate[d]`: the recent mean of it, day d included. Under the
    null the storm, not yet come, comes on day d with the chance law[d] / sum(law[d:]); the bet multiplies those odds by
    1 - bet + bet * share / rate. Days after the storm do not enter, so nothing done after it can raise the value."""
    if not 0 <= bet < 1:
        raise ValueError("the bet must be at least 0 and below 1")
    share, rate, law = (np.asarray(x, dtype=np.float64)[:day + 1] for x in (share, rate, law / np.cumsum(law[::-1])[::-1]))
    odds = np.where(rate > 0, 1 - bet + bet * np.divide(share, rate, out=np.zeros(len(share)), where=rate > 0), 1.0)
    return float(odds[day] / np.prod(1 - law + law * odds))


def running_evidence(month_values: list[float]) -> np.ndarray:
    """The running product of month e-values. Reaching 1/a at any time has probability at most a without skill (Ville)."""
    return np.cumprod(np.asarray(month_values, dtype=np.float64))
