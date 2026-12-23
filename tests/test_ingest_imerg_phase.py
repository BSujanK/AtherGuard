"""IMERG liquid-probability store: orientation, fill handling, day check, resume, manifest, status.

Offline. The subset files are synthetic netCDF in the (time, lon, lat) layout of `ingest.imerg`; discovery and the
download are replaced where a test is about the store and not about the file.
"""
import json
from datetime import date, timedelta

import numpy as np
import pytest
import xarray as xr

from aetherguard.http import DownloadError
from aetherguard.ingest import imerg_phase
from aetherguard.ingest.imerg import NOT_ATTEMPTED, Granule, ImergFormatError
from aetherguard.ingest.imerg_phase import NO_DATA, PhaseStore, read_day
from aetherguard.manifest import Manifest

ROWS, COLS = 280, 260
FILL = -9999.900390625


def make_field(value=50.0, plants=()):
    field = np.full((ROWS, COLS), value, dtype=np.float32)
    for row, col, planted in plants:
        field[row, col] = planted
    return field


def write_subset(path, day, field, day_stamp=None):
    """Write `field` (rows, cols) as the Hyrax subset: variable `probabilityLiquidPrecipitation` (time, lon, lat)."""
    lat = np.round(8.05 + 0.1 * np.arange(ROWS), 6)
    lon = np.round(72.05 + 0.1 * np.arange(COLS), 6).astype(np.float32)
    coords = {"time": [np.datetime64(day_stamp or day, "ns")], "lon": lon, "lat": lat}
    da = xr.DataArray(field.T[None].astype(np.float32), dims=("time", "lon", "lat"), coords=coords,
                      attrs={"units": "percent"})
    da.encoding["_FillValue"] = np.float32(FILL)
    ds = xr.Dataset({"probabilityLiquidPrecipitation": da})
    ds.to_netcdf(path, engine="h5netcdf")
    ds.close()


def days_from(start, n):
    return [start + timedelta(d) for d in range(n)]


def granule(day):
    return Granule(day=day, file_name=f"3B-DAY-E.MS.MRG.3IMERG.{day:%Y%m%d}-S000000-E235959.V07C.nc4",
                   version="V07C", opendap_url=f"https://example.invalid/granules/{day:%Y%m%d}", updated="")


@pytest.fixture
def source(monkeypatch):
    """Replace CMR and the download: `source.fields[day]` is what a fetch returns; `source.fetched` lists the fetches."""
    class Source:
        fields: dict = {}
        fetched: list = []
        fail: set = set()
        crash: set = set()
    Source.fields, Source.fetched, Source.fail, Source.crash = {}, [], set(), set()

    def discover(run, first, last):
        return {d: granule(d) for d in Source.fields if first <= d <= last}

    def fetch(self, granule, sessions, scratch, scratch_manifest):
        Source.fetched.append(granule.day)
        if granule.day in Source.crash:
            raise RuntimeError("process killed")
        if granule.day in Source.fail:
            raise DownloadError("HTTP 503", retriable=True)
        return Source.fields[granule.day]

    monkeypatch.setattr(imerg_phase, "discover", discover)
    monkeypatch.setattr(PhaseStore, "_fetch", fetch)
    return Source


@pytest.fixture
def make_store(isolated_data_root):
    def build(run="early"):
        processed = isolated_data_root / "processed" / "rain"
        return PhaseStore(processed, run, manifest=Manifest(isolated_data_root.parent / "manifest.jsonl",
                                                            isolated_data_root))
    return build


def stored(value=50, plants=()):
    field = np.full((ROWS, COLS), value, dtype=np.uint8)
    for row, col, planted in plants:
        field[row, col] = planted
    return field


def write_precip_index(root, run, days):
    """The precipitation store's index, reduced to the keys `ImergStore` reads."""
    years = {}
    for day in days:
        entry = years.setdefault(str(day.year), {"present": [], "versions": {}, "missing": [], "failed": []})
        entry["present"].append(day.isoformat())
        entry["versions"][day.isoformat()] = "V07C"
    path = root / "processed" / "rain" / f"imerg_{run}_index.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"years": years}), encoding="utf-8")


# ------------------------------------------------------------------------------------------ reading one file

def test_read_day_transposes_the_lon_major_file_into_lat_lon_order(tmp_path):
    day = date(2026, 12, 8)
    write_subset(tmp_path / "a.nc4", day, make_field(0.0, [(34, 41, 61.0), (0, 259, 7.0), (279, 0, 9.0)]))
    out = read_day(tmp_path / "a.nc4", day)
    assert out.shape == (ROWS, COLS) and out.dtype == np.uint8
    assert out[34, 41] == 61 and out[0, 259] == 7 and out[279, 0] == 9
    assert out[41, 34] == 0  # the un-transposed index holds nothing


