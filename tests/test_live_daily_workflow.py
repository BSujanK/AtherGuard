"""The cloud run syncs every file its configuration names, publishes the hash of its issue log and ends with the health check."""
from pathlib import Path

import yaml

from aetherguard.live import run as live_run
from test_cloud_state import DAY, cloud_state

ROOT = Path(__file__).resolve().parents[1]


def jobs():
    return yaml.safe_load((ROOT / ".github/workflows/live-daily.yml").read_text(encoding="utf-8"))["jobs"]


def test_the_files_of_the_district_product_are_part_of_the_cloud_state():
    block = live_run.load_run_config()["district_warnings"]
    assert {block["rule"], block["cells"]} <= set(cloud_state.state_patterns(DAY))


def test_the_health_check_runs_after_the_state_is_pushed():
    steps = jobs()["live"]["steps"]
    names = [s.get("name") for s in steps]
    health = steps[names.index("Health")]
    assert names.index("Health") > names.index("Push the state") and "live health" in health["run"] and "always()" in health["if"]
    assert names.index("Restore a day whose rerun was stopped") == names.index("Push the state") - 1
    assert "issue['hash']" in steps[names.index("Summary")]["run"]


def test_missed_days_are_computed_before_the_state_of_the_day_is_pulled():
    steps = jobs()["live"]["steps"]
    names = [s.get("name") for s in steps]
    missed = steps[names.index("Missed days")]
    assert names.index("Earthdata login") < names.index("Missed days") < names.index("Pull the state")
    assert missed["continue-on-error"] is True and "cloud_state.py missing" in missed["run"]


def test_the_waiting_job_starts_the_workflow_it_belongs_to_with_an_input_it_has():
    workflow = yaml.safe_load((ROOT / ".github/workflows/live-daily.yml").read_text(encoding="utf-8"))
    hour = workflow["jobs"]["hour"]
    assert hour["environment"] == "wait-one-hour" and "gh workflow run live-daily.yml" in hour["steps"][0]["run"]
    assert "-f relay=true" in hour["steps"][0]["run"] and "relay" in workflow[True]["workflow_dispatch"]["inputs"]      # YAML reads `on` as True


def test_the_public_site_cannot_stop_the_run():
    site = jobs()["site"]
    assert site["needs"] == "live" and not any("site" in str(job.get("needs", "")) for job in jobs().values())


def test_the_landslide_check_follows_the_run_and_nothing_waits_for_it():
    record = jobs()["record"]
    assert record["needs"] == "live" and not any("record" in str(job.get("needs", "")) for job in jobs().values())
    assert "!cancelled()" in record["if"] and "backtest != 'true'" in record["if"] and "backtest" in jobs()["live"]["outputs"]
    commands = [s["run"] for s in record["steps"] if "run" in s]
    order = [next(i for i, c in enumerate(commands) if word in c) for word in ("pull-record", "verify accountability --out data/live", "push-record", "no running score")]
    assert order == sorted(order)
