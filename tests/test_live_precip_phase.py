"""The snow share of the last 7 days' precipitation (live/precip_phase.py, stage 6b): the weights, the phase of each day
from the run that supplied its rain, UTC day D, the NaN rules, and that no level changes or run fails because of it."""
from datetime import timedelta

import numpy as np
import pandas as pd
import pytest

from aetherguard.grid import latlon_to_cell
from aetherguard.live import bulletin, precip_phase
from aetherguard.live import run as live_run

import live_run_helpers as H

KATHMANDU = int(latlon_to_cell(*H.POINTS["kathmandu"][:2]))
FAR_RAIN_MM = H.LIGHT_MM                     # Kathmandu is far from the heavy rain: 2 mm on every Late and Early day
TAIL_MM = 8 * 0.5                            # FakeGfs: 0.5 mm in 00-03 UTC, which stands for 4 mm on UTC day D


class FakePhaseStore:
    """A phase store: `percent` on each day of `days`; `update` records what it was asked for and adds nothing."""

    def __init__(self, days, percent: float) -> None:
        self.days, self.percent = set(days), percent
        self.asked: list[list] = []

    def dates(self):
        return sorted(self.days)

    def update(self, days) -> dict:
        self.asked.append(list(days))
        return {}

    def gather(self, rows, cols, first_day, length) -> np.ndarray:
        out = np.full((np.asarray(rows).size, length), np.nan, dtype=np.float32)
        for k in range(length):
            if first_day + timedelta(days=k) in self.days:
                out[:, k] = self.percent
        return out


def stores(late_percent=100.0, early_percent=0.0, late_days=None, early_days=None) -> dict:
    window = H.span(H.DAY - timedelta(days=7), H.DAY - timedelta(days=1))
    return {"late": FakePhaseStore(window[:-1] if late_days is None else late_days, late_percent),
            "early": FakePhaseStore(window[-1:] if early_days is None else early_days, early_percent)}


def run_with(tmp_path, phase_stores, enabled=True, **deps):
    cfg = H.make_cfg(tmp_path)
    cfg["precip_phase"]["enabled"] = enabled
    summary = live_run.run_day(H.DAY, cfg, deps=H.make_deps(phase_stores=phase_stores, **deps))
    return cfg, summary, live_run.live_root(cfg) / H.DAY.isoformat()


def kathmandu_row(run_dir) -> pd.Series:
    table = pd.read_parquet(run_dir / precip_phase.FILE)
    return table[table["cell_id"] == KATHMANDU].iloc[0]


def test_the_weights_give_the_models_seven_day_total_and_the_liquid_part_of_it():
    x = np.zeros((2, 8))
    x[0, 0], x[0, 7] = 8.0, 8.0           # D-7 weighs 0.875 and D 0.125
    x[1, 1:7] = 1.0                       # D-6..D-1 weigh 1
    p = np.full((2, 8), 100.0)
    p[0, 0] = 0.0                         # the D-7 rain fell as snow
    acc, liquid, share = precip_phase.compute(x, p, min_acc_mm=1.0)
    assert acc == pytest.approx([8 * 0.875 + 8 * 0.125, 6.0])
    assert liquid == pytest.approx([8 * 0.125, 6.0])
    assert share == pytest.approx([1 / 8, 1.0])


def test_a_share_needs_enough_rain_and_a_phase_for_every_rainy_day():
    x = np.full((4, 8), 1.0)
    p = np.full((4, 8), 50.0)
    x[0] = 0.1                            # 0.8 mm in all: under the minimum
    p[1, 3] = np.nan                      # a rainy day without a phase
    x[2, 3], p[2, 3] = 0.0, np.nan        # a dry day without a phase does not matter
    x[3, 2] = np.nan                      # a missing rain day: the total itself is missing
    acc, liquid, share = precip_phase.compute(x, p, min_acc_mm=1.0)
    assert np.isnan(share[[0, 1, 3]]).all() and share[2] == pytest.approx(0.5)
    assert np.isfinite(acc[[0, 1, 2]]).all() and np.isnan(acc[3]) and np.isnan(liquid[[1, 3]]).all()


def test_each_day_takes_the_phase_of_the_run_that_supplied_its_rain_and_day_d_takes_the_phase_of_d_minus_1(tmp_path):
    _, summary, run_dir = run_with(tmp_path, stores(late_percent=100.0, early_percent=0.0))
    record = summary["precip_phase"]
    late_days = 0.875 * FAR_RAIN_MM + 5 * FAR_RAIN_MM          # D-7..D-2 are Late and liquid; D-1 (Early) and D are snow
    total = late_days + FAR_RAIN_MM + 0.125 * TAIL_MM
    row = kathmandu_row(run_dir)
    assert row["acc_7"] == pytest.approx(total) and row["liquid_7"] == pytest.approx(late_days)
    assert row["liquid_share_7"] == pytest.approx(late_days / total)
    assert record["status"] == "ok" and record["day_d_phase_from"] == (H.DAY - timedelta(days=1)).isoformat()
    assert record["products"][(H.DAY - timedelta(days=2)).isoformat()] == "late"
    assert record["products"][(H.DAY - timedelta(days=1)).isoformat()] == "early"


