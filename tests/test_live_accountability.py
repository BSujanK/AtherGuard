"""Issue log, retry guard, district warnings, CAP drafts and health check (spec 2026-12-23, parts A, B, D, E, G)."""
import json
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest

from aetherguard.live import cap, district_warnings as DW, health, issue_log, republish
from aetherguard.live import run as live_run

import live_run_helpers as H

DAY = H.DAY
NOON = datetime(2026, 8, 12, 6, 30, tzinfo=timezone.utc)
IDS = ["WG1", "WG2", "HI1"]
CELLS = H.tiny_cells()


def write_district_files(tmp_path, cfg, share=0.5):
    """WG1 holds Wayanad, WG2 Idukki, HI1 both Himalayan cells; a district reaches a level at `share` of its cells."""
    ids = dict(zip(CELLS["cell_id"], ["WG1", "WG2", "HI1", "HI1"]))
    cells = pd.DataFrame({"cell_id": list(ids), "country": "India", "district_id": list(ids.values()),
                          "district": [{"WG1": "Wayanad", "WG2": "Idukki", "HI1": "Chamoli"}[v] for v in ids.values()], "how": "inside"})
    rule = {"districts": {"district_id": IDS}, "shares": np.full((3, 3, 3), share).tolist(),
            "seasons": ["monsoon", "post_monsoon", "rest"], "caps": {"Emergency": 0.1}, "attribution": "ODbL 1.0"}
    (tmp_path / "rule.json").write_text(json.dumps(rule), encoding="utf-8")
    cells.to_parquet(tmp_path / "cells.parquet", index=False)
    cfg["district_warnings"] = {"rule": str(tmp_path / "rule.json"), "cells": str(tmp_path / "cells.parquet")}
    cfg["cap"] = {"status": "Draft", "sender": "aetherguard-research"}
    return DW.DistrictRule(rule, cells)


@pytest.fixture
def cfg(tmp_path):
    return H.make_cfg(tmp_path)


def live(cfg):
    return live_run.live_root(cfg)


def run(cfg, sources=None, day=DAY, now=NOON, **options):
    return live_run.run_day(day, cfg, deps=H.make_deps(sources, now=lambda: now), **options)


def no_forecast(day=DAY):
    return {**H.healthy_sources(day), "gfs": H.FakeGfs(day, valid=(False, False, False))}


# ------------------------------------------------------------------------------------------------------- issue log

def test_a_publication_is_logged_and_a_forced_rerun_adds_a_line_without_touching_the_first(cfg):
    first = run(cfg)
    entry = issue_log.entries(live(cfg), "local")[0]
    stored = issue_log.log_dir(live(cfg), "local") / entry["snapshot"]["file"]
    before = stored.read_bytes()
    alerts = pd.read_parquet(live(cfg) / DAY.isoformat() / "alerts.parquet")
    said = issue_log.snapshot(live(cfg), entry).query("lead == 0")
    assert said["level"].tolist() == alerts["level"].tolist() and set(issue_log.snapshot(live(cfg), entry)["lead"]) == {0, 1, 2, 3}
    assert first["issue"]["hash"] == entry["hash"] and entry["previous"] == issue_log.GENESIS

    run(cfg, H.healthy_sources(heavy_days=[]), now=NOON + timedelta(hours=1), force=True)
    lines = issue_log.entries(live(cfg), "local")
    assert [e["seq"] for e in lines] == [1, 2] and lines[1]["previous"] == lines[0]["hash"] and lines[1]["forced"]
    assert stored.read_bytes() == before
    assert issue_log.verify(live(cfg), "local") == {"issuer": "local", "entries": 2, "head": lines[1]["hash"], "problems": []}


