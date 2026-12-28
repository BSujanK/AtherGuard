"""The declared season of validity of the published alert chain and its visible flag (reports/phase8_season_validity.md).

The model was fitted on every month of 2007-2017, but the post-model rules and the alert-engine parameters were chosen on
June-September panels only, the held-out look covered June-December, and the development events outside June-September
are few. A lead whose date falls outside the declared months is therefore published as it is, with the flag
`outside_validated_season` in run.json (`season_of_validity` and each lead's `outside_validated_season`) and a line in the
bulletin: a statement about the evidence behind the alert, never a suppression.

`season_record` also carries `statement`: per lead, what was measured for the season of its date, in words. The landslide counts
come from the year-round study (`reports/phase8_year_round.json`; docs/superpowers/specs/2026-12-12-aetherguard-year-round-trust.md,
stage 6a). Outside June-September the words give how often a landslide was recorded per alert in 2007-2017 beside the June-September
rate (`reports/phase13_all_season_levels_weather.json`; docs/superpowers/specs/2026-12-28-aetherguard-all-season-levels.md). Both
are committed and read at run time; without either `statement` is None and the flag is unaffected.

Configuration: `season_of_validity.months` in configs/live_run.yaml (default June-September).
"""
from __future__ import annotations

import json
from datetime import date, timedelta

from .sources import project_path

DEFAULT_MONTHS = (6, 7, 8, 9)
FLAG = "outside_validated_season"
LEADS = (0, 1, 2, 3)
NOTE = ("the post-model rules and alert-engine parameters were derived on June-September development panels only and the "
        "held-out evaluation covered June-December; outside the declared months an alert is published unchanged and "
        "flagged (reports/phase8_season_validity.md)")
YEAR_ROUND_REPORT = "reports/phase8_year_round.json"
MEASURED_REPORT = "reports/phase13_all_season_levels_weather.json"
PERIODS = {"october": ((10,), "October"), "cold": ((11, 12, 1, 2), "November to February"),
           "premonsoon": ((3, 4, 5), "March to May")}      # the periods the rate of landslides per alert was measured for
SEASONS = {"monsoon": ((6, 7, 8, 9), "June to September"), "post_monsoon": ((10, 11, 12), "October to December"),
           "rest": ((1, 2, 3, 4, 5), "January to May")}
REGIONS = ("himalaya", "western_ghats")
MONSOON_WORDS = ("June to September: the season the alert levels were built and tested on ({development} development and "
                 "{heldout} held-out landslides).")
MEASURED_WORDS = ("{label}: a Warning or Emergency is weaker evidence than in June to September. In 2007-2017 a landslide was "
                  "recorded {ratio:.2f} times as often per same-day alert (95% interval {low:.2f} to {high:.2f}, {landslides} "
                  "landslides). Landslides still fell on alert days {timing:.1f} times as often as chance would give (October to "
                  "May together).")


def validated_months(cfg: dict) -> tuple[int, ...]:
    months = tuple(int(m) for m in (cfg.get("season_of_validity") or {}).get("months", DEFAULT_MONTHS))
    if not months or any(m < 1 or m > 12 for m in months) or len(set(months)) != len(months):
        raise ValueError(f"season_of_validity.months must be distinct months 1-12, got {list(months)}")
    return months


def outside(day: date, months) -> bool:
    return day.month not in tuple(months)


def season_record(day: date, cfg: dict) -> dict:
    """run.json `season_of_validity` of the run of `day`: the declared months and, per lead, whether its date is outside."""
    months = validated_months(cfg)
    leads = {str(k): outside(day + timedelta(days=k), months) for k in LEADS}
    return {"months": list(months), "flag": FLAG, "leads": leads, "any_outside": any(leads.values()),
            "source": (cfg.get("season_of_validity") or {}).get("source", "reports/phase8_season_validity.md"), "note": NOTE,
            "statement": statement(day, cfg)}


def season_of(day: date) -> str:
    return next(name for name, (months, _) in SEASONS.items() if day.month in months)


def measured(cfg: dict) -> dict[str, dict]:
    """Per period outside June-September: landslides per alert at Warning or above relative to June-September with its 95%
    interval, the landslides behind it, and the timing ratio of October-May, all for the published levels in 2007-2017."""
    path = project_path((cfg.get("season_of_validity") or {}).get("measured", MEASURED_REPORT))
    today = json.loads(path.read_text(encoding="utf-8"))["licence_clean"]["today"]
    rates = today["rate_ratio"]["Warning"]
    return {name: {"ratio": rates[name]["ratio"], "low": rates[name]["ci95"][0], "high": rates[name]["ci95"][1],
                   "landslides": rates[name]["landslides"], "timing": today["timing"]["Warning"]["ratio"]} for name in PERIODS}


def statement(day: date, cfg: dict) -> dict | None:
    """run.json `season_of_validity.statement`: per lead the season of its date, the landslide counts behind it and the
    words that say what was measured; None when one of the two reports cannot be read."""
    path = project_path((cfg.get("year_round") or {}).get("criterion", YEAR_ROUND_REPORT))
    try:
        return _statement(day, json.loads(path.read_text(encoding="utf-8"))["summary"], measured(cfg))
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        return None


def _statement(day: date, summary: dict, rates: dict[str, dict]) -> dict:
    counts = {season: {kind: sum(summary["slide_counts"][kind][f"{region}|{season}"]["slides"] for region in REGIONS)
                       for kind in ("development", "heldout_w1")} for season in SEASONS}
    panels = {season: bool(summary["power"][season]["has_heldout_panels"]) for season in ("post_monsoon", "rest")}
    panels["monsoon"] = True
    out = {}
    for lead in LEADS:
        target = day + timedelta(days=lead)
        season = season_of(target)
        period = next((name for name, (months, _) in PERIODS.items() if target.month in months), None)
        development, heldout = counts[season]["development"], counts[season]["heldout_w1"]
        words = (MONSOON_WORDS.format(development=development, heldout=heldout) if period is None
                 else MEASURED_WORDS.format(label=PERIODS[period][1], **rates[period]))
        out[str(lead)] = {"season": season, "months_label": SEASONS[season][1], "development_slides": development,
                          "heldout_licence_clean_slides": heldout, "heldout_burden_checked": panels[season],
                          "heldout_detection_decidable": season == "monsoon", "measured": rates.get(period), "words": words}
    return out
