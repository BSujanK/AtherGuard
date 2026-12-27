"""Rain trigger on liquid precipitation: the liquid 7-day rain against the feature code, missing probabilities, the rain
minimum, the treatment's reach, the declared criteria, the held-out guard and the live-day replay. Offline, on fixtures."""
from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from alerts_helpers import CONFIG
from aetherguard.alerts import levels as lv
from aetherguard.features import imerg_features as F
from aetherguard.ingest.imerg import imerg_pixel
from aetherguard.live import hardening as H
from aetherguard.live import postrules as pr
from aetherguard.verify import liquid_trigger as LT
from aetherguard.verify import operating_options as O
from test_features_imerg import CELLS, FakeStore, WAYANAD, frame_for, make_clim

DAYS = [date(2012, 7, 30), date(2014, 6, 1), date(2016, 6, 30), date(2009, 1, 3)]


class ConstantStore:
    """`gather` of one value (or one per pixel: {(row, col): value}) on every day; `holes` are (row, col, day) NaNs."""

    def __init__(self, value=10.0, per_pixel=None, holes=()):
        self.value, self.per_pixel, self.holes = value, per_pixel or {}, set(holes)

    def gather(self, rows, cols, first_day, length):
        out = np.empty((len(rows), length), dtype=np.float32)
        for i, (r, c) in enumerate(zip(rows, cols)):
            for j in range(length):
                out[i, j] = np.nan if (int(r), int(c), first_day + timedelta(j)) in self.holes \
                    else self.per_pixel.get((int(r), int(c)), self.value)
        return out


# ------------------------------------------------------------------------------------------- liquid 7-day rain

@pytest.mark.parametrize("nan_rate", [0.15, 0.0])
def test_with_the_probability_at_100_liquid_acc_equals_the_features_irain_acc_7(nan_rate):
    store = FakeStore(nan_rate=nan_rate)
    frame = frame_for(DAYS)
    feature = F.build_imerg_features(frame, store, make_clim(store))["irain_acc_7"].to_numpy()
    got = LT.liquid_acc(frame["cell_id"], frame["date"], rain=store, phase=LT.FullyLiquid())
    assert got.dtype == np.float32
    np.testing.assert_array_equal(got, feature)
    assert np.isnan(got).any() == bool(nan_rate)


class ZeroOnDay:
    """A probability of 100 percent everywhere except 0 on one UTC day."""

    def __init__(self, day):
        self.day = day

    def gather(self, rows, cols, first_day, length):
        share = np.full((len(rows), length), 100.0, dtype=np.float32)
        if 0 <= (self.day - first_day).days < length:
            share[:, (self.day - first_day).days] = 0.0
        return share


def test_each_utc_day_is_weighted_by_its_probability_through_the_imd_day_blend():
    cell, day = WAYANAD, date(2012, 7, 30)
    rain = ConstantStore(10.0)
    assert LT.liquid_acc([cell], [day], rain=rain, phase=ConstantStore(50.0))[0] == 35.0
    for offset, weight in ((7, 0.875), (3, 1.0), (0, 0.125)):                 # the UTC day D-offset enters with its weight
        got = LT.liquid_acc([cell], [day], rain=rain, phase=ZeroOnDay(day - timedelta(days=offset)))[0]
        assert got == pytest.approx(70.0 - 10.0 * weight)
    assert LT.liquid_acc([cell], [day], rain=rain, phase=ZeroOnDay(day - timedelta(days=8)))[0] == 70.0


def test_a_missing_probability_counts_as_liquid_and_is_reported_as_a_gap():
    cell = WAYANAD
    row, col = imerg_pixel(cell)
    hole = date(2012, 7, 25)
    rain = ConstantStore(10.0)
    phase = ConstantStore(50.0, holes={(row, col, hole)})
    days = [date(2012, 7, 20) + timedelta(k) for k in range(20)]
    acc, gap = LT.liquid_panel([cell], days, rain=rain, phase=phase)
    window_of_hole = [hole <= d <= hole + timedelta(days=7) for d in days]
    assert gap[0].tolist() == window_of_hole
    in_window = np.array(window_of_hole)
    assert (acc[0][~in_window] == 35.0).all() and (acc[0][in_window] > 35.0).all()
    assert acc[0][in_window].max() == 40.0            # the hole day at weight 1 keeps its 5 mm that the 50% would remove


def test_a_missing_rain_day_keeps_the_window_missing():
    row, col = imerg_pixel(WAYANAD)
    rain = ConstantStore(10.0, holes={(row, col, date(2012, 7, 25))})
    acc, gap = LT.liquid_panel([WAYANAD], [date(2012, 7, 24) + timedelta(k) for k in range(12)], rain=rain,
                               phase=ConstantStore(100.0))
    assert np.isnan(acc[0][1:9]).all() and np.isfinite(acc[0][[0, 9, 10, 11]]).all() and not gap.any()