@pytest.mark.parametrize("tamper", ["line", "snapshot", "removed line"])
def test_an_edit_of_the_record_is_found(cfg, tamper):
    run(cfg)
    run(cfg, now=NOON + timedelta(hours=1), force=True)
    folder = issue_log.log_dir(live(cfg), "local")
    lines = (folder / issue_log.LOG_FILE).read_text(encoding="utf-8").splitlines()
    if tamper == "line":
        (folder / issue_log.LOG_FILE).write_text(lines[0].replace(DAY.isoformat(), "2026-08-11") + "\n" + lines[1] + "\n", encoding="utf-8")
    elif tamper == "snapshot":
        path = folder / json.loads(lines[0])["snapshot"]["file"]
        pd.read_parquet(path).assign(level=np.int8(3)).to_parquet(path, index=False)
    else:
        (folder / issue_log.LOG_FILE).write_text(lines[1] + "\n", encoding="utf-8")
    assert issue_log.verify(live(cfg), "local")["problems"]
    assert health.main(live(cfg), DAY, "23:00", now=NOON) == 1


def test_a_backtest_is_not_issued(cfg):
    assert run(cfg, backtest=True)["issue"]["status"] == "none"
    assert issue_log.issuers(live(cfg)) == []


@pytest.mark.parametrize("issued, expected", [("2026-08-11T18:29:59+00:00", "advance"), ("2026-08-11T18:30:00+00:00", "same_day"),
                                              ("2026-08-12T18:29:59+00:00", "same_day"), ("2026-08-12T18:30:00+00:00", "after")])
def test_timing_is_judged_on_the_indian_calendar_day(issued, expected):
    assert issue_log.timing(issued, DAY) == expected


def test_the_days_before_the_log_are_imported_once_with_the_time_their_files_were_computed(cfg):
    run(cfg)
    (live(cfg) / "issued" / "local" / "log.jsonl").unlink()
    for path in (live(cfg) / "issued").rglob("*.parquet"):
        path.unlink()
    assert issue_log.import_days(live(cfg), say=lambda *_: None) == 1
    entry = issue_log.entries(live(cfg), "local")[0]
    summary = json.loads((live(cfg) / DAY.isoformat() / "run.json").read_text(encoding="utf-8"))
    assert entry["kind"] == "imported" and entry["issued_utc"] == summary["finished_utc"]
    with pytest.raises(issue_log.IssueLogError, match="only into an empty log"):
        issue_log.import_days(live(cfg))


def test_the_cloud_run_keeps_a_log_of_its_own(cfg, monkeypatch):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    run(cfg)
    assert issue_log.issuers(live(cfg)) == ["cloud"] and issue_log.verify(live(cfg), "cloud")["problems"] == []


def test_a_failing_log_does_not_stop_the_alerts_but_fails_the_health_check(cfg):
    folder = issue_log.log_dir(live(cfg), "local")
    folder.mkdir(parents=True)
    (folder / issue_log.LOG_FILE).write_text("{broken\n", encoding="utf-8")
    summary = run(cfg)
    assert summary["issue"]["status"] == "failed" and (live(cfg) / DAY.isoformat() / "alerts.parquet").is_file()
    assert health.main(live(cfg), DAY, now=NOON) == 1


# ----------------------------------------------------------------------------------------------------- retry guard

def test_a_day_without_forecasts_is_retried_and_the_better_run_replaces_it(cfg):
    first = run(cfg, no_forecast())
    assert first["retry_recommended"] and "no forecast for D+1, D+2, D+3" in first["retry_reason"]
    second = run(cfg, now=NOON + timedelta(hours=1))
    assert not second["retry_recommended"] and all(v["published"] for v in second["leads"].values())
    assert "skipped" in run(cfg)


def test_a_day_stored_before_the_retry_rule_is_retried_all_the_same(cfg):
    run(cfg, no_forecast())
    path = live(cfg) / DAY.isoformat() / "run.json"
    path.write_text(json.dumps({**json.loads(path.read_text(encoding="utf-8")), "retry_recommended": False}), encoding="utf-8")
    assert "skipped" not in run(cfg, now=NOON + timedelta(hours=1))


