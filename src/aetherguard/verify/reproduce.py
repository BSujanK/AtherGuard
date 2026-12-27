"""Are the paper's numbers what this code computes? Every report behind the paper is computed again and compared with the committed file.

    python -m aetherguard.verify.reproduce                    # from the stored out-of-fold scores: reports/phase13_reproduction.{md,json}
    python -m aetherguard.verify.reproduce --fit-seed 0       # trains the models of one seed again and compares every score

A committed report is only read. A difference is printed with its place in the file and the command exits 1.
The reports need the stored results of the study (docs/reproducing.md says how to build them and which inputs cannot be passed on).
"""
from __future__ import annotations

import argparse
import json
import platform
import sys
import tempfile
import time
from importlib import metadata
from pathlib import Path

import numpy as np

from ..config import PROJECT_ROOT
from ..hazard import right_day as rd
from ..hazard import right_day_alerts, right_day_lhasa, right_day_limits, right_day_report
from ..hazard.jsonio import dump_json, jsonable
from . import alert_evidence

STEM = "phase13_reproduction"
TOLERANCE = 1e-9                    # relative; the same code on the same inputs gives 0, another BLAS or CPU the last digits
PACKAGES = ("numpy", "pandas", "lightgbm", "scikit-learn")


def _alerts() -> dict:
    panel = right_day_alerts.Panel()
    return {right_day_alerts.CALENDAR_FILE: right_day_alerts.storm_calendar(panel), report_file("phase11_right_day_alerts"): right_day_alerts.build(panel)}


def report_file(stem: str) -> Path:
    return Path(PROJECT_ROOT) / "reports" / f"{stem}.json"


STUDIES = {                         # name -> {committed file: the same content computed now}
    "right day": lambda: {report_file("phase11_right_day"): right_day_report.full()},
    "alerts and running score": _alerts,
    "what limits the day": lambda: {report_file("phase11_right_day_limits"): right_day_limits.build()},
    "NASA LHASA": lambda: {report_file("phase11_right_day_lhasa"): right_day_lhasa.report()},
    "alert evidence": lambda: {report_file(alert_evidence.REPORT_STEM): alert_evidence.full()},
}


def leaves(value, place: str = "") -> dict[str, object]:
    """{place in the document: value}; an empty list or object is a value too."""
    if isinstance(value, (dict, list)) and value:
        items = value.items() if isinstance(value, dict) else enumerate(value)
        return {k: v for key, child in items for k, v in leaves(child, f"{place}/{key}").items()}
    return {place: value}


def compare(committed, computed) -> dict:
    """How many numbers were compared, the largest relative difference and the places that differ by more than TOLERANCE."""
    old, new = leaves(committed), leaves(jsonable(computed))
    numbers, largest, differ = 0, 0.0, sorted(old.keys() ^ new.keys())
    for place in old.keys() & new.keys():
        a, b = old[place], new[place]
        if all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (a, b)):
            numbers += 1
            gap = abs(a - b) / max(abs(a), abs(b), 1e-300)
            largest = max(largest, gap)
            if gap > TOLERANCE:
                differ.append(place)
        elif type(a) is not type(b) or a != b:
            differ.append(place)
    return {"numbers": numbers, "largest_difference": largest, "differ": sorted(differ)}


def reports(say=print) -> list[dict]:
    rows = []
    for name, compute in STUDIES.items():
        started = time.perf_counter()
        for path, computed in compute().items():
            row = {"study": name, "file": path.relative_to(PROJECT_ROOT).as_posix(), **compare(json.loads(path.read_text(encoding="utf-8")), computed)}
            rows.append(row)
            say(f"{row['file']}: {row['numbers']:,} numbers, largest relative difference {row['largest_difference']:.1e}, {len(row['differ'])} differ")
            for place in row["differ"][:10]:
                say(f"  {place}")
        say(f"  {name}: {time.perf_counter() - started:.0f} s")
    return rows


def refit(seed: int, say=print) -> dict:
    """The models of one seed trained again from the study's tables, against the stored out-of-fold scores."""
    with tempfile.TemporaryDirectory() as folder, np.load(rd.output_dir() / f"scores_seed{seed}.npz") as stored:
        with np.load(rd.fit_seed(seed, say=say, folder=Path(folder))) as fitted:
            if set(stored.files) != set(fitted.files):
                raise ValueError(f"seed {seed}: other arrays than the stored ones")
            scores = [k for k in stored.files if "__" in k and not k.startswith("trees__")]
            largest = max(float(np.abs(stored[k] - fitted[k]).max()) for k in scores)
            return {"seed": seed, "scores": int(sum(stored[k].size for k in scores)), "largest_difference": largest}


def environment() -> dict:
    return {"python": platform.python_version(), "system": f"{platform.system()} {platform.machine()}", **{p: metadata.version(p) for p in PACKAGES}}


def markdown(result: dict) -> str:
    env = result["environment"]
    out = ["# The paper's numbers, computed again", "",
           "`python -m aetherguard.verify.reproduce` computes every report behind the paper from the stored out-of-fold scores and compares it with the "
           "committed file. `--fit-seed N` trains the models of seed N again first.", "",
           "| Study | Committed file | Numbers compared | Largest relative difference | Differ |", "|---|---|---|---|---|"]
    out += [f"| {r['study']} | `{r['file']}` | {r['numbers']:,} | {r['largest_difference']:.1e} | {len(r['differ'])} |" for r in result["reports"]]
    out += ["", "| Seed trained again | Scores compared | Largest difference |", "|---|---|---|"]
    out += [f"| {r['seed']} | {r['scores']:,} | {r['largest_difference']:.1e} |" for r in result["refits"]] or ["| none yet | | |"]
    return "\n".join([*out, "", "Computed with " + ", ".join(f"{k} {v}" for k, v in env.items()) + ".", ""])


def write(result: dict) -> None:
    path = report_file(STEM)
    dump_json(path, result)
    path.with_suffix(".md").write_text(markdown(result), encoding="utf-8", newline="\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--fit-seed", type=int, choices=range(rd.SEEDS), action="append", help="train the models of this seed again (repeatable; about a minute each)")
    args = parser.parse_args(argv)
    known = json.loads(report_file(STEM).read_text(encoding="utf-8")) if report_file(STEM).is_file() else {"reports": [], "refits": []}
    if args.fit_seed:
        done = [refit(seed) for seed in args.fit_seed]
        known["refits"] = sorted([r for r in known["refits"] if r["seed"] not in args.fit_seed] + done, key=lambda r: r["seed"])
        good = all(r["largest_difference"] <= TOLERANCE for r in done)
    else:
        known["reports"] = reports()
        good = not any(r["differ"] for r in known["reports"])
    write({"environment": environment(), "reports": known["reports"], "refits": known["refits"]})
    print("reproduced" if good else "NOT reproduced")
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
