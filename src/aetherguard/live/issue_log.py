"""The issue log: what was issued, when, kept so that a later run cannot rewrite it (spec 2026-12-23, part A).

    python -m aetherguard.live log verify     # recompute the chain and every checksum; exit 1 when something differs
    python -m aetherguard.live log import     # once: the days published before the log existed

`<live_dir>/issued/<issuer>/log.jsonl` has one line per publication, retries and forced reruns included. A line holds the
time of issue, the code commit, the model cards, the audit result, the checksums of the published files and the hash of the line
before it. `levels/<run date>/<seq>.parquet` holds the level, risk and confidence of every cell and lead of that publication and is never
overwritten. `<issuer>` is `local` or `cloud`: the two hosts publish the same days independently.

The chain shows an edit only against a copy of its last hash kept elsewhere; the bulletin and the public log of the cloud
run print that hash.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from ..config import PROJECT_ROOT
from ..manifest import sha256_file

IST = timezone(timedelta(hours=5, minutes=30), "IST")
ISSUED_DIR, LOG_FILE = "issued", "log.jsonl"
HOSTS = ("local", "cloud")
GENESIS = "0" * 64
LIVE, IMPORTED = "live", "imported"
ADVANCE, SAME_DAY, AFTER = "advance", "same_day", "after"
SNAPSHOT_COLUMNS = ("cell_id", "lead", "level", "risk", "confidence")
PUBLISHED_FILES = ("alerts.parquet", "risk_D0.parquet", "risk_D1.parquet", "risk_D2.parquet", "risk_D3.parquet",
                   "district_warnings.json")


class IssueLogError(RuntimeError):
    """The log cannot be read or extended."""


# ---------------------------------------------------------------------------------------------------- reading

def current_issuer() -> str:
    return "cloud" if os.environ.get("GITHUB_ACTIONS") == "true" else "local"


def log_dir(live_dir: Path, issuer: str) -> Path:
    return Path(live_dir) / ISSUED_DIR / issuer


def issuers(live_dir: Path) -> list[str]:
    return sorted(p.parent.name for p in (Path(live_dir) / ISSUED_DIR).glob(f"*/{LOG_FILE}"))


def entries(live_dir: Path, issuer: str) -> list[dict]:
    """The lines of one log, oldest first; an empty list when there is none."""
    path = log_dir(live_dir, issuer) / LOG_FILE
    if not path.is_file():
        return []
    out = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        try:
            out.append(json.loads(line))
        except ValueError as exc:
            raise IssueLogError(f"{path.name} of {issuer}: line {number} is not readable") from exc
    return out


def all_entries(live_dir: Path) -> list[dict]:
    """The lines of every issuer's log, by time of issue."""
    return sorted((e for name in issuers(live_dir) for e in entries(live_dir, name)), key=lambda e: e["issued_utc"])


def closed_file(live_dir: Path) -> Path:
    """The closed months of the running score (`verify.accountability`)."""
    return Path(live_dir) / ISSUED_DIR / "running_score" / "closed.jsonl"


def closed_months(live_dir: Path) -> list[dict]:
    """The months already scored, oldest first. They are never computed again."""
    path, previous, out = closed_file(live_dir), GENESIS, []
    for number, text in enumerate(path.read_text(encoding="utf-8").splitlines() if path.is_file() else [], start=1):
        try:
            line = json.loads(text)
        except ValueError as exc:
            raise IssueLogError(f"{path.name}: line {number} is not readable") from exc
        if line["previous"] != previous or line["hash"] != entry_hash(line):
            raise IssueLogError(f"{path.name}: the line of {line['month']} was changed after it was written")
        previous = line["hash"]
        out.append(line)
    return out


def snapshot(live_dir: Path, entry: dict) -> pd.DataFrame:
    return pd.read_parquet(log_dir(live_dir, entry["issuer"]) / entry["snapshot"]["file"])


def timing(issued_utc: str, target: date) -> str:
    """Whether a statement about IST day `target` was issued before that day, on it, or after it."""
    day = datetime.fromisoformat(issued_utc).astimezone(IST).date()
    return ADVANCE if day < target else SAME_DAY if day == target else AFTER


