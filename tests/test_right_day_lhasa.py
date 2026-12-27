"""The LHASA comparison of the right-day study: which days it needs, how values are looked up, and what stops it."""
from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd
import pytest

from aetherguard.hazard import right_day as rd
from aetherguard.hazard import right_day_lhasa as rl


@pytest.fixture
def three_days(tmp_path, monkeypatch):
    monkeypatch.setattr(rd, "output_dir", lambda: tmp_path)
    monkeypatch.setattr(rd, "scored_cells", lambda: pd.DataFrame({"cell_id": [30, 10, 20]}))
    rl.folder().mkdir()
    days = pd.date_range("2016-07-01", periods=3)
    for i, d in enumerate(days):
        np.save(rl.folder() / f"{d.date()}.npy", np.array([10, 20, 30], dtype=np.float32) + i)
    return days


def test_every_day_of_an_event_month_is_wanted_from_the_start_of_the_archive():
    days = rl.wanted_days(pd.DataFrame({"date": pd.to_datetime(["2015-04-20", "2016-02-03", "2016-02-09"])}))
    assert days[0] == date(2015, 4, 3) and days[-1] == date(2016, 2, 29) and len(days) == 28 + 29


def test_values_follow_the_cell_and_the_day_and_an_unscored_cell_has_none(three_days):
    source = rl.Lhasa(three_days)
    cells, dates = np.array([20, 30, 11, 99]), pd.Series(three_days[[0, 2, 1, 1]])
    assert np.array_equal(source.at(cells, dates), [20, 32, np.nan, np.nan], equal_nan=True)
    assert np.array_equal(source.at(cells, dates, shift=1), [21, np.nan, np.nan, np.nan], equal_nan=True)


def test_an_unfinished_download_stops_the_report(three_days):
    (rl.folder() / "2016-07-02.npy").unlink()
    with pytest.raises(SystemExit, match="1 of 3 days"):
        rl.Lhasa(three_days)


def test_a_file_that_does_not_decode_is_removed_and_counted_as_failed(three_days, tmp_path, monkeypatch):
    source = tmp_path / "broken.nc4"
    source.write_bytes(b"x")

    def broken(*_):
        raise rl.lhasa.LhasaFormatError("no variable")

    monkeypatch.setattr(rl.lhasa, "fetch_lhasa", lambda *a, **k: source)
    monkeypatch.setattr(rl.lhasa, "cell_max", broken)
    assert rl.fetch_day(date(2016, 7, 9), np.array([10]), None) == "LhasaFormatError"
    assert not source.exists() and not (rl.folder() / "2016-07-09.npy").exists()
