"""Results of the right-day study: reports/phase11_right_day.{md,json}
(docs/superpowers/specs/2026-12-27-aetherguard-right-day.md sections 3, 5 and 7).

    python -m aetherguard.hazard.right_day_report
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

from ..config import PROJECT_ROOT
from ..features import static_w5 as sw
from ..verify import case_crossover as cc
from . import right_day as rd
from .jsonio import dump_json

N_BOOT = 2000
BOOT_SEED = 20261227
TOP_DAYS = (1, 3, 5)
FAR_DAYS = 3
NEAR_DAYS = 10
WARNING_SHARE = 0.1644                  # the Warning+ share of cell-days of the published comparison
MODELS = (*rd.RAIN_RULES, *rd.FITTED, "two_part")
STORM_MONTHS = (6, 7, 8, 9)


class Scores:
    """The study rows with every model's score; boosted scores are the mean over the seeds present."""

    def __init__(self, tag: str = "") -> None:
        root = rd.output_dir()
        files = sorted(root.glob(f"scores{tag}_seed*.npz"))
        if not files:
            raise FileNotFoundError(f"no scores{tag}_seed*.npz in {root}; run `right_day fit` first")
        runs = [dict(np.load(f)) for f in files]
        self.n_seeds = len(runs)
        self.weight, self.trees = runs[0]["universe_weight"], {k: [r[k].tolist() for r in runs] for k in runs[0] if k.startswith("trees__")}
        self.month, self.space = (self._rows(name, runs[0][f"{name}_event"]) for name in ("month", "space"))
        self.seed_tauc = [{m: self._tauc(r[f"{m}__month"]) for m in rd.FITTED} for r in runs]
        self.score = {(m, f): np.mean([r[f"{m}__{f}"] for r in runs], axis=0) for m in rd.FITTED for f in ("month", "space", "universe")}
        for f in ("month", "space", "universe"):
            self.score["two_part", f] = self.score["calendar_map", f] + self.score["conditional", f]
        for j, (rule, column) in enumerate(rd.RAIN_RULES.items()):
            self.score[rule, "month"] = self.month[column].to_numpy(np.float64)
            self.score[rule, "space"] = self.space[column].to_numpy(np.float64)
            self.score[rule, "universe"] = runs[0]["universe_rain"][:, j].astype(np.float64)
        self.events = pd.read_parquet(root / "events.parquet").set_index("event").loc[np.unique(self.month["event"])]
        self.draws = cc.cluster_draws(self.events["storm"].to_numpy(), N_BOOT, BOOT_SEED)

    @staticmethod
    def _rows(name: str, event: np.ndarray) -> pd.DataFrame:
        columns = ["event", "date", "cell_id", *rd.RAIN_RULES.values()] + (["label", "gap"] if name == "month" else [])
        rows = pd.read_parquet(rd.output_dir() / f"{name}.parquet", columns=columns)
        rows = rows[rows["event"].isin(event)].reset_index(drop=True)
        if not np.array_equal(rows["event"], event):
            raise ValueError(f"the {name} scores do not belong to the {name} table")
        return rows

    def _tauc(self, score: np.ndarray) -> float:
        return float(np.nanmean(cc.rank_shares(score, self.month["label"], self.month["event"])[1]))

    def event_score(self, model: str) -> np.ndarray:
        return self.score[model, "month"][self.month["label"].to_numpy() == 1]

    def time_shares(self, model: str, keep: np.ndarray | None = None) -> np.ndarray:
        """Per event, the share of its other days (those in `keep`) scored below it."""
        keep = np.ones(len(self.month), dtype=bool) if keep is None else keep | (self.month["label"].to_numpy() == 1)
        return cc.rank_shares(self.score[model, "month"][keep], self.month["label"][keep], self.month["event"][keep])[1]

    def space_shares(self, model: str) -> np.ndarray:
        own = self.event_score(model)
        score = np.r_[own, self.score[model, "space"]]
        label = np.r_[np.ones(len(own)), np.zeros(len(self.space))]
        return cc.rank_shares(score, label, np.r_[self.events.index.to_numpy(), self.space["event"]])[1]


