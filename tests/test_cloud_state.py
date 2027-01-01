"""scripts/cloud_state.py: the state set of a run date and the pull / push / squash / pull-live commands, against a fake Hub."""
import importlib.util
import json
import sys
from datetime import date
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "cloud_state.py"
spec = importlib.util.spec_from_file_location("cloud_state", SCRIPT)
cloud_state = importlib.util.module_from_spec(spec)
sys.modules["cloud_state"] = cloud_state
spec.loader.exec_module(cloud_state)

TOKEN = "hf_not-a-real-token-0123456789"
REPO = "someone-private/state-dataset"
DAY = date(2026, 12, 5)


@pytest.fixture
def hub(monkeypatch):
    """A fake Hub: `files` is what the dataset holds, `commits` the operations of every create_commit call."""
    monkeypatch.setenv("HF_TOKEN", TOKEN)
    monkeypatch.setenv("AETHERGUARD_STATE_REPO", REPO)
    state = {"files": {}, "commits": [], "squashed": [], "created": []}

    class FakeApi:
        def repo_info(self, repo_id, **kwargs):
            if state.get("unreachable"):
                raise ConnectionError(repo_id)
            return type("Info", (), {"sha": "abc"})()

        def create_repo(self, repo_id, **kwargs):
            state["created"].append((repo_id, kwargs))

        def create_commit(self, repo_id, operations, **kwargs):
            state["commits"].append({"repo": repo_id, "paths": [op.path_in_repo for op in operations],
                                     "removed": [op.path_in_repo for op in operations if type(op).__name__ == "CommitOperationDelete"],
                                     "message": kwargs["commit_message"], "kwargs": kwargs})

        def super_squash_history(self, repo_id, **kwargs):
            state["squashed"].append((repo_id, kwargs))

        def file_exists(self, repo_id, filename, **kwargs):
            return filename in state["files"]

        def list_repo_tree(self, repo_id, path_in_repo=None, **kwargs):
            names = sorted({p[len(path_in_repo) + 1:].split("/")[0] for p in state["files"] if p.startswith(path_in_repo + "/")})
            return [type("Folder", (), {"path": f"{path_in_repo}/{n}"})() for n in names]

    def fake_download(repo_id, *, local_dir, allow_patterns, **kwargs):
        wanted = set(allow_patterns)
        for path, content in state["files"].items():
            if path in wanted or any(w.endswith("/*") and path.startswith(w[:-1]) for w in wanted):
                target = Path(local_dir) / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(content)

    monkeypatch.setattr(cloud_state, "HfApi", FakeApi)
    monkeypatch.setattr(cloud_state.time, "sleep", state.setdefault("waited", []).append)
    monkeypatch.setattr(cloud_state, "snapshot_download", fake_download)
    return state


def write(root, path, content=b"x"):
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)


def test_patterns_of_a_mid_year_day_hold_both_year_files_and_the_date_windows():
    patterns = cloud_state.state_patterns(date(2026, 6, 15))
    rain = "data/processed/rain"
    for run in ("late", "early"):
        assert f"{rain}/imerg_{run}_2025.npy" in patterns and f"{rain}/imerg_{run}_2026.npy" in patterns
        assert f"{rain}/imerg_{run}_index.json" in patterns
        assert f"{rain}/imerg_{run}_pliquid_index.json" in patterns
        assert f"{rain}/imerg_{run}_pliquid_2025.npy" in patterns and f"{rain}/imerg_{run}_pliquid_2026.npy" in patterns
    ecmwf = sorted(p for p in patterns if "ecmwf_imdday_" in p)
    assert ecmwf[0] == f"{rain}/ecmwf_imdday_2026-06-01.npz" and ecmwf[-1] == f"{rain}/ecmwf_imdday_2026-06-19.npz"
    assert len(ecmwf) == 19
    assert f"{rain}/gfs_imdday_2026-06-01.npz" in patterns and f"{rain}/gfs_imdday_2026-05-31.npz" not in patterns
    assert "data/processed/imerg_intensity/late/2026/20260619.npz" in patterns
    assert "data/processed/imerg_intensity/late/2026/20260620.npz" not in patterns
    assert "data/processed/hazard/model_v4_live/*" in patterns and "data/live/cache/*" in patterns


