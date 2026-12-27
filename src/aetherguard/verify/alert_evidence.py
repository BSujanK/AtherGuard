"""What a district warning has been worth: the record of 2007-2017 (spec 2026-12-27-aetherguard-alert-evidence).

    python -m aetherguard.verify.alert_evidence        # reports/phase12_alert_evidence.{json,md}

Input: the stored district counts of the published chain (`verify.district_cap counts`, out-of-fold model, development years only)
and the live district rule, with every year levelled by shares fitted without it. Output: how often a landslide was recorded in a
district at each level, how often each district is at a level at each time of year, and the range of alert volume the system was
tested in. `live.alert_evidence` puts these beside the warnings of a day. The checks A1-A4 were declared before this module ran.
"""
from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

import numpy as np

from ..alerts import frequency_levels as FL
from ..config import PROJECT_ROOT
from ..hazard.jsonio import jsonable
from ..live import burden
from ..live.alert_evidence import BANDS, FEW, MONTHS, VOLUMES, calendar_day
from . import district_cap as DC
from . import operating_options as oo

REPORT_STEM = "phase12_alert_evidence"
HALF_WINDOW = 15                    # days either side in the calendar
QUANTILE = 0.99
DRAWS, SEED = 2000, 20261227
A3_FACTOR, A3_YEARS, A4_SHARE = 2.0, 8, 0.05


def reference_path() -> Path:
    return PROJECT_ROOT / "reports" / f"{REPORT_STEM}.json"


def in_window(days: np.ndarray, centre: int) -> np.ndarray:
    gap = np.abs(np.asarray(days) - centre)
    return np.minimum(gap, 365 - gap) <= HALF_WINDOW


HALF_MONTH_CENTRES = [calendar_day(date(2001, m, d)) for m in range(1, 13) for d in (8, 23)]


class History:
    """Every development day of every district: `band` (districts, days; -1 not scored), `slide` (a landslide was recorded),
    and per region the share of scored cells at Warning or above and at Emergency (`volume`: regions, days, 2)."""

    def __init__(self, count: np.ndarray, n: np.ndarray, shares: np.ndarray, slide: np.ndarray, days: list[date], region: np.ndarray) -> None:
        self.region, self.days, self.slide = np.asarray(region), days, slide
        self.year = np.array([d.year for d in days])
        self.season = FL.season_index([d.month for d in days])
        self.calendar = np.array([calendar_day(d) for d in days])
        level = DC.district_level(DC.shares(count, n), shares)
        self.band = np.where(n > 0, np.maximum(level - 1, 0), -1).astype(np.int8)
        with np.errstate(invalid="ignore", divide="ignore"):
            self.volume = np.stack([count[self.region == r][..., 1:].sum(axis=0) / n[self.region == r].sum(axis=0)[:, None]
                                    for r in oo.REGIONS])

    @classmethod
    def load(cls, years=burden.DEV_YEARS) -> "History":
        burden._assert_development(years)
        data = DC.Data(years=years)
        fitted = DC.s_loyo(data, DC.ALTERNATIVE["family"], DC.ALTERNATIVE["caps"])
        counts, scored, shares, slides, days = [], [], [], [], []
        for window, year, _, season, events in data.parts:
            with np.load(DC.counts_path(window, year), allow_pickle=False) as z:
                counts.append(z["count"].astype(np.int32))
                scored.append(z["n"].astype(np.int32))
                days += [date.fromisoformat(str(d)) for d in z["days"]]
            shares.append(fitted[(window, year)][:, season, :])
            hit = np.zeros(scored[-1].shape, dtype=bool)
            inside = events[events["district"] >= 0]
            hit[inside["district"].to_numpy(), inside["day"].to_numpy()] = True
            slides.append(hit)
        return cls(*(np.concatenate(x, axis=1) for x in (counts, scored, shares, slides)), days, data.region)

    def by_year(self, region: str, season: str) -> dict[int, np.ndarray]:
        """{year: (3 bands, [district-days, landslide days])} of one region and season."""
        rows, cols = self.region == region, self.season == FL.SEASON_NAMES.index(season)
        out = {}
        for year in np.unique(self.year):
            block = np.ix_(rows, cols & (self.year == year))
            band, slide = self.band[block], self.slide[block]
            out[int(year)] = np.array([[(band == b).sum(), (slide & (band == b)).sum()] for b in range(len(BANDS))])
        return out

    def usual(self, district: int, centre: int, season: int | None = None) -> list[float | None]:
        """The share of the district's days in the window at Warning or above, and at Emergency; only those of `season` if given,
        because the district rule has other shares in each season."""
        days = in_window(self.calendar, centre)
        band = self.band[district, days if season is None else days & (self.season == season)]
        band = band[band >= 0]
        return [float((band >= b).mean()) for b in (1, 2)] if len(band) else [None, None]


