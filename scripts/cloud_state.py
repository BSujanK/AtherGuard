"""Keeps the daily live run's data state in a private Hugging Face dataset, so the run can happen on a GitHub Actions runner.

    python scripts/cloud_state.py pull --date YYYY-MM-DD      dataset -> working tree, before the run
    python scripts/cloud_state.py push --date YYYY-MM-DD [--scratch NAME]
                                                              files the run created or changed -> dataset, one commit
    python scripts/cloud_state.py seed --date YYYY-MM-DD      the whole state set of the working tree -> dataset (first time)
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
from datetime import date, timedelta
from pathlib import Path

from huggingface_hub import CommitOperationAdd, HfApi, snapshot_download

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

ISSUE_LOG_DIR = f"{LIVE_DIR}/issued/cloud"         # live/issue_log.py: the lines and files the cloud run issued

STATIC_PATTERNS = (
    "data/processed/alerts/alert_config_v3.json",
    "data/processed/alerts/district_cap/rule_alternative.json",
    "data/processed/alerts/post_rules_v3.json",
    "data/processed/alerts/year_round/levels_year_round.json",
    "data/processed/basemap/india_basemap.npz",
    "data/processed/districts/cell_districts.parquet",
    "data/processed/features/cell_regions.parquet",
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
    patterns.append(f"{ISSUE_LOG_DIR}/log.jsonl")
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


def commit(api: HfApi, repo: str, token: str, root: Path, files: list[str], message: str) -> None:
    operations = [CommitOperationAdd(path_in_repo=path, path_or_fileobj=root / path) for path in files]
    api.create_commit(repo, operations, repo_type=REPO_TYPE, commit_message=message, token=token)


def pull(root: Path, day: date) -> int:
    token, repo = settings()
    patterns = state_patterns(day)
    snapshot_download(repo, repo_type=REPO_TYPE, local_dir=root, allow_patterns=patterns, token=token)
    pulled = {path: sha256_of(root / path) for path in local_files(root, patterns)}
    record = root / PULLED_RECORD
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text(json.dumps(pulled), encoding="utf-8")
    print(f"pulled {len(pulled)} files for {day}")
    return 0


def push(root: Path, day: date, scratch: str | None = None) -> int:
    """Upload what the run of `day` created or changed. A backtest writes to `data/<scratch>` and `reports/<scratch>`
    instead of the live directories (a configuration override); those are uploaded too and its status is read there."""
    token, repo = settings()
    record = root / PULLED_RECORD
    pulled = json.loads(record.read_text(encoding="utf-8")) if record.is_file() else {}
    patterns = state_patterns(day) + ([f"data/{scratch}/*", f"reports/{scratch}/*"] if scratch else [])
    files = changed_files(root, patterns, pulled)
    if not files:
        print(f"nothing to push for {day}")
        return 0
    status = run_status(root, day, f"data/{scratch}" if scratch else LIVE_DIR)
    commit(HfApi(), repo, token, root, files, f"{day}: {'backtest, ' if scratch else ''}{status}")
    print(f"pushed {len(files)} files for {day}")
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


def sync_issue_log(source: Path, target: Path) -> int:
    """Copy the cloud run's issue log into the local one and return the number of new lines. A log is only ever extended: one that does not start
    with the lines already held here has been rewritten, and nothing is copied."""
    if not (source / "log.jsonl").is_file():
        return 0
    new, held = (source / "log.jsonl").read_bytes(), b""
    if (target / "log.jsonl").is_file():
        held = (target / "log.jsonl").read_bytes()
    if not new.startswith(held):
        raise RewrittenLog("the issue log in the dataset does not continue the local copy; nothing was copied from it")
    for path in sorted(p for p in source.rglob("*") if p.is_file() and p.name != "log.jsonl"):
        copy = target / path.relative_to(source)
        if not copy.is_file():
            copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, copy)
    target.mkdir(parents=True, exist_ok=True)
    (target / "log.jsonl.part").write_bytes(new)
    (target / "log.jsonl.part").replace(target / "log.jsonl")
    return new.count(b"\n") - held.count(b"\n")


class RewrittenLog(RuntimeError):
    """The issue log in the dataset is not a continuation of the one held here."""


def pull_live(live_dir: Path, since: date | None, missing: bool = False, before: date | None = None) -> int:
    """Copy finished days (those with a run.json) of the dataset's `data/live` into `live_dir`: the ones newer than `since`, or with `missing`
    every one `live_dir` has no finished run of; `before` leaves out that day and later ones. A day is copied whole under a temporary name and
    renamed, so a reader never sees half a day. The cloud run's issue log comes with them."""
    token, repo = settings()
    listing = HfApi().list_repo_tree(repo, path_in_repo=LIVE_DIR, repo_type=REPO_TYPE, token=token)
    days = []
    for entry in listing:
        try:
            days.append(date.fromisoformat(Path(entry.path).name))
        except ValueError:
            continue
    days = sorted(d for d in days if (since is None or d > since) and (before is None or d < before)
                  and not (missing and (live_dir / d.isoformat() / "run.json").is_file()))
    copied = []
    with tempfile.TemporaryDirectory() as scratch:
        snapshot_download(repo, repo_type=REPO_TYPE, local_dir=scratch, token=token,
                          allow_patterns=[f"{ISSUE_LOG_DIR}/*", *(f"{LIVE_DIR}/{d.isoformat()}/*" for d in days)])
        for d in days:
            source = Path(scratch) / LIVE_DIR / d.isoformat()
            if not (source / "run.json").is_file():
                continue
            target = live_dir / d.isoformat()
            staged = target.with_name(target.name + ".part")
            shutil.rmtree(staged, ignore_errors=True)
            shutil.copytree(source, staged)
            shutil.rmtree(target, ignore_errors=True)
            staged.rename(target)
            copied.append(d)
        lines = sync_issue_log(Path(scratch) / ISSUE_LOG_DIR, live_dir / "issued" / "cloud")
    print((f"pulled {len(copied)} days: {', '.join(d.isoformat() for d in copied)}" if copied else "no new days in the dataset")
          + (f"; {lines} new lines of the cloud issue log" if lines else ""))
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
    sub.add_parser("squash")
    live = sub.add_parser("pull-live")
    which = live.add_mutually_exclusive_group()
    which.add_argument("--since", type=date.fromisoformat, default=None, help="only days after this one, YYYY-MM-DD")
    which.add_argument("--missing", action="store_true", help="every day the live directory has no finished run of")
    live.add_argument("--before", type=date.fromisoformat, default=None, help="only days before this one, YYYY-MM-DD")
    live.add_argument("--live-dir", type=Path, default=REPO_ROOT / LIVE_DIR)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_arguments(argv)
    try:
        if args.command == "squash":
            return squash()
        if args.command == "pull-live":
            return pull_live(args.live_dir, args.since, args.missing, args.before)
        if args.command == "push":
            return push(args.root, args.date, args.scratch)
        return {"pull": pull, "seed": seed}[args.command](args.root, args.date)
    except RewrittenLog as exc:
        print(f"cloud_state {args.command} failed: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        # The text of a Hub error names the repository: the log of a public repository must not.
        status = getattr(getattr(exc, "response", None), "status_code", None)
        print(f"cloud_state {args.command} failed: {type(exc).__name__}" + (f" (HTTP {status})" if status else ""),
              file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
