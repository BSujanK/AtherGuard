import numpy as np
import pandas as pd
import pytest

from aetherguard.hazard import right_day as rd


def events_frame(cells, dates, source="frozen"):
    return pd.DataFrame({"cell_id": cells, "terrain_cell_id": cells, "date": pd.to_datetime(dates), "region": "himalaya", "source": source,
                         "event": np.arange(len(cells)), "storm": np.arange(len(cells))})


def test_month_days_covers_the_month_and_leaves_out_other_known_slide_days():
    rows = rd.month_days(events_frame([23445477, 23445477, 23445478], ["2012-02-03", "2012-02-10", "2012-02-10"]))
    first = rows[rows["event"] == 0]
    assert len(first) == 28 and pd.Timestamp("2012-02-10") not in set(first["date"])
    assert first.loc[first["label"] == 1, "date"].tolist() == [pd.Timestamp("2012-02-03")]
    assert (rows[rows["event"] == 2]["date"].dt.day.to_numpy() == np.arange(1, 30)).all()
    assert rows.groupby("event")["label"].sum().tolist() == [1, 1, 1]


def test_collect_events_keeps_one_row_per_cell_day_and_drops_unscored_cells():
    frozen = events_frame([23445477], ["2010-07-01"])
    added = events_frame([23445477, 23445478, 1], ["2010-07-01", "2010-07-02", "2010-07-02"], "gfld")
    events = rd.collect_events(frozen, added, pd.DataFrame({"cell_id": [23445477, 23445478]}))
    assert events[["cell_id", "source"]].to_numpy().tolist() == [[23445477, "frozen"], [23445478, "gfld"]]


def test_collect_events_refuses_a_held_out_year():
    late = events_frame([23445478], ["2018-07-02"], "gfld")
    with pytest.raises(ValueError, match="development period"):
        rd.collect_events(events_frame([23445477], ["2010-07-01"]), late, pd.DataFrame({"cell_id": [23445478]}))


def test_conditional_gradient_matches_finite_differences():
    rng = np.random.default_rng(3)
    score, label, starts = rng.normal(size=9), np.array([0, 1, 0, 0, 0, 0, 0, 0, 1]), np.array([0, 4])
    gradient, _ = rd._conditional_objective(starts, label)(score, None)
    for i in range(9):
        up, down = score.copy(), score.copy()
        up[i] += 1e-6
        down[i] -= 1e-6
        slope = (rd.conditional_loss(up, label, starts) - rd.conditional_loss(down, label, starts)) * len(starts) / 2e-6
        assert gradient[i] == pytest.approx(slope, abs=1e-6)


def test_strata_must_be_contiguous():
    with pytest.raises(ValueError, match="contiguous"):
        rd.stratum_starts(np.array([1, 1, 2, 1]))


def simulated(n=1500, days=30, seed=4):
    rng = np.random.default_rng(seed)
    x = rng.normal(size=(n * days, 2))
    p = rd.softmax_by(1.2 * x[:, 0], np.arange(0, n * days, days)).reshape(n, days)
    label = np.zeros((n, days), dtype=int)
    label[np.arange(n), [rng.choice(days, p=row) for row in p]] = 1
    return x, label.ravel(), np.arange(0, n * days, days)


def test_clogit_recovers_the_true_slope_and_shrinks_with_the_ridge():
    x, label, starts = simulated()
    beta = rd.fit_clogit(x, label, starts, 0.1)
    assert beta == pytest.approx([1.2, 0.0], abs=0.1)
    assert abs(rd.fit_clogit(x, label, starts, 1e5)[0]) < 0.1


def test_conditional_boosting_ignores_what_is_constant_in_a_stratum():
    x, label, _ = simulated(n=300)
    frame = pd.DataFrame({"rain": x[:, 0], "place": np.repeat(np.random.default_rng(0).normal(size=300), 30), "label": label,
                          "event": np.repeat(np.arange(300), 30)})
    settings = {"fixed": {"deterministic": True, "force_row_wise": True, "verbosity": -1}, "early_stopping_rounds": 10}
    hp = {"num_leaves": 7, "min_data_in_leaf": 40, "learning_rate": 0.1}
    booster = rd.boost(frame, None, ["place"], [0], hp, 1, settings, True, 20)
    loss = rd.conditional_loss(booster.predict(frame[["place"]]), label, rd.stratum_starts(frame["event"].to_numpy()))
    assert loss == pytest.approx(np.log(30))
    booster = rd.boost(frame, None, ["rain", "place"], [1, 0], hp, 1, settings, True, 20)
    assert rd.conditional_loss(booster.predict(frame[["rain", "place"]]), label, np.arange(0, 9000, 30)) < np.log(30) - 0.3
