"""IMERG daily `probabilityLiquidPrecipitation` (percent of the day's precipitation that fell as liquid): store.

Same granules, same CMR discovery, same OPeNDAP DAP4 subset and same domain grid as `ingest.imerg`; only the variable
differs. The store sits beside the precipitation arrays in `processed_dir` (data/processed/rain):
    imerg_<run>_pliquid_<year>.npy      uint8 (days_in_year, rows, cols), percent rounded to an integer, 255 = no data
    imerg_<run>_pliquid_index.json      days present with their granule version
Orientation is the precipitation store's: [day, row, col], row = latitude south -> north, col = longitude west -> east.
A day is present only once the index lists it, and the index is written after the arrays are flushed, so a killed run
resumes at its last checkpoint. The raw subset files are decoded and deleted; the arrays and the index are what the
manifest records (a manifest entry for a deleted file would be reported by `Manifest.verify`).

CLI: python -m aetherguard.ingest.imerg_phase update --run late|early [--start D --end D] [--workers N]
     python -m aetherguard.ingest.imerg_phase status --run late|early
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, timedelta
from pathlib import Path

import numpy as np

from ..config import data_root
from ..manifest import Manifest
from .imerg import (
    ABORT_AFTER, BACKOFF_S, CHECKPOINT_EVERY, COLS, COORD_TOLERANCE, FILE_DIMS, FORMAT_ATTEMPTS, GLOBAL_LAT0,
    GLOBAL_LON0, GRID, HISTORY_START, LICENCE, MANIFEST_PATH, MAX_WORKERS, NOT_ATTEMPTED, RETRIES, ROWS, RUNS, CMR_URL,
    Granule, ImergFormatError, ImergStore, _CFG, _FETCH_ERRORS, _Sessions, _as_date, _check_run, _days_in_year,
    _write_atomic, discover, domain_lat, domain_lon,
)
from ..http import download

VARIABLE = "probabilityLiquidPrecipitation"
NO_DATA = 255
CONSTRAINT = (f"dap4.ce=/{VARIABLE}[0][{GLOBAL_LON0}:{GLOBAL_LON0 + COLS - 1}][{GLOBAL_LAT0}:{GLOBAL_LAT0 + ROWS - 1}];"
              f"/time;/lon[{GLOBAL_LON0}:{GLOBAL_LON0 + COLS - 1}];/lat[{GLOBAL_LAT0}:{GLOBAL_LAT0 + ROWS - 1}]")
ORIENTATION = ("source files hold the probability as (time, lon, lat), i.e. lon-major; arrays here are "
               "[day, row, col] with row = latitude south -> north (row 0 = lat_first) and col = longitude "
               "west -> east (col 0 = lon_first); 255 = no data")


def subset_url(granule: Granule) -> str:
    return f"{granule.opendap_url}.dap.nc4?{CONSTRAINT}"


def read_day(path, day: date) -> np.ndarray:
    """One subset file as uint8 (rows, cols) in store orientation; fill, negative, NaN and > 100 become 255.

    Refuses (ImergFormatError) a file that is unreadable, lacks the variable, is not (time, lon, lat) on the domain
    grid, holds another day, or has no valid pixel.
    """
    import xarray as xr
    path = Path(path)
    try:
        with xr.open_dataset(path, engine="h5netcdf") as ds:
            if VARIABLE not in ds.data_vars:
                raise ImergFormatError(f"{path.name}: variable {VARIABLE!r} is missing")
            array = ds[VARIABLE]
            if array.dims != FILE_DIMS:
                raise ImergFormatError(f"{path.name}: unexpected dimensions {array.dims}, expected {FILE_DIMS}")
            if array.shape != (1, COLS, ROWS):
                raise ImergFormatError(f"{path.name}: unexpected shape {array.shape}, expected {(1, COLS, ROWS)}")
            if not (np.allclose(ds["lat"].values, domain_lat(), atol=COORD_TOLERANCE)
                    and np.allclose(ds["lon"].values, domain_lon(), atol=COORD_TOLERANCE)):
                raise ImergFormatError(f"{path.name}: coordinates are not the domain grid (south -> north, west -> east)")
            stamp = ds["time"].values[0].astype("datetime64[D]").astype(object)
            values = np.ascontiguousarray(array.values[0].T, dtype=np.float64)
    except ImergFormatError:
        raise
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ImergFormatError(f"{path.name}: cannot be read as an IMERG subset ({type(exc).__name__})") from exc
    if stamp != day:
        raise ImergFormatError(f"{path.name}: holds {stamp.isoformat()}, expected {day.isoformat()}")
    valid = np.isfinite(values) & (values >= 0) & (values <= 100)
    if not valid.any():
        raise ImergFormatError(f"{path.name}: no valid pixel in the domain")
    out = np.full(values.shape, NO_DATA, dtype=np.uint8)
    out[valid] = np.rint(values[valid]).astype(np.uint8)
    return out


class PhaseStore:
    """Daily liquid-precipitation probability on the 0.1 degree domain grid for one run (`late` or `early`)."""

    def __init__(self, processed_dir, run: str = "late", *, manifest: Manifest | None = None) -> None:
        self.run = _check_run(run)
        self.processed_dir = Path(processed_dir)
        self.manifest = manifest if manifest is not None else Manifest(MANIFEST_PATH, data_root())
        self._versions: dict[date, str] = {}
        self._maps: dict[int, np.ndarray] = {}
        self._load_index()

    @property
    def index_path(self) -> Path:
        return self.processed_dir / f"imerg_{self.run}_pliquid_index.json"

    def year_path(self, year: int) -> Path:
        return self.processed_dir / f"imerg_{self.run}_pliquid_{year}.npy"

    def _load_index(self) -> None:
        if not self.index_path.exists():
            return
        try:
            versions = json.loads(self.index_path.read_text(encoding="utf-8"))["versions"]
            self._versions = {date.fromisoformat(k): str(v) for k, v in versions.items()}
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise ValueError(f"{self.index_path} is corrupt ({exc})") from exc

    def _save_index(self) -> None:
        present = sorted(self._versions)
        index = {
            "source": f"NASA GPM IMERG V07 {self.run} run daily ({_CFG['runs'][self.run]['short_name']}), "
                      f"variable {VARIABLE}, Hyrax OPeNDAP DAP4 subset",
            "run": self.run, "collection_concept_id": _CFG["runs"][self.run]["concept_id"], "variable": VARIABLE,
            "units": "percent", "dtype": "uint8", "no_data": NO_DATA, "day_basis": "utc", "grid": GRID,
            "orientation": ORIENTATION, "days_present": len(present),
            "first_day": present[0].isoformat() if present else None,
            "last_day": present[-1].isoformat() if present else None,
            "versions": {d.isoformat(): self._versions[d] for d in present}}
        self.processed_dir.mkdir(parents=True, exist_ok=True)
        _write_atomic(self.index_path, json.dumps(index, indent=1, allow_nan=False) + "\n")

    def dates(self) -> list[date]:
        """Days with data in the store, ascending."""
        return sorted(self._versions)

    def _year_map(self, year: int) -> np.ndarray | None:
        if year not in self._maps:
            path = self.year_path(year)
            if not path.exists():
                return None
            stack = np.load(path, mmap_mode="r")
            if stack.shape != (_days_in_year(year), ROWS, COLS) or stack.dtype != np.uint8:
                raise ValueError(f"{path}: expected uint8 {(_days_in_year(year), ROWS, COLS)}, "
                                 f"found {stack.dtype} {stack.shape}")
            self._maps[year] = stack
        return self._maps[year]

    def gather(self, rows, cols, first_day, length: int) -> np.ndarray:
        """Liquid probability (percent) at the given pixels for `length` days from `first_day`: float32 (n, length).

        NaN for every day not present in the store and for every pixel the source marked as no data.
        """
        rows = np.asarray(rows, dtype=np.int64).ravel()
        cols = np.asarray(cols, dtype=np.int64).ravel()
        if rows.shape != cols.shape:
            raise ValueError("rows and cols must have the same length")
        if length < 1:
            raise ValueError("length must be at least 1")
        if np.any((rows < 0) | (rows >= ROWS) | (cols < 0) | (cols >= COLS)):
            raise ValueError(f"pixel outside the {ROWS}x{COLS} domain grid")
        out = np.full((rows.size, length), np.nan, dtype=np.float32)
        day, last, offset = _as_date(first_day), _as_date(first_day) + timedelta(length - 1), 0
        while day <= last:
            segment = (min(date(day.year, 12, 31), last) - day).days + 1
            stack = self._year_map(day.year)
            if stack is not None:
                present = np.fromiter(((day + timedelta(k)) in self._versions for k in range(segment)),
                                      dtype=bool, count=segment)
                if present.any():
                    first = day.timetuple().tm_yday - 1
                    block = np.asarray(stack[first:first + segment, rows, cols]).T[:, present].astype(np.float32)
                    block[block == NO_DATA] = np.nan
                    out[:, offset + np.flatnonzero(present)] = block
            day, offset = day + timedelta(segment), offset + segment
        return out

    def close(self) -> None:
        """Release the memory maps (Windows keeps the files locked while they are open)."""
        self._maps.clear()

    def _open_year_for_write(self, year: int) -> np.ndarray:
        path = self.year_path(year)
        shape = (_days_in_year(year), ROWS, COLS)
        if not path.exists():
            self.processed_dir.mkdir(parents=True, exist_ok=True)
            part = path.with_name(path.name + ".part")
            stack = np.lib.format.open_memmap(part, mode="w+", dtype=np.uint8, shape=shape)
            stack[:] = NO_DATA
            stack.flush()
            del stack
            part.replace(path)
        stack = np.load(path, mmap_mode="r+")
        if stack.shape != shape or stack.dtype != np.uint8:
            raise ValueError(f"{path}: expected uint8 {shape}, found {stack.dtype} {stack.shape}")
        return stack

    def _fetch(self, granule: Granule, sessions: _Sessions, scratch: Path, scratch_manifest: Manifest) -> np.ndarray:
        """Download the subset into `scratch`, decode it, and delete it; the decoded field is returned."""
        dest = scratch / f"{granule.file_name.rsplit('.', 1)[0]}.pliquid.nc4"
        source = f"NASA GPM IMERG V07 {self.run} daily ({_CFG['runs'][self.run]['short_name']}) OPeNDAP subset"
        try:
            for attempt in range(FORMAT_ATTEMPTS):
                download(subset_url(granule), dest, scratch_manifest, source, LICENCE, retries=RETRIES,
                         backoff=BACKOFF_S, session=sessions.get(), force=True)
                try:
                    return read_day(dest, granule.day)
                except ImergFormatError:
                    if attempt == FORMAT_ATTEMPTS - 1:
                        raise
                    time.sleep(BACKOFF_S * 2 ** attempt)
        finally:
            dest.unlink(missing_ok=True)
        raise AssertionError("unreachable")

    def _record(self, years: set[int]) -> None:
        """Manifest the arrays and the index as they stand (the latest entry per path is the current one)."""
        concept_id = _CFG["runs"][self.run]["concept_id"]
        url = f"{CMR_URL}?collection_concept_id={concept_id}"
        source = f"NASA GPM IMERG V07 {self.run} daily {VARIABLE}, decoded to uint8 percent (ingest.imerg_phase)"
        for path in [self.year_path(year) for year in sorted(years)] + [self.index_path]:
            self.manifest.add(path, source, url, LICENCE)

    def update(self, days: list[date], *, workers: int = MAX_WORKERS, log=None) -> dict:
        """Fetch and store every requested day that is not present yet; idempotent and resumable.

        Days already present cost no request. For the others one CMR search is made; a day without a CMR granule is
        `missing`, a day whose granule cannot be fetched or decoded is `failed`; both are tried again by the next
        call. After ABORT_AFTER consecutive failures the remaining days are not attempted. `log(text)` is called at
        each checkpoint. Returns the counts and the lists of missing / failed days (ISO text).
        """
        if not 1 <= workers <= MAX_WORKERS:
            raise ValueError(f"workers must be between 1 and {MAX_WORKERS}, got {workers}")
        wanted = sorted({_as_date(d) for d in days})
        todo = [d for d in wanted if d not in self._versions]
        summary = {"requested": len(wanted), "already_present": len(wanted) - len(todo), "added": 0,
                   "missing": [], "failed": [], "failure_reasons": {}}
        if not todo:
            return summary
        found = discover(self.run, todo[0], todo[-1])
        summary["missing"] = [d.isoformat() for d in todo if d not in found]

        scratch = Path(tempfile.mkdtemp(prefix="imerg_pliquid_"))
        scratch_manifest = Manifest(scratch / "manifest.jsonl", scratch)
        sessions = _Sessions()
        lock = threading.Lock()
        abort = threading.Event()
        consecutive = [0]

        def task(granule: Granule):
            if abort.is_set():
                return granule, None, NOT_ATTEMPTED
            try:
                field = self._fetch(granule, sessions, scratch, scratch_manifest)
            except _FETCH_ERRORS as exc:
                with lock:
                    consecutive[0] += 1
                    if consecutive[0] >= ABORT_AFTER:
                        abort.set()
                return granule, None, type(exc).__name__
            with lock:
                consecutive[0] = 0
            return granule, field, None

        writers: dict[int, np.ndarray] = {}
        touched: set[int] = set()
        started, done = time.monotonic(), 0

        def checkpoint() -> None:
            for stack in writers.values():
                stack.flush()
            self._save_index()
            self._record(touched)
            touched.clear()
            if log is not None:
                log(f"[imerg_phase {self.run}] {done}/{len(found)} fetched, added {summary['added']}, "
                    f"failed {len(summary['failed'])}, {time.monotonic() - started:.0f} s")

        try:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures = [pool.submit(task, found[d]) for d in todo if d in found]
                for future in as_completed(futures):
                    granule, field, reason = future.result()
                    day = granule.day
                    if field is None:
                        summary["failed"].append(day.isoformat())
                        reasons = summary["failure_reasons"]
                        reasons[reason] = reasons.get(reason, 0) + 1
                    else:
                        if day.year not in writers:
                            writers[day.year] = self._open_year_for_write(day.year)
                        writers[day.year][day.timetuple().tm_yday - 1] = field
                        touched.add(day.year)
                        self._versions[day] = granule.version
                        summary["added"] += 1
                    done += 1
                    if done % CHECKPOINT_EVERY == 0:
                        checkpoint()
        except BaseException:
            abort.set()  # queued days return at once instead of being downloaded while the error propagates
            raise
        finally:
            try:
                checkpoint()
            finally:
                for year in writers:
                    self._maps.pop(year, None)
                writers.clear()
                sessions.close()
                shutil.rmtree(scratch, ignore_errors=True)
        summary["failed"].sort()
        return summary


def gather(run: str, rows, cols, first_day, length: int, *, processed_dir=None) -> np.ndarray:
    """Liquid probability (percent) at pixels for `length` days from `first_day`: float32 (n, length), NaN for no data.

    Same shape and conventions as `ImergStore.gather`, so `precipitation * gather(...) / 100` is the expected liquid
    rain. `processed_dir` defaults to data/processed/rain.
    """
    store = PhaseStore(processed_dir if processed_dir is not None else data_root() / "processed" / "rain", run)
    try:
        return store.gather(rows, cols, first_day, length)
    finally:
        store.close()


def resolve_days(run: str, processed_dir, start: str | None, end: str | None) -> list[date]:
    """The days to fetch: those the run's precipitation index lists inside [start, end].

    The default window is HISTORY_START (late) or the first listed day (early) to the last listed day.
    """
    listed = ImergStore(processed_dir, run).dates()
    if not listed:
        raise ValueError(f"the {run} precipitation index lists no day; build it with ingest.imerg_build first")
    first = date.fromisoformat(start) if start else (HISTORY_START if run == "late" else listed[0])
    last = date.fromisoformat(end) if end else listed[-1]
    if last < first:
        raise ValueError(f"empty range: {first} is after {last}")
    return [d for d in listed if first <= d <= last]


def _cmd_update(args, parser) -> int:
    root = data_root()
    processed = root / "processed" / "rain"
    try:
        days = resolve_days(args.run, processed, args.start, args.end)
    except ValueError as exc:
        parser.error(str(exc))
    store = PhaseStore(processed, args.run, manifest=Manifest(args.manifest, root))
    if not days:
        parser.error("the precipitation index lists no day in that range")
    print(f"[imerg_phase {args.run}] {len(days)} days {days[0]}..{days[-1]} listed by the precipitation index",
          flush=True)
    started = time.monotonic()
    summary = store.update(days, workers=args.workers, log=lambda text: print(text, flush=True))
    print(f"[imerg_phase {args.run}] requested {summary['requested']}, already present {summary['already_present']}, "
          f"added {summary['added']}, missing {len(summary['missing'])}, failed {len(summary['failed'])} "
          f"in {time.monotonic() - started:.0f} s", flush=True)
    if summary["missing"]:
        print(f"[imerg_phase {args.run}] no CMR granule: {', '.join(summary['missing'][:20])}"
              f"{' ...' if len(summary['missing']) > 20 else ''}", flush=True)
    if summary["failed"]:
        print(f"[imerg_phase {args.run}] {len(summary['failed'])} failed day(s) {summary['failure_reasons']}; "
              "re-run the same command to retry them", file=sys.stderr)
        return 1
    return 0


def _cmd_status(args, parser) -> int:
    processed = data_root() / "processed" / "rain"
    present = set(PhaseStore(processed, args.run).dates())
    listed = ImergStore(processed, args.run).dates()
    absent = [d for d in listed if d not in present]
    print(f"[imerg_phase {args.run}] days done {len(present)}, missing against the precipitation index "
          f"{len(absent)} of {len(listed)}, first {min(present) if present else '-'}, "
          f"last {max(present) if present else '-'}")
    if absent:
        print(f"[imerg_phase {args.run}] first missing: {', '.join(d.isoformat() for d in absent[:10])}"
              f"{' ...' if len(absent) > 10 else ''}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Store IMERG V07 daily probabilityLiquidPrecipitation for the domain.")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, text in (("update", "fetch the days the precipitation index lists and the store lacks"),
                       ("status", "count days done and missing against the precipitation index")):
        command = commands.add_parser(name, help=text)
        command.add_argument("--run", choices=RUNS, required=True, help="IMERG run: late or early")
        if name == "update":
            command.add_argument("--manifest", type=Path, default=MANIFEST_PATH,
                                 help="manifest for the arrays (default: manifests/data_manifest.jsonl)")
            command.add_argument("--start", help="first UTC day, YYYY-MM-DD (default: 2006-10-01 for late, the "
                                                 "first day of the early precipitation index)")
            command.add_argument("--end", help="last UTC day, YYYY-MM-DD (default: the last day of the index)")
            command.add_argument("--workers", type=int, default=MAX_WORKERS,
                                 help=f"parallel downloads, 1..{MAX_WORKERS} (default {MAX_WORKERS})")
    args = parser.parse_args(argv)
    if args.command == "update" and not 1 <= args.workers <= MAX_WORKERS:
        parser.error(f"--workers must be between 1 and {MAX_WORKERS} (the configured politeness limit)")
    return {"update": _cmd_update, "status": _cmd_status}[args.command](args, parser)


if __name__ == "__main__":
    sys.exit(main())
