"""The adopted year-round treatment in the live run (live.year_round): uncertain_high off in October-December only."""
import hashlib
import json
from datetime import date, datetime, time, timezone

import pandas as pd
import pytest

from aetherguard.live import run as live_run
from aetherguard.live import year_round as yr

import live_run_helpers as H

REGION_CARD = {"alert_levels": {
    "watch": {"raw": 1.0, "risk": 0.2, "risk_by_region": {"himalaya": 0.4, "western_ghats": 0.2}},
    "warning": {"raw": 2.0, "risk": 0.5, "risk_by_region": {"himalaya": 0.6, "western_ghats": 0.5}},
    "emergency": {"raw": 3.0, "risk": 0.8, "risk_by_region": {"himalaya": 0.9, "western_ghats": 0.8}}}}
SEASONS = {"monsoon": ([6, 7, 8, 9], True), "post_monsoon": ([10, 11, 12], False), "rest": ([1, 2, 3, 4, 5], True)}


def write_treatment(tmp_path, adopt=True, scale=1.0, tamper=False) -> dict:
    """A treatment file and a criterion naming its hash; returns the `year_round` block."""
    doc = {"version": 1, "seasons": {s: {"months": m, "scale": scale if s == "post_monsoon" else 1.0, "uncertain_high": u,
                                         "thresholds": {}} for s, (m, u) in SEASONS.items()}}
    levels = tmp_path / "levels_year_round.json"
    levels.write_text(json.dumps(doc), encoding="utf-8")
    sha = hashlib.sha256(levels.read_bytes()).hexdigest()
    criterion = tmp_path / "phase8_year_round.json"
    criterion.write_text(json.dumps({"heldout_criterion": {"treatment_document_sha256": sha},
                                     "heldout": {"decision": {"adopt": adopt}}}), encoding="utf-8")
    if tamper:
        levels.write_text(json.dumps(doc) + " ", encoding="utf-8")
    return {"enabled": True, "levels": str(levels), "criterion": str(criterion)}


def test_no_block_or_disabled_means_no_treatment(tmp_path):
    assert yr.load({}) is None and yr.load({"year_round": {"enabled": False}}) is None
    assert yr.day_record(None, date(2026, 10, 1)) == {"enabled": False}


def test_the_adopted_file_switches_uncertain_high_off_in_october_to_december_only(tmp_path):
    treatment = yr.load({"year_round": write_treatment(tmp_path)})
    assert [treatment.uncertain_high(date(2026, m, 15)) for m in range(1, 13)] == [m not in (10, 11, 12) for m in range(1, 13)]
    record = yr.day_record(treatment, date(2026, 11, 3))
    assert record["season"] == "post_monsoon" and record["uncertain_high"] is False
    assert yr.lead0_config(H.ALERT_CONFIG, record).uncertain_percentile is None
    july = yr.day_record(treatment, date(2026, 7, 3))
    assert yr.lead0_config(H.ALERT_CONFIG, july) is H.ALERT_CONFIG


@pytest.mark.parametrize("change, message", [({"tamper": True}, "sha256"), ({"adopt": False}, "did not adopt"),
                                             ({"scale": 1.5}, "scales the thresholds")])
def test_a_changed_unadopted_or_scaling_file_stops_the_run(tmp_path, change, message):
    with pytest.raises(yr.YearRoundError, match=message):
        yr.load({"year_round": write_treatment(tmp_path, **change)})


def bound_model():
    """Every cell at point risk 0.1 (below every Watch) with an upper bound of 0.25, which reaches the Western Ghats
    Watch (0.2) and not the Himalayan one (0.4): uncertain_high raises the two Ghats cells to Watch."""
    from aetherguard.hazard.calibration import RegionCalibrator
    model = H.tiny_model()
    model.card = REGION_CARD
    model.region_calibrator = RegionCalibrator({}, model.calibrator)
    model.score = lambda frame: pd.DataFrame({"risk": 0.1, "risk_lo": 0.1, "risk_hi": 0.25, "risk_per_100k": 1e4},
                                             index=frame.index)
    return model


def run_on(tmp_path, day: date) -> tuple[dict, pd.DataFrame]:
    cfg = H.make_cfg(tmp_path / day.isoformat(), year_round=write_treatment(tmp_path))
    now = datetime.combine(day, time(5, 30), tzinfo=timezone.utc)
    summary = live_run.run_day(day, cfg, deps=H.make_deps(sources=H.healthy_sources(day), model=bound_model(),
                                                          thresholds=None, now=lambda: now))
    return summary, pd.read_parquet(live_run.live_root(cfg) / day.isoformat() / "alerts.parquet")


def test_an_october_day_publishes_no_uncertain_high_raise_and_a_july_day_still_does(tmp_path):
    ghats = set(H.tiny_cells().query("region == 'western_ghats'")["cell_id"])
    july, july_alerts = run_on(tmp_path, date(2026, 7, 15))
    assert july["year_round"]["uncertain_high"] is True
    raised = july_alerts[july_alerts["uncertain_high"]]
    assert set(raised["cell_id"]) == ghats and (raised["level"] == 1).all()
    assert raised["reason_codes"].str.contains("uncertain_high").all()
    october, october_alerts = run_on(tmp_path, date(2026, 10, 15))
    assert october["year_round"] == {**october["year_round"], "enabled": True, "season": "post_monsoon",
                                     "uncertain_high": False}
    assert not october_alerts["uncertain_high"].any() and (october_alerts["level"] == 0).all()
    assert not october_alerts["reason_codes"].str.contains("uncertain_high").any()
    for summary in (july, october):
        assert summary["audit"]["total_violations"] == 0, summary["audit"]["violations"]


def test_the_audit_flags_a_raise_the_treatment_forbids(tmp_path):
    """An October day published with uncertain_high on is caught when its run.json says the treatment switched it off."""
    from aetherguard.live import audit
    october = date(2026, 10, 15)
    cfg = H.make_cfg(tmp_path / "x")
    now = datetime.combine(october, time(5, 30), tzinfo=timezone.utc)
    deps = H.make_deps(sources=H.healthy_sources(october), model=bound_model(), thresholds=None, now=lambda: now)
    summary = live_run.run_day(october, cfg, deps=deps)
    assert summary["year_round"] == {"enabled": False} and summary["audit"]["total_violations"] == 0
    run_dir = live_run.live_root(cfg) / october.isoformat()
    forged = {**summary, "year_round": {"enabled": True, "season": "post_monsoon", "uncertain_high": False}}
    context = audit.context_from_config(cfg, rescore=True, model=deps.model, alert_config=deps.alert_config)
    result = audit.audit_day(run_dir, live_run.load_post_rules(cfg, deps), forged, context)
    assert result["violations"]["reproducible"] > 0
