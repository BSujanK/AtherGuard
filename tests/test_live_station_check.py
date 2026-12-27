"""What weather stations measured beside the satellite (live/station_check.py): the bulletins read, the totals, the radius, the
API's nearest station, and that no level changes or run fails because of it."""
import json
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest

from aetherguard.ingest import synop_store as store
from aetherguard.live import run as live_run
from aetherguard.live import station_check
from aetherguard.serve import dash_api

import live_run_helpers as H

NOW = datetime(H.DAY.year, H.DAY.month, H.DAY.day, 5, 30, tzinfo=timezone.utc)
KATHMANDU = H.POINTS["kathmandu"][:2]


def bulletin(*reports: str) -> str:
    return f"SNIN20 DEMS {H.DAY:%d}0300\nAAXX {H.DAY:%d}031\n" + "\n".join(f"{r}=" for r in reports) + "\n"


def ring(files: dict[str, tuple[datetime, str | Exception]]):
    """A fake of the bulletin ring: url -> bytes; `asked` lists the files read."""
    asked = []

    def fetch(url: str) -> bytes:
        name = url.removeprefix(store.RING_URL)
        if name == "ls-l":
            return "\n".join(f"-rw-r--r-- 1 a b 900 {t:%b %d %H:%M} {n}" for n, (t, _) in files.items()).encode()
        asked.append(name)
        if isinstance(files[name][1], Exception):
            raise files[name][1]
        return files[name][1].encode()

    fetch.asked = asked
    return fetch


REPORTS = bulletin("44454 11570 40000 10200 20180 30100 40100 60344", "42379 31570 40000 10200 20180 30100 40100",
                   "42382 41570 40000 10200 20180 30100 40100")


def config(tmp_path, stations=None, **block) -> dict:
    cfg = H.make_cfg(tmp_path)
    table = stations or [("44454", "Kathmandu Airport", KATHMANDU[0] + 0.02, KATHMANDU[1], 1337.0),
                         ("42379", "Gorakhpur", 26.75, 83.367, 77.0), ("42382", "Silent", 27.5, 84.0, np.nan)]
    tmp_path.mkdir(exist_ok=True)
    path = tmp_path / "stations.csv"
    pd.DataFrame(table, columns=["wmo", "name", "lat", "lon", "elev_m"]).to_csv(path, index=False)
    cfg["station_check"].update({"enabled": True, "stations": str(path), **block})
    return cfg


def run_with(tmp_path, fetch, **block):
    cfg = config(tmp_path, **block)
    summary = live_run.run_day(H.DAY, cfg, deps=H.make_deps(station_fetch=fetch, now=lambda: NOW))
    return summary, live_run.live_root(cfg) / H.DAY.isoformat()


def test_a_total_is_measured_reported_dry_or_missing_and_never_guessed(tmp_path):
    summary, run_dir = run_with(tmp_path, ring({"sn.0001.txt": (NOW - timedelta(hours=2), REPORTS)}))
    record = summary["station_check"]
    assert (record["status"], record["stations"], record["stations_with_total"]) == ("ok", 3, 2)
    rows = {s["name"]: s for s in json.loads((run_dir / station_check.FILE).read_text(encoding="utf-8"))["stations"]}
    assert (rows["Kathmandu Airport"]["measured_mm"], rows["Kathmandu Airport"]["how"]) == (34.0, "24h_group")
    assert (rows["Gorakhpur"]["measured_mm"], rows["Gorakhpur"]["how"]) == (0.0, "ir3_zero")       # "no rain", in so many words
    assert (rows["Silent"]["measured_mm"], rows["Silent"]["how"], rows["Silent"]["elev_m"]) == (None, "ir4_not_observed", None)


def test_the_satellite_value_is_the_rain_the_model_read_at_the_station(tmp_path):
    _, run_dir = run_with(tmp_path, ring({"sn.0001.txt": (NOW - timedelta(hours=2), REPORTS)}))
    row = json.loads((run_dir / station_check.FILE).read_text(encoding="utf-8"))["stations"][0]
    features = pd.read_parquet(run_dir / "features_D0.parquet")
    cell = int(station_check.latlon_to_cell(*KATHMANDU))
    assert row["satellite_mm"] == pytest.approx(features.set_index("cell_id").loc[cell, "irain_acc_1"], abs=0.05)


def test_only_files_written_after_the_day_ended_and_before_the_run_are_read(tmp_path):
    end = datetime(H.DAY.year, H.DAY.month, H.DAY.day, 3, tzinfo=timezone.utc)
    fetch = ring({"sn.0001.txt": (end - timedelta(hours=1), REPORTS), "sn.0002.txt": (end + timedelta(minutes=9), REPORTS),
                  "sn.0003.txt": (NOW + timedelta(minutes=5), REPORTS)})
    run_with(tmp_path, fetch)
    assert fetch.asked == ["sn.0002.txt"]


def test_an_unreadable_file_and_a_spent_budget_are_counted(tmp_path):
    files = {"sn.0001.txt": (NOW - timedelta(hours=2), REPORTS), "sn.0002.txt": (NOW - timedelta(hours=1), OSError("gone"))}
    assert run_with(tmp_path, ring(files))[0]["station_check"]["files"] == {"listed": 2, "read": 1, "failed": 1, "not_read": 0}
    reports, files = station_check.fetch_reports(H.DAY, NOW, -1.0, ring(files))
    assert reports == [] and files["not_read"] == 2


def test_the_levels_are_the_same_with_the_check_on_off_failed_or_too_late(tmp_path):
    def down(url):
        raise ConnectionError("no route")
    good = ring({"sn.0001.txt": (NOW - timedelta(hours=2), REPORTS)})
    cases = {"ok": (good, {}), "disabled": (good, {"enabled": False}), "failed": (down, {}), "unavailable": (good, {"ring_hours": 1})}
    tables = []
    for status, (fetch, block) in cases.items():
        summary, run_dir = run_with(tmp_path / status, fetch, **block)
        assert summary["station_check"]["status"] == status
        assert (run_dir / station_check.FILE).exists() == (status == "ok") == (station_check.FILE in summary["files"])
        tables.append(pd.read_parquet(run_dir / "alerts.parquet"))
    for other in tables[1:]:
        pd.testing.assert_frame_equal(tables[0], other)


def test_the_api_names_the_nearest_station_with_a_total_and_says_whether_it_is_near_enough(tmp_path):
    _, run_dir = run_with(tmp_path, ring({"sn.0001.txt": (NOW - timedelta(hours=2), REPORTS)}))
    detail = dash_api.station_check_detail(run_dir.parent, H.DAY.isoformat(), *KATHMANDU)
    assert (detail["station"], detail["measured_mm"], detail["near"]) == ("Kathmandu Airport", 34.0, True)
    assert detail["km"] == pytest.approx(2.2, abs=0.1)
    far = dash_api.station_check_detail(run_dir.parent, H.DAY.isoformat(), 27.5, 84.0)     # on the silent station
    assert (far["station"], far["near"], far["radius_km"]) == ("Gorakhpur", False, 25.0)
    assert dash_api.station_check_detail(run_dir.parent, "2020-01-01", *KATHMANDU) is None