def test_read_day_rounds_and_marks_fill_negative_and_over_100_as_no_data(tmp_path):
    day = date(2026, 12, 8)
    plants = [(1, 1, FILL), (2, 2, -3.0), (3, 3, 100.5), (4, 4, np.nan), (5, 5, 99.6), (6, 6, 0.4), (7, 7, 100.0)]
    write_subset(tmp_path / "a.nc4", day, make_field(50.0, plants))
    out = read_day(tmp_path / "a.nc4", day)
    assert [out[r, r] for r in (1, 2, 3, 4)] == [NO_DATA] * 4
    assert [out[r, r] for r in (5, 6, 7)] == [100, 0, 100]
    assert (out == NO_DATA).sum() == 4


def test_read_day_refuses_the_wrong_day_and_an_all_fill_day(tmp_path):
    day = date(2026, 12, 8)
    write_subset(tmp_path / "a.nc4", day, make_field(), day_stamp=date(2026, 12, 9))
    with pytest.raises(ImergFormatError, match="2026-12-09"):
        read_day(tmp_path / "a.nc4", day)
    write_subset(tmp_path / "b.nc4", day, make_field(FILL))
    with pytest.raises(ImergFormatError, match="no valid"):
        read_day(tmp_path / "b.nc4", day)


def test_read_day_refuses_a_file_without_the_variable(tmp_path):
    day = date(2026, 12, 8)
    write_subset(tmp_path / "a.nc4", day, make_field())
    with xr.open_dataset(tmp_path / "a.nc4", engine="h5netcdf") as ds:
        ds.rename({"probabilityLiquidPrecipitation": "precipitation"}).to_netcdf(tmp_path / "b.nc4", engine="h5netcdf")
    with pytest.raises(ImergFormatError, match="missing"):
        read_day(tmp_path / "b.nc4", day)


def test_subset_url_asks_only_for_the_probability_on_the_domain_box():
    url = imerg_phase.subset_url(granule(date(2026, 12, 8)))
    assert url == (granule(date(2026, 12, 8)).opendap_url + ".dap.nc4?dap4.ce=/probabilityLiquidPrecipitation"
                   "[0][2520:2779][980:1259];/time;/lon[2520:2779];/lat[980:1259]")


# ------------------------------------------------------------------------------------------ the store

def test_gather_gives_percent_and_nan_for_no_data_pixels_and_absent_days(source, make_store):
    days = days_from(date(2026, 12, 30), 3)  # crosses the year boundary
    source.fields = {d: stored(40 + i, [(10, 20, NO_DATA)] if i == 1 else [(10, 20, 100)]) for i, d in enumerate(days)}
    store = make_store()
    assert store.update(days)["added"] == 3
    out = store.gather(np.array([10, 11]), np.array([20, 20]), date(2026, 12, 29), 5)
    assert out.shape == (2, 5) and out.dtype == np.float32
    assert np.isnan(out[:, 0]).all() and np.isnan(out[:, 4]).all()
    assert out[0, 1] == 100 and np.isnan(out[0, 2]) and out[0, 3] == 100
    assert list(out[1, 1:4]) == [40, 41, 42]


def test_the_module_gather_reads_the_default_store_directory(source, make_store, isolated_data_root):
    day = date(2026, 12, 8)
    source.fields = {day: stored(0, [(34, 41, 61)])}
    make_store().update([day])
    out = imerg_phase.gather("early", [34], [41], day, 1)
    assert out.shape == (1, 1) and out[0, 0] == 61


def test_a_killed_run_resumes_at_its_checkpoint_without_refetching_done_days(source, make_store, monkeypatch):
    monkeypatch.setattr(imerg_phase, "CHECKPOINT_EVERY", 2)
    days = days_from(date(2026, 12, 1), 5)
    source.fields = {d: stored(i) for i, d in enumerate(days)}
    source.crash = {days[3]}
    with pytest.raises(RuntimeError, match="killed"):
        make_store().update(days, workers=1)
    assert make_store().dates() == days[:3]
    source.crash, source.fetched = set(), []
    summary = make_store().update(days, workers=1)
    assert source.fetched == days[3:] and summary["already_present"] == 3 and summary["added"] == 2
    assert make_store().gather([0], [0], days[0], 5)[0].tolist() == [0, 1, 2, 3, 4]


def test_days_without_a_granule_are_missing_and_failures_are_listed_and_retried(source, make_store):
    days = days_from(date(2026, 12, 1), 3)
    source.fields = {days[0]: stored(1), days[2]: stored(3)}
    source.fail = {days[2]}
    summary = make_store().update(days)
    assert summary["added"] == 1 and summary["missing"] == [days[1].isoformat()]
    assert summary["failed"] == [days[2].isoformat()] and summary["failure_reasons"] == {"DownloadError": 1}
    source.fail = set()
    assert make_store().update(days)["added"] == 1


