"""The daily panel, the two-statement alerts, the known-hazard simulation and the running score of the right-day study."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from aetherguard.hazard import right_day_alerts as ra
from aetherguard.hazard import right_day_panel as rp


def test_sampled_places_stand_for_every_scored_cell_and_event_places_for_none():
    cells = pd.DataFrame({"cell_id": np.arange(400), "region": ["himalaya"] * 300 + ["western_ghats"] * 100})
    events = pd.DataFrame({"cell_id": [5, 5, 399], "terrain_cell_id": [5, 5, 398], "region": ["himalaya", "himalaya", "western_ghats"]})
    places = rp.panel_places(events, cells, n=40)
    sampled = places[places["weight"] > 0]
    assert sampled.groupby("region").size().to_dict() == {"himalaya": 30, "western_ghats": 10}
    assert sampled["weight"].sum() == pytest.approx(400)
    assert places.loc[places["weight"] == 0, ["cell_id", "terrain_cell_id"]].to_numpy().tolist() == [[5, 5], [399, 398]]


def test_the_cut_covers_the_wanted_share_of_the_weight():
    score, weight = np.array([1.0, 4.0, 3.0, 2.0]), np.array([1.0, 1.0, 1.0, 5.0])
    cut = ra.cut_for(score, weight, 0.25)
    assert cut == 3.0 and weight[score >= cut].sum() / weight.sum() == 0.25


def test_shares_within_the_month_and_over_all_days_count_ties_half():
    score = np.array([[1.0, 2.0, 2.0], [5.0, 4.0, 3.0]])
    assert ra.place_month_shares(score).tolist() == [[0.0, 0.75, 0.75], [1.0, 0.5, 0.0]]
    assert ra.pooled_shares(score)[0].tolist() == pytest.approx([1 / 12, 1 / 3, 1 / 3])


def simulated_blocks(seed=0):
    rng = np.random.default_rng(seed)
    shape = (60, 3, 4, 30)
    place = ra.standard(rng.normal(size=60))
    return {"rain1": ra.standard(rng.normal(size=shape)), "rain30": ra.standard(rng.normal(size=shape)), "place": place,
            "road_rank": rng.permutation(60) / 60}


def test_known_hazard_puts_the_true_hazard_first_and_leaves_the_place_at_chance():
    result = ra.known_hazard(simulated_blocks())
    table = pd.DataFrame(result["rows"]).set_index(["scorer", "odds"])
    assert result["p_auc_order"][1][0] == "true hazard"
    assert table.loc["place alone", "t_auc"].tolist() == pytest.approx([0.5] * len(ra.ODDS))
    assert table.loc[("true hazard", 1), "t_auc"] > table.loc[("rain and place", 1), "t_auc"] > 0.6
    assert table.loc[("roads and wet month", 50), "p_auc"] > table.loc[("roads and wet month", 1), "p_auc"] + 0.05


class SmallPanel:
    """Two places over January and February 2007; one storm on 10-11 January, one that runs from 31 January into February."""
    days = pd.date_range("2007-01-01", "2007-02-28")
    month_index = np.asarray(days.month - 1)
    month_starts, month_length = np.array([0, 31]), np.array([31, 28])
    events = pd.DataFrame({"region": "himalaya", "storm": [0, 0, 1, 1]})
    event_place, event_day = np.array([0, 1, 0, 1]), np.array([9, 10, 30, 31])


def test_storm_curve_starts_at_what_happened_and_averages_to_the_alert_rate():
    alert = np.zeros((2, 59), dtype=bool)
    alert[0, [9, 30]], alert[1, [10, 20]] = True, True
    curves = ra.storm_curves(SmallPanel, alert)["himalaya"]
    assert list(curves) == [0] and len(curves[0]) == 2
    assert curves[0][0][0] == 1.0 and curves[0][0].mean() == pytest.approx(2 / 31)
    assert curves[0][1][0] == 1.0 and curves[0][1].mean() == pytest.approx(2 / 31)


def test_running_score_grows_on_good_days_and_not_on_an_alert_that_never_ends():
    alert = np.zeros((2, 59), dtype=bool)
    assert ra.running_score(SmallPanel, ~alert)["regions"]["himalaya"]["final"] == 1.0
    alert[0, [9, 30]], alert[1, 10] = True, True
    good = ra.running_score(SmallPanel, alert)["regions"]["himalaya"]
    assert good["final"] > 5 and good["months"] == 1 and good["storms"] == 2


def test_the_season_view_keeps_april_to_october_and_the_slides_of_those_days():
    p = object.__new__(ra.Panel)
    p.days = pd.date_range("2007-01-01", "2008-12-31")
    p.pooled = np.tile(np.arange(len(p.days), dtype=float), (2, 1))
    dates = pd.to_datetime(["2007-02-10", "2007-04-01", "2008-10-31"])
    p.events = pd.DataFrame({"date": dates})
    p.event_place, p.event_day = np.array([0, 1, 0]), (dates - p.days[0]).days.to_numpy()
    season = p.season()
    assert len(season.days) == 2 * 214 and season.month_length.tolist() == [30, 31, 30, 31, 31, 30, 31] * 2
    assert season.days[season.event_day].tolist() == dates[1:].tolist() and season.event_place.tolist() == [1, 0]
    assert season.month_index[season.event_day].tolist() == [0, 13]
    assert season.pooled[0, season.event_day].tolist() == p.event_day[1:].tolist()


def april_panel():
    """One place over April of 2007-2017, a storm on 20 April of every year but 2007, which has it on the 5th."""
    p = object.__new__(ra.Panel)
    p.days = pd.DatetimeIndex(np.concatenate([pd.date_range(f"{y}-04-01", f"{y}-04-30") for y in rp.YEARS]))
    p.month_index = np.repeat(np.arange(11), 30)
    p.month_starts, p.month_length = np.arange(11) * 30, np.full(11, 30)
    p.event_day = np.arange(11) * 30 + np.r_[4, np.full(10, 19)]
    p.event_place = np.zeros(11, dtype=int)
    p.events = pd.DataFrame({"region": "himalaya", "storm": np.arange(11)})
    p.pooled = np.zeros((1, 330))
    return p


def test_the_calendar_law_leans_to_the_dates_of_the_other_years_only():
    law = ra.DatedStorms(april_panel()).law["himalaya"]
    assert all(np.isclose(w.sum(), 1) for w in law.values())
    assert law[0].argmax() == 19 and law[1][19] > law[1][4] > law[0][4]
    days = np.arange(91, 121)
    others = np.r_[np.full(7, 110), np.full(3, 111)]               # 20 April of 2008-2017, three of them leap years
    assert law[0] == pytest.approx(ra.cc.calendar_law(days, others))


def eleven_dates():
    """A storm on another date in every year, and an alert on just that date."""
    p = april_panel()
    p.event_day = np.arange(11) * 30 + np.arange(11) * 2 + 5
    alert = np.zeros((1, 330), dtype=bool)
    alert[0, p.event_day] = True
    return p, alert


@pytest.mark.parametrize("form", [ra.UNIFORM, ra.CALENDAR, ra.DAILY])
def test_a_year_swap_never_uses_the_own_year(form):
    p, alert = eleven_dates()
    result = ra.DatedStorms(p).score(alert, form)["himalaya"]
    assert result["final"] > 1e6 and result["year_swap_crossings"] == result["year_swap_crossings_many"] == 0


def test_a_score_that_passed_the_limit_and_fell_back_still_crossed(monkeypatch):
    storms = ra.DatedStorms(april_panel())
    values = [30.0] + [0.1] * 10
    monkeypatch.setattr(storms, "e_values", lambda *a, **k: values)
    result = storms.score(None)["himalaya"]
    assert result["final"] < 1 and result["year_swap_crossings"] == 1 and result["months_to_limit"] == 1


@pytest.mark.parametrize("form", [ra.CALENDAR, ra.DAILY])
def test_a_storm_is_the_places_of_its_first_day(form):
    p = april_panel()
    alert = np.zeros((2, 330), dtype=bool)
    alert[0, p.event_day] = True
    alert[1, (p.days.day >= 10) & (p.days.day <= 14)] = True
    alone = ra.DatedStorms(p).e_values(alert, "himalaya", form)
    p.event_day, p.event_place = np.r_[p.event_day, p.event_day + 1], np.r_[p.event_place, np.ones(11, dtype=int)]
    p.events = pd.concat([p.events, p.events], ignore_index=True)
    assert ra.DatedStorms(p).e_values(alert, "himalaya", form) == alone


def test_an_alert_that_repeats_the_calendar_gains_under_the_uniform_law_and_less_under_the_calendar_law():
    p = april_panel()
    storms, every_year = ra.DatedStorms(p), np.zeros((1, 330), dtype=bool)
    every_year[0, (p.days.day >= 15) & (p.days.day <= 25)] = True
    assert storms.score(every_year)["himalaya"]["final"] < storms.score(every_year, ra.UNIFORM)["himalaya"]["final"]
    good = np.zeros((1, 330), dtype=bool)
    good[0, p.event_day] = True
    assert storms.score(good)["himalaya"]["months_to_limit"] is not None


def test_the_calendar_rate_of_a_place_leaves_out_its_own_year():
    p = april_panel()
    alert = np.zeros((1, 330), dtype=bool)
    alert[0, 15] = True
    rate = ra.calendar_rate(p, alert)
    assert rate[0, :30].max() == pytest.approx(0, abs=1e-6)
    assert rate[0, 30 + 15] == pytest.approx(1 / 15 / 10)


def test_the_rate_of_a_day_in_may_reaches_back_into_april():
    p = object.__new__(ra.Panel)
    p.days = pd.DatetimeIndex(np.concatenate([pd.date_range(f"{y}-04-01", f"{y}-05-31") for y in rp.YEARS]))
    p.month_index = np.repeat(np.arange(22), np.tile([30, 31], 11))
    p.month_starts, p.month_length = np.flatnonzero(np.r_[True, np.diff(p.month_index) > 0]), np.tile([30, 31], 11)
    p.event_day, p.event_place = np.arange(11) * 61 + 34, np.zeros(11, dtype=int)                 # 5 May of every year
    p.events = pd.DataFrame({"region": "himalaya", "storm": np.arange(11)})
    alert = np.zeros((1, 671), dtype=bool)
    alert[0, p.event_day] = alert[0, p.event_day - 14] = True                                     # and 21 April
    storms = ra.DatedStorms(p)
    law = storms.law["himalaya"][1]
    chance = law[4] / law[4:].sum()
    odds = 0.5 + 0.5 / (2 / 31)
    assert storms.e_values(alert, "himalaya", ra.DAILY)[0] == pytest.approx(odds / (1 - chance + chance * odds) / np.prod(1 - 0.5 * law[:4] / np.cumsum(law[::-1])[::-1][:4]))


@pytest.mark.parametrize(("crossings", "months", "c7", "c8"), [(0.05, 3, True, True), (0.051, 3, False, True), (0.0, None, True, False)])
def test_the_claims_of_the_third_form_hold_in_every_case_or_not_at_all(crossings, months, c7, c8):
    good = {"year_swap_crossings": 0.9, "year_swap_crossings_many": 0.01, "months_to_limit": 1}
    claims = ra.third_form_claims([{"third_form": {"a": good, "b": {**good, "year_swap_crossings_many": crossings, "months_to_limit": months}}}, {"third_form": {"a": good}}])
    assert (claims["C7"]["supported"], claims["C8"]["supported"]) == (c7, c8)
