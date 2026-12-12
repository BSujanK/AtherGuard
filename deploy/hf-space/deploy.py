"""Create or update the private dashboard Space: upload this folder and the two small JSON files the state dataset does
not hold, and give the Space the token it reads the state dataset with. Usage: HF_TOKEN=... python deploy.py <data dir>"""
import os
import shutil
import sys
import tempfile
from pathlib import Path

from huggingface_hub import HfApi

SPACE = "BSujanK/aetherguard-dashboard"
HERE = Path(__file__).parent
DATA = Path(sys.argv[1])

api = HfApi(token=os.environ["HF_TOKEN"])
api.create_repo(SPACE, repo_type="space", space_sdk="docker", private=True, exist_ok=True)
if not api.space_info(SPACE).private:
    sys.exit(f"{SPACE} is not private; refusing to upload")
api.add_space_secret(SPACE, "HF_TOKEN", os.environ["HF_TOKEN"])
with tempfile.TemporaryDirectory() as tmp:
    stage = Path(tmp)
    for name in ("Dockerfile", "README.md", "sync.py", "start.sh"):
        shutil.copy2(HERE / name, stage / name)
    (stage / "static").mkdir()
    shutil.copy2(DATA / "processed" / "basemap" / "india_basemap.json", stage / "static")
    shutil.copy2(DATA / "processed" / "places" / "places.json", stage / "static")
    api.upload_folder(repo_id=SPACE, repo_type="space", folder_path=stage, commit_message="Deploy the dashboard Space")
print(f"deployed https://huggingface.co/spaces/{SPACE}")