def test_repeated_failures_stop_the_run_and_count_the_rest_as_not_attempted(source, make_store, monkeypatch):
    monkeypatch.setattr(imerg_phase, "ABORT_AFTER", 2)
    days = days_from(date(2026, 12, 1), 6)
    source.fields = {d: stored(1) for d in days}
    source.fail = set(days)
    summary = make_store().update(days, workers=1)
    assert len(source.fetched) == 2 and len(summary["failed"]) == 6
    assert summary["failure_reasons"] == {"DownloadError": 2, NOT_ATTEMPTED: 4}


def test_the_arrays_and_index_are_in_the_manifest_and_no_raw_file_is_kept(source, make_store, isolated_data_root):
    days = days_from(date(2026, 12, 1), 3)
    source.fields = {d: stored(1) for d in days}
    make_store().update(days[:2])
    store = make_store()
    store.update(days)
    assert store.manifest.verify() == []
    assert sorted(store.manifest.entries()) == ["processed/rain/imerg_early_pliquid_2026.npy",
                                                "processed/rain/imerg_early_pliquid_index.json"]
    assert sorted(p.name for p in (isolated_data_root / "processed" / "rain").iterdir()) == [
        "imerg_early_pliquid_2026.npy", "imerg_early_pliquid_index.json"]


def test_fetch_decodes_a_download_deletes_it_and_fetches_again_when_the_file_is_the_wrong_day(
        make_store, tmp_path, monkeypatch):
    day = date(2026, 12, 8)
    served = [date(2026, 12, 9), day]  # first a file holding another day, then the right one
    urls = []

    def fake_download(url, dest, manifest, source, licence, **kwargs):
        urls.append(url)
        write_subset(dest, day, make_field(0.0, [(34, 41, 61.0)]), day_stamp=served.pop(0))

    monkeypatch.setattr(imerg_phase, "download", fake_download)
    monkeypatch.setattr(imerg_phase, "BACKOFF_S", 0.0)
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    field = make_store()._fetch(granule(day), imerg_phase._Sessions(), scratch, Manifest(scratch / "m.jsonl", scratch))
    assert field[34, 41] == 61 and len(urls) == 2 and list(scratch.iterdir()) == []


def test_a_corrupt_index_is_refused(make_store):
    store = make_store()
    store.index_path.parent.mkdir(parents=True)
    store.index_path.write_text('{"versions": {"not-a-date": "V07C"}}', encoding="utf-8")
    with pytest.raises(ValueError, match="corrupt"):
        make_store()


# ------------------------------------------------------------------------------------------ CLI

def test_default_days_are_the_precipitation_index_days_from_the_history_start(isolated_data_root):
    listed = [date(2006, 9, 30), date(2006, 10, 1), date(2006, 10, 3), date(2007, 1, 1)]
    write_precip_index(isolated_data_root, "late", listed)
    processed = isolated_data_root / "processed" / "rain"
    assert imerg_phase.resolve_days("late", processed, None, None) == listed[1:]
    assert imerg_phase.resolve_days("late", processed, "2006-10-02", "2006-12-31") == [date(2006, 10, 3)]
    write_precip_index(isolated_data_root, "early", listed)
    assert imerg_phase.resolve_days("early", processed, None, None) == listed
    with pytest.raises(ValueError, match="empty range"):
        imerg_phase.resolve_days("early", processed, "2007-01-02", "2007-01-01")


def test_status_counts_days_missing_against_the_precipitation_index(source, make_store, isolated_data_root, capsys):
    days = days_from(date(2026, 12, 1), 5)
    write_precip_index(isolated_data_root, "early", days)
    source.fields = {d: stored(1) for d in days[:3]}
    make_store().update(days[:3])
    assert imerg_phase.main(["status", "--run", "early"]) == 0
    out = capsys.readouterr().out
    assert "days done 3" in out and "missing against the precipitation index 2 of 5" in out
    assert "first 2026-12-01" in out and "last 2026-12-03" in out and "2026-12-04, 2026-12-05" in out


def test_cli_update_fetches_the_index_days_and_exits_1_when_a_day_fails(source, isolated_data_root, tmp_path, capsys):
    days = days_from(date(2026, 12, 1), 3)
    write_precip_index(isolated_data_root, "early", days)
    source.fields = {d: stored(1) for d in days}
    source.fail = {days[1]}
    argv = ["update", "--run", "early", "--workers", "2", "--manifest", str(tmp_path / "m.jsonl")]
    assert imerg_phase.main(argv) == 1
    captured = capsys.readouterr()
    assert "added 2" in captured.out and "1 failed day(s)" in captured.err
    source.fail = set()
    assert imerg_phase.main(argv) == 0 and "added 1" in capsys.readouterr().out


def test_cli_rejects_more_workers_than_the_politeness_limit(capsys):
    with pytest.raises(SystemExit) as info:
        imerg_phase.main(["update", "--run", "late", "--workers", "7"])
    assert info.value.code == 2 and "--workers" in capsys.readouterr().err
