"""scripts/run_kit.py: what the public run kit holds, what it must never hold, and its checksum verification."""
import importlib.util
import json
import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from aetherguard.features import static_w5

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location("run_kit", SCRIPTS / "run_kit.py")
run_kit = importlib.util.module_from_spec(spec)
sys.modules["run_kit"] = run_kit
spec.loader.exec_module(run_kit)

TOKEN = "hf_not-a-real-token-0123456789"
DAY = date(2026, 12, 5)
FORBIDDEN = ["live/2026-12-05/run.json", "live/2026-12-05/raw/imd_rt/2026-12-04.grd", "raw/imd_rt/2026-12-04.grd",
            "raw/imd/imd_2020.grd", "raw/manual/bipad/events.csv", "processed/places/cell_places.parquet",
            "processed/alerts/replay/live/alerts/2026-12-05.parquet", "processed/labels/events.parquet",
            "processed/splits/positive_cell_days.parquet", "processed/alerts/heldout_seasons/x.parquet"]
NOT_IN_THE_KIT = [*FORBIDDEN, "processed/rain/chirps_2018.npy", "processed/rain/ecmwf_imdday_2026-12-05.npz"]


def write(root, path, content=b"x"):
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)


def static_table(roads=1.5):
    columns = {name: np.linspace(0.1, 0.9, 3) for name in static_w5.STATIC_COLUMNS}
    columns["road_density"] = np.full(3, roads)
    return pd.DataFrame({"cell_id": np.array([1, 2, 3], dtype=np.int64), **columns})


@pytest.fixture
def data(tmp_path):
    """A data tree holding every file of the kit for DAY and, beside them, files the kit must leave out."""
    root = tmp_path / "data"
    for pattern in run_kit.kit_patterns(DAY):
        if pattern.endswith("/*"):
            write(root, pattern[:-2] + "/part.json")
        elif pattern != run_kit.STATIC_TABLE:
            write(root, pattern, pattern.encode())
    (root / run_kit.STATIC_TABLE).parent.mkdir(parents=True, exist_ok=True)
    static_table().to_parquet(root / run_kit.STATIC_TABLE, index=False)
    for path in NOT_IN_THE_KIT:
        write(root, path)
    return root


def test_the_kit_of_a_mid_year_day_holds_both_year_stores_and_the_intensity_days_up_to_the_run_date():
    patterns = run_kit.kit_patterns(date(2026, 6, 15))
    for run in ("late", "early"):
        assert f"processed/rain/imerg_{run}_2025.npy" in patterns and f"processed/rain/imerg_{run}_2026.npy" in patterns
        assert f"processed/rain/imerg_{run}_index.json" in patterns
    days = sorted(p for p in patterns if p.startswith("processed/imerg_intensity/late/"))
    assert days[0] == "processed/imerg_intensity/late/2026/20260601.npz"
    assert days[-1] == "processed/imerg_intensity/late/2026/20260615.npz" and len(days) == 15
    for needed in ("processed/hazard/model_v4_live/*", "processed/integrity/model/*", "processed/rain/forecast_maps.json",
                   "raw/ghcnd/ghcnd-stations.txt", "live/cache/imerg_climatology.npz", run_kit.STATIC_TABLE):
        assert needed in patterns


def test_the_kit_of_early_january_reaches_into_the_previous_year():
    days = [p for p in run_kit.kit_patterns(date(2026, 1, 3)) if p.startswith("processed/imerg_intensity/late/")]
    assert "processed/imerg_intensity/late/2025/20251220.npz" in days
    assert "processed/imerg_intensity/late/2025/20251231.npz" in days
    assert "processed/imerg_intensity/late/2026/20260103.npz" in days
    assert "processed/imerg_intensity/late/2026/20260104.npz" not in days and len(days) == 15


def test_files_the_kit_must_not_hold_never_reach_the_staging_folder(data, tmp_path):
    run_kit.build(DAY, data, tmp_path / "staging")
    staged = {p.relative_to(tmp_path / "staging").as_posix() for p in (tmp_path / "staging").rglob("*") if p.is_file()}
    assert "processed/hazard/model_v4_live/part.json" in staged
    assert staged.isdisjoint(NOT_IN_THE_KIT)


@pytest.mark.parametrize("path", FORBIDDEN)
def test_the_guard_refuses_each_excluded_kind_of_path(path):
    assert run_kit.forbidden(path)


def test_a_forbidden_file_inside_a_kit_folder_stops_the_build(data, tmp_path):
    write(data, "processed/hazard/model_v4_live/heldout_scores.json")
    with pytest.raises(SystemExit, match="heldout_scores"):
        run_kit.build(DAY, data, tmp_path / "staging")


def test_a_personal_path_in_a_text_file_stops_the_build(data, tmp_path):
    write(data, "processed/features/samples/samples_manifest.json", b'{"path": "C:\\\\Users\\\\someone\\\\data"}')
    with pytest.raises(SystemExit, match="samples_manifest"):
        run_kit.build(DAY, data, tmp_path / "staging")


def test_a_missing_early_store_of_the_previous_year_is_tolerated_but_a_missing_model_is_not(data, tmp_path):
    (data / "processed" / "rain" / "imerg_early_2025.npy").unlink()
    run_kit.build(DAY, data, tmp_path / "ok")
    (data / "processed" / "rain" / "imerg_late_2025.npy").unlink()
    with pytest.raises(SystemExit, match="imerg_late_2025.npy"):
        run_kit.build(DAY, data, tmp_path / "refused")