def test_patterns_of_early_january_reach_into_the_previous_year():
    patterns = cloud_state.state_patterns(date(2026, 1, 3))
    rain = "data/processed/rain"
    assert f"{rain}/imerg_late_2025.npy" in patterns and f"{rain}/imerg_early_2025.npy" in patterns
    assert f"{rain}/imerg_late_pliquid_2025.npy" in patterns and f"{rain}/imerg_early_pliquid_2025.npy" in patterns
    assert f"{rain}/ecmwf_imdday_2025-12-20.npz" in patterns and f"{rain}/ecmwf_imdday_2026-01-07.npz" in patterns
    assert "data/processed/imerg_intensity/late/2025/20251220.npz" in patterns
    assert "data/processed/imerg_intensity/late/2026/20260107.npz" in patterns
    assert "data/live/2025-12-31/*" in patterns and "data/live/2025-12-04/alerts.parquet" in patterns
    assert cloud_state.state_patterns(date(2026, 1, 1)) != cloud_state.state_patterns(date(2026, 1, 5))


def test_live_days_are_whole_for_three_days_and_three_files_for_the_hysteresis_history():
    patterns = cloud_state.state_patterns(DAY)
    for day in ("2026-12-02", "2026-12-03", "2026-12-04", "2026-12-05"):
        assert f"data/live/{day}/*" in patterns
    assert "data/live/2026-12-01/*" not in patterns and "data/live/2026-12-06/*" not in patterns
    for name in ("alerts.parquet", "run.json", "features_D0.parquet"):
        assert f"data/live/2026-12-01/{name}" in patterns and f"data/live/2026-11-05/{name}" in patterns
        assert f"data/live/2026-11-04/{name}" not in patterns
    assert "data/live/2026-12-01/features_D1.parquet" not in patterns
    assert "reports/live/2026-12-05.md" in patterns and "reports/live/audit/2026-12-05.json" in patterns
    assert "data/processed/alerts/replay/live/*" in patterns


def test_push_uploads_only_the_new_and_changed_files_under_the_patterns(hub, tmp_path):
    held = "data/processed/rain/imerg_late_2026.npy"
    hub["files"] = {held: b"year-store-v1", "data/live/2026-12-04/run.json": b'{"status": "complete"}',
                    "data/live/2026-12-04/alerts.parquet": b"yesterday"}
    assert cloud_state.main(["pull", "--date", DAY.isoformat(), "--root", str(tmp_path)]) == 0
    write(tmp_path, held, b"year-store-v2")
    write(tmp_path, "data/live/2026-12-05/run.json", json.dumps({"status": "complete", "retry_recommended": True}).encode())
    write(tmp_path, "data/live/2026-12-05/raw/imd_rt/2026-12-04.grd.part")
    write(tmp_path, "data/raw/other/not-state.bin")
    write(tmp_path, "data/live/2026-12-09/run.json")
    assert cloud_state.main(["push", "--date", DAY.isoformat(), "--root", str(tmp_path)]) == 0
    assert len(hub["commits"]) == 1
    assert sorted(hub["commits"][0]["paths"]) == ["data/live/2026-12-05/run.json", held]
    assert hub["commits"][0]["message"] == "2026-12-05: complete, retry recommended"


def test_push_of_a_backtest_uploads_its_scratch_folders_and_reads_the_status_there(hub, tmp_path):
    write(tmp_path, "data/live_backtest/2026-12-05/run.json", json.dumps({"status": "complete"}).encode())
    write(tmp_path, "reports/live_backtest/audit/2026-12-05.json")
    write(tmp_path, "data/live_other/2026-12-05/run.json")
    argv = ["push", "--date", DAY.isoformat(), "--root", str(tmp_path), "--scratch", "live_backtest"]
    assert cloud_state.main(argv) == 0
    assert sorted(hub["commits"][0]["paths"]) == ["data/live_backtest/2026-12-05/run.json",
                                                   "reports/live_backtest/audit/2026-12-05.json"]
    assert hub["commits"][0]["message"] == "2026-12-05: backtest, complete"


