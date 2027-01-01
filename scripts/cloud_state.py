"""Keeps the daily live run's data state in a private Hugging Face dataset, so the run can happen on a GitHub Actions runner.

    python scripts/cloud_state.py pull --date YYYY-MM-DD      dataset -> working tree, before the run
    python scripts/cloud_state.py push --date YYYY-MM-DD [--scratch NAME]
                                                              files the run created or changed -> dataset, one commit
    python scripts/cloud_state.py seed --date YYYY-MM-DD      the whole state set of the working tree -> dataset (first time)
    python scripts/cloud_state.py missing --date YYYY-MM-DD [--days 3]
                                                              the days before the date that have no finished run, one a line
    python scripts/cloud_state.py pull-record                 what the landslide check reads: the issue logs, every level
                                                              issued, the reported landslides and the closed months
    python scripts/cloud_state.py push-record                 its report and the closed months -> dataset
    python scripts/cloud_state.py squash                      squash the dataset history (the year files are rewritten daily)
    python scripts/cloud_state.py pull-live [--since YYYY-MM-DD | --missing] [--before YYYY-MM-DD] [--live-dir DIR]
                                                              finished days of data/live newer than --since, or every one
                                                              DIR lacks, and the cloud run's issue log -> DIR

HF_TOKEN and AETHERGUARD_STATE_REPO (`<user>/<name>`) come from the environment and are never printed: the Actions log of
a public repository is public.

`state_patterns(day)` is the list of files the run of `day` may read or write (docs/superpowers/specs/
2026-12-06-aetherguard-cloud-daily-run.md section 3). A pattern is either one file or `<directory>/*`, which means
everything below that directory, the way `huggingface_hub` matches it.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import tempfile
import threading
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from huggingface_hub import CommitOperationAdd, CommitOperationDelete, HfApi, snapshot_download

from aetherguard.live import issue_log, lock

REPO_ROOT = Path(__file__).resolve().parents[1]
REPO_TYPE = "dataset"
TOKEN_VARIABLE = "HF_TOKEN"
REPO_VARIABLE = "AETHERGUARD_STATE_REPO"
LIVE_DIR = "data/live"
RAIN_DIR = "data/processed/rain"
INTENSITY_DIR = "data/processed/imerg_intensity/late"
REPLAY_DIR = "data/processed/alerts/replay"
PULLED_RECORD = "data/.cloud_state_pulled.json"

BEFORE_DAYS, AFTER_DAYS = 14, 4        # forecast and half-hourly day files near the run date (spec section 3)
LIVE_FULL_DAYS = 3                     # the IMD real-time grids are looked up in the raw folders of D-3..D
LIVE_HISTORY_DAYS = 30                 # hysteresis_history_days of configs/live_run.yaml; live/audit.py reads 30 as well
LIVE_HISTORY_FILES = ("alerts.parquet", "run.json", "features_D0.parquet")

RETRY_WAITS = (20, 60)                 # seconds; the Hub now and then refuses a request that works a minute later

SCRATCH_PREFIX = f"aetherguard-sync-{os.getpid()}-"      # one per process: the time limit removes only its own
LOG_FILES_AT_ONCE = 200
ISSUE_LOG_DIR = f"{LIVE_DIR}/issued/cloud"         # live/issue_log.py: the lines and files the cloud run issued
CLOSED_MONTHS = issue_log.closed_file(Path(LIVE_DIR)).as_posix()
CELL_REGIONS = "data/processed/features/cell_regions.parquet"

# The landslide check (`verify accountability`) looks at every day since the service began, not only at the last ones.
RECORD_INPUTS = (*(f"{LIVE_DIR}/issued/{host}/{name}" for host in issue_log.HOSTS for name in ("log.jsonl", "levels/*")),
                 "data/raw/manual/live_events/*", CELL_REGIONS, CLOSED_MONTHS)
RECORD_RESULTS = (CLOSED_MONTHS, f"{LIVE_DIR}/accountability.json", f"{LIVE_DIR}/accountability.md")

STATIC_PATTERNS = (
    "data/processed/alerts/alert_config_v3.json",
    "data/processed/alerts/district_cap/rule_alternative.json",
    "data/processed/alerts/post_rules_v3.json",
    "data/processed/alerts/year_round/levels_year_round.json",
    "data/processed/basemap/india_basemap.npz",
    "data/processed/districts/cell_districts.parquet",
    CELL_REGIONS,
    "data/processed/features/samples/samples_manifest.json",
    "data/processed/features/static_w5/cell_static.parquet",
    "data/processed/hazard/model_v3_live/*",
    "data/processed/hazard/model_v4_live/*",
    "data/processed/hazard/model_v4_static_live/*",
    "data/processed/integrity/model/*",
    "data/processed/places/cell_places.parquet",
    "data/processed/terrain/cell_terrain.parquet",
    f"{RAIN_DIR}/forecast_maps.json",
    "data/raw/ghcnd/ghcnd-inventory.txt",
    "data/raw/ghcnd/ghcnd-stations.txt",
)


def _days(day: date, before: int, after: int) -> list[date]:
    return [day + timedelta(days=k) for k in range(-before, after + 1)]


def state_patterns(day: date) -> list[str]:
    """Everything the run of IST date `day` reads or writes in the working tree, relative to the repository root."""
    patterns = list(STATIC_PATTERNS)
    for run in ("late", "early"):
        patterns.append(f"{RAIN_DIR}/imerg_{run}_index.json")
        patterns += [f"{RAIN_DIR}/imerg_{run}_{year}.npy" for year in (day.year - 1, day.year)]
        patterns.append(f"{RAIN_DIR}/imerg_{run}_pliquid_index.json")
        patterns += [f"{RAIN_DIR}/imerg_{run}_pliquid_{year}.npy" for year in (day.year - 1, day.year)]
    for d in _days(day, BEFORE_DAYS, AFTER_DAYS):
        patterns += [f"{RAIN_DIR}/ecmwf_imdday_{d.isoformat()}.npz", f"{RAIN_DIR}/gfs_imdday_{d.isoformat()}.npz",
                     f"{INTENSITY_DIR}/{d.year}/{d:%Y%m%d}.npz"]
    patterns.append(f"{LIVE_DIR}/cache/*")
    patterns += [f"{LIVE_DIR}/{d.isoformat()}/*" for d in _days(day, LIVE_FULL_DAYS, 0)]
    patterns += [f"{LIVE_DIR}/{(day - timedelta(days=k)).isoformat()}/{name}"
                 for k in range(LIVE_FULL_DAYS + 1, LIVE_HISTORY_DAYS + 1) for name in LIVE_HISTORY_FILES]
    patterns += [f"{ISSUE_LOG_DIR}/log.jsonl", CLOSED_MONTHS]
    patterns += [f"{ISSUE_LOG_DIR}/{kind}/{d.isoformat()}/*" for kind in ("levels", "cap") for d in _days(day, LIVE_FULL_DAYS, 0)]
    patterns += [f"{REPLAY_DIR}/store_manifest.json", f"{REPLAY_DIR}/live/*",
                 f"reports/live/{day.isoformat()}.md", f"reports/live/audit/{day.isoformat()}.json"]
    return patterns


def local_files(root: Path, patterns: list[str]) -> list[str]:
    """Repository-relative paths of the files under `root` that `patterns` name, sorted. Partial writes (`*.part*`) are
    left out: an interrupted run leaves them behind."""
    found = set()
    for pattern in patterns:
        if pattern.endswith("/*"):
            found.update(p.relative_to(root).as_posix() for p in (root / pattern[:-2]).rglob("*") if p.is_file())
        elif (root / pattern).is_file():
            found.add(pattern)
    return sorted(path for path in found if ".part" not in Path(path).name)


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def changed_files(root: Path, patterns: list[str], pulled: dict[str, str]) -> list[str]:
    """The files of `patterns` that are new or differ from what `pull` recorded."""
    return [path for path in local_files(root, patterns) if pulled.get(path) != sha256_of(root / path)]


def run_status(root: Path, day: date, live_dir: str = LIVE_DIR) -> str:
    summary = root / live_dir / day.isoformat() / "run.json"
    if not summary.is_file():
        return "no run.json"
    record = json.loads(summary.read_text(encoding="utf-8"))
    return f"{record['status']}, retry recommended" if record.get("retry_recommended") else record["status"]


def settings() -> tuple[str, str]:
    values = {name: os.environ.get(name, "") for name in (TOKEN_VARIABLE, REPO_VARIABLE)}
    missing = [name for name, value in values.items() if not value]
    if missing:
        raise SystemExit(f"set the environment variable(s): {', '.join(missing)}")
    return values[TOKEN_VARIABLE], values[REPO_VARIABLE]


def download(repo: str, token: str, folder, patterns: list[str]) -> None:
    """`snapshot_download` of the newest revision. When the Hub cannot be reached it returns the folder as it is, without an error;
    asking for the revision first makes that a failure."""
    revision = HfApi().repo_info(repo, repo_type=REPO_TYPE, token=token).sha
    snapshot_download(repo, repo_type=REPO_TYPE, local_dir=folder, allow_patterns=patterns, token=token, revision=revision)


def commit(api: HfApi, repo: str, token: str, root: Path, files: list[str], message: str, gone: tuple | list = ()) -> None:
    operations = [CommitOperationAdd(path_in_repo=path, path_or_fileobj=root / path) for path in files]
    operations += [CommitOperationDelete(path_in_repo=path) for path in gone]
    api.create_commit(repo, operations, repo_type=REPO_TYPE, commit_message=message, token=token)


def pull(root: Path, patterns: list[str], what: str) -> int:
    token, repo = settings()
    download(repo, token, root, patterns)
    pulled = {path: sha256_of(root / path) for path in local_files(root, patterns)}
    record = root / PULLED_RECORD
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text(json.dumps(pulled), encoding="utf-8")
    print(f"pulled {len(pulled)} files for {what}")
    return 0


def pulled_files(root: Path) -> dict[str, str]:
    record = root / PULLED_RECORD
    return json.loads(record.read_text(encoding="utf-8")) if record.is_file() else {}


def push_record(root: Path) -> int:
    """Upload the report of the landslide check and the closed months."""
    token, repo = settings()
    files = changed_files(root, list(RECORD_RESULTS), pulled_files(root))
    if files:
        commit(HfApi(), repo, token, root, files, "Landslide check")
    print(f"pushed {len(files)} files of the landslide check")
    return 0


def push(root: Path, day: date, scratch: str | None = None) -> int:
    """Upload what the run of `day` created or changed, and remove the files of that day which it deleted (a lead or an evidence file
    of an earlier run of the day would otherwise come back with the next pull). A backtest writes to `data/<scratch>` and `reports/<scratch>`
    instead of the live directories (a configuration override); those are uploaded too and its status is read there."""
    token, repo = settings()
    pulled = pulled_files(root)
    patterns = state_patterns(day) + ([f"data/{scratch}/*", f"reports/{scratch}/*"] if scratch else [])
    files = changed_files(root, patterns, pulled)
    gone = sorted(path for path in pulled if path.startswith(f"{LIVE_DIR}/{day.isoformat()}/") and not (root / path).exists())
    if not files and not gone:
        print(f"nothing to push for {day}")
        return 0
    status = run_status(root, day, f"data/{scratch}" if scratch else LIVE_DIR)
    commit(HfApi(), repo, token, root, files, f"{day}: {'backtest, ' if scratch else ''}{status}", gone)
    print(f"pushed {len(files)} files for {day}" + (f", removed {len(gone)}" if gone else ""))
    return 0


def missing(day: date, days: int) -> int:
    """Print the days before `day` without a finished run in the dataset, the oldest first."""
    token, repo = settings()
    api = HfApi()
    api.repo_info(repo, repo_type=REPO_TYPE, token=token)       # file_exists answers False for a dataset it may not see
    for d in _days(day, days, -1):
        if not api.file_exists(repo, f"{LIVE_DIR}/{d.isoformat()}/run.json", repo_type=REPO_TYPE, token=token):
            print(d.isoformat())
    return 0


def seed(root: Path, day: date) -> int:
    token, repo = settings()
    files = local_files(root, state_patterns(day))
    api = HfApi()
    api.create_repo(repo, repo_type=REPO_TYPE, private=True, exist_ok=True, token=token)
    commit(api, repo, token, root, files, f"Seed the state set for {day}")
    print(f"seeded {len(files)} files for {day}")
    return 0


def squash() -> int:
    token, repo = settings()
    HfApi().super_squash_history(repo, repo_type=REPO_TYPE, commit_message="Squash history (monthly)", token=token)
    print("squashed the dataset history")
    return 0


class RewrittenLog(RuntimeError):
    """The issue log in the dataset is not a continuation of the one held here."""


def new_log_files(log: bytes, target: Path) -> list[str]:
    """The files the lines of the cloud's log name and `target` lacks. A log is only ever extended: one that does not start with the
    lines already held here has been rewritten, and nothing at all is copied."""
    held = (target / "log.jsonl").read_bytes() if (target / "log.jsonl").is_file() else b""
    if not log.startswith(held):
        raise RewrittenLog("the issue log in the dataset does not continue the local copy; nothing was copied")
    named = [item["file"] for line in log.decode("utf-8").splitlines() for entry in [json.loads(line)]
             for item in (entry["snapshot"], *entry["messages"])]
    return [name for name in named if not (target / name).is_file()]


def install(source: Path, target: Path) -> None:
    """Copy a file so that `target` is either absent or whole."""
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    shutil.copyfile(source, part)
    part.replace(target)


def record_sync(live_dir: Path, reason: str | None, rewritten: bool = False) -> None:
    """What `live health` reads: whether the last copy from the dataset worked."""
    live_dir.mkdir(parents=True, exist_ok=True)
    (live_dir / "cloud_sync.json").write_text(json.dumps(
        {"at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "ok": reason is None, "reason": reason,
         "rewritten": rewritten}) + "\n", encoding="utf-8")


def stop_after(seconds: float, live_dir: Path) -> threading.Timer:
    """End the process when the copy takes longer than `seconds`: it must not hold up the run. A half-copied day is never visible."""
    def stop():
        record_sync(live_dir, f"stopped after {seconds:.0f} s")
        print(f"cloud_state pull-live stopped after {seconds:.0f} s", file=sys.stderr, flush=True)
        for folder in Path(tempfile.gettempdir()).glob(f"{SCRATCH_PREFIX}*"):
            shutil.rmtree(folder, ignore_errors=True)
        os._exit(1)
    timer = threading.Timer(seconds, stop)
    timer.daemon = True
    timer.start()
    return timer


def publish_gauges(source: Path, replay_dir: Path, day: date) -> None:
    """Add a copied day to the `live` set of the replay store at `replay_dir`, which answers the cell detail and the gauges of the
    dashboard. `source` holds the dataset's store; a day it lacks is left out and stays visible on the map."""
    alerts, manifest = source / "live" / "alerts" / f"{day}.parquet", source / "store_manifest.json"
    if not (alerts.is_file() and manifest.is_file()):
        return
    import pandas as pd
    from aetherguard.live.run import publish_replay_day
    theirs = json.loads(manifest.read_text(encoding="utf-8"))["sets"]["live"]
    ours = replay_dir / "store_manifest.json"
    held = json.loads(ours.read_text(encoding="utf-8"))["sets"].get("live") if ours.is_file() else None
    about = {key: value for key, value in (held or theirs).items() if key in ("source", "thresholds", "thresholds_by_region")}
    sensors = source / "live" / "sensors" / f"{day}.parquet"
    publish_replay_day(replay_dir, "live", pd.read_parquet(alerts), about, pd.read_parquet(sensors) if sensors.is_file() else None,
                       None if sensors.is_file() else theirs.get("sensor_gaps", {}).get(day.isoformat()))