def test_liquid_panel_needs_consecutive_days():
    with pytest.raises(ValueError, match="consecutive"):
        LT.liquid_panel([WAYANAD], [date(2012, 7, 1), date(2012, 7, 3)], rain=ConstantStore(), phase=ConstantStore())


# --------------------------------------------------------------------------------------------- rain minimum

def test_minimum_is_the_5th_percentile_and_each_year_is_left_out_in_turn():
    rng = np.random.default_rng(4)
    total = rng.gamma(2.0, 20.0, 400)
    table = pd.DataFrame({"year": np.repeat([2007, 2008, 2009, 2010], 100), "stored": total.astype(np.float32).astype(np.float64),
                          "total": total.astype(np.float32).astype(np.float64), "liquid": total * 0.5})
    live = float(np.percentile(table["stored"], 5))
    out = LT.derive_thresholds(table, live)
    assert out["reproduces_live_minimum"] and out["liquid_mm"] == pytest.approx(0.5 * out["total_recomputed_mm"])
    rest = table[table["year"] != 2008]["liquid"]
    assert out["liquid_loyo_mm"]["2008"] == pytest.approx(np.percentile(rest, 5))
    assert LT.derive_thresholds(table, live + 1.0)["reproduces_live_minimum"] is False


# ------------------------------------------------------------------------------------------ the chain

def tiny_year(acc7):
    """One Himalaya cell per row of `acc7` (cells x days) and a Western Ghats cell with 50 mm everywhere, October 2012,
    risk above the Emergency threshold throughout."""
    days = [date(2012, 10, 1) + timedelta(k) for k in range(acc7.shape[1])]
    acc7 = np.vstack([acc7, np.full((1, acc7.shape[1]), 50.0)])
    n = acc7.shape[0]
    values = {"risk": np.full(acc7.shape, 1e-3), "new_hi": np.full(acc7.shape, 1e-3),
              "acc_1": np.full(acc7.shape, 5.0, dtype=np.float32), "acc_3": np.full(acc7.shape, 9.0, dtype=np.float32),
              "acc_7": acc7.astype(np.float32)}
    cells = pd.DataFrame({"cell_id": np.arange(n) + 1, "region": ["himalaya"] * (n - 1) + ["western_ghats"], "in_universe": [True] * n})
    return O.Year.from_panel(2012, H.Panel(cells, days, 10, values), first=5)


def with_ghats(acc7):
    return np.vstack([acc7, np.full((1, acc7.shape[1]), 50.0)])


def tiny_rules(minimum=10.0):
    return pr.PostRules(None, pr.RainRule({7: minimum}), gated_levels=(lv.WATCH, lv.WARNING, lv.EMERGENCY),
                        hold_windows={lv.WATCH: 2, lv.WARNING: 1, lv.EMERGENCY: 1})


def test_the_treatment_changes_only_cells_whose_liquid_rain_fails_the_minimum():
    thr = lv.Thresholds(1e-5, 4e-5, 1e-4, "test")
    card = {"himalaya": thr, "western_ghats": thr}
    total = np.array([np.full(25, 50.0), np.full(25, 50.0), np.full(25, 3.0), np.full(25, 50.0)])
    liquid = np.array([np.full(25, 50.0), np.full(25, 2.0), np.full(25, 3.0), np.full(25, 50.0), ])
    y = tiny_year(total)
    today = LT.published_levels(y, card, CONFIG, tiny_rules(), ())["published"]
    treated = LT.published_levels(LT.with_liquid_rain(y, with_ghats(liquid)), card, CONFIG, LT.with_minimum(tiny_rules(), 10.0), ())["published"]
    assert (today[0] == lv.EMERGENCY).all() and (today[2] == lv.WATCH).all()
    assert (treated[1] == lv.WATCH).all()                                    # liquid rain fails: capped, not held
    assert np.array_equal(treated[[0, 2, 3]], today[[0, 2, 3]])
    assert (today[1] == lv.EMERGENCY).all()


def test_the_published_chain_reads_the_liquid_rain_in_the_hold_release_too():
    thr = lv.Thresholds(1e-5, 4e-5, 1e-4, "test")
    card = {"himalaya": thr, "western_ghats": thr}
    total = np.full((1, 25), 50.0)
    liquid = np.full((1, 25), 50.0)
    liquid[0, 12:] = 1.0                                                     # the liquid rain stops on day 12
    y = tiny_year(total)
    treated = LT.published_levels(LT.with_liquid_rain(y, with_ghats(liquid)), card, CONFIG, tiny_rules(), ())["published"][0]
    assert (treated[:7] == lv.EMERGENCY).all() and (treated[7:] == lv.WATCH).all()


