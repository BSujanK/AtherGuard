"""Copy what the dashboard reads from the private state dataset into /app/data: the live runs (without their raw
downloads and forecast feature tables), the replay store, terrain, basemap and place names. Rerun to fetch new days."""
import os
import shutil
from pathlib import Path

from huggingface_hub import snapshot_download

APP = Path("/app")
STATIC = {"india_basemap.json": "basemap", "places.json": "places"}   # not in the state dataset; shipped with the Space

snapshot_download("BSujanK/aetherguard-state", repo_type="dataset", local_dir=APP, token=os.environ["HF_TOKEN"],
                  allow_patterns=["data/live/20*/run.json", "data/live/20*/freshness.json",
                                  "data/live/20*/alerts.parquet", "data/live/20*/risk_D*.parquet",
                                  "data/live/20*/features_D0.parquet", "data/processed/alerts/**",
                                  "data/processed/terrain/*", "data/processed/basemap/*", "data/processed/places/*"])
for name, folder in STATIC.items():
    shutil.copy2(Path(__file__).parent / "static" / name, APP / "data" / "processed" / folder / name)
days = sorted(p.name for p in (APP / "data" / "live").iterdir() if (p / "alerts.parquet").is_file())
print(f"synced {len(days)} live days, newest {days[-1] if days else None}", flush=True)
