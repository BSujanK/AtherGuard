"""The season-of-validity flag (reports/phase8_season_validity.md): every lead dated outside the months the alert chain was
developed and tested on is flagged in run.json and the bulletin, never suppressed."""
import json
from datetime import date

import pytest

from aetherguard.live import bulletin, season
from aetherguard.live import run as live_run
from aetherguard.live import season_validity as sv

import live_run_helpers as H


def test_the_declared_season_is_june_to_september_unless_configured():
    assert season.validated_months({}) == (6, 7, 8, 9)
    assert season.validated_months({"season_of_validity": {"months": [6, 7, 8, 9, 10]}}) == (6, 7, 8, 9, 10)
    assert not season.outside(date(2026, 7, 1), (6, 7, 8, 9)) and season.outside(date(2026, 11, 13), (6, 7, 8, 9))
    with pytest.raises(ValueError):
        season.validated_months({"season_of_validity": {"months": [0, 13]}})


def test_each_lead_is_judged_by_its_own_date():
    record = season.season_record(date(2026, 9, 30), {})
    assert record["flag"] == season.FLAG and record["months"] == [6, 7, 8, 9]
    assert record["leads"] == {"0": False, "1": True, "2": True, "3": True}
    assert record["any_outside"] is True


def test_an_in_season_run_carries_the_record_without_a_banner(tmp_path):
    cfg = H.make_cfg(tmp_path)
    summary = live_run.run_day(H.DAY, cfg, deps=H.make_deps())          # 12 August
    assert summary["season_of_validity"]["any_outside"] is False
    assert all(summary["leads"][k]["outside_validated_season"] is False for k in ("0", "1", "2", "3"))
    text = (live_run.project_path(cfg["report_dir"]) / f"{H.DAY}.md").read_text(encoding="utf-8")
    assert "outside the validated season" not in text.lower()


def test_an_out_of_season_run_is_flagged_and_still_published(tmp_path):
    day = date(2026, 11, 13)
    cfg = H.make_cfg(tmp_path)
    now = H.NOW + (day - H.DAY)
    summary = live_run.run_day(day, cfg, deps=H.make_deps(H.healthy_sources(day), now=lambda: now))
    assert summary["season_of_validity"]["any_outside"] is True
    assert all(summary["leads"][k]["outside_validated_season"] is True for k in ("0", "1", "2", "3"))
    assert summary["leads"]["0"]["published"] and summary["leads"]["0"]["levels"]["Emergency"] >= 1   # not suppressed
    text = (live_run.project_path(cfg["report_dir"]) / f"{day}.md").read_text(encoding="utf-8")
    assert "outside the validated season" in text.lower() and "June-September" in text


def test_the_bulletin_line_names_the_flagged_leads():
    summary = {"season_of_validity": season.season_record(date(2026, 9, 30), {})}
    line = " ".join(bulletin.season_lines(summary))
    assert "D+1" in line and "D+3" in line and "outside the validated season" in line.lower()
    assert bulletin.season_lines({}) == []                        # a summary from before the record has no line


def report_with(tmp_path, development: int, heldout: int) -> dict:
    counts = {kind: {f"{region}|{name}": {"slides": n if region == "himalaya" else 0}
                     for region in season.REGIONS for name in season.SEASONS} for kind, n in
              (("development", development), ("heldout_w1", heldout))}
    power = {"post_monsoon": {"has_heldout_panels": True}, "rest": {"has_heldout_panels": False}}
    path = tmp_path / "report.json"
    path.write_text(json.dumps({"summary": {"slide_counts": counts, "power": power}}), encoding="utf-8")
    return {"year_round": {"criterion": str(path)}}


def test_the_statement_gives_each_lead_the_counts_of_its_own_season():
    statement = season.season_record(date(2026, 9, 30), {})["statement"]
    assert statement["0"]["season"] == "monsoon" and statement["1"]["season"] == "post_monsoon"
    assert (statement["0"]["development_slides"], statement["0"]["heldout_licence_clean_slides"]) == (585, 83)
    assert (statement["3"]["development_slides"], statement["3"]["heldout_licence_clean_slides"]) == (42, 3)
    assert statement["0"]["heldout_detection_decidable"] is True and statement["3"]["heldout_detection_decidable"] is False
    assert statement["3"]["heldout_burden_checked"] is True
    assert "585 development and 83 held-out landslides" in statement["0"]["words"]
    assert statement["0"]["measured"] is None