def test_push_without_changes_makes_no_commit(hub, tmp_path):
    hub["files"] = {"data/live/2026-12-04/run.json": b"{}"}
    assert cloud_state.main(["pull", "--date", DAY.isoformat(), "--root", str(tmp_path)]) == 0
    assert cloud_state.main(["push", "--date", DAY.isoformat(), "--root", str(tmp_path)]) == 0
    assert hub["commits"] == []


def test_push_after_a_failed_run_names_the_missing_summary(hub, tmp_path):
    write(tmp_path, "data/live/2026-12-05/raw/imd_rt/2026-12-04.grd")
    assert cloud_state.main(["push", "--date", DAY.isoformat(), "--root", str(tmp_path)]) == 0
    assert hub["commits"][0]["message"] == "2026-12-05: no run.json"


def test_seed_creates_a_private_dataset_and_uploads_everything_in_the_set(hub, tmp_path):
    write(tmp_path, "data/processed/hazard/model_v4_live/ensemble/member_00.txt")
    write(tmp_path, "data/processed/terrain/cell_terrain.parquet")
    write(tmp_path, "data/raw/gfs/tail/2026120500/f003.grib2")
    assert cloud_state.main(["seed", "--date", DAY.isoformat(), "--root", str(tmp_path)]) == 0
    assert hub["created"][0][1]["private"] is True and hub["created"][0][1]["repo_type"] == "dataset"
    assert sorted(hub["commits"][0]["paths"]) == ["data/processed/hazard/model_v4_live/ensemble/member_00.txt",
                                                   "data/processed/terrain/cell_terrain.parquet"]


def test_squash_squashes_the_dataset_branch(hub):
    assert cloud_state.main(["squash"]) == 0
    assert hub["squashed"][0][0] == REPO and hub["squashed"][0][1]["repo_type"] == "dataset"


def test_pull_live_copies_the_finished_days_newer_than_since(hub, tmp_path):
    hub["files"] = {f"data/live/{d}/{name}": b"x" for d in ("2026-12-03", "2026-12-04", "2026-12-05")
                    for name in ("alerts.parquet", "run.json")}
    del hub["files"]["data/live/2026-12-05/run.json"]
    hub["files"]["data/live/logs/2026-12-05.log"] = b"x"
    live = tmp_path / "live"
    assert cloud_state.main(["pull-live", "--since", "2026-12-03", "--live-dir", str(live)]) == 0
    assert sorted(p.name for p in live.iterdir() if p.is_dir()) == ["2026-12-04"]
    assert (live / "2026-12-04" / "run.json").is_file()


def cloud_day(hub, day, previous=b"", mark=""):
    """The dataset after a cloud run of `day`: the day, and its issue log with one more line."""
    line = json.dumps({"run_date": day, "mark": mark, "snapshot": {"file": f"levels/{day}/000001.parquet"}, "messages": []}).encode() + b"\n"
    hub["files"].update({f"data/live/{day}/{name}": b"x" for name in ("alerts.parquet", "run.json")})
    hub["files"]["data/live/issued/cloud/log.jsonl"] = previous + line
    hub["files"][f"data/live/issued/cloud/levels/{day}/000001.parquet"] = line
    return previous + line