def test_a_retry_that_comes_out_worse_leaves_the_published_day_and_the_log_alone(cfg):
    run(cfg, no_forecast())
    folder = live(cfg) / DAY.isoformat()
    before = {p.name: p.read_bytes() for p in folder.iterdir() if p.is_file() and p.name != "run.json"}
    blind = {**no_forecast(), **H.imerg_sources(late_missing=True, early_missing=True)}
    result = run(cfg, blind, now=NOON + timedelta(hours=1))
    assert result["discarded"] and result["retry_recommended"]
    assert {p.name: p.read_bytes() for p in folder.iterdir() if p.is_file() and p.name != "run.json"} == before
    stored = json.loads((folder / "run.json").read_text(encoding="utf-8"))
    assert len(stored["discarded_attempts"]) == 1 and len(issue_log.entries(live(cfg), "local")) == 1
    assert not (live(cfg) / republish.KEPT_DIR / DAY.isoformat()).exists()


def test_a_run_that_fails_or_is_killed_half_way_leaves_the_published_day(cfg, monkeypatch):
    run(cfg, no_forecast())
    folder = live(cfg) / DAY.isoformat()
    before = (folder / "alerts.parquet").read_bytes()

    def stop(*args, **kwargs):
        (folder / "alerts.parquet").write_bytes(b"half a file")
        raise RuntimeError("stopped")
    monkeypatch.setattr(live_run, "_forecast_leads", stop)
    with pytest.raises(RuntimeError, match="stopped"):
        run(cfg, now=NOON + timedelta(hours=1))
    assert (folder / "alerts.parquet").read_bytes() == before

    audit_file = live_run.project_path(cfg["report_dir"]) / "audit" / f"{DAY.isoformat()}.json"
    republish.set_aside(folder, audit_file)                 # as a killed process leaves it
    (folder / "alerts.parquet").write_bytes(b"half a file")
    with pytest.raises(RuntimeError, match="stopped"):
        run(cfg, now=NOON + timedelta(hours=2))
    assert (folder / "alerts.parquet").read_bytes() == before


# ----------------------------------------------------------------------------------------------- district warnings

def cell_table(levels, risk=None):
    return pd.DataFrame({"cell_id": CELLS["cell_id"], "level": np.array(levels, dtype=np.int8),
                         "risk": [0.1] * 4 if risk is None else risk})


def test_a_district_takes_the_level_its_share_of_scored_cells_reaches(tmp_path, cfg):
    rule = write_district_files(tmp_path, cfg, share=0.6)
    out = rule.assess(cell_table([2, 0, 3, 0]), DAY).set_index("district_id")
    assert out["level"].to_dict() == {"WG1": 2, "WG2": 0, "HI1": 0}
    held = rule.assess(cell_table([2, 0, 3, 0], [0.1, 0.1, 0.1, np.nan]), DAY).set_index("district_id")
    assert held.loc["HI1", "level"] == 3 and held.loc["HI1", "scored"] == 1            # the cell without a score has no vote
    assert [(d["district_id"], d["listed_for"]) for d in DW.listed(out.reset_index())] == [("WG1", "rule"), ("HI1", "cells")]


def test_a_missing_forecast_is_carried_from_the_newest_run_that_made_one(tmp_path, cfg):
    write_district_files(tmp_path, cfg)
    before = DAY - timedelta(days=1)
    run(cfg, H.healthy_sources(before), day=before, now=NOON - timedelta(days=1))
    summary = run(cfg, no_forecast())
    days = summary["district_warnings"]["days"]
    assert [(d["carried"], d["available"]) for d in days] == [(False, True), (True, True), (True, True), (False, False)]
    assert days[1]["run_date"] == before.isoformat() and days[1]["lead"] == 2 and days[1]["date"] == "2026-08-13"
    said = issue_log.snapshot(live(cfg), issue_log.entries(live(cfg), "local")[0]).query("lead == 2")
    assert days[1]["levels"]["Emergency"] == int((said["level"] == 3).sum())     # every district holds one cell or two quiet ones
    assert not (live(cfg) / DAY.isoformat() / "risk_D1.parquet").exists()
    text = (live_run.project_path(cfg["report_dir"]) / f"{DAY.isoformat()}.md").read_text(encoding="utf-8")
    assert f"carried from the run of {before}" in text and summary["issue"]["hash"] in text


