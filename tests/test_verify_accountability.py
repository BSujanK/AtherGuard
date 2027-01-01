"""The live service is judged by what the issue log shows was said in time (spec 2026-12-23, section 4)."""
import json
from datetime import date, datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest

from aetherguard.grid import latlon_to_cell
from aetherguard.live import issue_log
from aetherguard.verify import accountability as A

START = date(2026, 8, 1)
NEAR, FAR = int(latlon_to_cell(11.55, 76.15)), int(latlon_to_cell(12.55, 75.75))      # more than 100 km apart
CELLS = pd.DataFrame({"cell_id": [NEAR, FAR], "region": "western_ghats"})
HEADER = "date,latitude,longitude,location_text,source_url,accuracy_km\n"


def publish(live, day, levels, hour_utc=6, on=None, leads=(0, 1, 2, 3), n_scored=2, issuer="local"):
    """Log one run of `day`: `levels` {lead: level of the NEAR cell} (0 elsewhere), issued at `hour_utc` of `on` (the day)."""
    folder = live / day.isoformat()
    folder.mkdir(parents=True, exist_ok=True)
    info = {}
    for lead in range(4):
        published = lead in leads
        info[str(lead)] = {"date": (day + timedelta(days=lead)).isoformat(), "published": published, "levels": {}, "n_scored": n_scored,
                           "reason": None if published else "GFS unavailable"}
        if published:
            pd.DataFrame({"cell_id": [NEAR, FAR], "level": np.array([levels.get(lead, 0), 0], dtype=np.int8), "risk": [0.25, 0.25],
                          "confidence": "High"}).to_parquet(folder / ("alerts.parquet" if lead == 0 else f"risk_D{lead}.parquet"), index=False)
    issued = datetime.combine(on or day, datetime.min.time(), tzinfo=timezone.utc) + timedelta(hours=hour_utc)
    issue_log.append(live, issuer, {"date": day.isoformat(), "leads": info, "audit": {"total_violations": 0}}, issued)


def judge(live, tmp_path, rows, today, close=False):
    folder = tmp_path / "events"
    folder.mkdir(exist_ok=True)
    (folder / "2026.csv").write_text(HEADER + "".join(f"{d},{lat},{lon},{place},https://example.org/{place},{km}\n"
                                                      for d, lat, lon, place, km in rows), encoding="utf-8")
    return A.build(live, folder, CELLS, today, close)


@pytest.fixture
def live(tmp_path):
    return tmp_path / "live"


def day(k):
    return START + timedelta(days=k)


def test_only_a_forecast_issued_before_the_day_is_a_warning_in_advance(live, tmp_path):
    publish(live, day(0), {2: 3})
    publish(live, day(1), {1: 2})
    publish(live, day(2), {0: 1})
    slide = judge(live, tmp_path, [(day(2), 11.55, 76.15, "a", 1)], day(2))["slides"][0]
    assert [slide["leads"][k]["level"] for k in "0123"] == [1, 2, 3, None]
    assert slide["best_level_in_advance"] == 3 and slide["finding"] == "warned in advance (Warning)"    # what stood the day before
    assert slide["leads"]["3"]["why_nothing"] == A.NO_RUN


def test_a_level_raised_on_the_day_is_not_called_a_warning_in_advance(live, tmp_path):
    publish(live, day(0), {1: 1})
    publish(live, day(1), {0: 3})
    assert judge(live, tmp_path, [(day(1), 11.55, 76.15, "a", 1)], day(1))["slides"][0]["finding"] == "Emergency on the day itself, not in advance"


def test_the_first_publication_counts_and_a_better_one_made_later_does_not(live, tmp_path):
    publish(live, day(0), {1: 0})
    publish(live, day(0), {1: 3}, hour_utc=9)
    publish(live, day(1), {0: 0})
    result = judge(live, tmp_path, [(day(1), 11.55, 76.15, "a", 1)], day(1))
    assert result["slides"][0]["finding"] == "missed: below Warning" and result["service"]["reissued_days"] == 1