# ---------------------------------------------------------------------------------------------------- writing

def entry_hash(entry: dict) -> str:
    body = {k: v for k, v in entry.items() if k != "hash"}
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")).hexdigest()


def code_commit() -> str | None:
    """The commit of the running code, with `+changes` when tracked files differ from it; None outside a git checkout."""
    try:
        def git(*args):
            return subprocess.run(["git", "-C", str(PROJECT_ROOT), *args], capture_output=True, text=True, timeout=30,
                                  check=True).stdout.strip()
        return git("rev-parse", "HEAD") + ("+changes" if git("status", "--porcelain", "--untracked-files=no") else "")
    except (OSError, subprocess.SubprocessError):
        return None


def snapshot_table(run_dir: Path, summary: dict) -> pd.DataFrame:
    """The published level, risk and confidence of every cell of every published lead."""
    parts = []
    for key, info in sorted(summary["leads"].items()):
        if not info["published"]:
            continue
        name = "alerts.parquet" if key == "0" else f"risk_D{key}.parquet"
        table = pd.read_parquet(Path(run_dir) / name, columns=["cell_id", "level", "risk", "confidence"])
        parts.append(table.assign(lead=np.int8(int(key))))
    out = pd.concat(parts, ignore_index=True)[list(SNAPSHOT_COLUMNS)]
    return out.astype({"cell_id": "int64", "level": "int8", "risk": "float32", "confidence": "category"})


