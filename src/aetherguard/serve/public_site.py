"""The dashboard's answers for the newest days as static files, so a file host can serve the dashboard without the API.

    python -m aetherguard.serve.public_site <out dir> [--days 3] [--jobs 4]

Written below `<out dir>`:
  mode.json                         /api/mode for the days held, with `build` (changes when any answer does) and `shards`
  places.bin basemap.bin sources.bin   /api/places, /api/basemap, /api/sources/status
  <day>/grid-<lead>.bin rain.bin sensors.bin
  <day>/cells-<lead>/<k>.bin        {cell id: /risk/cell answer} of the cells from `shards[k]` up to the next shard's first cell
  <day>/history/<k>.bin             {cell id: /api/cells/<id>/history answer} of the same cells
A .bin file is gzipped JSON. A day whose run and code are unchanged since the last build in the same directory is kept.

IMD does not allow its rain to be passed on, so no IMD total leaves here, nor a number one could be computed back from.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import math
import shutil
from concurrent.futures import ProcessPoolExecutor
from datetime import date as Date
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from fastapi import HTTPException

from . import api, dash_api

SHARD_CELLS = 256
DAYS = 3                     # about 20 MB a day; the host takes 100 MB
STAMP = "stamp.json"
IMD_EVIDENCE = ("imd_acc_1", "imd_acc_3", "dis_ratio_1", "dis_ratio_3", "max_1day", "spread_1day")   # IMD totals, or derived from one


def rounded(value):
    """`value` with every float at six significant digits (null when not finite): more digits are noise and triple the size."""
    if isinstance(value, float):
        return float(f"{value:.6g}") if math.isfinite(value) else None
    if isinstance(value, dict):
        return {key: rounded(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [rounded(item) for item in value]
    return value


def without_imd(evidence: dict | None) -> dict | None:
    return evidence and {key: value for key, value in evidence.items() if key not in IMD_EVIDENCE}


def public_cell(body: dict) -> dict:
    """A /risk/cell answer without IMD rain. The second opinion compares IMD with the satellite, so all of it goes."""
    rain = body["rain"] and {**body["rain"], "observed": without_imd(body["rain"]["observed"])}
    return rounded({**body, "sources": without_imd(body["sources"]), "rain": rain, "second_opinion": None})


def write(path: Path, body) -> None:
    data = body if isinstance(body, bytes) else json.dumps(body, separators=(",", ":"), allow_nan=False).encode()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(gzip.compress(data, 9, mtime=0))


def request() -> SimpleNamespace:
    return SimpleNamespace(app=api.app)


def answer(route, *args) -> bytes | None:
    """The body of a route that answers with a response; None when it has nothing for these arguments."""
    try:
        return route(request(), *args).body
    except HTTPException as error:
        if error.status_code != 404:
            raise
        return None


def shard_starts(day: str) -> list[int]:
    _, path = dash_api._alert_source(request(), day, None)
    return np.sort(pq.read_table(path, columns=["cell_id"])["cell_id"].to_numpy())[::SHARD_CELLS].tolist()


def shards_of(cells: np.ndarray, starts: list[int]) -> list[np.ndarray]:
    """The cells of each shard; those before the first start belong to it."""
    cells = np.sort(cells)
    return np.split(cells, np.searchsorted(cells, starts[1:]))


def write_cells(out: Path, day: str, lead: int, starts: list[int]) -> None:
    _, path = dash_api._alert_source(request(), day, None)
    if lead:
        path = path.with_name(f"risk_D{lead}.parquet")
    for k, cells in enumerate(shards_of(pq.read_table(path, columns=["cell_id"])["cell_id"].to_numpy(), starts)):
        write(out / day / f"cells-{lead}" / f"{k}.bin",
              {int(c): public_cell(api.risk_cell(request(), int(c), day, dash_api.LIVE_SET, lead).model_dump()) for c in cells})


def histories(day: str, dates: list[str]) -> dict[int, dict]:
    """/api/cells/<id>/history of every cell for the window ending at `day`, read by day instead of by cell."""
    config = api.app.state.dash
    first = (Date.fromisoformat(day) - timedelta(days=dash_api.HISTORY_DAYS - 1)).isoformat()
    columns = [c for c in dash_api.HISTORY_COLUMNS if c not in IMD_EVIDENCE]
    rain_columns = [c for c in columns if c in dash_api.HISTORY_RAIN_COLUMNS]
    found: dict[int, dict] = {}
    for d in (d for d in dates if first <= d <= day):
        _, path = dash_api._alert_source(request(), d, dash_api.LIVE_SET)
        present = pq.read_schema(path).names
        frame = pd.read_parquet(path, columns=[c for c in columns if c in present]).reindex(columns=columns)
        for cell, risk, level, *rain in zip(*(frame[c].tolist() for c in columns)):
            body = found.setdefault(cell, {"cell_id": cell, "set": dash_api.LIVE_SET, "days": dash_api.HISTORY_DAYS, "dates": [], "risk": [],
                                           "level": [], "rain": {c: [] for c in rain_columns}, "place": None, "issued_date": day, "forecast": []})
            body["dates"].append(d)
            body["risk"].append(risk)
            body["level"].append(int(level))
            for column, value in zip(rain_columns, rain):
                body["rain"][column].append(value)
    for cell, body in found.items():
        body["place"] = dash_api.place_of(config, cell)
    for lead in range(1, dash_api.LEADS + 1):
        path = config.live_dir / day / f"risk_D{lead}.parquet"
        if path.is_file():
            target = (Date.fromisoformat(day) + timedelta(days=lead)).isoformat()
            frame = pd.read_parquet(path, columns=["cell_id", "risk", "risk_lo", "risk_hi", "level"])
            for cell, risk, lo, hi, level in zip(*(frame[c].tolist() for c in frame.columns)):
                if cell in found:
                    found[cell]["forecast"].append({"lead": lead, "target_date": target, "risk": risk, "risk_lo": lo, "risk_hi": hi,
                                                    "level": int(level)})
    return found


def write_history(out: Path, day: str, dates: list[str], starts: list[int]) -> None:
    found = histories(day, dates)
    for k, cells in enumerate(shards_of(np.fromiter(found, dtype=np.int64), starts)):
        write(out / day / "history" / f"{k}.bin", {int(c): rounded(found[int(c)]) for c in cells})


def write_maps(out: Path, day: str, leads: list[int]) -> None:
    for lead in leads:
        write(out / day / f"grid-{lead}.bin", dash_api.grid(request(), day, lead, None).body)
    if rain := answer(dash_api.rain, day, None):
        write(out / day / "rain.bin", rain)
    write(out / day / "sensors.bin", rounded(api.sensors(request(), day, None, None).model_dump()))


def day_stamp(day: str, dates: list[str], leads: list[int], starts: list[int]) -> dict:
    """What the files of `day` depend on: its run, the earlier days its charts show, the shards and this code."""
    live_dir = api.app.state.dash.live_dir
    runs = [dash_api._alert_source(request(), d, dash_api.LIVE_SET)[1].with_name("run.json") for d in dates if d <= day]
    digest = hashlib.sha256(json.dumps([leads, starts]).encode())
    for path in (*runs, live_dir / day / "risk_D1.parquet", *(Path(module.__file__) for module in (api, dash_api)), Path(__file__)):
        digest.update(path.read_bytes() if path.is_file() else b"-")
    return {"sha256": digest.hexdigest()}


def build(out: Path, days: int = DAYS, jobs: int = 1) -> dict:
    """Write the site data to `out` and return mode.json's content. Days no longer shown are removed from `out`."""
    mode = dash_api.mode(request())
    if mode["mode"] != "live":
        raise SystemExit("there is no live run to publish")
    dates = mode["dates"]
    shown = [d for d in dates if (api.app.state.dash.live_dir / d / "risk_D1.parquet").is_file()][-days:] or dates[-1:]
    leads = {d: mode["leads"][d] for d in shown}
    starts = shard_starts(shown[-1])
    out.mkdir(parents=True, exist_ok=True)
    for old in out.iterdir():
        if old.is_dir() and old.name not in shown:
            shutil.rmtree(old)
    stamps = {d: day_stamp(d, dates, leads[d], starts) for d in shown}
    todo = [d for d in shown if not (out / d / STAMP).is_file() or json.loads((out / d / STAMP).read_text("utf-8")) != stamps[d]]
    for d in todo:
        shutil.rmtree(out / d, ignore_errors=True)
    with ProcessPoolExecutor(jobs) as pool:
        work = [pool.submit(write_cells, out, d, lead, starts) for d in todo for lead in leads[d]]
        work += [pool.submit(write_history, out, d, dates, starts) for d in todo]
        work += [pool.submit(write_maps, out, d, leads[d]) for d in todo]
        for task in work:
            task.result()
    for d in todo:                                           # last, so a build that was stopped is not taken for a whole one
        (out / d / STAMP).write_text(json.dumps(stamps[d]), encoding="utf-8")
    for name, route in (("places", dash_api.places), ("basemap", dash_api.basemap)):
        if body := answer(route):
            write(out / f"{name}.bin", body)
    write(out / "sources.bin", rounded(dash_api.sources(request())))
    digest = hashlib.sha256()
    for path in sorted(out.rglob("*.bin")):
        digest.update(path.relative_to(out).as_posix().encode() + path.read_bytes())
    shown_mode = {**mode, "dates": shown, "leads": leads, "build": digest.hexdigest()[:16], "shards": starts}
    (out / "mode.json").write_text(json.dumps(rounded(shown_mode), separators=(",", ":"), allow_nan=False), encoding="utf-8")
    return shown_mode


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out", type=Path)
    parser.add_argument("--days", type=int, default=DAYS)
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args(argv)
    mode = build(args.out, args.days, args.jobs)
    files = [p for p in args.out.rglob("*") if p.is_file()]
    print(f"{', '.join(mode['dates'])}: {len(files)} files, {sum(p.stat().st_size for p in files) / 1e6:.1f} MB, build {mode['build']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
