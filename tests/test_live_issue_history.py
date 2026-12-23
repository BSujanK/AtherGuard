"""The thresholds a run recorded are the ones its day is judged by later."""
import json
from datetime import date, timedelta

import pandas as pd

from aetherguard.alerts import levels as lv
from aetherguard.live import run as live_run

DAY = date(2026, 12, 23)
POOLED = lv.Thresholds(0.1, 0.2, 0.3, "card")


def write_day(root, back, model):
    folder = root / (DAY - timedelta(days=back)).isoformat()
    folder.mkdir()
    (folder / "alerts.parquet").write_bytes(b"")
    (folder / "run.json").write_text(json.dumps({"model": model}), encoding="utf-8")


def test_the_thresholds_of_the_previous_days_come_from_their_own_run_records(tmp_path):
    regional = lv.RegionThresholds({"himalaya": lv.Thresholds(0.4, 0.5, 0.6, "h")}, POOLED)
    write_day(tmp_path, 1, {"thresholds": POOLED.to_dict(), "thresholds_by_region": regional.to_dict()})
    write_day(tmp_path, 2, {"thresholds": POOLED.to_dict(), "thresholds_by_region": None})
    write_day(tmp_path, 3, None)                       # a record from before thresholds were kept
    write_day(tmp_path, 5, {"thresholds": POOLED.to_dict()})      # behind a gap: not part of the history
    found = live_run.previous_thresholds(tmp_path, DAY, 7)
    assert found == {pd.Timestamp("2026-12-22"): regional, pd.Timestamp("2026-12-21"): POOLED}