def test_the_total_agrees_with_the_irain_acc_7_the_model_read(tmp_path):
    _, summary, _ = run_with(tmp_path, stores())
    assert summary["precip_phase"]["acc_check_max_abs_mm"] < 1e-3


def test_only_the_missing_days_of_each_run_are_fetched(tmp_path):
    window = H.span(H.DAY - timedelta(days=7), H.DAY - timedelta(days=3))        # Late lacks D-2; Early lacks D-1
    phase = stores(late_days=window, early_days=[])
    run_with(tmp_path, phase)
    assert phase["late"].asked == [[H.DAY - timedelta(days=2)]]
    assert phase["early"].asked == [[H.DAY - timedelta(days=1)]]


def test_a_rainy_day_without_a_phase_leaves_the_share_empty_but_keeps_the_total(tmp_path):
    late_days = H.span(H.DAY - timedelta(days=7), H.DAY - timedelta(days=2))
    _, summary, run_dir = run_with(tmp_path, stores(late_days=[d for d in late_days if d != H.DAY - timedelta(days=5)]))
    row = kathmandu_row(run_dir)
    assert np.isnan(row["liquid_share_7"]) and row["acc_7"] > 0
    assert summary["precip_phase"]["cells_with_share"] == 0 and summary["leads"]["0"]["published"]


def test_cells_that_are_mostly_snow_are_counted_by_level(tmp_path):
    _, summary, run_dir = run_with(tmp_path, stores(late_percent=20.0, early_percent=20.0))
    levels = summary["leads"]["0"]["levels"]
    by_level = summary["precip_phase"]["by_level"]
    assert kathmandu_row(run_dir)["liquid_share_7"] == pytest.approx(0.2)
    for name in ("Watch", "Warning", "Emergency"):
        assert by_level[name]["cells"] == levels[name]
        assert by_level[name]["mostly_snow"] == by_level[name]["with_share"]
    assert sum(by_level[name]["cells"] for name in by_level) >= 1


def test_the_levels_are_the_same_with_the_step_on_off_or_failed(tmp_path):
    class Broken(FakePhaseStore):
        def update(self, days):
            raise ConnectionError("NASA is down")
    broken = {"late": Broken([], 100.0), "early": Broken([], 0.0)}
    outputs = {}
    for name, (enabled, phase) in {"on": (True, stores()), "off": (False, stores()), "failed": (True, broken)}.items():
        _, summary, run_dir = run_with(tmp_path / name, phase, enabled)
        outputs[name] = (summary, pd.read_parquet(run_dir / "alerts.parquet"))
    pd.testing.assert_frame_equal(outputs["on"][1], outputs["off"][1])
    pd.testing.assert_frame_equal(outputs["failed"][1], outputs["off"][1])
    assert [outputs[n][0]["precip_phase"]["status"] for n in ("on", "off", "failed")] == ["ok", "disabled", "failed"]


def test_a_failure_is_recorded_and_leaves_no_file(tmp_path):
    class Broken(FakePhaseStore):
        def update(self, days):
            raise ConnectionError("NASA is down")
    _, summary, run_dir = run_with(tmp_path, {"late": Broken([], 100.0), "early": Broken([], 0.0)})
    assert summary["precip_phase"]["status"] == "failed" and "ConnectionError" in summary["precip_phase"]["reason"]
    assert not (run_dir / precip_phase.FILE).exists() and precip_phase.FILE not in summary["files"]
    assert summary["leads"]["0"]["published"] and (run_dir / "run.json").is_file()


def test_a_disabled_step_builds_no_store(tmp_path, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("a phase store was built")
    monkeypatch.setattr(precip_phase, "PhaseStore", forbidden)
    _, summary, run_dir = run_with(tmp_path, None, enabled=False)
    assert summary["precip_phase"]["status"] == "disabled" and not (run_dir / precip_phase.FILE).exists()


def test_the_bulletin_line_appears_only_when_the_step_succeeded(tmp_path):
    cfg, summary, _ = run_with(tmp_path / "ok", stores(late_percent=20.0, early_percent=20.0))
    text = (live_run.project_path(cfg["report_dir"]) / f"{H.DAY}.md").read_text(encoding="utf-8")
    assert "Snow share of the last 7 days' precipitation" in text and "count snow as rain" in text
    high = [summary["precip_phase"]["by_level"][n] for n in ("Warning", "Emergency")]
    known = sum(h["with_share"] for h in high)
    assert known >= 1 and f"{known} of {known} Warning and Emergency cells" in text
    assert bulletin.precip_phase_line({"precip_phase": {"status": "failed", "reason": "x"}}) == []
    assert bulletin.precip_phase_line({}) == []
