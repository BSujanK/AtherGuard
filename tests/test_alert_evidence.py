"""What stands behind a warning: the record of 2007-2017 and its place beside today's levels (spec 2026-12-27-aetherguard-alert-evidence)."""
from __future__ import annotations

import json
from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from aetherguard.live import alert_evidence as AE
from aetherguard.live import cap, health
from aetherguard.live import district_warnings as DW
from aetherguard.live import run as live_run
from aetherguard.serve import population
from aetherguard.verify import accountability
from aetherguard.verify import alert_evidence as VE
from tests import live_run_helpers as H
from tests.test_live_accountability import CELLS, DAY, NOON, cell_table, live, no_forecast, run, write_district_files

IDS = ["WG1", "WG2", "HI1"]


def reference(limit=0.9, enough=True):
    volume = {r: np.tile([[0.1, limit, 1.0], [0.05, limit, 1.0]], (365, 1, 1)).tolist() for r in ("himalaya", "western_ghats")}
    levels = {b: {"district_days": n, "landslide_days": k} for b, n, k in zip(AE.BANDS, (1000, 100, 50), (1, 2, 5))}
    row = {"season": "monsoon", "enough": enough, "levels": levels, "same_place": {"of": 8, "hits": 7, "expected": 5.0, "ratio": 1.4, "ci": [0.9, 1.6]}}
    return {"years": [2007, 2017], "volume": volume, "track_record": [{"region": r, **row} for r in volume],
            "districts": {i: {"region": "himalaya" if i == "HI1" else "western_ghats", "usual": [[0.4, 0.2]] * 24} for i in IDS},
            "checks": [{"check": "A1", "passed": True}, {"check": "A3", "passed": False}]}


@pytest.fixture
def cfg(tmp_path):
    cfg = H.make_cfg(tmp_path)
    write_district_files(tmp_path, cfg)
    (tmp_path / "reference.json").write_text(json.dumps(reference()), encoding="utf-8")
    pd.DataFrame({"cell_id": CELLS["cell_id"], "people": [1000, 200, 30, 4]}).to_parquet(tmp_path / "people.parquet", index=False)
    cfg["alert_evidence"] = {"reference": str(tmp_path / "reference.json"), "people": str(tmp_path / "people.parquet")}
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

def built(tmp_path, cfg, levels, risk=None, limit=0.9):
    folder = live(cfg) / DAY.isoformat()
    folder.mkdir(parents=True, exist_ok=True)
    cell_table(levels, risk).to_parquet(folder / "alerts.parquet", index=False)
    missing = {"published": False, "reason": "no forecast"}
    rule = DW.DistrictRule.load(cfg)
    warnings = DW.build(DAY, {"leads": {"0": {"published": True, "n_scored": 4}, "1": missing, "2": missing, "3": missing}}, live(cfg), rule, NOON)
    return warnings, AE.build(warnings, live(cfg), rule, reference(limit), AE.load(cfg)[1])


def test_a_district_says_how_usual_its_level_is_and_who_lives_in_its_raised_cells(tmp_path, cfg):
    warnings, found = built(tmp_path, cfg, [3, 0, 2, 0])
    assert found["days"] == [{"date": DAY.isoformat(), "districts": {"WG1": {"usual": 0.2, "people": 1000}, "HI1": {"usual": 0.4, "people": 30}}}]
    row = next(d for d in AE.beside(warnings, found)["days"][0]["districts"] if d["district_id"] == "WG1")
    assert row["people"] == 1000 and "people" not in warnings["days"][0]["districts"][0]


def test_a_day_above_the_tested_volume_is_marked_in_its_region_only(tmp_path, cfg):
    _, found = built(tmp_path, cfg, [3, 0, 0, 0], limit=0.4)
    assert {v["region"]: v["outside"] for v in found["volume"]} == {"himalaya": False, "western_ghats": True} and found["outside_tested_range"]
    assert built(tmp_path, cfg, [3, 0, 0, 0], limit=0.5)[1]["outside_tested_range"] is False         # at the limit is inside
    _, held = built(tmp_path, cfg, [3, 0, 0, 0], [np.nan, 0.1, 0.1, 0.1], limit=0.4)
    assert not held["outside_tested_range"]                                                            # a held level has no vote


def test_the_run_publishes_the_evidence_and_the_bulletin_prints_it(cfg):
    summary = run(cfg)
    stored = json.loads((live(cfg) / DAY.isoformat() / AE.FILE).read_text(encoding="utf-8"))
    assert summary["alert_evidence"] == {"status": "ok", "file": AE.FILE, **stored} and stored["track_record"]
    text = (live_run.project_path(cfg["report_dir"]) / f"{DAY.isoformat()}.md").read_text(encoding="utf-8")
    assert "## What stands behind these warnings" in text and "Emergency: 5 of 50" in text and "check A3 failed" in text
    assert "not shown that a warning picks the day" in text and "people in raised cells" in text


def test_failing_evidence_stops_nothing_and_is_reported(cfg, tmp_path):
    whole = run(cfg)
    for name in ("alerts.parquet", "district_warnings.json"):
        (tmp_path / name).write_bytes((live(cfg) / DAY.isoformat() / name).read_bytes())
    (tmp_path / "reference.json").write_text("torn", encoding="utf-8")
    summary = run(cfg, force=True)
    assert summary["alert_evidence"]["status"] == "failed" and summary["issue"]["status"] == summary["cap"]["status"] == "ok"
    assert summary["leads"]["0"]["levels"] == whole["leads"]["0"]["levels"]
    assert (live(cfg) / DAY.isoformat() / "alerts.parquet").read_bytes() == (tmp_path / "alerts.parquet").read_bytes()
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
                "watch": 1, "warning": 2, "emergency": 3, "usual": 0.37, "people": 51234}
    item = {"type": cap.ALERT, "district_id": "WG1", "date": DAY.isoformat(), "lead": 0, "level": 2, "district": district, "previous": None}
    text = cap.message(item, NOON, "aetherguard-research", "Draft", "local", 1, "ODbL 1.0")["xml"].decode()
    assert "at Warning or above on 37% of the days at this time of year" in text and "About 51,234 people" in text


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
    assert found == expected and f"{expected['count']} outages" in accountability.outage_line(found)
