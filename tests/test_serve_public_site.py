"""The file export of the dashboard (aetherguard.serve.public_site) against the API it copies, on a small fake live run."""
import gzip
import json

import pandas as pd
import pytest

from aetherguard.serve import api, public_site
from alerts_store_helpers import build_store
from test_serve_dash_api import FORECAST_CELL, make_client, write_forecast

DAYS = ["2026-07-01", "2026-07-02"]


class Inline:
    """The pool, in this process: another one would not have the fixture's app."""

    def __init__(self, jobs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *error):
        return False

    def submit(self, work, *args):
        work(*args)
        return self

    def result(self):
        return None


@pytest.fixture
def client(tmp_path, monkeypatch):
    _, store = build_store(tmp_path, {"live": {"n_cells": 3, "n_days": 2, "start": DAYS[0]}})
    for day in DAYS:
        folder = write_forecast(tmp_path / "live", day)
        path = store / "live" / "alerts" / f"{day}.parquet"
        table = pd.read_parquet(path)
        table["cell_id"] = table["cell_id"].replace(1000, FORECAST_CELL)
        for target in (path, folder / "alerts.parquet"):
            table.to_parquet(target, index=False)
    client = make_client(store, tmp_path)
    monkeypatch.setattr(api, "app", client.app)
    monkeypatch.setattr(public_site, "ProcessPoolExecutor", Inline)
    monkeypatch.setattr(public_site, "SHARD_CELLS", 2)
    return client


def unpack(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def cells_of(folder, starts):
    """Every cell of the shards in `folder`, after checking that each lies in the shard its id belongs to."""
    found = {}
    for k, path in enumerate(sorted(folder.iterdir())):
        for cell, body in unpack(path).items():
            assert max((i for i, first in enumerate(starts) if first <= int(cell)), default=0) == k
            found[int(cell)] = body
    return found


def without_imd(evidence):
    return {k: v for k, v in evidence.items() if k not in public_site.IMD_EVIDENCE}


def test_the_files_answer_what_the_api_answers_except_for_imd_rain(client, tmp_path):
    out = tmp_path / "site"
    mode = public_site.build(out)
    assert mode["dates"] == DAYS and mode["leads"] == {day: [0, 1, 2, 3] for day in DAYS} and len(mode["shards"]) == 2
    saw_imd = False
    for day in DAYS:
        for lead in range(4):
            assert unpack(out / day / f"grid-{lead}.bin") == client.get("/api/grid", params={"date": day, "lead": lead}).json()
            for cell, body in cells_of(out / day / f"cells-{lead}", mode["shards"]).items():
                theirs = client.get(f"/risk/cell/{cell}", params={"date": day, "set": "live", "lead": lead}).json()
                saw_imd |= theirs["sources"].get("imd_acc_1") is not None
                theirs.update(sources=without_imd(theirs["sources"]), second_opinion=None)
                if theirs["rain"]:
                    theirs["rain"]["observed"] = without_imd(theirs["rain"]["observed"])
                assert body == public_site.rounded(theirs)
        held = cells_of(out / day / "history", mode["shards"])
        assert len(held) == 3 and len(held[FORECAST_CELL]["forecast"]) == 3
        for cell, body in held.items():
            theirs = client.get(f"/api/cells/{cell}/history", params={"date": day, "set": "live"}).json()
            del theirs["rain"]["imd_acc_1"]
            assert body == public_site.rounded(theirs)
    assert saw_imd                                           # the fixture has IMD rain, so leaving it out was put to the test
    assert not [p for p in out.rglob("*.bin") if b'"imd_acc' in gzip.decompress(p.read_bytes())]


def test_only_a_changed_day_is_computed_again_and_an_old_day_goes(client, tmp_path):
    out = tmp_path / "site"
    first = public_site.build(out)
    written = {p: p.stat().st_mtime_ns for p in out.rglob("cells-*/*.bin")}
    assert public_site.build(out)["build"] == first["build"]
    assert {p: p.stat().st_mtime_ns for p in out.rglob("cells-*/*.bin")} == written
    (tmp_path / "live" / DAYS[1] / "run.json").write_text('{"rerun": true}', encoding="utf-8")
    public_site.build(out)
    changed = {p.relative_to(out).parts[0] for p, stamp in written.items() if p.stat().st_mtime_ns != stamp}
    assert changed == {DAYS[1]}
    assert public_site.build(out, days=1)["dates"] == DAYS[1:] and not (out / DAYS[0]).exists()


def test_a_day_that_is_done_is_kept_when_a_later_one_fails(client, tmp_path, monkeypatch):
    out, write_maps = tmp_path / "site", public_site.write_maps

    def fails_on_the_second(folder, day, leads):
        if day == DAYS[1]:
            raise OSError(day)
        write_maps(folder, day, leads)

    monkeypatch.setattr(public_site, "write_maps", fails_on_the_second)
    monkeypatch.setattr(Inline, "submit", lambda self, work, *args: type("Task", (), {"result": lambda task: work(*args)})())
    with pytest.raises(OSError):
        public_site.build(out)
    assert (out / DAYS[0] / public_site.STAMP).is_file() and not (out / DAYS[1] / public_site.STAMP).exists()