def test_a_day_computed_afterwards_or_never_is_a_miss_with_that_reason(live, tmp_path):
    publish(live, day(0), {0: 3}, on=day(5))
    publish(live, day(2), {0: 0})
    result = judge(live, tmp_path, [(day(0), 11.55, 76.15, "a", 1), (day(4), 11.55, 76.15, "b", 1)], day(6))
    assert [s["finding"] for s in result["slides"]] == ["missed: nothing on record (computed after the day)", "missed: below Warning"]
    assert result["slides"][1]["leads"]["0"]["why_nothing"] == A.NO_RUN and result["slides"][1]["leads"]["2"]["level"] == 0
    assert result["service"]["counts"] == {"complete": 1, A.INCOMPLETE: 0, A.TOO_LATE: 1, A.NO_RUN: 5}
    assert result["slides_on_issued_days"] == 0


def test_an_outage_at_a_landslide_is_a_miss_in_the_score(live, tmp_path):
    publish(live, day(0), {0: 3})
    result = judge(live, tmp_path, [(day(1), 11.55, 76.15, "a", 1)], day(1))
    row = next(r for r in result["skill"] if r["lead"] == 0 and r["level"] == "Warning")
    assert row["hits"] == 0 and row["slides"] == 1


def test_an_alarm_that_always_stands_is_no_better_than_chance_at_its_place(live, tmp_path):
    for k in range(4):
        publish(live, day(k), {0: 3})
    row = next(r for r in judge(live, tmp_path, [(day(2), 11.55, 76.15, "a", 1)], day(3))["skill"] if r["lead"] == 0 and r["level"] == "Emergency")
    assert row["hits"] == 1 and row["local"] == {"expected_hits": 1.0, "gain": 1.0, "p_value": 1.0}
    assert row["regional"] == {"expected_hits": 0.5, "gain": 2.0, "p_value": 0.5}       # one of the two places, every day


def test_reports_of_one_slide_count_once_with_the_best_location(live, tmp_path):
    publish(live, day(0), {})
    publish(live, day(1), {})
    rows = [(day(0), 11.56, 76.17, "vague", 9), (day(1), 11.55, 76.15, "exact", 1), (day(1), 12.55, 75.75, "other", 1)]
    result = judge(live, tmp_path, rows, day(1))
    assert sorted((s["place"], s["reports"]) for s in result["slides"]) == [("exact", 2), ("other", 1)]
    assert not result["enough_slides"] and "decide nothing yet" in A.markdown(result)


def test_the_expected_number_of_slides_adds_the_risks_issued_in_time(live, tmp_path):
    publish(live, day(0), {})
    publish(live, day(1), {}, on=day(3))
    assert judge(live, tmp_path, [], day(1))["expected_slides"] == pytest.approx(0.5)


def test_the_upper_tail_of_unequal_chances():
    assert A.upper_tail(np.array([0.5, 0.2]), 1) == pytest.approx(1 - 0.5 * 0.8)
    assert A.upper_tail(np.array([0.5, 0.2]), 2) == pytest.approx(0.1)


def test_without_a_log_there_is_nothing_to_judge(live, tmp_path):
    with pytest.raises(ValueError, match="issue log is empty"):
        judge(live, tmp_path, [], day(0))


def test_a_forecast_warning_taken_back_before_the_day_is_a_miss(live, tmp_path):
    publish(live, day(0), {2: 2})
    publish(live, day(1), {1: 0})
    publish(live, day(2), {0: 0})
    slide = judge(live, tmp_path, [(day(2), 11.55, 76.15, "a", 1)], day(2))["slides"][0]
    assert slide["finding"] == "missed: an earlier forecast of Warning was taken back before the day" and slide["leads"]["2"]["level"] == 2


def test_levels_held_without_rain_data_say_nothing_and_take_nothing_back(live, tmp_path):
    publish(live, day(0), {2: 2})
    publish(live, day(1), {1: 0}, n_scored=0)
    publish(live, day(2), {0: 0})
    result = judge(live, tmp_path, [(day(2), 11.55, 76.15, "a", 1)], day(2))
    assert result["slides"][0]["finding"] == "warned in advance (Warning)" and result["slides"][0]["leads"]["1"]["why_nothing"] == A.BLIND
    assert result["service"]["counts"][A.INCOMPLETE] == 1


def test_an_outage_does_not_make_chance_look_small(live, tmp_path):
    publish(live, day(0), {0: 3})
    publish(live, day(3), {0: 3})
    row = next(r for r in judge(live, tmp_path, [(day(3), 11.55, 76.15, "a", 1)], day(3))["skill"] if r["lead"] == 0 and r["level"] == "Emergency")
    assert row["local"] == {"expected_hits": 1.0, "gain": 1.0, "p_value": 1.0}


