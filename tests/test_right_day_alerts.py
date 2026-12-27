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
