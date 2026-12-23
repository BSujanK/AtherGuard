"""The cloud run syncs every file its configuration names, publishes the hash of its issue log and ends with the health check."""
from pathlib import Path

import yaml

from aetherguard.live import run as live_run
from test_cloud_state import DAY, cloud_state

ROOT = Path(__file__).resolve().parents[1]


def test_the_files_of_the_district_product_are_part_of_the_cloud_state():
    block = live_run.load_run_config()["district_warnings"]
    assert {block["rule"], block["cells"]} <= set(cloud_state.state_patterns(DAY))


def test_the_health_check_runs_after_the_state_is_pushed():
    steps = yaml.safe_load((ROOT / ".github/workflows/live-daily.yml").read_text(encoding="utf-8"))["jobs"]["live"]["steps"]
    names = [s.get("name") for s in steps]
    health = steps[names.index("Health")]
    assert names.index("Health") > names.index("Push the state") and "live health" in health["run"] and "always()" in health["if"]
    assert names.index("Restore a day whose rerun was stopped") == names.index("Push the state") - 1
    assert "issue['hash']" in steps[names.index("Summary")]["run"]
