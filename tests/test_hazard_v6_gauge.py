"""Candidate v6r: the gauge inputs never see the target day, and the declared criteria are applied as written."""
from datetime import date

import numpy as np
import pandas as pd
import pytest

from aetherguard.features import imerg_features as F
from aetherguard.grid import latlon_to_cell
from aetherguard.hazard import v6_gauge as G

DAY = date(2014, 7, 30)
CELL = int(latlon_to_cell(30.40, 79.30))


class Gauge:
    """1 mm on every day, `spike` mm on the target day; NaN on `missing` days."""
    def __init__(self, missing=()):
        self.missing = {int(F.day_numbers(np.array([d], dtype="datetime64[D]"))[0]) for d in missing}
        self.target = int(F.day_numbers(np.array([DAY], dtype="datetime64[D]"))[0])

    def gather(self, pix, first_day, length):
        days = np.asarray(first_day)[:, None] + np.arange(length)
        out = np.where(days >= self.target, 999.0, 1.0)
        return np.where(np.isin(days, list(self.missing)), np.nan, out).astype(np.float32)


class Satellite:
    def __init__(self, mm):
        self.mm, self.last = mm, None

    def gather(self, rows, cols, first_day, length):
        self.last = first_day + pd.Timedelta(days=length - 1)
        return np.full((len(rows), length), self.mm, dtype=np.float32)


def frame():
    return pd.DataFrame({"cell_id": [CELL], "date": pd.to_datetime([DAY])})


def test_every_window_ends_the_day_before_the_target_day():
    satellite = Satellite(2.0)
    row = G.gauge_features(frame(), Gauge(), satellite).iloc[0]
    assert [row[c] for c in G.ACC] == [1.0, 3.0, 7.0, 30.0]
    assert row[G.RATIO] == pytest.approx(0.5)
    assert satellite.last == date(2014, 7, 29)


def test_a_missing_gauge_day_empties_only_the_windows_that_hold_it():
    row = G.gauge_features(frame(), Gauge([date(2014, 7, 25)]), Satellite(2.0)).iloc[0]
    assert row["imd_acc_3"] == 3.0 and np.isnan(row["imd_acc_7"]) and np.isnan(row["imd_acc_30"]) and np.isnan(row[G.RATIO])


def test_the_ratio_is_empty_where_the_satellite_saw_almost_nothing():
    assert np.isnan(G.gauge_features(frame(), Gauge(), Satellite(0.1)).iloc[0][G.RATIO])


def seed(precision, hits):
    entry = {"precision_per_100k": precision, "hits": hits, "positives": 50}
    return {"himalaya": {level: dict(entry) for level in G.LEVELS}}


def test_the_criteria_need_the_interval_the_precision_and_the_detections():
    good = {"reference": 0.01, "candidate": 0.02, "difference": 0.01, "lo": 0.001, "hi": 0.02}
    seeds = [{"v4": seed(p, 10), "v6r": seed(p, 11)} for p in (4.0, 6.0)]
    assert all(c["passed"] for c in G.judge(good, seeds))
    assert not G.judge({**good, "lo": -0.001}, seeds)[0]["passed"]
    worse = [{"v4": seed(p, 10), "v6r": seed(p - 2, 9)} for p in (4.0, 6.0)]
    assert [c["passed"] for c in G.judge(good, worse)] == [True, False, False, False, False]