def pull_live(live_dir: Path, since: date | None, missing: bool = False, before: date | None = None,
              replay_dir: Path | None = None) -> int:
    """Copy finished days (those with a run.json) of the dataset's `data/live` into `live_dir`: the ones newer than `since`, or with `missing`
    every one `live_dir` has no finished run of; `before` leaves out that day and later ones. A day is copied whole under a temporary name and
    renamed, so a reader never sees half a day, and added to the replay store at `replay_dir`. New lines of the cloud run's issue log come with them."""
    token, repo = settings()
    days = []
    for entry in HfApi().list_repo_tree(repo, path_in_repo=LIVE_DIR, repo_type=REPO_TYPE, token=token):
        try:
            days.append(date.fromisoformat(Path(entry.path).name))
        except ValueError:
            continue

    def wanted(d: date) -> bool:
        return not (missing and (live_dir / d.isoformat() / "run.json").is_file())
    days = sorted(d for d in days if (since is None or d > since) and (before is None or d < before) and wanted(d))
    held, copied, lines = live_dir / "issued" / "cloud", [], 0
    with tempfile.TemporaryDirectory(prefix=SCRATCH_PREFIX) as scratch:
        def fetch(*patterns: str) -> None:
            download(repo, token, scratch, list(patterns))
        issued = Path(scratch) / ISSUE_LOG_DIR
        fetch(f"{ISSUE_LOG_DIR}/log.jsonl")
        log = (issued / "log.jsonl").read_bytes() if (issued / "log.jsonl").is_file() else b""
        files = new_log_files(log, held) if log else []
        for d in days:                                      # one at a time: a copy that is stopped keeps the days it has
            fetch(f"{LIVE_DIR}/{d.isoformat()}/*", f"{REPLAY_DIR}/store_manifest.json",
                  *(f"{REPLAY_DIR}/live/{kind}/{d.isoformat()}.parquet" for kind in ("alerts", "sensors")))
            source, target = Path(scratch) / LIVE_DIR / d.isoformat(), live_dir / d.isoformat()
            with lock.writing(live_dir):
                if not (source / "run.json").is_file() or not wanted(d):         # a local run may have finished meanwhile
                    continue
                staged = target.with_name(target.name + ".part")
                shutil.rmtree(staged, ignore_errors=True)
                shutil.copytree(source, staged)
                if replay_dir is not None:                                       # first, so that a day whose tables fail is tried again
                    publish_gauges(Path(scratch) / REPLAY_DIR, replay_dir, d)
                shutil.rmtree(target, ignore_errors=True)
                staged.rename(target)
            copied.append(d)
        for start in range(0, len(files), LOG_FILES_AT_ONCE):
            batch = files[start:start + LOG_FILES_AT_ONCE]
            fetch(*(f"{ISSUE_LOG_DIR}/{name}" for name in batch))
            for name in batch:
                if (issued / name).is_file():
                    install(issued / name, held / name)
        if log:
            before_bytes = (held / "log.jsonl").read_bytes() if (held / "log.jsonl").is_file() else b""
            install(issued / "log.jsonl", held / "log.jsonl")
            lines = log.count(b"\n") - before_bytes.count(b"\n")
    print((f"pulled {len(copied)} days: {', '.join(d.isoformat() for d in copied)}" if copied else "no new days in the dataset")
          + (f"; {lines} new lines of the cloud issue log" if lines else ""))
    record_sync(live_dir, None)
    return 0


