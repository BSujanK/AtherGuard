"""scripts/cloud_gate.py: what a started run of the daily workflow does, by the clock."""
import importlib.util
from datetime import datetime, timedelta
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "cloud_gate.py"
spec = importlib.util.spec_from_file_location("cloud_gate", SCRIPT)
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


def at(clock):
    return datetime.fromisoformat(f"2026-12-21T{clock}:00+05:30")


@pytest.mark.parametrize("clock, older, relay, expected", [
    ("01:36", 0, False, "hour"),          # the only start of 21 December before the evening
    ("01:36", 1, False, "stop"),
    ("02:37", 1, True, "hour"),           # the run that started the relay is still ending
    ("09:29", 0, False, "hour"),
    ("09:30", 0, False, "sleep"),
    ("10:59", 1, True, "sleep"),
    ("11:00", 1, False, "run"),
    ("23:44", 0, False, "run"),
])
def test_a_scheduled_run(clock, older, relay, expected):
    event = "workflow_dispatch" if relay else "schedule"
    assert gate.decide(at(clock), event, True, relay, older) == expected


def test_a_run_started_by_hand_goes_ahead_and_a_schedule_that_is_off_does_not():
    assert gate.decide(at("03:00"), "workflow_dispatch", False, False, 2) == "run"
    assert gate.decide(at("12:00"), "schedule", False, False, 0) == "stop"
    assert gate.decide(at("12:00"), "workflow_dispatch", False, True, 0) == "stop"


def test_the_relay_ends_at_the_run_time_from_any_start():
    for minute in range(gate.RUN_AT):
        now, relay = at("00:00") + timedelta(minutes=minute), False
        while (what := gate.decide(now, "workflow_dispatch" if relay else "schedule", True, relay, 0)) == "hour":
            now, relay = now + timedelta(minutes=62), True                # the timer and the start of the next run
        assert what == "sleep" and now < at("11:00")


def test_the_run_date_is_the_day_the_gate_saw(tmp_path, monkeypatch):
    slept = []
    monkeypatch.setattr(gate, "datetime", type("Clock", (datetime,), {"now": classmethod(lambda cls, tz: at("10:30"))}))
    monkeypatch.setattr(gate.time, "sleep", slept.append)
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "out"))
    monkeypatch.setenv("EVENT", "schedule")
    monkeypatch.setenv("ENABLED", "true")
    monkeypatch.delenv("RELAY", raising=False)
    monkeypatch.delenv("OLDER_RUNS", raising=False)
    assert gate.main() == 0 and slept == [1800.0]
    assert (tmp_path / "out").read_text().splitlines()[:2] == ["do=run", "date=2026-12-21"]
