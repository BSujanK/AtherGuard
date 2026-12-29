"""One cell's row from a day's table: the same values as a filtered parquet read, and never those of an older file."""
import json

import numpy as np
import pandas as pd
import pytest

from aetherguard.alerts import cell_rows
from aetherguard.alerts.store import ReplayStore
from aetherguard.serve import dash_api
from alerts_store_helpers import build_store
from test_serve_dash_api import decode, make_client, write_run


def write_table(path, n=700, risk=0.0):
    pd.DataFrame({"cell_id": np.arange(n) * 3, "date": pd.Timestamp("2026-07-01"), "risk": np.arange(n) / n + risk,
                  "level": np.int8(np.arange(n) % 4), "reasons_json": [json.dumps({"n": i}) for i in range(n)],
                  "gauge": [None if i % 2 else float(i) for i in range(n)]}).to_parquet(path, index=False)
    return path


@pytest.mark.parametrize("cell_id", [0, 255 * 3, 256 * 3, 699 * 3])            # both sides of a block edge and the ends
@pytest.mark.parametrize("columns", [None, ["risk", "reasons_json", "not_there"]])
def test_a_row_equals_the_filtered_parquet_read(tmp_path, cell_id, columns):
    path = write_table(tmp_path / "day.parquet")
    present = None if columns is None else ["cell_id", "risk", "reasons_json"]
    expected = pd.read_parquet(path, columns=present, filters=[("cell_id", "==", cell_id)]).iloc[0]
    pd.testing.assert_series_equal(cell_rows.cell_row(path, cell_id, columns), expected, check_names=False)


def test_a_missing_cell_has_no_row_and_a_missing_file_is_an_error(tmp_path):
    path = write_table(tmp_path / "day.parquet")
    assert cell_rows.cell_row(path, 1) is None and cell_rows.cell_numbers(path, 1, ("cell_id", "risk")) is None
    with pytest.raises(FileNotFoundError):
        cell_rows.cell_row(tmp_path / "none.parquet", 0)


def test_a_rewritten_file_is_read_again(tmp_path):
    path = write_table(tmp_path / "day.parquet")
    columns = ("cell_id", "risk", "not_there")
    assert cell_rows.cell_row(path, 0)["risk"] == 0.0 and cell_rows.cell_numbers(path, 0, columns)["risk"] == 0.0
    write_table(path, n=701, risk=0.5)
    assert cell_rows.cell_row(path, 0)["risk"] == 0.5 and cell_rows.cell_numbers(path, 0, columns)["risk"] == 0.5


def test_only_the_latest_tables_are_kept(tmp_path, monkeypatch):
    monkeypatch.setattr(cell_rows, "MAX_TABLES", 2)
    paths = [write_table(tmp_path / f"{i}.parquet", n=5) for i in range(4)]
    for path in paths:
        cell_rows.packed(path)
    assert list(cell_rows._tables) == [str(p) for p in paths[-2:]]


def test_warm_reads_the_newest_run_so_that_requests_find_it_ready(tmp_path):
    _, root = build_store(tmp_path, {"case_a": {"n_cells": 2, "n_days": 2}})
    client = make_client(root, tmp_path)
    write_run(tmp_path / "live", "2026-07-02", leads=(0, 1))
    dash_api.warm(ReplayStore(root), client.app.state.dash)
    before = dash_api._grid_payload.cache_info().misses, dash_api._rain_payload.cache_info().misses
    assert str(tmp_path / "live" / "2026-07-02" / "risk_D1.parquet") in cell_rows._tables
    for lead in (0, 1):
        assert client.get("/api/grid", params={"date": "2026-07-02", "lead": lead}).status_code == 200
    assert client.get("/api/rain", params={"date": "2026-07-02"}).status_code == 200
    assert (dash_api._grid_payload.cache_info().misses, dash_api._rain_payload.cache_info().misses) == before


def test_warm_without_a_live_run_does_nothing(tmp_path):
    _, root = build_store(tmp_path, {"case_a": {"n_cells": 2, "n_days": 2}})
    config = make_client(root, tmp_path).app.state.dash
    dash_api.warm(ReplayStore(root), config)
    dash_api.warm(ReplayStore(tmp_path / "nothing"), config)


def test_a_grid_answer_follows_a_rewritten_run(tmp_path):
    _, root = build_store(tmp_path, {"case_a": {"n_cells": 2, "n_days": 2}})
    client = make_client(root, tmp_path)
    folder = write_run(tmp_path / "live", "2026-07-02", leads=(0,))
    params = {"date": "2026-07-02", "lead": 0}
    assert list(decode(client.get("/api/grid", params=params).json()["level"], "u1")) == [0, 2, 3]
    frame = pd.read_parquet(folder / "alerts.parquet").assign(level=np.int8(1), note="rewritten")
    frame.to_parquet(folder / "alerts.parquet", index=False)
    assert list(decode(client.get("/api/grid", params=params).json()["level"], "u1")) == [1, 1, 1]


def test_keeping_warm_survives_a_failure(monkeypatch, caplog):
    turns = []

    def pause(seconds):
        turns.append(seconds)
        if len(turns) == 2:
            raise SystemExit

    def broken(*args):
        raise OSError("disk away")

    monkeypatch.setattr(dash_api, "sleep", pause)
    monkeypatch.setattr(dash_api, "_snapshot", broken)
    with pytest.raises(SystemExit):
        dash_api.keep_warm(None, type("C", (), {"live_dir": None})(), interval=1.0)
    assert turns == [1.0, 1.0] and "could not be filled" in caplog.text
