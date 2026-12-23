"""A second run of a published day replaces it only when it is at least as complete (spec 2026-12-23, part B).

The files of the published day are set aside before the run and put back when the run fails, is killed (the next start of any
day puts them back) or comes out less complete."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

KEPT_DIR = ".kept"
AUDIT_FILE = "audit.json"


class LessComplete(Exception):
    """The new run of a published day is less complete than what is published."""

    def __init__(self, summary: dict) -> None:
        super().__init__(f"{summary['date']}: the new run is less complete than the published one")
        self.summary = summary


def scored(lead: dict) -> bool:
    """A lead is published with its held levels even when no cell has the rain a score needs; it then says nothing new."""
    return bool(lead["published"] and lead["n_scored"])


def completeness(summary: dict) -> tuple[bool, bool, bool, int, bool]:
    """Ordered by what matters most: the rain of the day assembled, scores for the day, a clean audit, leads with scores, lead 0
    by its own model."""
    return (summary["imd_day_inputs"]["D"]["product"] != "missing", scored(summary["leads"]["0"]),
            not (summary.get("audit") or {}).get("total_violations"),
            sum(scored(v) for v in summary["leads"].values()), not (summary.get("intensity") or {}).get("fallback"))


def retry_reasons(summary: dict) -> list[str]:
    """Why a later attempt could do better; empty when nothing is missing."""
    reasons = []
    inputs = summary["imd_day_inputs"]["D"]
    if inputs["product"] == "missing":
        detail = ", ".join(f"{k}: {v}" for k, v in inputs.items() if k != "product")
        reasons.append(f"the rain of IMD day D could not be assembled ({detail})")
    blind = [f"D+{k}" if k != "0" else "D" for k, v in sorted(summary["leads"].items()) if v["published"] and not v["n_scored"]]
    if blind and inputs["product"] != "missing":
        reasons.append(f"no cell has a score for {', '.join(blind)}")
    absent = [f"D+{k}" for k, v in sorted(summary["leads"].items()) if not v["published"]]
    if absent:
        reasons.append(f"no forecast for {', '.join(absent)}")
    violations = (summary.get("audit") or {}).get("total_violations")
    if violations:
        reasons.append(f"the audit of the run found {violations} violations")
    return reasons


def _kept(run_dir: Path) -> Path:
    return run_dir.parent / KEPT_DIR / run_dir.name


def set_aside(run_dir: Path, audit_file: Path) -> None:
    target = _kept(run_dir)
    part = target.with_name(target.name + ".part")
    shutil.rmtree(part, ignore_errors=True)
    part.mkdir(parents=True)
    for path in run_dir.iterdir():
        if path.is_file():
            shutil.copy2(path, part / path.name)
    if audit_file.is_file():
        shutil.copy2(audit_file, part / f"{KEPT_DIR}.{AUDIT_FILE}")
    shutil.rmtree(target, ignore_errors=True)
    part.rename(target)


def put_back(run_dir: Path, audit_file: Path) -> bool:
    """Restore the files set aside (run.json last); False when there are none, or when the new run got as far as its own
    run.json, which is written last."""
    source = _kept(run_dir)
    if not (source / "run.json").is_file():
        return False
    if (run_dir / "run.json").is_file() and (run_dir / "run.json").read_bytes() != (source / "run.json").read_bytes():
        discard(run_dir)
        return False
    names = {p.name for p in source.iterdir()}
    for path in run_dir.iterdir():
        if path.is_file() and path.name not in names:
            path.unlink()
    for name in sorted(names, key=lambda n: n == "run.json"):
        target = audit_file if name == f"{KEPT_DIR}.{AUDIT_FILE}" else run_dir / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source / name, target)
    discard(run_dir)
    return True


def restore_all(live_dir: Path, audit_dir: Path) -> list[str]:
    """Put back every day whose rerun was stopped half-way, whatever day it was."""
    days = sorted(p.name for p in (Path(live_dir) / KEPT_DIR).glob("????-??-??"))
    return [d for d in days if put_back(Path(live_dir) / d, Path(audit_dir) / f"{d}.json")]


def discard(run_dir: Path) -> None:
    shutil.rmtree(_kept(run_dir), ignore_errors=True)


def note_discarded(run_dir: Path, summary: dict, at: str) -> dict:
    """Record in the published run.json that a later attempt came out worse; returns the published summary."""
    path = run_dir / "run.json"
    published = json.loads(path.read_text(encoding="utf-8"))
    published.setdefault("discarded_attempts", []).append({"finished_utc": at, "missing": retry_reasons(summary)})
    part = path.with_name(path.name + ".part")
    part.write_text(json.dumps(published, indent=2, ensure_ascii=False), encoding="utf-8")
    part.replace(path)
    return published