def headline(s: Scores) -> dict:
    out = {}
    for m in MODELS:
        own, label, event = s.event_score(m), s.month["label"].to_numpy(), s.month["event"].to_numpy()
        out[m] = {"t_auc": cc.mean_interval(s.time_shares(m), s.draws), "s_auc": cc.mean_interval(s.space_shares(m), s.draws),
                  "p_auc": cc.weighted_auc(own, s.score[m, "universe"], s.weight),
                  "hit": {k: cc.mean_interval(cc.top_day_hits(s.score[m, "month"], label, event, k), s.draws) for k in TOP_DAYS}}
    days = np.bincount(np.unique(s.month["event"], return_inverse=True)[1])
    out["chance"] = {"t_auc": 0.5, "hit": {k: float((k / days).mean()) for k in TOP_DAYS}}
    return out


def difference(s: Scores, a: str, b: str, keep=None, subset=None) -> dict:
    """T-AUC of `a` minus `b` on the same events, with the storm-cluster interval."""
    values = s.time_shares(a, keep) - s.time_shares(b, keep)
    if subset is not None:
        values = np.where(subset, values, np.nan)
    return cc.mean_interval(values, s.draws)


def sensitivities(s: Scores, best_rain: str) -> dict:
    """T-AUC of the main models and the two deciding differences under other referents and on subsets of events."""
    gap, month = s.month["gap"].to_numpy(), s.events["date"].dt.month
    referents = {"at least 4 days away": np.abs(gap) > FAR_DAYS, "within 10 days": np.abs(gap) <= NEAR_DAYS, "before the slide only": gap < 0}
    subsets = {"June to September": month.isin(STORM_MONTHS), "Himalaya": s.events["region"] == "himalaya",
               "Western Ghats": s.events["region"] == "western_ghats", "frozen records only": s.events["source"] == "frozen",
               "added records only": s.events["source"] != "frozen"}
    out = {}
    for name, keep, subset in [*((n, k, None) for n, k in referents.items()), *((n, None, v.to_numpy()) for n, v in subsets.items())]:
        entry = {}
        for m in ("pooled", "conditional", best_rain):
            values = s.time_shares(m, keep)
            entry[m] = cc.mean_interval(values if subset is None else np.where(subset, values, np.nan), s.draws)
        entry["conditional - pooled"] = difference(s, "conditional", "pooled", keep, subset)
        entry[f"conditional - {best_rain}"] = difference(s, "conditional", best_rain, keep, subset)
        out[name] = entry
    out["best of the day and the day before"] = day_or_day_before(s, best_rain)
    return out


def by_roads(s: Scores, best_rain: str) -> dict:
    """Added after the first results: T-AUC in thirds of the events by road density, and how far reports lean to roads."""
    roads = sw.static_table().set_index("cell_id")["road_density"]
    own = roads.loc[s.events["terrain_cell_id"]].to_numpy()
    third = np.digitize(own, np.quantile(own, [1 / 3, 2 / 3]))
    thirds = {name: {m: cc.mean_interval(np.where(third == k, s.time_shares(m), np.nan), s.draws) for m in ("pooled", "conditional", best_rain)}
              for k, name in enumerate(("fewest roads", "middle", "most roads"))}
    return {"events_in_the_half_with_more_roads": float((own > roads.loc[rd.scored_cells()["cell_id"]].median()).mean()), "thirds": thirds}


def day_or_day_before(s: Scores, best_rain: str) -> dict:
    """Every day scored by the higher of its own and the previous day's score, for events and referents alike."""
    frame, out, values = s.month[["event", "gap", "label"]], {}, {}
    adjacent = (frame["event"].diff().eq(0) & frame["gap"].diff().eq(1)).to_numpy()
    for m in ("pooled", "conditional", best_rain):
        score = s.score[m, "month"]
        widened = np.where(adjacent, np.maximum(score, np.r_[-np.inf, score[:-1]]), score)
        values[m] = cc.rank_shares(widened, frame["label"], frame["event"])[1]
        out[m] = cc.mean_interval(values[m], s.draws)
    for other in ("pooled", best_rain):
        out[f"conditional - {other}"] = cc.mean_interval(values["conditional"] - values[other], s.draws)
    return out


