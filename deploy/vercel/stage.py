"""Assemble the folder that `vercel deploy` uploads: the entry (main.py), the aetherguard package, its configs, the built
dashboard and the two JSON tables the state dataset does not hold. Build the dashboard first (npm run build).
Usage: python deploy/vercel/stage.py <data dir> <out dir>"""
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
DATA, OUT = Path(sys.argv[1]), Path(sys.argv[2])

if not (REPO / "dashboard" / "dist" / "index.html").is_file():
    sys.exit("build the dashboard first: cd dashboard && npm ci && npm run build")
OUT.mkdir(parents=True, exist_ok=True)
for old in OUT.iterdir():                     # keep .vercel, the link to the Vercel project
    if old.name != ".vercel":
        shutil.rmtree(old) if old.is_dir() else old.unlink()
for name in ("main.py", "requirements.txt", ".python-version", ".vercelignore", "vercel.json"):
    shutil.copy2(HERE / name, OUT / name)
skip = shutil.ignore_patterns("__pycache__", "*.pyc")
shutil.copytree(REPO / "src" / "aetherguard", OUT / "src" / "aetherguard", ignore=skip)
shutil.copytree(REPO / "configs", OUT / "configs", ignore=skip)
shutil.copytree(REPO / "dashboard" / "dist", OUT / "dashboard" / "dist")
(OUT / "static").mkdir()
shutil.copy2(DATA / "processed" / "basemap" / "india_basemap.json", OUT / "static")
shutil.copy2(DATA / "processed" / "places" / "places.json", OUT / "static")
print(f"staged {sum(1 for p in OUT.rglob('*') if p.is_file())} files in {OUT}")