def parse_arguments(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("pull", "push", "seed"):
        command = sub.add_parser(name)
        command.add_argument("--date", type=date.fromisoformat, required=True, help="the IST date of the run, YYYY-MM-DD")
        command.add_argument("--root", type=Path, default=REPO_ROOT, help="the working tree (default: this repository)")
        if name == "push":
            command.add_argument("--scratch", help="folder name under data/ and reports/ that a backtest wrote to")
    for name in ("pull-record", "push-record"):
        sub.add_parser(name).add_argument("--root", type=Path, default=REPO_ROOT, help="the working tree (default: this repository)")
    gaps = sub.add_parser("missing")
    gaps.add_argument("--date", type=date.fromisoformat, required=True, help="the IST date whose earlier days are looked at")
    gaps.add_argument("--days", type=int, default=3, help="how many of them (the sources hold a few days)")
    sub.add_parser("squash")
    live = sub.add_parser("pull-live")
    which = live.add_mutually_exclusive_group()
    which.add_argument("--since", type=date.fromisoformat, default=None, help="only days after this one, YYYY-MM-DD")
    which.add_argument("--missing", action="store_true", help="every day the live directory has no finished run of")
    live.add_argument("--before", type=date.fromisoformat, default=None, help="only days before this one, YYYY-MM-DD")
    live.add_argument("--live-dir", type=Path, default=REPO_ROOT / LIVE_DIR)
    live.add_argument("--replay-dir", type=Path, default=None,
                      help="the replay store the days are added to (default: this tree's own for its own live directory, else none)")
    live.add_argument("--time-limit", type=float, default=None, help="give up after this many seconds")
    return parser.parse_args(argv)


def execute(args: argparse.Namespace) -> int:
    if args.command == "squash":
        return squash()
    if args.command == "missing":
        return missing(args.date, args.days)
    if args.command == "pull-live":
        timer = stop_after(args.time_limit, args.live_dir) if args.time_limit else None
        try:
            return pull_live(args.live_dir, args.since, args.missing, args.before, args.replay_dir)
        finally:
            if timer:
                timer.cancel()
    if args.command == "push":
        return push(args.root, args.date, args.scratch)
    if args.command == "push-record":
        return push_record(args.root)
    if args.command == "seed":
        return seed(args.root, args.date)
    if args.command == "pull-record":
        return pull(args.root, list(RECORD_INPUTS), "the landslide check")
    return pull(args.root, state_patterns(args.date), args.date.isoformat())


def main(argv: list[str] | None = None) -> int:
    args = parse_arguments(argv)
    if args.command == "pull-live" and args.replay_dir is None and args.live_dir.resolve() == (REPO_ROOT / LIVE_DIR).resolve():
        args.replay_dir = REPO_ROOT / REPLAY_DIR
    # The laptop's copy comes round again by itself and must not hold up its run.
    waits = [] if args.command == "pull-live" else list(RETRY_WAITS)
    while True:
        try:
            return execute(args)
        except (RewrittenLog, lock.Locked) as exc:
            record_sync(args.live_dir, str(exc), isinstance(exc, RewrittenLog))
            print(f"cloud_state {args.command} failed: {exc}", file=sys.stderr)
            return 1
        except Exception as exc:
            # The text of a Hub error names the repository: the log of a public repository must not.
            status = getattr(getattr(exc, "response", None), "status_code", None)
            text = type(exc).__name__ + (f" (HTTP {status})" if status else "")
            if args.command == "pull-live":
                record_sync(args.live_dir, text)
            print(f"cloud_state {args.command} failed: {text}" + (f"; again in {waits[0]} s" if waits else ""), file=sys.stderr, flush=True)
            if not waits:
                return 1
            time.sleep(waits.pop(0))


if __name__ == "__main__":
    raise SystemExit(main())