def test_the_rest_of_the_year_was_not_checked_on_held_out_years():
    rest = season.season_record(date(2026, 3, 1), {})["statement"]["0"]
    assert rest["season"] == "rest" and rest["months_label"] == "January to May"
    assert rest["heldout_burden_checked"] is False and rest["heldout_detection_decidable"] is False
    assert (rest["development_slides"], rest["heldout_licence_clean_slides"]) == (93, 1)


@pytest.mark.parametrize("day, label, measured", [
    (date(2026, 10, 5), "October:", "0.58 times as often per same-day alert (95% interval 0.31 to 0.92, 37 landslides)"),
    (date(2026, 12, 28), "November to February:", "0.30 times as often per same-day alert (95% interval 0.17 to 0.46, 21 landslides)"),
    (date(2027, 5, 1), "March to May:", "0.27 times as often per same-day alert (95% interval 0.18 to 0.38, 52 landslides)")])
def test_outside_the_monsoon_the_words_give_the_rate_measured_for_that_period(day, label, measured):
    words = season.season_record(day, {})["statement"]["0"]["words"]
    assert words.startswith(label) and measured in words and "on alert days 1.6 times as often as chance" in words


@pytest.mark.parametrize("damage", [None, {"ratio": None}, {"ci95": []}])
def test_without_a_readable_measured_report_there_is_no_statement_and_the_flag_stays(tmp_path, damage):
    path = tmp_path / "measured.json"
    if damage is not None:
        report = json.loads(live_run.project_path(season.MEASURED_REPORT).read_text(encoding="utf-8"))
        report["licence_clean"]["today"]["rate_ratio"]["Warning"]["cold"].update(damage)
        path.write_text(json.dumps(report), encoding="utf-8")
    record = season.season_record(date(2026, 12, 28), {"season_of_validity": {"measured": str(path)}})
    assert record["statement"] is None and record["any_outside"] is True


def test_the_counts_come_from_the_report_not_from_the_code(tmp_path):
    record = season.season_record(date(2026, 11, 13), report_with(tmp_path, development=7, heldout=2))
    assert record["statement"]["0"]["development_slides"] == 7
    assert record["statement"]["0"]["heldout_licence_clean_slides"] == 2


@pytest.mark.parametrize("content", [None, "not json", json.dumps({"summary": {}})])
def test_an_unreadable_report_leaves_the_statement_empty_and_the_flag_alone(tmp_path, content):
    path = tmp_path / "report.json"
    if content is not None:
        path.write_text(content, encoding="utf-8")
    record = season.season_record(date(2026, 11, 13), {"year_round": {"criterion": str(path)}})
    assert record["statement"] is None
    assert record["leads"] == {"0": True, "1": True, "2": True, "3": True} and record["flag"] == season.FLAG


def test_the_bulletin_adds_the_words_of_each_distinct_flagged_season_once():
    summary = {"season_of_validity": season.season_record(date(2026, 9, 30), {})}       # D+1..D+3 are all October
    lines = bulletin.season_lines(summary)
    assert "**Outside the validated season (June-September)**" in lines[0]
    assert [line for line in lines if line.startswith("- ")] == ["- " + summary["season_of_validity"]["statement"]["1"]["words"]]
    mixed = {"season_of_validity": season.season_record(date(2026, 10, 30), {})}        # D, D+1: October, then November
    assert len([line for line in bulletin.season_lines(mixed) if line.startswith("- ")]) == 2


def test_the_bulletin_without_a_statement_keeps_today_text():
    record = {**season.season_record(date(2026, 9, 30), {}), "statement": None}
    assert [line for line in bulletin.season_lines({"season_of_validity": record}) if line.startswith("- ")] == []


def test_live_days_are_tabulated_by_month_and_model(tmp_path):
    for d, model, levels in (("2026-10-30", "m3", {"Normal": 90, "Watch": 6, "Warning": 3, "Emergency": 1}),
                             ("2026-11-13", "m4", {"Normal": 80, "Watch": 10, "Warning": 6, "Emergency": 4})):
        folder = tmp_path / d
        folder.mkdir()
        (folder / "run.json").write_text(json.dumps({"date": d, "model": {"dir": model}, "leads": {"0": {
            "n_cells": 100, "n_scored": 100, "levels": levels}}}), encoding="utf-8")
    rows = sv.live_days(tmp_path)
    table = sv.live_by_month(rows)
    assert table["11|m4"]["share"] == {"watch": 0.2, "warning": 0.1, "emergency": 0.04}
    assert table["10|m3"]["days"] == 1