def test_pull_live_missing_fills_the_gaps_and_leaves_the_days_that_are_there(hub, tmp_path):
    for d in ("2026-12-02", "2026-12-03", "2026-12-04", "2026-12-05"):
        cloud_day(hub, d)
    live = tmp_path / "live"
    write(live, "2026-12-03/run.json", b"local")
    write(live, "2026-12-04/alerts.parquet", b"a run that was stopped")
    assert cloud_state.main(["pull-live", "--missing", "--before", "2026-12-05", "--live-dir", str(live)]) == 0
    assert sorted(p.name for p in live.iterdir() if p.is_dir()) == ["2026-12-02", "2026-12-03", "2026-12-04", "issued"]
    assert (live / "2026-12-03" / "run.json").read_bytes() == b"local" and (live / "2026-12-04" / "run.json").is_file()


def test_the_cloud_issue_log_is_only_ever_extended_here(hub, tmp_path, capsys):
    live = tmp_path / "live"
    first = cloud_day(hub, "2026-12-04")
    assert cloud_state.main(["pull-live", "--missing", "--live-dir", str(live)]) == 0
    both = cloud_day(hub, "2026-12-05", first)
    assert cloud_state.main(["pull-live", "--missing", "--live-dir", str(live)]) == 0
    log = live / "issued" / "cloud" / "log.jsonl"
    assert log.read_bytes() == both and "1 new lines of the cloud issue log" in capsys.readouterr().out
    assert (live / "issued" / "cloud" / "levels" / "2026-12-05" / "000001.parquet").is_file()
    assert json.loads((live / "cloud_sync.json").read_text())["ok"]
    cloud_day(hub, "2026-12-06", cloud_day(hub, "2026-12-04", mark="rewritten"))
    assert cloud_state.main(["pull-live", "--missing", "--live-dir", str(live)]) == 1
    assert log.read_bytes() == both and "does not continue the local copy" in capsys.readouterr().err
    assert not (live / "2026-12-06").exists() and json.loads((live / "cloud_sync.json").read_text())["rewritten"]


def test_a_local_run_that_finishes_during_the_download_is_not_replaced(hub, tmp_path, monkeypatch):
    live, download = tmp_path / "live", cloud_state.snapshot_download
    cloud_day(hub, "2026-12-05")

    def slow(*args, **kwargs):
        download(*args, **kwargs)
        write(live, "2026-12-05/run.json", b"local")
    monkeypatch.setattr(cloud_state, "snapshot_download", slow)
    assert cloud_state.main(["pull-live", "--missing", "--live-dir", str(live)]) == 0
    assert (live / "2026-12-05" / "run.json").read_bytes() == b"local"


def test_a_copy_that_is_stopped_keeps_the_days_it_has(hub, tmp_path, monkeypatch):
    live, download = tmp_path / "live", cloud_state.snapshot_download
    for d in ("2026-12-04", "2026-12-05"):
        cloud_day(hub, d)

    def breaks(*args, allow_patterns, **kwargs):
        if any("2026-12-05" in p for p in allow_patterns):
            raise ConnectionError
        download(*args, allow_patterns=allow_patterns, **kwargs)
    monkeypatch.setattr(cloud_state, "snapshot_download", breaks)
    assert cloud_state.main(["pull-live", "--missing", "--live-dir", str(live)]) == 1
    assert (live / "2026-12-04" / "run.json").is_file() and not (live / "2026-12-05").exists()
    assert json.loads((live / "cloud_sync.json").read_text())["reason"] == "ConnectionError"


def test_nothing_is_copied_into_the_live_directory_while_a_run_writes_to_it(hub, tmp_path, capsys):
    live = tmp_path / "live"
    cloud_day(hub, "2026-12-05")
    with cloud_state.lock.writing(live):
        assert cloud_state.main(["pull-live", "--missing", "--live-dir", str(live)]) == 1
    assert "another run is writing" in capsys.readouterr().err and not (live / "2026-12-05").exists()


def test_the_state_of_a_run_holds_the_whole_issue_log_and_the_files_of_the_last_days():
    patterns = cloud_state.state_patterns(DAY)
    assert "data/live/issued/cloud/log.jsonl" in patterns
    assert "data/live/issued/cloud/levels/2026-12-02/*" in patterns and "data/live/issued/cloud/cap/2026-12-05/*" in patterns
    assert not any("issued/cloud/levels/2026-12-01" in p for p in patterns)


