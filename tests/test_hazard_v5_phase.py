"""Stage 3 candidate v5: the liquid and solid series, the equivalence at p = 100, the per-season leave-one-year-out
calibration, matched burden and the declared criteria. Offline, on fixtures."""
from datetime import date

import numpy as np
import pytest

from aetherguard.features import imerg_features as F
from aetherguard.hazard import calibration as cal
from aetherguard.hazard import v5_phase as V
from aetherguard.verify.liquid_trigger import FullyLiquid
from test_features_imerg import FakeStore, frame_for, make_clim
from test_verify_liquid_trigger import ConstantStore

DAYS = [date(2012, 7, 30), date(2014, 6, 1), date(2016, 6, 30), date(2009, 1, 3)]


def liquid_and_solid(rain, phase):
    frame = frame_for(DAYS)
    clim = make_clim(V.PhaseView(rain, phase, "liquid"))
    liquid = F.build_imerg_features(frame, V.PhaseView(rain, phase, "liquid"), clim)
    solid = F.build_imerg_features(frame, V.PhaseView(rain, phase, "solid"), clim)
    return frame, clim, liquid, solid


def test_liquid_and_solid_inputs_add_up_to_the_total_rain():
    rain, phase = FakeStore(nan_rate=0.15), ConstantStore(37.0)
    frame, _, liquid, solid = liquid_and_solid(rain, phase)
    total = F.build_imerg_features(frame, rain, make_clim(rain))
    for n in (7, 30, 90):
        np.testing.assert_allclose(liquid[f"irain_acc_{n}"] + solid[f"irain_acc_{n}"], total[f"irain_acc_{n}"], rtol=1e-6, atol=1e-5)
    assert np.isnan(total["irain_acc_7"]).any()
    np.testing.assert_array_equal(np.isnan(liquid["irain_acc_7"]), np.isnan(total["irain_acc_7"]))
    np.testing.assert_array_equal(np.isnan(solid["irain_acc_7"]), np.isnan(total["irain_acc_7"]))


def test_a_missing_probability_counts_as_fully_liquid():
    rain, phase = ConstantStore(10.0), ConstantStore(np.nan)
    liquid = V.PhaseView(rain, phase, "liquid").gather([0], [0], date(2012, 7, 1), 3)
    solid = V.PhaseView(rain, phase, "solid").gather([0], [0], date(2012, 7, 1), 3)
    assert liquid.tolist() == [[10.0, 10.0, 10.0]] and solid.tolist() == [[0.0, 0.0, 0.0]]


def test_with_the_probability_at_100_the_liquid_inputs_equal_the_irain_inputs_exactly():
    rain = FakeStore(nan_rate=0.15)
    frame, _, liquid, solid = liquid_and_solid(rain, FullyLiquid())
    total = F.build_imerg_features(frame, rain, make_clim(rain))
    names = F.feature_names()["irain"]
    assert len(names) == 16
    np.testing.assert_array_equal(liquid[names].to_numpy(), total[names].to_numpy())
    assert (solid["irain_acc_90"].dropna() == 0.0).all()


def test_the_phase_columns_follow_the_feature_code_and_refuse_a_foreign_window():
    liquid, solid = V.phase_columns([7, 30, 90])
    assert liquid[:3] == ["lrain_acc_1", "lrain_acc_3", "lrain_acc_5"] and "lrain_acc30_vs_clim" in liquid
    assert solid == ["isol_acc_7", "isol_acc_30", "isol_acc_90"]
    with pytest.raises(ValueError, match="not accumulation windows"):
        V.phase_columns([7, 45])


def rows(raw, region, season, year, weight=None):
    n = len(raw)
    return V.Rows(np.asarray(raw, dtype=float), np.asarray(region, dtype=object), np.asarray(season),
                  np.asarray(year), np.ones(n) if weight is None else np.asarray(weight, dtype=float))


def small_population():
    """One region, one season (0): years 2007-2009, positives at high scores, universe rows spread over the scores."""
    rng = np.random.default_rng(5)
    years = np.repeat([2007, 2008, 2009], 60)
    neg = rows(rng.random(180), ["himalaya"] * 180, np.zeros(180, dtype=int), years, np.full(180, 50.0))
    pos = rows(np.r_[rng.uniform(0.5, 1, 6), rng.uniform(0, 1, 6)], ["himalaya"] * 12, np.zeros(12, dtype=int),
               np.repeat([2007, 2008, 2009], 4), None)
    return pos, neg


def fit_without(pos, neg, year):
    p, n = pos.year != year, neg.year != year
    return cal.MonotoneCalibrator.fit(np.r_[pos.raw[p], neg.raw[n]], np.r_[np.ones(p.sum()), np.zeros(n.sum())],
                                      np.r_[np.ones(p.sum()), neg.weight[n]])


def test_the_calibration_applied_to_a_year_is_fitted_without_that_year():
    pos, neg = small_population()
    risk_pos, risk_neg, fallbacks = V.loyo_season_risk(pos, neg, ["himalaya"])
    assert fallbacks == []
    for year in (2007, 2008, 2009):
        without = fit_without(pos, neg, year)
        np.testing.assert_array_equal(risk_neg[neg.year == year], without.predict(neg.raw[neg.year == year]))
        np.testing.assert_array_equal(risk_pos[pos.year == year], without.predict(pos.raw[pos.year == year]))
    including = cal.MonotoneCalibrator.fit(np.r_[pos.raw, neg.raw], np.r_[np.ones(12), np.zeros(180)], np.r_[np.ones(12), neg.weight])
    assert not np.array_equal(risk_neg, including.predict(neg.raw))


