"""Vercel entry of the AetherGuard dashboard: the project's API and the built dashboard.

On a cold start the newest live runs (DASHBOARD_DAYS, default 3) and the terrain, basemap and place tables are copied from
the private state dataset into /tmp; a request more than 30 minutes after the last copy starts a new one in the
background. The replay store keeps only its live set for those days. HF_TOKEN (read access to the state dataset)
stays on the server.
"""
import importlib
import json
import os
import shutil
import sys
import threading
import time
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("DASHBOARD_ROOT", "/tmp/aetherguard"))
DATA = ROOT / "data"
os.environ["AETHERGUARD_DATA_DIR"] = str(DATA)
os.environ.setdefault("HF_HOME", str(ROOT / "hf-home"))      # the home folder is read-only on Vercel
sys.path.insert(0, str(HERE / "src"))


def _stand_in(name: str) -> types.ModuleType:
    """An importable placeholder for a library the dashboard imports but never calls; calling into it raises."""
    def attribute(attr: str):
        if attr.startswith("__"):
            raise AttributeError(attr)

        def missing(*args, **kwargs):
            raise RuntimeError(f"{name}.{attr} is not installed in the dashboard deployment")
        return missing
    module = types.ModuleType(name)
    module.__getattr__, module.__path__ = attribute, []
    return module


# Model training and calibration (lightgbm, which also needs libgomp, absent on Vercel; scikit-learn) and the basemap
# build (h5py, shapely) are imported by the API's modules but never run by it. Leaving them out keeps the bundle small
# enough that Vercel does not unpack it into /tmp, where the data goes.
for _name in ("lightgbm", "sklearn", "sklearn.isotonic", "h5py", "shapely", "shapely.geometry"):
    try:
        importlib.import_module(_name)
    except (ImportError, OSError):
        sys.modules[_name] = _stand_in(_name)

from huggingface_hub import HfApi, snapshot_download  # noqa: E402

from aetherguard.serve.api import create_app  # noqa: E402

STATE = "BSujanK/aetherguard-state"
DAYS = int(os.environ.get("DASHBOARD_DAYS", "3"))    # /tmp holds about 250 MB next to the unpacked libraries
REFRESH_SECONDS = 1800
DAY_FILES = ("run.json", "freshness.json", "alerts.parquet", "risk_D1.parquet", "risk_D2.parquet", "risk_D3.parquet",
             "features_D0.parquet", "precip_phase.parquet", "station_check.json", "district_warnings.json", "alert_evidence.json")
RECORD_FILES = ("accountability.json", "health.json")        # directly under data/live
NEWEST_DAY_FILES = ("features_D1.parquet", "features_D2.parquet", "features_D3.parquet")   # forecast rain in the detail
REPLAY = DATA / "processed" / "alerts" / "replay"     # the live set of the replay store: lead-0 detail and gauges
STATIC = {"india_basemap.json": "basemap", "places.json": "places"}    # not in the state dataset; shipped here

_lock = threading.Lock()
_last_sync = 0.0


def _trim_replay_manifest(days: list[str]) -> None:
    """Keep only the live set, and only the days copied here, in the replay store's manifest."""
    path = REPLAY / "store_manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    live = manifest["sets"]["live"]
    live["dates"] = [d for d in live.get("dates", []) if d in days]
    live["sensor_dates"] = [d for d in live.get("sensor_dates", []) if d in days]
    live["sensor_gaps"] = {d: why for d, why in (live.get("sensor_gaps") or {}).items() if d in days}
    manifest["sets"] = {"live": live}
    part = path.with_suffix(".json.part")
    part.write_text(json.dumps(manifest), encoding="utf-8")
    os.replace(part, path)


def sync() -> None:
    """Copy the newest DAYS live runs and the static tables from the state dataset; drop older local days."""
    global _last_sync
    if not _lock.acquire(blocking=False):
        return
    try:
        token = os.environ["HF_TOKEN"]
        listed = HfApi(token=token).list_repo_tree(STATE, repo_type="dataset", path_in_repo="data/live")
        days = sorted(p.path.rsplit("/", 1)[-1] for p in listed if p.path.rsplit("/", 1)[-1][:2] == "20")[-DAYS:]
        patterns = [f"data/live/{day}/{name}" for day in days for name in DAY_FILES]
        patterns += [f"data/live/{days[-1]}/{name}" for name in NEWEST_DAY_FILES]
        patterns += [f"data/live/{name}" for name in RECORD_FILES]
        patterns += [f"data/processed/alerts/replay/live/{kind}/{day}.parquet" for day in days for kind in ("alerts", "sensors")]
        patterns += ["data/processed/alerts/replay/store_manifest.json", "data/processed/terrain/*",
                     "data/processed/basemap/*", "data/processed/places/*"]
        snapshot_download(STATE, repo_type="dataset", local_dir=ROOT, token=token, allow_patterns=patterns)
        for name, folder in STATIC.items():
            shutil.copy2(HERE / "static" / name, DATA / "processed" / folder / name)
        _trim_replay_manifest(days)
        for folder in (DATA / "live", REPLAY / "live" / "alerts", REPLAY / "live" / "sensors"):
            for old in folder.iterdir():
                if old.name.removesuffix(".parquet") not in days and old.name not in RECORD_FILES:
                    shutil.rmtree(old) if old.is_dir() else old.unlink()
        for day in days[:-1]:
            for name in NEWEST_DAY_FILES:
                (DATA / "live" / day / name).unlink(missing_ok=True)
        print(f"synced {days[0]}..{days[-1]}; {shutil.disk_usage(ROOT).free / 1e6:.0f} MB free in {ROOT}", flush=True)
        _last_sync = time.time()
    finally:
        _lock.release()


sync()
api = create_app()


async def app(scope, receive, send):
    """ASGI wrapper: start a background refresh of the data when it is older than 30 minutes, then the AetherGuard app."""
    if scope["type"] == "http" and time.time() - _last_sync > REFRESH_SECONDS:
        threading.Thread(target=sync, daemon=True).start()
    await api(scope, receive, send)