def test_the_bulletin_prints_the_hash_of_the_last_closed_month(cfg):
    line = {"month": "2026-06", "previous": issue_log.GENESIS}
    line["hash"] = issue_log.entry_hash(line)
    issue_log.closed_file(live(cfg)).parent.mkdir(parents=True)
    issue_log.write_line(issue_log.closed_file(live(cfg)), line)
    summary = run(cfg)
    text = (live_run.project_path(cfg["report_dir"]) / f"{DAY.isoformat()}.md").read_text(encoding="utf-8")
    assert summary["issue"]["closed_month"] == {"month": "2026-06", "hash": line["hash"]}
    assert f"last closed month 2026-06: sha256 `{line['hash']}`" in text


def test_closed_months_that_cannot_be_read_do_not_look_like_a_failed_issue(cfg):
    issue_log.closed_file(live(cfg)).parent.mkdir(parents=True)
    issue_log.closed_file(live(cfg)).write_text("torn", encoding="utf-8")
    summary = run(cfg)
    assert summary["issue"]["status"] == "ok" and "closed_month" not in summary["issue"]


# ------------------------------------------------------------------------------------------------------- CAP drafts

def warnings_of(level, day="2026-08-13", lead=1, carried=False):
    districts = [] if level < 2 else [{"district_id": "WG1", "district": "Wayanad", "state": "Kerala", "country": "India", "level": level,
                                       "cells": 9, "scored": 9, "watch": 1, "warning": 2, "emergency": 3}]
    return {"attribution": "ODbL 1.0", "days": [{"date": day, "lead": lead, "carried": carried, "available": True, "unassessed": [], "districts": districts}]}


def say(level, entries, hour, **options):
    made = cap.messages(warnings_of(level, **options), entries, NOON + timedelta(hours=hour), "aetherguard-research", "Draft", "local")
    entries.append({"messages": [{k: v for k, v in m.items() if k != "xml"} for m in made]})
    return made


def test_a_warning_is_updated_and_withdrawn_by_messages_that_name_the_one_before():
    entries = []
    first, = say(2, entries, 0)
    assert say(2, entries, 1) == []                                    # nothing new to say
    second, = say(3, entries, 2)
    assert say(0, entries, 3, carried=True) == []                      # a carried day withdraws nothing
    third, = say(0, entries, 4)
    assert [m["type"] for m in (first, second, third)] == ["Alert", "Update", "Cancel"]
    assert second["replaces"] == first["identifier"] and third["replaces"] == second["identifier"]
    assert say(0, entries, 5) == [] and say(2, entries, 6)[0]["type"] == "Alert"
    root = ET.fromstring(third["xml"])
    space = {"c": cap.NAMESPACE}
    assert root.find("c:references", space).text == f"aetherguard-research,{second['identifier']},{second['sent']}"
    assert root.find("c:info/c:area/c:areaDesc", space).text == "Wayanad district, Kerala, India"


ORDER = {"alert": "identifier sender sent status msgType source scope restriction addresses code note references incidents info".split(),
         "info": ("language category event responseType urgency severity certainty audience eventCode effective onset expires senderName "
                  "headline description instruction web contact parameter resource area").split(),
         "area": "areaDesc polygon circle geocode altitude ceiling".split()}