def alert_days(s: Scores, model: str, share: float = WARNING_SHARE) -> dict:
    """Alerts on `share` of all cell-days: slides hit, the hits its own alert days in that month would give a random date, and the
    share of that month's days the slide's place was under alert."""
    score, weight = s.score[model, "universe"], s.weight
    order = np.argsort(-score, kind="stable")
    cut = score[order][np.searchsorted(np.cumsum(weight[order]), share * weight.sum())]
    on = s.score[model, "month"] >= cut
    event, position = np.unique(s.month["event"], return_inverse=True)
    label = s.month["label"].to_numpy() == 1
    rate = np.bincount(position, on, len(event)) / np.bincount(position)
    hit = on[label].astype(float)
    return {"cut": float(cut), "events": len(event), "hits": int(hit.sum()), "hits_by_chance_date": float(rate.sum()),
            "excess_share": cc.mean_interval(hit - rate, s.draws)}


def claims(s: Scores, table: dict) -> dict:
    ratio = (table["calendar_map"]["p_auc"] - 0.5) / (table["pooled"]["p_auc"] - 0.5)
    best_rain = max(rd.RAIN_RULES, key=lambda m: table[m]["t_auc"]["mean"])
    c2, c3 = difference(s, "conditional", "pooled"), difference(s, "conditional", best_rain)
    return {"best_rain": best_rain, "C1": {"ratio": ratio, "supported": ratio >= 0.8},
            "C2": {**c2, "supported": c2["low"] > 0}, "C3": {**c3, "supported": c3["low"] > 0},
            "extra": {"pooled - best rain": difference(s, "pooled", best_rain), "conditional - within_bce": difference(s, "conditional", "within_bce"),
                      "conditional - clogit": difference(s, "conditional", "clogit")}}


def _ci(entry: dict, sign: bool = False) -> str:
    f = "{:+.3f}" if sign else "{:.3f}"
    return f"{f.format(entry['mean'])} [{f.format(entry['low'])}, {f.format(entry['high'])}]"


def with_bipad(b: dict) -> list[str]:
    """The declared sensitivity with the records of no stated licence: aggregate numbers only."""
    c2, c3 = b["claims"]["C2"], b["claims"]["C3"]
    return ["", "## With the 142 BIPAD records (declared sensitivity, decides nothing)", "",
            (f"{b['events']} slides, {b['seeds']} seeds. C2 {_ci(c2, True)}: {'supported' if c2['supported'] else 'not supported'}. "
             f"C3 {_ci(c3, True)}: {'supported' if c3['supported'] else 'not supported'}. C1: {b['claims']['C1']['ratio']:.0%}.")]