def resampled(tables: np.ndarray, statistic) -> list[float]:
    """The 95% interval of `statistic` (of the summed table) when the years are drawn again."""
    draws = np.random.default_rng(SEED).integers(0, len(tables), size=(DRAWS, len(tables)))
    with np.errstate(invalid="ignore", divide="ignore"):
        return [float(v) for v in np.nanquantile(statistic(tables[draws].sum(axis=1)), (0.025, 0.975))]


def track_record(h: History) -> list[dict]:
    rows = []
    for region in oo.REGIONS:
        for season in FL.SEASON_NAMES:
            tables = h.by_year(region, season)
            stacked = np.stack(list(tables.values())).astype(np.float64)
            total = stacked.sum(axis=0)
            enough = bool(total[:, 1].sum() >= FEW)
            row = {"region": region, "season": season, "landslide_days": int(total[:, 1].sum()), "enough": enough, "levels": {}}
            for b, name in enumerate(BANDS):
                n, hits = total[b]
                row["levels"][name] = {"district_days": int(n), "landslide_days": int(hits)}
                if enough and n:
                    row["levels"][name] |= {"rate": hits / n, "ci": resampled(stacked[:, b], lambda t: t[:, 1] / t[:, 0])}
            if enough:
                row["same_place"], row["same_season"] = same_place(h, region, season), same_place(h, region, season, within=True)
            rows.append(row)
    return rows


def by_month(h: History) -> dict[str, list[list[list[int]]]]:
    """{region: per month, per band, [district-days, landslide days]}: a season can owe its record to one of its months."""
    month = np.array([d.month for d in h.days])
    out = {}
    for region in oo.REGIONS:
        blocks = [np.ix_(h.region == region, month == m) for m in range(1, 13)]
        out[region] = [[[int((h.band[b] == k).sum()), int((h.slide[b] & (h.band[b] == k)).sum())] for k in range(len(BANDS))] for b in blocks]
    return out


def same_place(h: History, region: str, season: str, within: bool = False) -> dict:
    """Landslide days at Warning or above, over the number expected from how often the same districts are there at that time of year.
    `within`: count only days of the same season, whose district rule is the same. Check A2 was declared without it."""
    only = FL.SEASON_NAMES.index(season) if within else None
    district, day = np.nonzero(h.slide & (h.region == region)[:, None] & (h.season == FL.SEASON_NAMES.index(season))[None, :] & (h.band >= 0))
    hit = h.band[district, day] >= 1
    chance = np.array([h.usual(d, h.calendar[t], only)[0] for d, t in zip(district, day)])
    years = np.unique(h.year)
    per_year = np.array([[hit[h.year[day] == y].sum(), chance[h.year[day] == y].sum()] for y in years], dtype=np.float64)
    return {"hits": int(hit.sum()), "of": len(hit), "expected": float(chance.sum()), "ratio": float(hit.sum() / chance.sum()),
            "ci": resampled(per_year, lambda t: t[:, 0] / t[:, 1])}


