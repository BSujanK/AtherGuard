"""What stands behind a warning: the record of 2007-2017 and its place beside today's levels (spec 2026-12-27-aetherguard-alert-evidence)."""
from __future__ import annotations

import json
from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from aetherguard.alerts import frequency_levels as FL
from aetherguard.live import alert_evidence as AE
from aetherguard.live import cap, health
from aetherguard.live import district_warnings as DW
from aetherguard.live import run as live_run
from aetherguard.serve import population
from aetherguard.verify import accountability
from aetherguard.verify import alert_evidence as VE
from aetherguard.verify import district_cap as DC
from tests import live_run_helpers as H
from tests.test_live_accountability import CELLS, DAY, NOON, cell_table, live, no_forecast, run, write_district_files

IDS = ["WG1", "WG2", "HI1"]


def reference(limit=0.9, highest=1.0):
    """August has 40 landslide days in the Himalaya and 2 in the Western Ghats."""
    volume = {r: np.tile([[0.1, limit, highest], [0.05, limit, highest]], (365, 1, 1)).tolist() for r in ("himalaya", "western_ghats")}
    row = {"season": "monsoon", "same_season": {"of": 80, "hits": 70, "expected": 50.0, "ratio": 1.4, "ci": [0.9, 1.6]}}
    months = {r: [[[1000, 0], [100, 0], [50, 0]]] * 7 + [[[1000, 0], [100, 1], [50, k]]] + [[[1000, 0], [100, 0], [50, 0]]] * 4
              for r, k in (("himalaya", 39), ("western_ghats", 1))}
    return {"years": [2007, 2017], "volume": volume, "by_month": months, "track_record": [{"region": r, **row} for r in volume],
            "districts": {i: {"region": "himalaya" if i == "HI1" else "western_ghats", "usual": [[0.4, 0.2]] * 24} for i in IDS},
            "checks": [{"check": "A1", "passed": True}, {"check": "A3", "passed": False}]}


@pytest.fixture
def cfg(tmp_path):
    cfg = H.make_cfg(tmp_path)
    write_district_files(tmp_path, cfg)
    (tmp_path / "reference.json").write_text(json.dumps(reference()), encoding="utf-8")
    pd.DataFrame({"cell_id": CELLS["cell_id"], "people": [1000, 200, 30, 4]}).to_csv(tmp_path / "people.csv", index=False)
    cfg["alert_evidence"] = {"reference": str(tmp_path / "reference.json"), "people": str(tmp_path / "people.csv")}
    return cfg


# ------------------------------------------------------------------------------------------------------- the record

def history(level, slide, years=(2008, 2009), region=("himalaya",)):
    """Districts of ten cells, the first days of August of each year; `level` and `slide` are districts x days."""
    n_days = np.shape(level)[1] // len(years)
    days = [date(y, 8, 1) + timedelta(days=k) for y in years for k in range(n_days)]
    level = np.asarray(level)
    count = np.stack([np.where(level >= k, 10, 0) for k in (1, 2, 3)], axis=-1)
    return VE.History(count, np.full(level.shape, 10), np.full((*level.shape, 3), 0.5), np.asarray(slide, dtype=bool), days, np.array(region))


def test_the_record_counts_district_days_and_landslide_days_by_level():
    h = history([[0, 2, 3, 3], [1, 0, 2, 3]], [[1, 0, 1, 1], [0, 0, 0, 0]], region=("himalaya", "himalaya"))
    tables = h.by_year("himalaya", "monsoon")
    assert tables[2008].tolist() == [[3, 1], [1, 0], [0, 0]] and tables[2009].tolist() == [[0, 0], [1, 0], [3, 2]]
    row = VE.track_record(h)[[r["region"] + r["season"] for r in VE.track_record(h)].index("himalayamonsoon")]
    assert not row["enough"] and row["landslide_days"] == 3 and "same_place" not in row


def test_the_same_place_ratio_is_one_where_a_district_is_always_warned():
    always = VE.same_place(history([[2] * 8], [[1, 0, 0, 1, 1, 0, 0, 1]]), "himalaya", "monsoon")
    assert always["ratio"] == 1.0 and always["hits"] == always["of"] == 4
    on_the_day = VE.same_place(history([[2, 0, 0, 0, 2, 0, 0, 0]], [[1, 0, 0, 0, 1, 0, 0, 0]]), "himalaya", "monsoon")
    assert on_the_day["expected"] == 0.5 and on_the_day["ratio"] == 4.0