@pytest.mark.parametrize("level", [2, 3])
def test_a_message_follows_the_element_order_and_time_format_of_the_standard(level):
    root = ET.fromstring(say(level, [], 0)[0]["xml"])
    for element in root.iter():
        name = element.tag.removeprefix(f"{{{cap.NAMESPACE}}}")
        assert element.tag != name                                     # every element is in the CAP namespace
        if name in ORDER:
            children = [c.tag.removeprefix(f"{{{cap.NAMESPACE}}}") for c in element]
            assert children == sorted(children, key=ORDER[name].index)
    sent = root.find(f"{{{cap.NAMESPACE}}}sent").text
    assert sent == "2026-08-12T12:00:00+05:30"
    assert root.find(f"{{{cap.NAMESPACE}}}status").text == "Draft"


@pytest.mark.parametrize("status", ["Actual", "System", ""])
def test_an_actual_warning_can_not_be_written(status):
    with pytest.raises(ValueError, match="not allowed"):
        cap.messages(warnings_of(3), [], NOON, "aetherguard-research", status, "local")


def test_the_drafts_of_a_run_are_stored_with_its_log_line(tmp_path, cfg):
    write_district_files(tmp_path, cfg)
    summary = run(cfg)
    entry = issue_log.entries(live(cfg), "local")[0]
    assert summary["cap"]["status"] == "ok" and entry["messages"] and entry["messages"][0]["area"] == "Wayanad district, India"
    path = issue_log.log_dir(live(cfg), "local") / entry["messages"][0]["file"]
    path.write_bytes(path.read_bytes().replace(b"Draft", b"Test"))
    assert issue_log.verify(live(cfg), "local")["problems"]


@pytest.mark.parametrize("case", ["violations", "other day"])
def test_a_failed_audit_or_a_rerun_of_another_day_writes_no_message(tmp_path, cfg, monkeypatch, case):
    write_district_files(tmp_path, cfg)
    if case == "violations":
        monkeypatch.setattr(live_run, "audit_run", lambda *a, **k: {"violations": {"blind_hold": 2}, "total_violations": 2, "rows": 4, "file": "x"})
        summary = run(cfg)
        assert summary["retry_recommended"] and "2 violations" in summary["retry_reason"]
        assert health.main(live(cfg), DAY, "23:00", now=NOON) == 1
    else:
        summary = run(cfg, now=NOON + timedelta(days=1))
    assert summary["cap"]["status"] == "withheld" and issue_log.entries(live(cfg), "local")[0]["messages"] == []


# ----------------------------------------------------------------------------------------------------------- health

def test_a_missing_forecast_fails_only_after_the_deadline(cfg, capsys):
    run(cfg, no_forecast())
    assert health.main(live(cfg), DAY, "18:00", now=NOON) == 0 and "waiting: no forecast" in capsys.readouterr().out
    assert health.main(live(cfg), DAY, "18:00", now=NOON + timedelta(hours=6)) == 1


def test_a_missing_day_and_a_file_changed_after_issue_are_found(cfg):
    assert health.check(live(cfg), DAY)["late"] == [f"no run for {DAY}"]
    run(cfg)
    assert health.main(live(cfg), DAY, now=NOON) == 0
    path = live(cfg) / DAY.isoformat() / "alerts.parquet"
    pd.read_parquet(path).assign(level=np.int8(0)).to_parquet(path, index=False)
    assert "alerts.parquet" in health.check(live(cfg), DAY)["failures"][0]


# ------------------------------------------------------------------------------------- findings of the review, 2026-12-23

def blind(day=DAY):
    return {**H.healthy_sources(day), **H.imerg_sources(late_missing=True, early_missing=True)}