def _write_new(path: Path, write) -> str:
    """Write a file of a new line and return its checksum. One that exists already was left by a run stopped before its line was
    written; it is kept under another name."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        os.replace(path, path.with_name(path.name + ".orphan"))
    part = path.with_name(path.name + ".part")
    write(part)
    os.replace(part, path)
    return sha256_file(path)


def finish_last_line(path: Path) -> None:
    """A run stopped while it wrote its line leaves a line without an end: complete it if it can be read, else move it out."""
    raw = path.read_bytes() if path.is_file() else b""
    if not raw or raw.endswith(b"\n"):
        return
    kept, _, fragment = raw.rpartition(b"\n")
    kept += b"\n" if kept else b""
    try:
        json.loads(fragment)
        kept = raw + b"\n"
    except ValueError:
        with path.with_name(path.name + ".fragments").open("ab") as handle:
            handle.write(fragment + b"\n")
    part = path.with_name(path.name + ".part")
    part.write_bytes(kept)
    os.replace(part, path)


def write_line(path: Path, line: dict) -> None:
    """Append `line` to a chained file and see it on the disk."""
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(line, ensure_ascii=False) + "\n")
        handle.flush()
        os.fsync(handle.fileno())


def append(live_dir: Path, issuer: str, summary: dict, issued: datetime, kind: str = LIVE, messages: list[dict] = (),
           commit: str | None = None) -> dict:
    """Record the publication `summary` (its files are in `<live_dir>/<date>`) and return the new line. `messages` are the
    CAP messages of the publication ({..., "xml": bytes}); each is written beside the log and listed without its text."""
    folder, run_dir = log_dir(live_dir, issuer), Path(live_dir) / summary["date"]
    finish_last_line(folder / LOG_FILE)
    previous = entries(live_dir, issuer)
    seq = len(previous) + 1
    levels = f"levels/{summary['date']}/{seq:06d}.parquet"
    table = snapshot_table(run_dir, summary)
    digest = _write_new(folder / levels, lambda part: table.to_parquet(part, index=False, compression="zstd"))
    listed = []
    for message in messages:
        name = f"cap/{summary['date']}/{message['identifier']}.xml"
        listed.append({**{k: v for k, v in message.items() if k != "xml"}, "file": name,
                       "sha256": _write_new(folder / name, lambda part, m=message: part.write_bytes(m["xml"]))})
    models = {k: summary[k] for k in ("model", "forecast_model") if summary.get(k)}
    entry = {
        "seq": seq, "previous": previous[-1]["hash"] if previous else GENESIS, "issuer": issuer, "kind": kind,
        "issued_utc": issued.astimezone(timezone.utc).isoformat(timespec="seconds"), "run_date": summary["date"],
        "forced": bool(summary.get("forced")), "commit": commit,
        "models": {k: {"dir": m.get("dir"), "card_sha256": m.get("card_sha256")} for k, m in models.items()},
        "leads": {k: ({"date": v["date"], "published": True, "levels": v["levels"], "n_scored": v["n_scored"]} if v["published"]
                      else {"date": v["date"], "published": False, "reason": v["reason"]}) for k, v in summary["leads"].items()},
        "audit_violations": (summary.get("audit") or {}).get("total_violations"),
        "failed_sources": summary.get("failed_sources", []),
        "files": {n: sha256_file(run_dir / n) for n in PUBLISHED_FILES if (run_dir / n).is_file()},
        "snapshot": {"file": levels, "sha256": digest, "rows": len(table)}, "messages": listed}
    entry["hash"] = entry_hash(entry)
    write_line(folder / LOG_FILE, entry)
    return entry


def import_days(live_dir: Path, issuer: str = "local", say=print) -> int:
    """The finished days of `live_dir` from before the log existed, by the time their files were computed. Only into an empty
    log, so an import can never follow a live line."""
    if entries(live_dir, issuer):
        raise IssueLogError(f"the log of {issuer} has entries already; days are imported only into an empty log")
    days = []
    for path in Path(live_dir).glob("????-??-??/run.json"):
        summary = json.loads(path.read_text(encoding="utf-8"))
        if summary.get("status") == "complete" and not summary.get("backtest"):
            days.append(summary)
    for summary in sorted(days, key=lambda s: s["finished_utc"]):
        append(live_dir, issuer, summary, datetime.fromisoformat(summary["finished_utc"]), kind=IMPORTED)
    say(f"imported {len(days)} days into the issue log of {issuer}")
    return len(days)


# -------------------------------------------------------------------------------------------------- verification

def verify(live_dir: Path, issuer: str, files_since: date | None = None, files_until: date | None = None, messages: bool = True) -> dict:
    """Recompute the chain and the checksums: {entries, head, problems}. The files of run days before `files_since` or after
    `files_until` are not looked at (the cloud run holds only the days before the one it computes), and without `messages` neither
    are the CAP files."""
    problems, previous, last_issue = [], GENESIS, ""
    try:
        lines = entries(live_dir, issuer)
    except IssueLogError as exc:
        return {"issuer": issuer, "entries": None, "head": None, "problems": [str(exc)]}
    folder = log_dir(live_dir, issuer)
    for position, entry in enumerate(lines, start=1):
        label = f"line {position} ({entry.get('run_date')})"
        if entry.get("seq") != position:
            problems.append(f"{label}: sequence number {entry.get('seq')}")
        if entry.get("previous") != previous:
            problems.append(f"{label}: does not follow the line before it")
        if entry.get("hash") != entry_hash(entry):
            problems.append(f"{label}: content differs from its hash")
        if entry["issued_utc"] < last_issue:
            problems.append(f"{label}: issued before the line before it")
        previous, last_issue = entry.get("hash"), entry["issued_utc"]
        if ((files_since is not None and entry["run_date"] < files_since.isoformat())
                or (files_until is not None and entry["run_date"] > files_until.isoformat())):
            continue
        for item in (entry["snapshot"], *(entry["messages"] if messages else ())):
            path = folder / item["file"]
            if not path.is_file():
                problems.append(f"{label}: {item['file']} is missing")
            elif sha256_file(path) != item["sha256"]:
                problems.append(f"{label}: {item['file']} differs from its checksum")
    return {"issuer": issuer, "entries": len(lines), "head": previous if lines else None, "problems": problems}


def unlogged_files(live_dir: Path, day: date) -> list[str]:
    """The published files of `day` that no line of any log lists with their present content: the day was changed without
    being issued."""
    logged = [e["files"] for e in all_entries(live_dir) if e["run_date"] == day.isoformat()]
    run_dir = Path(live_dir) / day.isoformat()
    return [n for n in PUBLISHED_FILES if (run_dir / n).is_file()
            and sha256_file(run_dir / n) not in {files.get(n) for files in logged}]