def test_a_landslide_far_from_every_assessed_cell_stays_in_the_count(live, tmp_path):
    publish(live, day(0), {0: 3})
    result = judge(live, tmp_path, [(day(0), 11.55, 76.15, "near", 1), (day(0), 10.05, 77.05, "far", 1)], day(0))
    row = next(r for r in result["skill"] if r["lead"] == 0 and r["level"] == "Emergency")
    assert (row["hits"], row["slides"]) == (1, 2)


# ------------------------------------------------------------------------------- running score (spec 2026-12-27, section 14)

SLIDE = [(day(9), 11.55, 76.15, "a", 1)]
CLOSED = date(2026, 10, 1)


def august(live, alert_days, levels=(2, 0), skip=(), **how):
    for k in range(31):
        if k not in skip:
            publish(live, day(k), {1: levels[0] if k + 1 in alert_days else levels[1]}, **how)


def score(live, tmp_path, rows=SLIDE, today=CLOSED):
    return judge(live, tmp_path, rows, today, close=True)["running_score"]


def ghats(live, tmp_path, rows=SLIDE, today=CLOSED):
    return score(live, tmp_path, rows, today)["score"]["western_ghats"]


def test_the_score_of_one_alert_on_the_day_of_the_slide_by_hand(live, tmp_path):
    """Warning for day 9 alone. Rate there: 1 of the 9 days with a statement, so the odds of that day are multiplied by 1/2 + 9/2 = 5."""
    august(live, {9})
    storms = np.array(A.json.loads(A.CALENDAR_FILE.read_text(encoding="utf-8"))["storm_days_of_year"]["western_ghats"])
    law = np.exp(-0.5 * ((np.arange(213, 244)[:, None] - storms) / 7) ** 2).sum(axis=1) / (7 * np.sqrt(2 * np.pi)) + 5 / 31
    chance = law[9] / law[9:].sum()
    result = ghats(live, tmp_path)
    assert result["score"] == pytest.approx(5 / (1 - chance + 5 * chance), rel=1e-6)
    assert (result["months"], result["slides"]) == (1, 1)


def test_the_day_of_the_slide_is_found_in_a_later_month(live, tmp_path):
    for k in range(-12, 0):
        publish(live, day(k), {1: 0})
    august(live, {9})
    longer = ghats(live, tmp_path)
    august(tmp_path / "short", {9})
    assert longer["months"] == 2 and longer["score"] > ghats(tmp_path / "short", tmp_path)["score"] > 1       # a rarer alert pays more


def test_watch_is_no_alert_and_a_standing_alert_earns_nothing(live, tmp_path):
    august(live, {9}, levels=(1, 0))
    assert ghats(live, tmp_path)["score"] == 1
    august(tmp_path / "standing", {9}, levels=(2, 3))
    assert ghats(tmp_path / "standing", tmp_path)["score"] == pytest.approx(1)


def test_an_alert_before_the_slide_and_none_on_its_day_loses_and_an_outage_counts_as_none(live, tmp_path):
    august(live, {5, 9}, skip=(8,))
    assert ghats(live, tmp_path)["score"] < 1


def test_alerts_after_the_slide_do_not_enter(live, tmp_path):
    august(live, {5, 9})
    august(tmp_path / "other", {5, 9, *range(12, 28)})
    assert ghats(live, tmp_path)["score"] == ghats(tmp_path / "other", tmp_path)["score"] > 1


def test_a_slide_counts_only_in_its_region_and_not_without_an_assessed_cell(live, tmp_path):
    august(live, {9})
    alone = ghats(live, tmp_path)["score"]
    august(tmp_path / "more", {9})
    rows = [*SLIDE, (day(20), 30.5, 79.0, "himalaya", 1), (day(21), 14.5, 74.6, "far", 1)]
    result = score(tmp_path / "more", tmp_path, rows)["score"]
    assert result["western_ghats"]["slides"] == 2 and result["western_ghats"]["score"] == alone
    assert result["himalaya"]["slides"] == 1 and result["himalaya"]["score"] == 1


