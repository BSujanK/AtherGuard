"""deploy/vercel/stage.py: the folder Vercel gets, from a stand-in dashboard build and export."""
import importlib.util
import json
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "deploy" / "vercel" / "stage.py"
spec = importlib.util.spec_from_file_location("vercel_stage", SCRIPT)
stage = importlib.util.module_from_spec(spec)
spec.loader.exec_module(stage)


@pytest.fixture
def staged(tmp_path, monkeypatch):
    dist, data = tmp_path / "dist", tmp_path / "tree"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<head>\n  </head>", encoding="utf-8")
    (dist / "assets" / "index-new.js").write_text("", encoding="utf-8")

    def build(out, days, jobs):
        (out / "2026-12-29").mkdir(parents=True, exist_ok=True)
        return {"dates": ["2026-12-28", "2026-12-29"], "build": "b1"}

    monkeypatch.setattr(stage, "DIST", dist)
    monkeypatch.setattr(stage, "data_root", lambda: data)
    monkeypatch.setattr(stage.public_site, "build", build)
    out = tmp_path / "out"
    for kept in (".vercel", "data/2026-12-28", "assets"):
        (out / kept).mkdir(parents=True)
        (out / kept / "old").write_text("", encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["stage.py", str(out)])
    assert stage.main() == 0
    return out, data


def test_the_folder_holds_the_new_build_and_keeps_the_days_and_the_project_link(staged):
    out, data = staged
    assert (out / "assets" / "index-new.js").is_file() and not (out / "assets" / "old").exists()
    assert (out / "data/2026-12-28/old").is_file() and (out / ".vercel/old").is_file() and (out / "vercel.json").is_file()
    assert (data / "processed/basemap/india_basemap.json").is_file() and (data / "processed/places/places.json").is_file()


def test_the_page_asks_for_the_newest_day_at_once(staged):
    page = (staged[0] / "index.html").read_text(encoding="utf-8")
    assert 'href="/data/2026-12-29/grid-0.bin?v=b1"' in page and 'href="/data/mode.json"' in page


def test_a_changed_answer_has_a_new_address_so_only_the_index_of_days_is_asked_for_again(staged):
    rules = json.loads((staged[0] / "vercel.json").read_text(encoding="utf-8"))["headers"]
    kept = [rule["source"] for rule in rules if any(h["key"] == "Cache-Control" for h in rule["headers"])]
    assert kept == ["/(assets|fonts)/(.*)", "/data/(.*).bin"]
