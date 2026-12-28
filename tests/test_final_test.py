import json

import numpy as np
import pandas as pd
import pytest

from aetherguard.hazard import final_test as ft
from aetherguard.verify import case_crossover as cc

CELL, OTHER = 23445477, 23445478


def slides_frame(cells, dates, region="himalaya"):
    n = len(cells)
    return pd.DataFrame({"cell_id": cells, "date": pd.to_datetime(dates), "source": "x", "region": region, "event": np.arange(n), "storm": np.arange(n)})


def with_alerts(slides, level_of_day):
    """Scored slides whose place has the published level `level_of_day(date)` on every June-December day."""
    days = {(c, d.year): np.array([level_of_day(x) for x in pd.date_range(f"{d.year}-06-01", f"{d.year}-12-31")], dtype=np.uint8)
            for c, d in zip(slides["cell_id"], slides["date"])}
    return {"slides": slides, "alert_days": days}


def test_slide_table_keeps_scored_cells_and_june_to_december_once():
    regions = pd.Series({CELL: "himalaya", OTHER: "western_ghats"})
    table = ft.slide_table([CELL, CELL, OTHER, 1, CELL], ["2019-07-01", "2019-07-01", "2020-06-01", "2020-07-01", "2020-05-31"], "x", regions)
    assert table[["cell_id", "region"]].to_numpy().tolist() == [[CELL, "himalaya"], [OTHER, "western_ghats"]]
    assert table["event"].tolist() == [0, 1]


def test_every_panel_of_the_look_is_a_held_out_season_and_no_other_year_is():
    assert all("v4_seasons" in str(ft.panel_path(y)) for y in ft.HELD_YEARS)
    assert "oof_v4_full" in str(ft.panel_path(2017))


@pytest.mark.parametrize("low, high, bounds, expected", [
    (0.51, 0.9, (0.5,), "supported"), (0.49, 0.9, (0.5,), "not supported"), (0.2, 0.4, (0.5,), "contradicted"),
    (-0.04, 0.04, (-0.05, 0.05), "supported"), (-0.04, 0.06, (-0.05, 0.05), "not supported"), (0.06, 0.1, (-0.05, 0.05), "contradicted")])
def test_verdict(low, high, bounds, expected):
    assert ft.verdict(low, high, *bounds) == expected


def test_the_running_score_rises_only_when_alerts_fall_on_the_storm_days():
    slides = slides_frame([CELL] * 8, [f"{y}-07-15" for y in ft.HELD_YEARS])
    laws = {"himalaya": np.arange(160, 270)}
    on_the_day = ft.evidence(ft.storm_bets(with_alerts(slides, lambda d: 3 if d.day == 15 else 0), 3, laws))
    always = ft.evidence(ft.storm_bets(with_alerts(slides, lambda d: 3), 3, laws))
    never = ft.evidence(ft.storm_bets(with_alerts(slides, lambda d: 0), 3, laws))
    assert on_the_day.iloc[-1] > cc.EVIDENCE_LIMIT and len(on_the_day) == 8
    assert np.allclose(always, 1.0) and np.allclose(never, 1.0)


def test_a_storm_bets_on_the_places_of_its_first_day_only():
    slides = slides_frame([CELL, OTHER], ["2019-07-15", "2019-07-17"]).assign(storm=0)
    o = with_alerts(slides, lambda d: 3 if d.day == 15 else 0)
    o["alert_days"][OTHER, 2019][:] = 0
    alone = with_alerts(slides.iloc[:1], lambda d: 3 if d.day == 15 else 0)
    laws = {"himalaya": np.arange(160, 270)}
    assert ft.storm_bets(o, 3, laws)["value"].tolist() == ft.storm_bets(alone, 3, laws)["value"].tolist()


def test_share_of_the_gain():
    o = {"p": {"calendar_map": np.array([0.9, 0.7]), "v4": np.array([0.9, 0.9])}}
    share = ft.gain_share(o, np.array([[2, 0], [0, 2]]), "calendar_map", 1.0)
    assert [share[k] for k in ("mean", "low", "high")] == pytest.approx([0.75, 0.5, 1.0])


def test_without_skill_neither_equality_with_rain_nor_the_share_of_the_map_counts():
    level = np.full(40, 0.5)
    o = {"slides": pd.DataFrame(index=range(40)), "t": {"v4": level, "rain1": level}, "p": {"v4": level - 0.1, "calendar_map": level - 0.1},
         "hits": {"Warning or above": np.full((2, 40), 0.3)}}
    bets = pd.DataFrame({"year": 2019, "month": [7, 8], "value": 1.0})
    found = ft.claims(o, cc.cluster_draws(np.arange(40), 200, 1), bets)
    assert found["F2"]["mean"] == pytest.approx(1.0) and {c["verdict"] for c in found.values()} == {"not supported"}


def test_the_look_is_taken_once(tmp_path, monkeypatch):
    monkeypatch.setattr(ft, "folder", lambda: tmp_path)
    monkeypatch.setattr(ft, "REPORT", tmp_path / "report.json")
    monkeypatch.setattr(ft, "committed", lambda: "0" * 40)
    monkeypatch.setattr(ft, "frozen_files", lambda: {"a": "1"})
    (tmp_path / "preflight.json").write_text(json.dumps({"commit": "0" * 40, "files": {"a": "2"}}), encoding="utf-8")
    with pytest.raises(RuntimeError, match="changed since the preflight"):
        ft.look()
    (tmp_path / "preflight.json").write_text(json.dumps({"commit": "0" * 40, "files": {"a": "1"}}), encoding="utf-8")
    (tmp_path / "look_started.json").write_text("{}", encoding="utf-8")
    with pytest.raises(FileExistsError):
        ft.look()