def test_days_of_another_season_count_only_in_the_declared_ratio():
    days = [date(y, 5, 31) for y in (2008, 2009)] + [date(y, 6, 1) for y in (2008, 2009)]
    count = np.zeros((1, 4, 3), dtype=int)
    count[0, 2:] = 10
    h = VE.History(count, np.full((1, 4), 10), np.full((1, 4, 3), 0.5), np.array([[False, False, True, False]]), days, np.array(["himalaya"]))
    june = AE.calendar_day(date(2001, 6, 1))
    assert h.usual(0, june) == [0.5, 0.5] and h.usual(0, june, int(h.season[2])) == [1.0, 1.0]
    assert VE.same_place(h, "himalaya", "monsoon")["expected"] == 0.5 and VE.same_place(h, "himalaya", "monsoon", within=True)["expected"] == 1.0
    assert VE.by_month(h)["himalaya"][4:6] == [[[2, 0], [0, 0], [0, 0]], [[0, 0], [0, 0], [2, 1]]]


def test_each_year_is_levelled_by_shares_fitted_without_it(tmp_path, monkeypatch):
    monkeypatch.setattr(DC, "results_dir", lambda: tmp_path)
    (tmp_path / "districts.json").write_text(json.dumps({"districts": {"region": ["himalaya", "himalaya"]}}), encoding="utf-8")
    for year, high in ((2007, 9), (2008, 1)):
        days = [date(year, 8, 1) + timedelta(days=k) for k in range(20)]
        count = np.zeros((2, 20, 3), dtype=np.int16)
        count[0, :15] = high
        np.savez(tmp_path / f"counts_jun_dec_{year}.npz", count=count, n=np.full((2, 20), 10, dtype=np.int16), season=np.full(20, FL.SEASON_NAMES.index("monsoon")),
                 days=np.array([d.isoformat() for d in days]), event_district=np.array([0, -1]), event_day=np.array([3, 4]),
                 event_cell=np.array([CELLS["cell_id"].iloc[0]] * 2), event_date=np.array([days[3].isoformat(), days[4].isoformat()]))
    h = VE.History.load(years=(2007, 2008))
    assert h.slide.sum() == 2 and h.slide[0, 3] and h.slide[0, 23]              # an event outside every district is left out
    # Emergency may take 10% of district-days: 0.9 clears what the quiet year allows, and would not if its own year had a say
    assert (h.band[0, :15] == 2).all() and (h.band[0, 20:35] == 0).all()


def test_a_year_is_judged_by_the_rates_of_the_other_years():
    found = VE.unseen_years(history([[2] * 8], [[1, 1, 0, 0, 1, 0, 0, 0]]))
    assert [(y["expected"], y["recorded"], y["within"]) for y in found] == [(1.0, 2, True), (2.0, 1, True)]
    assert not VE.unseen_years(history([[2] * 8], [[1, 1, 1, 0, 1, 0, 0, 0]]))[1]["within"]


def test_a_day_above_the_other_years_is_marked():
    quiet, loud = [0] * 5, [0, 0, 0, 0, 3]
    marked = VE.marked_share(history([quiet + loud, quiet + quiet], np.zeros((2, 10)), region=("himalaya", "western_ghats")))
    assert [m["share"] for m in marked] == [0.0, 0.1]


def test_the_calendar_window_goes_over_new_year_and_takes_29_february():
    assert VE.in_window(np.array([364, 0, 14, 15, 350]), 0).tolist() == [True, True, True, True, True]
    assert not VE.in_window(np.array([16, 349]), 0).any()
    assert AE.calendar_day(date(2012, 2, 29)) == AE.calendar_day(date(2011, 2, 28)) and AE.calendar_day(date(2012, 12, 31)) == 364
    assert [AE.half_month(d) for d in (date(2026, 1, 15), date(2026, 1, 16), date(2026, 12, 31))] == [0, 1, 23]


def test_the_check_fails_when_the_rate_does_not_rise():
    levels = {b: {"rate": r} for b, r in zip(AE.BANDS, (0.1, 0.3, 0.2))}
    row = {"region": "himalaya", "season": "monsoon", "enough": True, "levels": levels, "same_place": {"ci": [1.1, 1.4]}}
    good = [{"within": True}] * 8 + [{"within": False}] * 3
    result = {c["check"]: c["passed"] for c in VE.checks([row], good, [{"share": 0.05}])}
    assert result == {"A1": False, "A2": True, "A3": True, "A4": True}
    assert not VE.checks([row], good[1:], [{"share": 0.06}])[2]["passed"] and not VE.checks([row], good, [{"share": 0.06}])[3]["passed"]