def unseen_years(h: History) -> list[dict]:
    """Per year: the landslide days at Warning or above expected from the other years' rates, and those recorded."""
    tables = [h.by_year(r, s) for r in oo.REGIONS for s in FL.SEASON_NAMES]
    out = []
    for year in np.unique(h.year):
        expected = recorded = 0.0
        for t in tables:
            other = sum(v for y, v in t.items() if y != year)[1:]
            rate = np.divide(other[:, 1], other[:, 0], out=np.zeros(2), where=other[:, 0] > 0)
            expected += float((t[int(year)][1:, 0] * rate).sum())
            recorded += int(t[int(year)][1:, 1].sum())
        out.append({"year": int(year), "expected": expected, "recorded": int(recorded),
                    "within": bool(expected / A3_FACTOR <= recorded <= expected * A3_FACTOR)})
    return out


def volume_limits(volume: np.ndarray, calendar: np.ndarray, centres=range(365)) -> np.ndarray:
    """(centres, 2, [median, limit, highest]) of one region's daily volume in the window around each calendar day of `centres`."""
    return np.stack([np.nanquantile(volume[in_window(calendar, c)], (0.5, QUANTILE, 1.0), axis=0).T for c in centres])


def marked_share(h: History) -> list[dict]:
    """Per year: the share of region-days above the limits of the other years."""
    out = []
    for year in np.unique(h.year):
        mine, marks = h.year == year, []
        for volume in h.volume:
            limits = volume_limits(volume[~mine], h.calendar[~mine], h.calendar[mine])[:, :, 1]
            marks.append((volume[mine] > limits).any(axis=1)[np.isfinite(volume[mine]).all(axis=1)])
        out.append({"year": int(year), "share": float(np.concatenate(marks).mean())})
    return out


def checks(record: list[dict], years: list[dict], marked: list[dict]) -> list[dict]:
    judged = [r for r in record if r["enough"]]
    order = [bool(np.all(np.diff([r["levels"][b].get("rate", np.nan) for b in BANDS]) > 0)) for r in judged]
    monsoon = [r for r in record if r["season"] == "monsoon"]
    timing = [bool(r["enough"] and r["same_place"]["ci"][0] > 1) for r in monsoon]
    within, mean = sum(y["within"] for y in years), float(np.mean([m["share"] for m in marked]))
    return [{"check": "A1", "text": "the landslide rate rises from below Warning to Warning to Emergency, in every region and season with "
             f"at least {FEW} landslide days", "found": f"{sum(order)} of {len(order)}", "passed": all(order) and bool(order)},
            {"check": "A2", "text": "June to September, both regions: more landslide days fell under a warning than the same places' usual share "
             "of warned days explains (interval above 1)", "found": f"{sum(timing)} of {len(timing)}", "passed": all(timing) and bool(timing)},
            {"check": "A3", "text": f"landslide days at Warning or above within a factor of {A3_FACTOR:g} of what the other years' rates give, in at "
             f"least {A3_YEARS} years", "found": f"{within} of {len(years)} years", "passed": within >= A3_YEARS},
            {"check": "A4", "text": f"at most {A4_SHARE:.0%} of days marked as unusually large when each year is judged by the others",
             "found": f"{mean:.1%}", "passed": mean <= A4_SHARE}]


def build(h: History, district_ids: list[str]) -> dict:
    record, years, marked = track_record(h), unseen_years(h), marked_share(h)
    season_of = [int(FL.season_index([m])[0]) for m in range(1, 13) for _ in range(2)]
    return {"schema": "aetherguard.alert_evidence/1", "years": [int(h.year.min()), int(h.year.max())], "half_window_days": HALF_WINDOW,
            "track_record": record, "by_month": by_month(h), "unseen_years": years, "marked_by_year": marked, "checks": checks(record, years, marked),
            "volume": {r: volume_limits(v, h.calendar) for r, v in zip(oo.REGIONS, h.volume)},
            "volume_columns": [f"{v} {q}" for v in VOLUMES for q in ("median", "limit", "highest")],
            "districts": {i: {"region": str(h.region[d]), "usual": [h.usual(d, c, s) for c, s in zip(HALF_MONTH_CENTRES, season_of)]}
                          for d, i in enumerate(district_ids)},
            "attribution": DC.DI.ATTRIBUTION}


