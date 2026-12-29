"""Assemble the folder that `vercel deploy` uploads: the dashboard built for a file host and the answers it reads
(aetherguard.serve.public_site). Build the dashboard first (npm run build:public in dashboard/).

    python deploy/vercel/stage.py <out dir> [--days 3] [--jobs 4]

A second call with the same folder computes only the days that changed. Nothing secret goes into the folder.
"""
import argparse
import shutil
import sys
from pathlib import Path

from aetherguard.config import data_root
from aetherguard.serve import public_site

HERE = Path(__file__).resolve().parent
DIST = HERE.parents[1] / "dashboard" / "dist-public"
STATIC = {"india_basemap.json": "basemap", "places.json": "places"}      # the state dataset of the cloud run lacks these two
LIMIT_MB = 100                                                           # Vercel's Hobby plan takes no larger upload


def preloads(mode: dict) -> str:
    """The files the first view reads, asked for with the page instead of after its code has run."""
    day = mode["dates"][-1]
    files = ["mode.json", *(f"{name}.bin?v={mode['build']}" for name in (f"{day}/grid-0", "places"))]
    return "".join(f'    <link rel="preload" href="/data/{name}" as="fetch" crossorigin />\n' for name in files)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out", type=Path)
    parser.add_argument("--days", type=int, default=public_site.DAYS)
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    if not (DIST / "index.html").is_file():
        sys.exit("build the dashboard first: cd dashboard && npm ci && npm run build:public")
    for name, folder in STATIC.items():
        target = data_root() / "processed" / folder / name
        if not target.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(HERE / "static" / name, target)
    args.out.mkdir(parents=True, exist_ok=True)
    for old in args.out.iterdir():                     # keep the days already computed and .vercel, the link to the project
        if old.name not in (".vercel", "data"):
            shutil.rmtree(old) if old.is_dir() else old.unlink()
    mode = public_site.build(args.out / "data", args.days, args.jobs)
    shutil.copytree(DIST, args.out, dirs_exist_ok=True)
    shutil.copy2(HERE / "vercel.json", args.out / "vercel.json")
    page = args.out / "index.html"
    page.write_text(page.read_text(encoding="utf-8").replace("  </head>", preloads(mode) + "  </head>"), encoding="utf-8")
    files = [p for p in args.out.rglob("*") if p.is_file() and ".vercel" not in p.parts]
    size = sum(p.stat().st_size for p in files) / 1e6
    print(f"staged {', '.join(mode['dates'])}: {len(files)} files, {size:.0f} MB, build {mode['build']}")
    return 0 if size < LIMIT_MB else f"the folder is larger than {LIMIT_MB} MB; use fewer --days"


if __name__ == "__main__":
    sys.exit(main())