def test_the_committed_record_holds_every_district_and_names_its_failed_check():
    cfg = live_run.load_run_config()
    record, people = AE.load(cfg)
    assert len(record["districts"]) == 555 and [c["check"] for c in record["checks"] if not c["passed"]] == ["A3"]
    assert all(len(v) == 365 for v in record["volume"].values()) and people.index.is_unique and (people >= 0).all()


# ----------------------------------------------------------------------------------------------------- beside a day

def built(tmp_path, cfg, levels, risk=None, people=None, **limits):
    folder = live(cfg) / DAY.isoformat()
    folder.mkdir(parents=True, exist_ok=True)
    cell_table(levels, risk).to_parquet(folder / "alerts.parquet", index=False)
    missing = {"published": False, "reason": "no forecast"}
    rule = DW.DistrictRule.load(cfg)
    warnings = DW.build(DAY, {"leads": {"0": {"published": True, "n_scored": 4}, "1": missing, "2": missing, "3": missing}}, live(cfg), rule, NOON)
    return warnings, AE.build(warnings, live(cfg), rule, reference(**limits), AE.load(cfg)[1] if people is None else people)


def test_a_district_says_how_usual_its_level_is_and_who_lives_in_its_raised_cells(tmp_path, cfg):
    warnings, found = built(tmp_path, cfg, [3, 0, 2, 0])
    assert found["days"] == [{"date": DAY.isoformat(), "districts": {"WG1": {"usual": 0.2, "people": 1000}, "HI1": {"usual": 0.4, "people": 30}}}]
    row = next(d for d in AE.beside(warnings, found)["days"][0]["districts"] if d["district_id"] == "WG1")
    assert row["people"] == 1000 and "people" not in warnings["days"][0]["districts"][0]


def test_a_raised_cell_without_a_figure_does_not_count_as_empty(tmp_path, cfg):
    known = pd.Series([200, 34], index=CELLS["cell_id"].to_numpy()[[1, 3]])
    assert built(tmp_path, cfg, [3, 0, 2, 2], people=known)[1]["days"][0]["districts"] == {
        "WG1": {"usual": 0.2, "people": None}, "HI1": {"usual": 0.4, "people": None}}
    assert [AE.residents(v) for v in (1067279.0, 34.0, 0.0)] == [1_100_000, 34, 0]


@pytest.mark.parametrize(("limits", "unusual", "unseen"), [
    ({"limit": 0.5}, False, False), ({"limit": 0.4}, True, False), ({"limit": 0.4, "highest": 0.5}, True, False), ({"limit": 0.4, "highest": 0.45}, True, True)])
def test_a_large_day_is_marked_in_its_region_only(tmp_path, cfg, limits, unusual, unseen):
    found = {v["region"]: v for v in built(tmp_path, cfg, [3, 0, 0, 0], **limits)[1]["volume"]}
    assert (found["western_ghats"]["unusual"], found["western_ghats"]["unseen"]) == (unusual, unseen)
    assert not found["himalaya"]["unusual"]
    text = AE.volume_line(found["western_ghats"])
    assert ("Unusually large" in text, "not tested on a day like this" in text) == (unusual and not unseen, unseen)


def test_a_held_level_without_a_score_does_not_make_a_day_large(tmp_path, cfg):
    _, held = built(tmp_path, cfg, [3, 0, 0, 0], [np.nan, 0.1, 0.1, 0.1], limit=0.4)
    assert not any(v["unusual"] for v in held["volume"])


def test_the_record_is_that_of_the_month_and_says_when_it_is_too_thin(tmp_path, cfg):
    rows = {r["region"]: r for r in built(tmp_path, cfg, [3, 0, 2, 0])[1]["track_record"]}
    assert (rows["himalaya"]["month"], rows["himalaya"]["enough"], rows["western_ghats"]["enough"]) == (8, True, False)
    assert "Emergency 39 of 50" in AE.record_line(rows["himalaya"]) and "not shown that a warning picks the day" in AE.record_line(rows["himalaya"])
    thin = AE.record_line(rows["western_ghats"])
    assert "August 2007-2017" in thin and "Too few landslides in this month" in thin and "ratio" not in thin
    september = AE.month_record("himalaya", 9, reference())
    assert not september["enough"] and september["levels"]["Emergency"]["landslide_days"] == 0


def test_a_day_without_scores_says_that_its_size_was_not_checked(cfg):
    evidence = {"status": "ok", "date": DAY.isoformat(), "volume": [], "track_record": [], "failed_checks": [], "attribution": "x"}
    assert f"{DAY.isoformat()}: no cell has a score, so the size of the day could not be checked." in "\n".join(AE.lines(evidence))