def markdown(r: dict) -> str:
    lines = ["# What a district warning has been worth, 2007-2017", "",
             "Written by `python -m aetherguard.verify.alert_evidence`. Development years only: the model of each year was trained without it, and so was "
             "the district rule. The levels are those of the published chain on satellite rain, for the day itself and not for a forecast. Most landslides "
             "are never recorded, so every rate is a lower bound. The years 2018-2025 were not read.", "",
             "## Declared checks", "", "| Check | What must hold | Found | Result |", "|---|---|---|---|"]
    lines += [f"| {c['check']} | {c['text']} | {c['found']} | {'passed' if c['passed'] else '**failed**'} |" for c in r["checks"]]
    lines += ["", "## A recorded landslide in a district, per day at the level", "",
              "| Region and season | Level | District-days | With a landslide | Rate (95% interval) |", "|---|---|---|---|---|"]
    for row in r["track_record"]:
        for name in BANDS:
            v = row["levels"][name]
            rate = f"1 in {1 / v['rate']:,.0f} ({v['ci'][0]:.3%} to {v['ci'][1]:.3%})" if v.get("rate") else "none recorded" if row["enough"] else "too few to say"
            lines.append(f"| {row['region']}, {row['season']} | {name} | {v['district_days']:,} | {v['landslide_days']} | {rate} |")
    lines += ["", "## Is it the day, or only the place?", "",
              "Landslide days at Warning or above, against the number expected from how often the same districts are at that level at that time of year.", "",
              "The last column counts only days of the same season, because the district rule changes with the season; "
              "check A2 was declared on the one before.", "",
              "| Region and season | At Warning or above | Expected | Ratio (95% interval) | Within the season |", "|---|---|---|---|---|"]
    for row in r["track_record"]:
        if row["enough"]:
            s, w = row["same_place"], row["same_season"]
            lines.append(f"| {row['region']}, {row['season']} | {s['hits']} of {s['of']} | {s['expected']:.0f} | {s['ratio']:.2f} ({s['ci'][0]:.2f} to {s['ci'][1]:.2f}) | "
                         f"{w['ratio']:.2f} ({w['ci'][0]:.2f} to {w['ci'][1]:.2f}) |")
    lines += ["", "## Month by month", "",
              "Landslide days of district-days. A season can owe its record to one month, so the daily bulletin prints the month.", "",
              "| Region | Month | " + " | ".join(BANDS) + " |", "|---|---|---|---|---|"]
    lines += [f"| {region} | {MONTHS[m]} | " + " | ".join(f"{k} of {n:,}" for n, k in bands) + " |" for region, months in r["by_month"].items()
              for m, bands in enumerate(months)]
    lines += ["", "## Years the rates had not seen", "", "| Year | Landslide days expected at Warning or above | Recorded | Days unusually large by the other years |",
              "|---|---|---|---|"]
    lines += [f"| {y['year']} | {y['expected']:.0f} | {y['recorded']}{'' if y['within'] else ' (outside)'} | {m['share']:.1%} |"
              for y, m in zip(r["unseen_years"], r["marked_by_year"])]
    if not all(y["within"] for y in r["unseen_years"]):
        lines += ["", "The recorded rate is not stable from year to year, so the rates above are no forecast, and the daily bulletin gives counts instead of a "
                  "chance. More complete reporting in later years would fit the rise; nothing here tests that."]
    return "\n".join([*lines, "", f"District boundaries: {r['attribution']}.", ""])


def rounded(value):
    """Five significant digits, for the file that goes into the repository."""
    if isinstance(value, dict):
        return {k: rounded(v) for k, v in value.items()}
    if isinstance(value, list):
        return [rounded(v) for v in value]
    return float(f"{value:.5g}") if isinstance(value, float) else value


def full() -> dict:
    info = json.loads((DC.results_dir() / "districts.json").read_text(encoding="utf-8"))["districts"]
    return rounded(jsonable(build(History.load(), info["district_id"])))


def main() -> int:
    result = full()
    reference_path().write_text(json.dumps(result, separators=(",", ":"), allow_nan=False) + "\n", encoding="utf-8")
    (PROJECT_ROOT / "reports" / f"{REPORT_STEM}.md").write_text(markdown(result), encoding="utf-8")
    for c in result["checks"]:
        print(c["check"], "passed" if c["passed"] else "FAILED", c["found"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