def test_the_commands_print_neither_the_token_nor_the_repository(hub, tmp_path, capsys):
    write(tmp_path, "data/processed/terrain/cell_terrain.parquet")
    for command in ("seed", "pull", "push"):
        assert cloud_state.main([command, "--date", DAY.isoformat(), "--root", str(tmp_path)]) == 0
    assert cloud_state.main(["squash"]) == 0
    seen = capsys.readouterr()
    assert seen.out.strip() and TOKEN not in seen.out + seen.err and REPO not in seen.out + seen.err


def test_a_hub_error_is_reported_by_class_name_only(hub, monkeypatch, tmp_path, capsys):
    def refuse(*args, **kwargs):
        raise RuntimeError(f"401 for https://huggingface.co/datasets/{REPO} with token {TOKEN}")

    monkeypatch.setattr(cloud_state, "snapshot_download", refuse)
    assert cloud_state.main(["pull", "--date", DAY.isoformat(), "--root", str(tmp_path)]) == 1
    seen = capsys.readouterr()
    assert TOKEN not in seen.out + seen.err and REPO not in seen.out + seen.err
    assert "RuntimeError" in seen.err


def test_missing_settings_are_named_without_values(hub, monkeypatch, tmp_path):
    monkeypatch.delenv("HF_TOKEN")
    with pytest.raises(SystemExit) as stop:
        cloud_state.main(["pull", "--date", DAY.isoformat(), "--root", str(tmp_path)])
    assert "HF_TOKEN" in str(stop.value) and "AETHERGUARD_STATE_REPO" not in str(stop.value)


def test_a_hub_that_cannot_be_reached_is_a_failure_and_not_an_empty_pull(hub, tmp_path, capsys):
    hub["unreachable"] = True
    assert cloud_state.main(["pull", "--date", DAY.isoformat(), "--root", str(tmp_path)]) == 1
    assert "failed: ConnectionError" in capsys.readouterr().err and not (tmp_path / cloud_state.PULLED_RECORD).exists()


def test_push_removes_the_files_of_the_day_that_the_run_deleted(hub, tmp_path):
    lead, older = f"data/live/{DAY}/risk_D3.parquet", "data/live/2026-12-04/run.json"
    hub["files"] = {lead: b"1", older: b"{}", f"data/live/{DAY}/run.json": b'{"status": "ok"}'}
    assert cloud_state.main(["pull", "--date", DAY.isoformat(), "--root", str(tmp_path)]) == 0
    (tmp_path / lead).unlink()
    (tmp_path / older).unlink()                                         # another day is not this run's to remove
    assert cloud_state.main(["push", "--date", DAY.isoformat(), "--root", str(tmp_path)]) == 0
    assert hub["commits"][0]["removed"] == [lead]


def test_a_copied_day_answers_the_cell_detail_and_the_gauges_too(hub, tmp_path, monkeypatch):
    import io

    import pandas as pd
    from aetherguard.alerts.store import ReplayStore

    def parquet(frame):
        out = io.BytesIO()
        frame.to_parquet(out, index=False)
        return out.getvalue()
    alerts = pd.DataFrame({"cell_id": [1, 2], "date": pd.Timestamp(DAY), "risk": [0.1, 0.2]})
    sensors = pd.DataFrame({"station": ["A"], "date": pd.Timestamp(DAY), "trust": [0.9]})
    store = "data/processed/alerts/replay"
    hub["files"] = {f"data/live/{DAY}/run.json": b"{}", f"data/live/{DAY}/alerts.parquet": parquet(alerts),
                    f"{store}/live/alerts/{DAY}.parquet": parquet(alerts), f"{store}/live/sensors/{DAY}.parquet": parquet(sensors),
                    f"{store}/store_manifest.json": json.dumps({"sets": {"live": {"dates": [str(DAY)], "source": "live runner",
                                                                                 "thresholds": {"watch": 1e-6}}}}).encode()}
    live, replay = tmp_path / "live", tmp_path / "replay"
    monkeypatch.setattr(cloud_state, "REPO_ROOT", tmp_path / "tree")
    assert cloud_state.main(["pull-live", "--missing", "--live-dir", str(tmp_path / "copy")]) == 0
    assert not (tmp_path / "tree").exists()                      # a copy made elsewhere leaves this tree's store alone
    assert cloud_state.main(["pull-live", "--missing", "--live-dir", str(live), "--replay-dir", str(replay)]) == 0
    held = ReplayStore(replay)
    assert held.cell(2, str(DAY))[1]["risk"] == 0.2 and held.sensors(str(DAY))[1]["trust"].tolist() == [0.9]
    assert held.manifest["sets"]["live"]["thresholds"] == {"watch": 1e-6}


