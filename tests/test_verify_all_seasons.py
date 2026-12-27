"""The all-season level study (verify.all_seasons) on tiny synthetic inputs."""
from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from aetherguard.live import precip_phase as PP
from aetherguard.verify import all_seasons as A

from alerts_helpers import CONFIG
from test_verify_year_round import CARD, RULES, year_of

FACTORS = {"monsoon": 1.0, "october": 0.5, "cold": 0.5, "premonsoon": 0.5, "snow": 0.25}


def chains(y, snow=False):
    strata = A.strata_of(A.panel_periods(y), np.full((2, len(y.panel.days)), snow))
    return A.both_chains(y, A.stratum_factor(FACTORS, strata), CARD, CONFIG, RULES)


def test_every_month_has_its_period():
    named = [A.PERIODS[k] for k in A.period_index(range(1, 13))]
    assert named == ["cold"] * 2 + ["premonsoon"] * 3 + ["monsoon"] * 4 + ["october"] + ["cold"] * 2


def test_snow_is_a_stratum_outside_the_monsoon_only():
    strata = A.strata_of(np.array([0, 1, 2]), np.array([[True, True, False]]))
    assert [A.STRATA[k] for k in strata[0]] == ["monsoon", "snow", "cold"]


def sums(**landslides):
    """Risk 10 in the Himalaya of every stratum, 0 in the Western Ghats except 10 in the monsoon; monsoon ratio 1."""
    one = {"monsoon": 10, **landslides}
    return {s: {"himalaya": {"risk": 10.0, "landslides": one.get(s, 0)},
                "western_ghats": {"risk": 10.0 if s == "monsoon" else 0.0, "landslides": 10 if s == "monsoon" else 0}}
            for s in A.STRATA}


def test_a_factor_is_the_landslides_seen_over_expected_drawn_to_the_pooled_ratio():
    fit = A.fit_factors(sums(october=8, cold=0, premonsoon=8, snow=4))
    assert fit["pooled"] == pytest.approx(0.5)
    assert fit["factors"]["october"] == pytest.approx((8 + 2.5) / 15)
    assert fit["factors"]["cold"] == pytest.approx(2.5 / 15)          # no landslide seen: low, never zero
    assert fit["factors"]["monsoon"] == 1.0


def test_a_factor_never_raises_a_level():
    assert A.fit_factors(sums(october=40, cold=40, premonsoon=40, snow=40))["factors"]["october"] == 1.0


def test_a_monsoon_day_and_watch_do_not_change():
    # 28-30 September then October; risk 3 is Warning at the card and Watch at factor 0.5 (threshold 4)
    out = chains(year_of([3.0] * 6, [3.0] * 6, [50.0] * 6))
    assert out["today"][0].tolist() == [2] * 6
    assert out["corrected"][0, :3].tolist() == [2, 2, 2] and out["corrected"][0, -1] == 1


def test_a_dry_warning_stays_at_watch():
    # without rain the cap turns Warning into Watch but Watch into Normal: the corrected chain alone would drop the cell
    out = chains(year_of([3.0] * 6, [3.0] * 6, [1.0] * 6))
    assert out["today"][0].tolist() == out["corrected"][0].tolist() == [1] * 6


def test_a_risk_above_the_corrected_threshold_keeps_its_level():
    out = chains(year_of([9.0] * 6, [9.0] * 6, [50.0] * 6))
    assert out["corrected"][0].tolist() == [3] * 6
    assert chains(year_of([9.0] * 6, [9.0] * 6, [50.0] * 6), snow=True)["corrected"][0, -1] == 2


def test_the_liquid_share_of_each_day_is_the_live_one():
    rng = np.random.default_rng(0)
    x, p = rng.gamma(1, 5, (4, 12)), rng.uniform(0, 100, (4, 12))
    x[0, 3] = np.nan
    x[1] = 0.0
    share = A.liquid_share(x, p, 1.0)
    assert share.shape == (4, 5) and np.isnan(share[0, 0]) and np.isnan(share[1]).all()
    phase = p[:, 4:12].copy()
    phase[:, 7] = phase[:, 6]
    np.testing.assert_allclose(share[:, 4], PP.compute(x[:, 4:12], phase, 1.0)[2].astype(np.float32))


