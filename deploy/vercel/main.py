"""Vercel entry of the private AetherGuard dashboard: the project's API and built dashboard behind one password.

On a cold start the newest live runs (DASHBOARD_DAYS, default 5) and the terrain, basemap and place tables are copied from
the private state dataset into /tmp; a request more than 30 minutes after the last copy starts a new one in the
background. Every request needs HTTP Basic auth with the password in DASHBOARD_PASSWORD (any user name); without that
variable every request is refused.
"""
import base64
import hmac
import importlib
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
os.environ.setdefault("AETHERGUARD_REPLAY_DIR", str(DATA / "no-replay"))     # the replay store (0.8 GB) stays out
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
DAYS = int(os.environ.get("DASHBOARD_DAYS", "5"))
REFRESH_SECONDS = 1800
DAY_FILES = ("run.json", "freshness.json", "alerts.parquet", "risk_D1.parquet", "risk_D2.parquet", "risk_D3.parquet",
             "features_D0.parquet")
STATIC = {"india_basemap.json": "basemap", "places.json": "places"}    # not in the state dataset; shipped here

_lock = threading.Lock()
_last_sync = 0.0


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
        patterns += ["data/processed/terrain/*", "data/processed/basemap/*", "data/processed/places/*"]
        snapshot_download(STATE, repo_type="dataset", local_dir=ROOT, token=token, allow_patterns=patterns)
        for name, folder in STATIC.items():
            shutil.copy2(HERE / "static" / name, DATA / "processed" / folder / name)
        for old in (DATA / "live").iterdir():
            if old.name not in days:
                shutil.rmtree(old, ignore_errors=True)
        (DATA / "no-replay").mkdir(exist_ok=True)
        _last_sync = time.time()
    finally:
        _lock.release()


sync()
api = create_app()


def _authorised(headers: list[tuple[bytes, bytes]]) -> bool:
    password = os.environ.get("DASHBOARD_PASSWORD", "")
    value = dict(headers).get(b"authorization", b"").decode("latin-1")
    if not password or not value.startswith("Basic "):
        return False
    try:
        given = base64.b64decode(value[6:]).decode("utf-8").partition(":")[2]
    except ValueError:
        return False
    return hmac.compare_digest(given.encode(), password.encode())


async def app(scope, receive, send):
    """ASGI wrapper: Basic auth on every HTTP request, then the AetherGuard app (streams pass through unbuffered)."""
    if scope["type"] == "http":
        if not _authorised(scope["headers"]):
            await send({"type": "http.response.start", "status": 401,
                        "headers": [(b"www-authenticate", b'Basic realm="AetherGuard"'), (b"content-type", b"text/plain")]})
            await send({"type": "http.response.body", "body": b"Password required."})
            return
        if time.time() - _last_sync > REFRESH_SECONDS:
            threading.Thread(target=sync, daemon=True).start()
    await api(scope, receive, send)