def test_the_run_publishes_the_evidence_and_the_bulletin_prints_it(cfg):
    summary = run(cfg)
    stored = json.loads((live(cfg) / DAY.isoformat() / AE.FILE).read_text(encoding="utf-8"))
    assert summary["alert_evidence"] == {"status": "ok", "file": AE.FILE, **stored} and stored["track_record"]
    text = (live_run.project_path(cfg["report_dir"]) / f"{DAY.isoformat()}.md").read_text(encoding="utf-8")
    assert "## What stands behind these warnings" in text and "check A3 failed" in text and "not people in danger. Residents: WorldPop" in text
    assert "residents of raised cells |" in text and AE.record_line(stored["track_record"][0]) in text


def test_failing_evidence_stops_nothing_and_is_reported(cfg, tmp_path):
    whole = run(cfg)
    for name in ("alerts.parquet", "district_warnings.json"):
        (tmp_path / name).write_bytes((live(cfg) / DAY.isoformat() / name).read_bytes())
    (tmp_path / "reference.json").write_text("torn", encoding="utf-8")
    summary = run(cfg, force=True)
    assert summary["alert_evidence"]["status"] == "failed" and summary["issue"]["status"] == summary["cap"]["status"] == "ok"
    assert summary["leads"]["0"]["levels"] == whole["leads"]["0"]["levels"]
    assert (live(cfg) / DAY.isoformat() / "alerts.parquet").read_bytes() == (tmp_path / "alerts.parquet").read_bytes()
    assert not (live(cfg) / DAY.isoformat() / AE.FILE).exists()                 # the shares of the first run belong to its levels
    assert any("evidence" in f for f in health.check(live(cfg), DAY, NOON)["failures"])
    assert "Not available" in (live_run.project_path(cfg["report_dir"]) / f"{DAY.isoformat()}.md").read_text(encoding="utf-8")


def test_a_carried_day_takes_its_cells_from_the_run_that_said_it(cfg):
    before = DAY - timedelta(days=1)
    run(cfg, H.healthy_sources(before), day=before, now=NOON - timedelta(days=1))
    first = json.loads((live(cfg) / before.isoformat() / AE.FILE).read_text(encoding="utf-8"))
    later = run(cfg, no_forecast())["alert_evidence"]
    tomorrow = (DAY + timedelta(days=1)).isoformat()
    assert {d["date"]: d for d in later["days"]}[tomorrow] == {d["date"]: d for d in first["days"]}[tomorrow]


def test_a_draft_says_how_usual_the_level_is():
    district = {"district_id": "WG1", "district": "Wayanad", "state": "Kerala", "country": "India", "level": 2, "cells": 9, "scored": 9,
                "watch": 1, "warning": 2, "emergency": 3, "usual": 0.37, "people": 51000}
    item = {"type": cap.ALERT, "district_id": "WG1", "date": DAY.isoformat(), "lead": 0, "level": 2, "district": district, "previous": None}
    text = cap.message(item, NOON, "aetherguard-research", "Draft", "local", 1, "ODbL 1.0")["xml"].decode()
    assert "at Warning or above on 37% of the days at this time of year (levels of the day itself, not forecasts)" in text
    assert "About 51,000 people" in text and "how many of them are in danger is not known" in text and "WorldPop" in text


def test_a_small_share_is_not_printed_as_never():
    assert [AE.share_text(v) for v in (None, 0.0, 0.002, 0.01, 0.38)] == ["not known", "none", "under 1%", "1%", "38%"]


# ------------------------------------------------------------------------------------------- people and service figures

def test_a_pixel_counts_for_the_cell_of_its_centre():
    cells = np.sort(CELLS["cell_id"].to_numpy())
    lat, lon = population.cell_center(cells[:1])
    people, pixels = population.cell_sums(np.array([[5.0, 7.0, -99999.0]]), lat, np.array([lon[0] - 0.01, lon[0] + 0.01, lon[0] + 0.02]), cells)
    assert people.tolist() == [12.0, 0, 0, 0] and pixels.tolist() == [2, 0, 0, 0]


@pytest.mark.parametrize(("complete", "expected"), [
    ([1, 1, 0, 0, 1, 0], {"available": 0.5, "count": 2, "mean_days": 1.5, "longest_days": 2, "days_between": 1.5}),
    ([1, 1], {"available": 1.0, "count": 0, "mean_days": 0.0, "longest_days": 0, "days_between": None})])
def test_outages_are_runs_of_incomplete_days(complete, expected):
    found = accountability.outages([bool(c) for c in complete])
    assert found == expected and f"{expected['count']} outage" in accountability.outage_line(found)