def events(n_monsoon, n_out, found_out):
    rows = [("monsoon", True)] * n_monsoon + [("cold", i < found_out) for i in range(n_out)]
    return pd.DataFrame([{"period": p, "region": "himalaya", "hit": h, "storm_id": i} for i, (p, h) in enumerate(rows)])


def test_the_rate_ratio_compares_landslides_per_alert_day_with_the_monsoon():
    exposure = {p: {"himalaya": 1000, "western_ghats": 1000} for p in A.PERIODS}
    out = A.ratio_draws(events(40, 30, 20), exposure, "hit")
    assert out["cold"]["ratio"] == pytest.approx(0.5) and out["cold"]["expected"] == 40.0
    assert out["cold"]["ci95"][0] < 0.5 < out["cold"]["ci95"][1]
    assert out["all"]["expected"] == 120.0


def test_the_timing_ratio_is_found_over_what_the_usual_share_gives():
    out = A.timing_ratio(events(0, 30, 20), np.full(30, 0.1), "hit")
    assert (out["found"], out["by_chance"], out["ratio"]) == (20, 3.0, 6.67) and out["ci95"][0] > 1


def passing():
    row = {"ratio": 0.9, "ci95": [0.6, 1.4]}
    rr = {lev: {p: dict(row) for p in (*A.OUT, "all")} for lev in ("Warning", "Emergency")}
    return ({"rate_ratio": rr, "timing": {"Warning": {"ci95": [2.0, 4.0]}}}, {"Warning": {"today": 10, "corrected": 8}},
            [{"watch_changed": 0, "raised": 0, "monsoon_changed": 0}])


def test_all_four_checks_must_hold():
    assert A.decide(*passing())["all"]
    for change, name in ((lambda c, k, p: c["rate_ratio"]["Emergency"]["cold"].update(ratio=0.49), "D1"),
                         (lambda c, k, p: c["rate_ratio"]["Warning"]["all"].update(ci95=[0.4, 1.0]), "D1"),
                         (lambda c, k, p: p[0].update(watch_changed=1), "D2"),
                         (lambda c, k, p: k["Warning"].update(corrected=7), "D3"),
                         (lambda c, k, p: c["timing"]["Warning"].update(ci95=[0.9, 4.0]), "D4")):
        args = passing()
        change(*args)
        got = A.decide(*args)
        assert not got[name] and not got["all"]


def test_a_year_after_2017_is_refused():
    with pytest.raises(ValueError):
        A._year(2018, "jun_dec")


def test_the_weather_correction_recovers_a_known_one_and_never_raises():
    rng = np.random.default_rng(1)
    n = 200_000
    z = rng.normal(size=(n, 5)) * [1, 2, 1, 1, 0.5] + 1
    period, expected = rng.integers(1, 4, n), np.full(n, 0.02)
    true = np.exp(np.array([0, -1.0, -2.0, -1.5])[period] + 0.6 * (z[:, 0] - 1))
    fit = A.fit_weather(z, period, expected, rng.poisson(expected * true).astype(float), np.ones(n))
    assert fit["slope"]["log_risk"] == pytest.approx(0.6, abs=0.1) and abs(fit["slope"]["log_acc_3"]) < 0.1
    assert fit["constant"]["cold"] == pytest.approx(-2.0, abs=0.15)
    c = A.weather_factor(fit, z, period)
    assert c.max() == 1.0 and c.min() > 0
    assert (A.weather_factor(fit, z[:5], np.zeros(5, dtype=int)) == 1.0).all()


def test_the_correction_moves_warning_and_emergency_thresholds_only():
    rows = np.ones((1, 2, 3)) * [1.0, 2.0, 4.0]
    assert A.corrected_rows(rows, np.array([[1.0, 0.5]])).tolist() == [[[1.0, 2.0, 4.0], [1.0, 4.0, 8.0]]]