def test_the_road_density_column_is_blank_and_the_table_still_validates(data, tmp_path):
    run_kit.build(DAY, data, tmp_path / "staging")
    out = tmp_path / "staging" / run_kit.STATIC_TABLE
    table = static_w5.static_table(out)
    assert list(table.columns) == ["cell_id", *static_w5.STATIC_COLUMNS]
    assert table["road_density"].isna().all() and table["road_density"].dtype == np.float64
    original = pd.read_parquet(data / run_kit.STATIC_TABLE)
    pd.testing.assert_frame_equal(table.drop(columns="road_density"), original.drop(columns="road_density"))
    assert not original["road_density"].isna().any()


def test_the_manifest_lists_every_staged_file_with_its_checksum(data, tmp_path):
    entries = run_kit.build(DAY, data, tmp_path / "staging")
    manifest = json.loads((tmp_path / "staging" / "MANIFEST.json").read_text(encoding="utf-8"))
    assert manifest["day"] == "2026-12-05" and manifest["files"] == entries
    staged = {p.relative_to(tmp_path / "staging").as_posix() for p in (tmp_path / "staging").rglob("*") if p.is_file()}
    assert staged == {e["path"] for e in entries} | {"MANIFEST.json", "README.md", "LICENSES.md"}
    run_kit.verify_manifest(tmp_path / "staging")


def test_a_corrupted_file_fails_the_verification(data, tmp_path):
    run_kit.build(DAY, data, tmp_path / "staging")
    victim = tmp_path / "staging" / "processed" / "rain" / "forecast_maps.json"
    victim.write_bytes(b"?" * victim.stat().st_size)
    with pytest.raises(SystemExit, match="forecast_maps.json"):
        run_kit.verify_manifest(tmp_path / "staging")


def test_a_missing_file_fails_the_verification(data, tmp_path):
    run_kit.build(DAY, data, tmp_path / "staging")
    (tmp_path / "staging" / "raw" / "ghcnd" / "ghcnd-stations.txt").unlink()
    with pytest.raises(SystemExit, match="ghcnd-stations.txt"):
        run_kit.verify_manifest(tmp_path / "staging")


def test_fetch_downloads_anonymously_into_the_data_folder_and_verifies(data, tmp_path, monkeypatch):
    staging = tmp_path / "staging"
    run_kit.build(DAY, data, staging)
    calls = []

    def fake_download(repo_id, *, local_dir, **kwargs):
        calls.append((repo_id, kwargs))
        for path in staging.rglob("*"):
            if path.is_file():
                target = Path(local_dir) / path.relative_to(staging)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(path.read_bytes())
        damaged = Path(local_dir) / "raw" / "ghcnd" / "ghcnd-stations.txt"
        damaged.write_bytes(b"?" * damaged.stat().st_size)

    monkeypatch.setattr(run_kit, "snapshot_download", fake_download)
    root = tmp_path / "clone"
    with pytest.raises(SystemExit, match="ghcnd-stations.txt"):
        run_kit.main(["fetch", "--root", str(root)])
    assert calls[0][0] == "BSujanK/aetherguard-run-kit" and calls[0][1]["repo_type"] == "dataset"
    assert calls[0][1]["token"] is False
    assert (root / "data" / "processed" / "rain" / "forecast_maps.json").is_file()


def test_publish_creates_a_public_dataset_and_uploads_the_folder_in_one_commit(data, tmp_path, monkeypatch, capsys):
    staging = tmp_path / "staging"
    run_kit.build(DAY, data, staging)
    seen = {"created": [], "uploads": []}

    class FakeApi:
        def create_repo(self, repo_id, **kwargs):
            seen["created"].append((repo_id, kwargs))

        def upload_folder(self, **kwargs):
            seen["uploads"].append(kwargs)

    monkeypatch.setattr(run_kit, "HfApi", FakeApi)
    monkeypatch.setenv("HF_TOKEN", TOKEN)
    assert run_kit.main(["publish", "--dir", str(staging), "--repo", "someone/kit"]) == 0
    assert seen["created"][0][0] == "someone/kit" and seen["created"][0][1]["private"] is False
    assert seen["created"][0][1]["repo_type"] == "dataset"
    assert len(seen["uploads"]) == 1 and Path(seen["uploads"][0]["folder_path"]) == staging
    shown = capsys.readouterr()
    assert TOKEN not in shown.out + shown.err


def test_publish_refuses_a_staging_folder_that_does_not_match_its_manifest(data, tmp_path, monkeypatch):
    staging = tmp_path / "staging"
    run_kit.build(DAY, data, staging)
    victim = staging / "processed" / "rain" / "forecast_maps.json"
    victim.write_bytes(b"?" * victim.stat().st_size)

    class FakeApi:
        def create_repo(self, *args, **kwargs):
            raise AssertionError("must not create a repository")

    monkeypatch.setattr(run_kit, "HfApi", FakeApi)
    monkeypatch.setenv("HF_TOKEN", TOKEN)
    with pytest.raises(SystemExit, match="forecast_maps.json"):
        run_kit.main(["publish", "--dir", str(staging), "--repo", "someone/kit"])


def test_the_licence_file_names_every_source_and_the_readme_says_how_to_run(data, tmp_path):
    run_kit.build(DAY, data, tmp_path / "staging")
    licences = (tmp_path / "staging" / "LICENSES.md").read_text(encoding="utf-8")
    for source in ("IMERG", "GHCN", "Copernicus DEM", "WorldCover", "SoilGrids", "ETOPO", "Natural Earth", "ECMWF", "GFS"):
        assert source in licences
    assert "road_density" in licences and "GRIP4" in licences
    readme = (tmp_path / "staging" / "README.md").read_text(encoding="utf-8")
    assert "run_kit.py fetch" in readme and "aetherguard.live run" in readme and "2026-12-05" in readme