def test_a_day_without_rain_data_withdraws_no_warning(tmp_path, cfg):
    write_district_files(tmp_path, cfg)
    before = DAY - timedelta(days=1)
    assert run(cfg, H.healthy_sources(before), day=before, now=NOON - timedelta(days=1))["cap"]["messages"]
    summary = run(cfg, blind())
    assert summary["leads"]["0"]["published"] and not summary["leads"]["0"]["n_scored"]
    assert summary["cap"] == {"status": "ok", "reason": None, "messages": []}
    days = summary["district_warnings"]["days"]
    assert [(d["available"], d["carried"]) for d in days] == [(True, True), (True, True), (True, True), (False, False)]
    assert days[3]["reason"] == "No cell has the rain data a score needs."
    assert "no cell has a score for D" in health.check(live(cfg), DAY)["late"][-1] and summary["retry_recommended"]


def test_a_district_without_a_scored_cell_keeps_its_message(tmp_path):
    entries = []
    say(3, entries, 0)
    quiet = warnings_of(0)
    quiet["days"][0]["unassessed"] = ["WG1"]
    assert cap.messages(quiet, entries, NOON, "aetherguard-research", "Draft", "local") == []


def test_a_rerun_killed_yesterday_is_put_back_by_the_next_run(cfg):
    before = DAY - timedelta(days=1)
    run(cfg, no_forecast(before), day=before, now=NOON - timedelta(days=1))
    folder = live(cfg) / before.isoformat()
    good = (folder / "alerts.parquet").read_bytes()
    republish.set_aside(folder, live_run.project_path(cfg["report_dir"]) / "audit" / f"{before}.json")
    (folder / "alerts.parquet").write_bytes(b"half a file")
    run(cfg)
    assert (folder / "alerts.parquet").read_bytes() == good and not list((live(cfg) / republish.KEPT_DIR).iterdir())


def test_a_run_stopped_after_its_last_file_is_kept(cfg, monkeypatch):
    run(cfg, no_forecast())
    with monkeypatch.context() as patch:
        patch.setattr(republish, "discard", lambda run_dir: None)
        run(cfg, now=NOON + timedelta(hours=1))
    assert "skipped" in run(cfg) and (live(cfg) / DAY.isoformat() / "risk_D1.parquet").is_file()


def test_a_published_day_is_not_touched_when_it_cannot_be_set_aside(cfg, monkeypatch):
    run(cfg, no_forecast())
    before = (live(cfg) / DAY.isoformat() / "alerts.parquet").read_bytes()

    def full(*args):
        raise OSError("No space left on device")
    monkeypatch.setattr(republish, "set_aside", full)
    with pytest.raises(OSError, match="No space"):
        run(cfg, blind(), now=NOON + timedelta(hours=1))
    assert (live(cfg) / DAY.isoformat() / "alerts.parquet").read_bytes() == before


def test_a_day_that_cannot_be_restored_now_does_not_stop_todays_alerts(cfg, monkeypatch):
    before = DAY - timedelta(days=1)
    run(cfg, no_forecast(before), day=before, now=NOON - timedelta(days=1))
    republish.set_aside(live(cfg) / before.isoformat(), live_run.project_path(cfg["report_dir"]) / "audit" / f"{before}.json")

    def locked(run_dir, audit_file):
        raise PermissionError("in use")
    with monkeypatch.context() as patch:
        patch.setattr(republish, "put_back", locked)
        assert run(cfg)["issue"]["status"] == "ok"
    assert any(str(before) in text and "not restored" in text for text in health.check(live(cfg), DAY)["late"])


def test_a_stop_inside_restore_or_discard_loses_no_published_file(cfg, monkeypatch):
    run(cfg, no_forecast())
    folder, audit_file = live(cfg) / DAY.isoformat(), live_run.project_path(cfg["report_dir"]) / "audit" / f"{DAY}.json"
    published = {p.name: p.read_bytes() for p in folder.iterdir() if p.is_file()}
    copy = republish.shutil.copy2

    def stop_at_run_json(source, target):
        copy(source, target)
        if "run.json" in str(target):
            target.write_bytes(b"{half")
            raise KeyboardInterrupt
    republish.set_aside(folder, audit_file)
    (folder / "alerts.parquet").write_bytes(b"half a file")
    with monkeypatch.context() as patch, pytest.raises(KeyboardInterrupt):
        patch.setattr(republish.shutil, "copy2", stop_at_run_json)
        republish.put_back(folder, audit_file)
    assert republish.put_back(folder, audit_file)
    assert {n: (folder / n).read_bytes() for n in published} == published

    republish.set_aside(folder, audit_file)
    with monkeypatch.context() as patch:
        patch.setattr(republish.shutil, "rmtree", lambda *a, **k: None)          # stopped after the first step of discard
        republish.discard(folder)
    assert not republish.put_back(folder, audit_file) and {n: (folder / n).read_bytes() for n in published} == published