def markdown(r: dict) -> str:
    table, claim, rain = r["headline"], r["claims"], r["claims"]["best_rain"]
    lines = ["# Does the model know the day? Same-place scores on 2007-2017", "",
             (f"{r['events']} landslide cell-days (a cell and day with a reported slide, called a slide below) in {r['storms']} storm clusters, {r['seeds']} seeds, year-blocked out-of-fold scores. Design declared "
             "first: `docs/superpowers/specs/2026-12-27-aetherguard-right-day.md`. Intervals resample storm clusters."), "",
             ("T-AUC: share of the other days of the month at the same place scored below the slide's day. S-AUC: share of 200 places of the "
             "region scored below it on that day. P-AUC: ordinary ROC area over all places and days. hit@k: the slide's day is among the k "
             "highest days of the month at its place."), "",
             "| model | T-AUC | S-AUC | P-AUC | hit@1 | hit@3 | hit@5 |", "|---|---|---|---|---|---|---|"]
    for m in MODELS:
        e = table[m]
        lines.append(f"| {m} | {_ci(e['t_auc'])} | {_ci(e['s_auc'])} | {e['p_auc']:.3f} | " + " | ".join(f"{e['hit'][k]['mean']:.3f}" for k in TOP_DAYS) + " |")
    lines += ["| chance | 0.500 | 0.500 | 0.500 | " + " | ".join(f"{table['chance']['hit'][k]:.3f}" for k in TOP_DAYS) + " |", "", "## Declared claims", "",
              (f"- C1, most measured skill is place and season: calendar_map reaches {claim['C1']['ratio']:.0%} of the pooled model's P-AUC gain "
              f"over chance (declared 80%): **{'supported' if claim['C1']['supported'] else 'not supported'}**."),
              (f"  Gains do not add up: {rain}, which knows neither place nor month, reaches {(table[rain]['p_auc'] - 0.5) / (table['pooled']['p_auc'] - 0.5):.0%} "
              "of the same gain (comparison added after review)."),
              (f"- C2, training at the day helps: T-AUC conditional - pooled {_ci(claim['C2'], True)}: "
              f"**{'supported' if claim['C2']['supported'] else 'not supported'}**."),
              (f"- C3, the model beats rain on the day: conditional - {rain} {_ci(claim['C3'], True)}: "
              f"**{'supported' if claim['C3']['supported'] else 'not supported'}**."),
              *(f"- Described, not declared: {k} {_ci(v, True)}." for k, v in claim["extra"].items()), *with_bipad(r["with_bipad"]), "", "## Other referents and subsets", "",
              "`added records only` was not declared.", "",
              f"| case | events | pooled | conditional | {rain} | conditional - pooled | conditional - {rain} |", "|---|---|---|---|---|---|---|"]
    for name, e in r["sensitivities"].items():
        lines.append(f"| {name} | {e['pooled']['n']} | {_ci(e['pooled'])} | {_ci(e['conditional'])} | {_ci(e[rain])} | "
                     f"{_ci(e['conditional - pooled'], True)} | {_ci(e[f'conditional - {rain}'], True)} |")
    lines += ["", f"## Alerts on {WARNING_SHARE:.1%} of all place-days of the year (not declared)", "",
              ("The published comparison takes this share of April to October only, so the alert here is heavier; see the season table of "
              "`phase11_right_day_alerts.md`."), "",
              "| model | slides hit | hits its own alert days would give a random date in the month | excess share |", "|---|---|---|---|"]
    for m, e in r["alerts"].items():
        lines.append(f"| {m} | {e['hits']} of {e['events']} | {e['hits_by_chance_date']:.0f} | {_ci(e['excess_share'], True)} |")
    lines += ["", "## Roads (added after the first results)", "",
              f"{r['roads']['events_in_the_half_with_more_roads']:.0%} of the slides lie in the half of the scored cells with more roads. T-AUC by third of the slides:", "",
              f"| third | pooled | conditional | {rain} |", "|---|---|---|---|",
              *(f"| {name} | {_ci(e['pooled'])} | {_ci(e['conditional'])} | {_ci(e[rain])} |" for name, e in r["roads"]["thirds"].items())]
    lines += ["", "## T-AUC by seed", "", "| seed | " + " | ".join(rd.FITTED) + " |", "|---" * (len(rd.FITTED) + 1) + "|"]
    lines += [f"| {i} | " + " | ".join(f"{e[m]:.4f}" for m in rd.FITTED) + " |" for i, e in enumerate(r["t_auc_by_seed"])]
    return "\n".join(lines) + "\n"


def build(tag: str = "") -> dict:
    s = Scores(tag)
    table = headline(s)
    claim = claims(s, table)
    return {"events": len(s.events), "storms": int(s.events["storm"].nunique()), "sources": s.events["source"].value_counts().to_dict(),
            "seeds": s.n_seeds, "headline": table, "claims": claim, "sensitivities": sensitivities(s, claim["best_rain"]),
            "alerts": {m: alert_days(s, m) for m in ("calendar_map", "pooled", "two_part", claim["best_rain"])},
            "roads": by_roads(s, claim["best_rain"]), "t_auc_by_seed": s.seed_tauc, "trees": s.trees}


def full() -> dict:
    result = build()
    if result["seeds"] != rd.SEEDS:
        raise SystemExit(f"{result['seeds']} of {rd.SEEDS} seeds are present")
    other = build("_bipad")
    result["with_bipad"] = {k: other[k] for k in ("events", "storms", "seeds", "headline", "claims")}
    return result


def main() -> int:
    stem = Path(PROJECT_ROOT) / "reports" / "phase11_right_day"
    result = full()
    dump_json(stem.with_suffix(".json"), result)
    stem.with_suffix(".md").write_text(markdown(result), encoding="utf-8", newline="\n")
    print(markdown(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