def test_a_month_is_closed_thirty_days_after_its_end_and_then_stays(live, tmp_path):
    august(live, {9})
    assert ghats(live, tmp_path, today=date(2026, 9, 30))["months"] == 0 and not issue_log.closed_file(live).exists()
    first = ghats(live, tmp_path)
    late = ghats(live, tmp_path, rows=[(day(20), 11.55, 76.15, "b", 1), (day(25), 11.55, 76.15, "c", 1)])
    assert late["score"] == first["score"] and (late["slides"], late["slides_on_file_now"]) == (1, 2)


def edit_closed(live, change):
    path = issue_log.closed_file(live)
    path.write_text(change(path.read_text(encoding="utf-8")), encoding="utf-8", newline="\n")


def september(live, tmp_path, rows, today=date(2026, 11, 1)):
    for k in range(31, 61):
        publish(live, day(k), {1: 0})
    return ghats(live, tmp_path, rows, today)


def test_a_closed_month_that_was_edited_gives_no_score(live, tmp_path):
    august(live, {9})
    ghats(live, tmp_path)
    edit_closed(live, lambda text: text.replace('"slides": 1', '"slides": 0'))
    assert "2026-08 was changed" in score(live, tmp_path)["why"]


def test_a_closed_month_that_was_taken_out_gives_no_score(live, tmp_path):
    august(live, {9})
    assert september(live, tmp_path, SLIDE)["months"] == 2
    edit_closed(live, lambda text: text.splitlines(keepends=True)[1])
    assert "2026-09 was changed" in score(live, tmp_path)["why"]


def test_a_torn_last_line_is_set_aside_and_its_month_closed_again(live, tmp_path):
    august(live, {9})
    first = ghats(live, tmp_path)
    edit_closed(live, lambda text: text[:50])
    assert "line 1 is not readable" in judge(live, tmp_path, SLIDE, CLOSED)["running_score"]["why"]
    assert ghats(live, tmp_path) == first and issue_log.closed_file(live).with_name("closed.jsonl.fragments").is_file()


def test_only_a_report_of_the_real_day_closes_a_month(live, tmp_path, monkeypatch):
    august(live, {9})
    assert judge(live, tmp_path, SLIDE, CLOSED)["running_score"]["score"]["western_ghats"]["months"] == 0
    monkeypatch.setattr(A, "load_cells", lambda: CELLS)
    monkeypatch.setattr(A, "events_dir", lambda: tmp_path / "events")
    A.write(live, tmp_path / "out", date(2027, 6, 1), say=lambda *_: None)
    assert not issue_log.closed_file(live).exists()

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 10, 1, 12, tzinfo=tz)
    monkeypatch.setattr(A, "datetime", Clock)
    A.write(live, tmp_path / "out", say=lambda *_: None)
    assert [line["month"] for line in issue_log.closed_months(live)] == ["2026-08"]


def test_the_log_of_an_unknown_host_does_not_count(live, tmp_path):
    august(live, {5})
    august(live, {9}, issuer="backup", hour_utc=5)
    missed = ghats(live, tmp_path)["score"]
    august(tmp_path / "alone", {5})
    assert missed == ghats(tmp_path / "alone", tmp_path)["score"] < 1


def test_an_issue_log_rewritten_after_a_month_was_closed_gives_no_score(live, tmp_path):
    august(live, {9})
    ghats(live, tmp_path)
    issue_log.log_dir(live, "local").rename(tmp_path / "old")
    august(live, {9, 12})
    assert "no longer holds the line" in score(live, tmp_path)["why"]


def test_a_late_report_cannot_pull_a_miss_into_a_closed_month(live, tmp_path):
    august(live, {9, 20})
    miss = (day(31), 11.55, 76.15, "miss", 1)
    ghats(live, tmp_path)
    late = september(live, tmp_path, [*SLIDE, miss, (day(30), 11.55, 76.15, "vague", 20)])
    assert late["slides"] == 2


END = (day(30), 11.55, 76.15, "end", 1)
MISS = (day(31), 11.55, 76.15, "miss", 1)


def close_august(live, tmp_path, rows):
    august(live, {9, 20})
    ghats(live, tmp_path, rows)


@pytest.mark.parametrize("changed", [[(day(40), *END[1:])], [(day(30), 11.55, 76.15, "end/", 1)], [END]], ids=["re-dated", "renamed", "as it was"])
def test_a_counted_landslide_is_not_counted_again(live, tmp_path, changed):
    close_august(live, tmp_path, [END])
    companion = [] if changed[0][0] == day(40) else [(day(31), 11.55, 76.15, "next day", 1)]
    assert september(live, tmp_path, changed + companion)["slides"] == 1