def test_a_run_stopped_while_it_wrote_the_log_does_not_block_the_next_one(tmp_path, cfg):
    write_district_files(tmp_path, cfg)
    run(cfg)
    folder = issue_log.log_dir(live(cfg), "local")
    orphan = folder / "levels" / DAY.isoformat() / "000002.parquet"
    orphan.write_bytes(b"left behind")
    with (folder / issue_log.LOG_FILE).open("ab") as handle:
        handle.write(b'{"seq": 2, "prev')
    assert run(cfg, now=NOON + timedelta(hours=1), force=True)["issue"]["seq"] == 2
    assert issue_log.verify(live(cfg), "local")["problems"] == []
    assert orphan.with_name("000002.parquet.orphan").read_bytes() == b"left behind"
    assert (folder / "log.jsonl.fragments").read_bytes() == b'{"seq": 2, "prev\n'


def test_a_second_run_does_not_start_while_one_is_writing(cfg):
    with live_run.lock.writing(live(cfg)), pytest.raises(live_run.lock.Locked):
        run(cfg)


@pytest.mark.parametrize("name, content, kind, text", [
    ("cloud_sync.json", {"ok": False, "reason": "HTTP 401", "rewritten": False}, "late", "HTTP 401"),
    ("cloud_sync.json", {"ok": False, "reason": "does not continue", "rewritten": True}, "failures", "does not continue"),
    ("cloud_sync.json", {"ok": True, "at_utc": "2026-08-09T06:00:00+00:00"}, "late", "since 2026-08-09"),
    ("accountability.json", {"today": "2026-08-11"}, "late", "last written for 2026-08-11")])
def test_health_sees_a_failed_copy_and_a_stale_record(cfg, name, content, kind, text):
    run(cfg)
    (live(cfg) / name).write_text(json.dumps(content), encoding="utf-8")
    assert text in health.check(live(cfg), DAY, NOON)[kind][0]


def test_the_laptop_also_expects_the_copy_and_the_record(cfg):
    run(cfg)
    assert health.check(live(cfg), DAY, NOON)["late"] == [] and len(health.check(live(cfg), DAY, NOON, laptop=True)["late"]) == 2


def test_a_district_says_how_many_raised_cells_had_mostly_snow(tmp_path, cfg):
    rule = write_district_files(tmp_path, cfg)
    folder = live(cfg) / DAY.isoformat()
    folder.mkdir(parents=True)
    cell_table([3, 0, 3, 2]).to_parquet(folder / "alerts.parquet", index=False)
    pd.DataFrame({"cell_id": CELLS["cell_id"], "liquid_share_7": [0.9, 0.1, 0.2, np.nan]}).to_parquet(folder / "precip_phase.parquet", index=False)
    missing = {"published": False, "reason": "no forecast"}
    summary = {"leads": {"0": {"published": True, "n_scored": 4}, "1": missing, "2": missing, "3": missing},
               "precip_phase": {"status": "ok", "mostly_snow_liquid_share_below": 0.5}}
    rows = {d["district_id"]: d["mostly_snow"] for d in DW.build(DAY, summary, live(cfg), rule, NOON)["days"][0]["districts"]}
    assert rows == {"WG1": 0, "HI1": 1}