def test_missing_names_the_earlier_days_without_a_finished_run(hub, capsys):
    hub["files"] = {f"data/live/{d}": b"{}" for d in ("2026-12-01/alerts.parquet", "2026-12-02/run.json", "2026-12-03/alerts.parquet",
                                                      "2026-12-05/alerts.parquet")}
    assert cloud_state.main(["missing", "--date", DAY.isoformat()]) == 0
    assert capsys.readouterr().out.split() == ["2026-12-03", "2026-12-04"]


def test_a_command_is_tried_again_when_the_hub_refuses_it(hub, monkeypatch, tmp_path, capsys):
    works, refused = cloud_state.snapshot_download, []

    def once(*args, **kwargs):
        if not refused:
            refused.append(1)
            raise ConnectionError(REPO)
        return works(*args, **kwargs)

    monkeypatch.setattr(cloud_state, "snapshot_download", once)
    hub["files"] = {f"data/live/{DAY}/run.json": b"{}"}
    assert cloud_state.main(["pull", "--date", DAY.isoformat(), "--root", str(tmp_path)]) == 0
    assert hub["waited"] == [20] and (tmp_path / f"data/live/{DAY}/run.json").is_file() and REPO not in capsys.readouterr().err


def test_the_copy_to_the_laptop_is_not_tried_again(hub, tmp_path):
    hub["unreachable"] = True
    assert cloud_state.main(["pull-live", "--missing", "--live-dir", str(tmp_path)]) == 1 and hub["waited"] == []


def test_the_landslide_check_gets_every_level_issued_by_both_hosts_and_returns_only_its_results(hub, tmp_path):
    old, closed = "levels/2026-10-16/000001.parquet", "data/live/issued/running_score/closed.jsonl"
    kept = ["data/live/issued/local/log.jsonl", f"data/live/issued/local/{old}", "data/live/issued/cloud/log.jsonl",
            f"data/live/issued/cloud/{old}", "data/raw/manual/live_events/2026.csv", "data/processed/features/cell_regions.parquet", closed]
    hub["files"] = dict.fromkeys([*kept, "data/live/issued/cloud/cap/2026-10-16/a.xml", "data/live/2026-12-05/run.json"], b"1")
    assert cloud_state.main(["pull-record", "--root", str(tmp_path)]) == 0
    assert sorted(p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*") if p.is_file()) == sorted([*kept, cloud_state.PULLED_RECORD])
    write(tmp_path, "data/live/accountability.json")
    write(tmp_path, "data/live/accountability.md")
    write(tmp_path, kept[0], b"changed here")
    assert cloud_state.main(["push-record", "--root", str(tmp_path)]) == 0
    assert hub["commits"][-1]["paths"] == ["data/live/accountability.json", "data/live/accountability.md"]
    write(tmp_path, closed, b"12")
    cloud_state.main(["push-record", "--root", str(tmp_path)])
    assert closed in hub["commits"][-1]["paths"]


def test_the_daily_run_reads_the_closed_months_so_that_its_bulletin_names_the_last_hash():
    assert "data/live/issued/running_score/closed.jsonl" in cloud_state.state_patterns(DAY)