def test_with_liquid_rain_keeps_nan_where_the_panels_rain_is_nan():
    total = np.full((2, 25), 50.0)
    total[0, 3] = np.nan
    swapped = LT.with_liquid_rain(tiny_year(total), np.full((3, 25), 7.0))
    assert np.isnan(swapped.panel["acc_7"][0, 3]) and swapped.panel["acc_7"][0, 4] == 7.0
    assert swapped.panel["acc_7"].dtype == np.float32


# ----------------------------------------------------------------------------------------------- criteria

def test_criteria_pass_and_fail_on_a_hand_made_table():
    lost = {"monsoon": {"cell_exact|1": 0, "tolerant|3": 0}, "post_monsoon": {"cell_exact|1": 1, "tolerant|3": 0},
            "rest": {"cell_exact|1": 3, "tolerant|3": 1}}
    warning = {"himalaya": {"today": 1000, "treatment": 700}, "western_ghats": {"today": 400, "treatment": 400}}
    result = {c["criterion"].split(":")[0]: c["passed"] for c in LT.evaluate_criteria(lost, warning)}
    assert result == {"monsoon (Jun-Sep)": True, "post-monsoon (Oct-Dec)": True, "rest of year (Jan-May)": False,
                      "Himalaya": True, "Western Ghats": False}
    worse = {**lost, "monsoon": {"cell_exact|1": 1}}
    assert not LT.evaluate_criteria(worse, warning)[0]["passed"]


def test_the_held_out_decision_is_the_w1_slides_lost():
    detection = {"heldout_w1": {"slides": 5, "lost": {"tolerant|1": 0, "cell_exact|3": 0}},
                 "heldout_v2_all_unlicensed_included": {"slides": 9, "lost": {"tolerant|1": 4}}}
    assert LT.decide(detection)["adopt"] is True
    detection["heldout_w1"]["lost"]["cell_exact|3"] = 1
    assert LT.decide(detection) == {"adopt": False, "w1_slides": 5, "max_w1_slides_lost": 1,
                                    "failed": ["detection veto (W1)"]}


def test_the_held_out_look_refuses_without_the_development_summary_and_after_a_start(isolated_data_root):
    (isolated_data_root / "processed" / "alerts" / LT.RESULTS).mkdir(parents=True)
    with pytest.raises(FileNotFoundError, match="development steps"):
        LT.heldout_look(say=lambda _: None)
    LT.started_path().write_text("2026-12-12T00:00:00Z\n", encoding="utf-8")
    with pytest.raises(FileExistsError, match="taken or started"):
        LT.heldout_look(say=lambda _: None)


# --------------------------------------------------------------------------------------------- live day

def test_live_replay_takes_the_snow_part_off_the_live_acc_7_and_counts_cells_under_the_minimum(isolated_data_root, monkeypatch):
    folder = isolated_data_root / "live" / "2026-12-12"
    folder.mkdir(parents=True)
    wet, dry = CELLS[0], CELLS[3]
    pd.DataFrame({"cell_id": [wet, dry], "region": ["himalaya", "himalaya"], "level": [3, 2],
                  "level_name": ["Emergency", "Warning"], "rain_ok": [True, True]}).to_parquet(folder / "alerts.parquet")
    pd.DataFrame({"cell_id": [wet, dry], "irain_acc_7": [40.0, 40.0]}).to_parquet(folder / "features_D0.parquet")
    pixel = imerg_pixel(wet)
    monkeypatch.setattr(LT, "default_stores", lambda run="late": (ConstantStore(0.0, per_pixel={pixel: 10.0}),
                                                                  ConstantStore(50.0)))
    out = LT.live_replay("2026-12-12", 10.0)
    assert out["levels"]["Emergency"]["liquid_acc_7_under_minimum"] == 1          # 40 - 5 * (0.875 + 6) = 5.625
    assert out["levels"]["Warning"]["liquid_acc_7_under_minimum"] == 0            # no rain at its pixel: acc_7 stays 40
    assert out["warning_plus_capped"] == 1


def test_a_slide_the_treatment_gains_does_not_make_up_for_one_it_loses():
    today, treatment, slide = [2, 0, 1, 3], [0, 3, 1, 3], ["a", "b", "c", "d"]
    assert [LT.slides_lost(today, treatment, slide, k) for k in (1, 2, 3)] == [1, 1, 0]
    assert LT.slides_lost([2, 0], [0, 2], ["a", "a"], 2) == 0                  # another record of the same slide still finds it
    assert LT.slides_lost([], [], [], 1) == 0