@pytest.mark.parametrize(("counted", "corrected"), [((day(9), 11.55, 76.15, "a", 1), (day(30), 11.55, 76.15, "a", 1)),
                                                    ((day(30), 12.55, 75.75, "a", 1), (day(30), 11.55, 76.15, "a", 1))], ids=["re-dated", "moved"])
def test_a_correction_in_a_closed_month_cannot_take_in_a_miss_of_the_next(live, tmp_path, counted, corrected):
    close_august(live, tmp_path, [counted])
    assert september(live, tmp_path, [corrected, MISS])["slides"] == 2


def test_another_landslide_with_the_same_source_and_place_name_counts(live, tmp_path):
    close_august(live, tmp_path, SLIDE)
    assert september(live, tmp_path, [*SLIDE, (day(45), *SLIDE[0][1:])])["slides"] == 2


def test_a_report_without_an_accuracy_is_kept_as_it_was(live, tmp_path):
    close_august(live, tmp_path, [(*SLIDE[0][:4], "")])
    assert issue_log.closed_months(live)[0]["reports"][0]["accuracy_km"] is None
    assert september(live, tmp_path, [(*SLIDE[0][:4], ""), MISS])["slides"] == 2


def test_the_page_says_when_a_month_was_closed_and_who_collects_the_reports(live, tmp_path):
    august(live, {9})
    result = judge(live, tmp_path, SLIDE, CLOSED, close=True)
    page = A.markdown(result)
    assert "Closed: 2026-08 on 2026-10-01." in page and result["running_score"]["head"] in page
    assert "two regions are two chances" in page and "collects the reports itself" in page and "can be replaced as a whole" in page


def test_imported_lines_do_not_count_and_the_score_starts_with_the_first_line_written_in_time(live, tmp_path, monkeypatch):
    real = issue_log.append
    monkeypatch.setattr(issue_log, "append", lambda *a, **k: real(*a, **k, kind=issue_log.IMPORTED))
    august(live, {9}, skip=range(15, 31))
    assert score(live, tmp_path)["score"] is None
    monkeypatch.undo()
    august(live, {20}, skip=range(15))
    result = score(live, tmp_path, [*SLIDE, (day(20), 11.55, 76.15, "b", 1)])
    assert result["since"] == day(15).isoformat() and result["score"]["western_ghats"]["slides"] == 1


def test_a_log_that_does_not_verify_gives_no_score(live, tmp_path):
    august(live, {9})
    path = issue_log.log_dir(live, "local") / issue_log.LOG_FILE
    path.write_text(path.read_text(encoding="utf-8").replace('"total_violations"', '"Total_violations"', 1).replace("2026-08-05T06", "2026-08-05T05", 1), encoding="utf-8")
    result = judge(live, tmp_path, SLIDE, CLOSED)
    assert result["running_score"]["score"] is None and "No score: the issue log of local does not verify." in A.markdown(result)


def test_two_reports_of_one_slide_count_on_the_earlier_day_however_well_they_are_located(live, tmp_path):
    values = set()
    for name, first, second in (("x", 4, 5), ("y", 5, 4)):
        august(tmp_path / name, {9})
        rows = [(day(9), 11.55, 76.15, "a", first), (day(10), 11.55, 76.15, "b", second)]
        values.add(ghats(tmp_path / name, tmp_path, rows)["score"])
    assert len(values) == 1 and values.pop() > 1


def test_a_changed_level_file_is_a_problem_and_a_missing_message_file_is_left_to_the_log_check(live, tmp_path):
    publish(live, day(0), {0: 1})
    log = issue_log.log_dir(live, "local") / issue_log.LOG_FILE
    entry = issue_log.entries(live, "local")[0]
    entry["messages"] = [{"file": "cap/a.xml", "sha256": "0"}]
    entry["hash"] = issue_log.entry_hash(entry)
    log.write_text(json.dumps(entry) + "\n", encoding="utf-8")
    assert "cap/a.xml is missing" in issue_log.verify(live, "local")["problems"][0]
    assert judge(live, tmp_path, [], day(0))["log"][0]["problems"] == []
    (log.parent / entry["snapshot"]["file"]).write_bytes(b"other")
    assert "differs from its checksum" in issue_log.verify(live, "local", messages=False)["problems"][0]