def test_a_region_season_without_other_year_positives_falls_back_to_the_region_map_without_the_year():
    pos, neg = small_population()
    season = neg.season.copy()
    season[neg.year == 2009] = 1
    neg = rows(neg.raw, neg.region, season, neg.year, neg.weight)
    pos = rows(pos.raw, pos.region, np.where(pos.year == 2009, 1, 0), pos.year, None)
    _, risk_neg, fallbacks = V.loyo_season_risk(pos, neg, ["himalaya"])
    assert fallbacks == [{"region": "himalaya", "season": V.SEASONS[1], "year": 2009}]
    np.testing.assert_array_equal(risk_neg[neg.year == 2009], fit_without(pos, neg, 2009).predict(neg.raw[neg.year == 2009]))


def treatment(risk_pos, risk_neg, alert_pos, alert_neg):
    return V.Treatment(np.asarray(risk_pos, float), np.asarray(risk_neg, float), {"watch": np.asarray(alert_pos)},
                       {"watch": np.asarray(alert_neg)})


def test_matched_burden_ranks_by_risk_then_raw_and_cuts_at_the_weighted_universe_share():
    pos = rows([0.9, 0.2], ["r", "r"], [0, 0], [2010, 2010])
    neg = rows([0.8, 0.7, 0.7, 0.1], ["r"] * 4, [0] * 4, [2010] * 4, [10.0, 10.0, 10.0, 70.0])
    risk_pos, risk_neg = [0.5, 0.01], [0.4, 0.3, 0.3, 0.01]
    p, n = np.ones(2, dtype=bool), np.ones(4, dtype=bool)
    t = treatment(risk_pos, risk_neg, [True, False], [True, False, False, False])
    stats = V.matched_stats(pos, neg, p, n, t, 0.2)          # 20% of 100 = the first two universe rows
    assert stats["hits"] == 1 and stats["alert_cell_days"] == 21 and stats["burden"] == pytest.approx(0.2)
    assert stats["expected"] == pytest.approx(0.5 + 10 * 0.4 + 10 * 0.3)
    assert stats["precision_per_100k"] == pytest.approx(1e5 / 21)
    assert V.matched_stats(pos, neg, p, n, t, 0.0)["hits"] == 1    # a positive ranked above the first universe row costs no burden


def test_natural_alert_statistics_count_hits_burden_and_expected_over_observed():
    pos = rows([0.9, 0.2], ["r", "r"], [0, 0], [2010, 2010])
    neg = rows([0.8, 0.7, 0.1], ["r"] * 3, [0] * 3, [2010] * 3, [10.0, 10.0, 80.0])
    t = treatment([0.5, 0.01], [0.4, 0.3, 0.01], [True, False], [True, True, False])
    stats = V.stratum_stats(pos, neg, np.ones(2, dtype=bool), np.ones(3, dtype=bool), t, "watch")
    assert stats["hits"] == 1 and stats["positives"] == 2 and stats["burden"] == pytest.approx(0.2)
    assert stats["expected"] == pytest.approx(0.5 + 4.0 + 3.0) and stats["expected_over_observed"] == pytest.approx(7.5)


def criteria_table(v5_precision, v5_expected, v4_expected=(8.0, 8.0), hits=(4, 4)):
    keys = ["himalaya|post_monsoon", "western_ghats|rest"]
    precision = {"v4": {"himalaya": [3.0, 3.2, 2.8], "western_ghats": [2.0, 2.1, 1.9]},
                 "v5": {"himalaya": v5_precision[0], "western_ghats": v5_precision[1]}}
    expected = {"v4": {k: [e] for k, e in zip(keys, v4_expected)}, "v5": {k: [e] for k, e in zip(keys, v5_expected)}}
    counts = {m: {k: [h] for k, h in zip(keys, hits)} for m in ("v4", "v5")}
    return V.evaluate_criteria(precision, expected, counts, "v4", "v5")


def test_the_criteria_evaluator_passes_and_fails_on_a_hand_made_table():
    rows_ = criteria_table(([3.1, 3.0, 3.2], [2.0, 2.0, 2.0]), (5.0, 4.4))
    assert [r["passed"] for r in rows_] == [True, True, True, True]
    margin = [r for r in rows_ if r["criterion"] == "monsoon_precision" and r["region"] == "himalaya"][0]
    assert margin["reference"]["mean"] == pytest.approx(3.0) and margin["margin"] == pytest.approx(0.2)
    lower = criteria_table(([2.7, 2.7, 2.7], [1.0, 1.0, 1.0]), (5.0, 4.4))      # 0.3 below with a seed sd of 0.2; 1.0 below with 0.1
    assert [r["passed"] for r in lower if r["criterion"] == "monsoon_precision"] == [False, False]
    farther = criteria_table(([3.0, 3.0, 3.0], [2.0, 2.0, 2.0]), (5.0, 12.0))   # E/O 1.25 against 2.0, then 3.0 against 2.0
    assert [r["passed"] for r in farther if r["criterion"] == "out_of_season_eo"] == [True, False]
    silent = criteria_table(([3.0, 3.0, 3.0], [2.0, 2.0, 2.0]), (5.0, 4.4), hits=(4, 0))
    assert [r["passed"] for r in silent if r["criterion"] == "out_of_season_eo"] == [True, False]
