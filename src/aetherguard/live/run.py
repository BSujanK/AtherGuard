"""The daily live run: fetch, featurise, score, alert, publish.

    python -m aetherguard.live run --date today|YYYY-MM-DD [--force] [--backtest] [--config configs/live_run.yaml]

For IST date D (run at 11:00 IST) the run writes, under `<live_dir>/<D>/`:
    raw/                    source files (IMD real-time grids, the gauge table, ...)
    freshness.json          every source's status and the product behind the last two IMD days (read by the dashboard API)
    features_D0.parquet     one row per scored cell: terrain, `irain_/iapi_/inbr_` model inputs, the alert engine's `src_*`/`integ_*`
    risk_D0.parquet ..      risk, interval, level and confidence per cell for lead 0 (D) and leads 1..3 (D+1..D+3); the
                            forecast leads also hold `reason_codes`, `shap_json` and `reasons_json` (the lead's own input contributions)
    features_D1.parquet ..  forecast leads: the model inputs of that lead's feature day plus `gfs_rain_d1..d<k>`, the
                            forecast IMD-day rain (mm) at the cell for D+1..D+k (what the dashboard shows as "forecast rain")
    alerts.parquet          the alert engine's table for lead 0 (hysteresis continued from the previous days' live state)
    run.json                the run summary; written last, so its presence means the day is complete
plus the bulletin `<report_dir>/<D>.md` and the day's alert table and gauge table (every gauge of the integrity run, with
its state on D and its last reading date; none when the integrity engine did not run) in the replay-store set `live`.

Rules the run follows (spec sections 5 and 10)
* A source that is late or missing never stops the run. A cell whose rain inputs are missing (`irain_acc_3` NaN) gets no
  risk (NaN), confidence `Insufficient` (cause `model_input_missing`), and the blind-escalation rule still applies:
  heavy rain in any other source raises it to at least Watch. A cell without a score keeps the level it had the day
  before (hysteresis never steps down on missing data). IMD real-time missing lowers confidence to `Degraded` only.
* The second-opinion rain check (IMD real-time against IMERG) uses the newest IMD day due by the run time under the
  source's declared latency, D-1 at 11:00 IST, or D when its file is already there (`second_opinion`, the `chk_` columns
  of features_D0, run.json `second_opinion`): a day inside its latency is not a degradation; IMD later than that is.
* The 00-03 UTC rain of IMD day D comes from the GFS 00Z cycle of D, else the 18Z or 12Z cycle of D-1, else is persisted
  from UTC D-1; persisted, every cell is capped at `Degraded` (cause `nowcast_tail_persisted`) and the blind rule is
  applied again. GFS alone therefore never makes lead 0 Insufficient.
* Each forecast lead D+1..D+3 uses the forecast `forecast_selection` names for it, else GFS; with neither, the lead file is absent
  and the bulletin says why. Their
  interval is widened by the factors of the forecast-skill report when it exists; otherwise confidence is at most
  `Degraded` (cause `forecast_uncertainty_uncalibrated`) and no factor is invented.
* Idempotent: a day whose run.json exists is skipped unless `--force`, except a day `live.republish.retry_reasons` finds something missing in (its rain
  could not be assembled, a forecast lead is missing, or its own audit found a violation), which is recomputed. A recomputed
  day that comes out less complete, or a run that fails, leaves the published day as it was (`live.republish`).
* Every publication is recorded in the append-only issue log (`live.issue_log`) with its district warnings
  (`live.district_warnings`, `district_warnings.json`) and their CAP drafts (`live.cap`). These change no level or risk; a failure in
  one is recorded in run.json and reported by `python -m aetherguard.live health`.
* The hysteresis judges the risk of an earlier day by the thresholds of the model that scored that day.
* `--backtest` admits only inputs issued before the data cut-off (11:00 IST of D).
* Only the model's candidate cells are scored (`load_candidate_cells`); the other cells of the scored regions are not
  assessed and not written, and the bulletin states both counts. A cell is scored (at any lead) only when every rain
  input of the model is known (`scorable_mask`), and a forecast lead only for cells scored on day D.
* The model must be frozen (FROZEN.json verified); otherwise the CLI exits 1 with "v3-live model not frozen yet: ...".
* Two models (W3 live switch): lead 0 is scored by the model `lead0_model_config` names, the forecast leads by the one
  `model_config` names (both by `model_config` when the first is absent; every study reads `model_config`). A model with
  rain-intensity inputs (`iint_`) is never a forecast-lead model, since no forecast lead has an observed intensity day. Lead 0 reads them as training did: the
  complete half-hourly Late days of the model's lag (D-3..D-1 at lag 1), fetched when missing, and the per-cell W5
  static inputs from the static table; while either is missing, lead 0 is scored by the forecast-lead model and
  run.json `intensity` says why.
* Season of validity (`live.season`): a lead dated outside the declared months (`season_of_validity`, June-September)
  is published unchanged and flagged `outside_validated_season` in run.json and the bulletin.
* Precipitation phase (`live.precip_phase`): the share of each cell's last 7 days of precipitation that IMERG calls liquid,
  written to `precip_phase.parquet` and summarised in run.json `precip_phase` and one bulletin line. It changes no level
  or risk, and a failure there is recorded as `status: failed` while the run publishes as before.
* Post-model rules (spec section 11, `live.postrules`, the file named by `post_rules`): the rain trigger caps cell-days
  without recent rain (`no_recent_rain`) before the hysteresis, which holds a level only while it rained within the hold
  window and over at most `blind_hold_days` days without a score (`held_while_blind`); a Warning+ point the ensemble does
  not support is capped at Degraded (`ensemble_disagrees`). The forecast leads get the rain cap on their own rain windows,
  their `uncertain_high` bound from the rules and a confidence of their own (never High). Every published row is then
  audited (`live.audit`); the result is in run.json and `<report_dir>/audit/<D>.json`.

Exit codes: 0 published (or skipped), 3 published with `retry_recommended`, 1 error (no run.json written).
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import shutil
import sys
import time
from collections import Counter
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from ..alerts import levels as lv
from ..alerts.config import DEFAULT_UNCERTAIN_PERCENTILE, AlertConfig, alerts_settings, upper_column
from ..alerts.config import load_config_file as load_alert_config
from ..alerts.engine import EVIDENCE, TIER_CODES, reason_details, run_alerts, uncertain_bound
from ..alerts.store import ALERTS_DIR, MANIFEST_FILE, SENSORS_DIR, iso, write_set
from ..config import PROJECT_ROOT, load_config_file
from ..features import imerg_build
from ..features import imerg_features as F
from ..features import imerg_intensity as ii
from ..features import static_w5
from ..features.compute import MIN_SHARE_ACC3_MM, STAT_COLUMNS, ClimTable
from ..features.sampling import candidate_cells
from ..hazard import model as hm
from ..hazard.freeze import FROZEN_NAME, FrozenMismatchError, default_external_files, verify_freeze
from ..ingest import imerg as imerg_grid
from ..ingest import imerg_hh
from ..manifest import sha256_file
from . import (adapter, alert_evidence, audit, bulletin, cap, district_warnings, forecast_choice, forecast_features, forecast_map, health,
               issue_log, lock, precip_phase, republish, season, station_check)
from . import lead_intensity as li
from . import postrules as pr
from .sources import (PERSIST, SOURCE_NAMES, GfsData, GhcnData, ImergSource, LiveRainView, SourceStatus, default_sources,
                      describe_error, failed, fetch_all, freshness_record, imd_due_day, local_tz, make_context, project_path, resolve_day,
                      source_state, write_json_atomic)
from . import year_round as yr

log = logging.getLogger("aetherguard.live")

UTC = timezone.utc
SCHEMA = 1
CONFIDENCE = ("High", "Degraded", "Insufficient")
CORE_COLUMN = "irain_acc_3"          # the rain of the last three IMD days; `scorable_mask` checks every rain input
RAIN_INPUTS = frozenset(F.all_names())
SHARE_COLUMN = "irain_share1_3"      # NaN by definition when the 3-day rain is under MIN_SHARE_ACC3_MM
CELL_SET_DEFINITION = ("own-terrain cells of the regions in scope with a mean slope at or above the slope floor of the "
                       "frozen samples (the cells the model's universe, sampling and evaluation are drawn from)")
CAUSE_MODEL_INPUT = "model_input_missing"
CAUSE_FORECAST_MISSING = pr.CAUSE_FORECAST_MISSING
CAUSE_UNCALIBRATED = pr.CAUSE_UNCALIBRATED
CAUSE_NOWCAST_TAIL = "nowcast_tail_persisted"
INTENSITY_PREFIX = "iint_"
LEAD0_KEY = "lead0_model_config"
LEAD_KEY = "lead_model_config"         # W7: the model of the forecast leads (absent: the incumbent, `model_config`)
EXPECTED_WEIGHTS = {"p10": 0.3, "p50": 0.4, "p90": 0.3}    # Swanson's rule: the mean from the 10th, 50th and 90th percentiles
EXIT_RETRY = 3
RISK_COLUMNS = ["risk", "risk_lo", "risk_hi", "risk_per_100k"]
LEAD_COLUMNS = ["cell_id", "date", "lead", "lat", "lon", "region", *RISK_COLUMNS, "level", "level_name", "confidence",
                "confidence_causes", "uncertain_high", "widened", "certainty", "level_min", "level_max"]
REPLAY_STAGE = ".stage-live"
INTEGRITY_NOTE = ("the integrity engine ran with the IMD real-time grid and IMERG in place of the IMD final grid and CHIRPS "
                  "it was trained against, and without soil-wetness references; this substitution is not validated")


class LiveRunError(RuntimeError):
    """The run cannot be carried out at all (configuration, model, inputs); nothing is published."""


class ModelNotFrozen(LiveRunError):
    pass


@dataclass
class LiveDeps:
    """Replaceable parts of a run (tests pass fakes; every None is built from the configuration)."""
    sources: dict | None = None
    model: hm.HazardModel | None = None
    thresholds: lv.Thresholds | lv.RegionThresholds | None = None
    alert_config: AlertConfig | None = None
    cells: pd.DataFrame | None = None            # cell_id, lat, lon, region, stat_*
    clim: ClimTable | None = None
    integrity: Callable[[GhcnData, object, dict], pd.DataFrame] | None = None
    widening: dict | None = None
    now: Callable[[], datetime] | None = None
    cell_set: dict | None = None                 # counts for the bulletin when `cells` is handed in
    post_rules: pr.PostRules | None = None       # None: the file named by `post_rules` (no rules without that key)
    choice: forecast_choice.ForecastChoice | None = None    # None: the file named by `forecast_selection` (GFS everywhere without it)
    maps: forecast_map.ForecastMaps | None = None            # None: the file the choice names
    forecast_model: hm.HazardModel | None = None             # None: `model_config` when `lead0_model_config` is set, else the lead-0 model
    forecast_thresholds: lv.Thresholds | lv.RegionThresholds | None = None    # None: from the forecast-lead model's card
    intensity_root: Path | None = None                       # None: imerg_intensity.default_root()
    intensity_fetch: Callable | None = None                  # None: imerg_hh.fetch_complete_days
    static_table: pd.DataFrame | None = None                 # None: the W5 static table on disk
    incumbent_model: hm.HazardModel | None = None            # None: `model_config`, the fallback of a lead model with intensity
    incumbent_thresholds: lv.Thresholds | lv.RegionThresholds | None = None
    lead_sources: Callable | None = None                     # (day, GfsData | None) -> lead_intensity.LeadSources; None: `lead_intensity`
    expected_risk: bool | None = None                        # None: `lead_intensity.expected_risk` (False without the block)
    phase_stores: dict | None = None                         # run (late, early) -> PhaseStore-like; None: `imerg.processed_dir`
    station_fetch: Callable[[str], bytes] | None = None      # url -> bytes of the bulletin ring; None: over the network


# ------------------------------------------------------------------------------------------------------ inputs

def load_run_config(path: Path | str | None = None) -> dict:
    return load_config_file(Path(path) if path else PROJECT_ROOT / "configs" / "live_run.yaml")


def live_root(cfg: dict) -> Path:
    return project_path(cfg["live_dir"])


def load_live_model(cfg: dict) -> hm.HazardModel:
    """The frozen v3-live model named by `cfg["model_config"]`; ModelNotFrozen unless its freeze record verifies."""
    config_path = project_path(cfg["model_config"])
    model_dir = hm.configured_model_dir(hm.hazard_config(config_path))
    if not (model_dir / FROZEN_NAME).is_file():
        raise ModelNotFrozen(f"v3-live model not frozen yet: {hm.display_path(model_dir / FROZEN_NAME)} not found "
                             f"(train and freeze it with --config {hm.display_path(config_path)})")
    try:
        verify_freeze(model_dir, default_external_files(config_path))
    except FrozenMismatchError as exc:
        raise ModelNotFrozen(f"v3-live model does not match its freeze record: {exc}") from exc
    return hm.HazardModel.load(model_dir)


def uses_intensity(model) -> bool:
    return any(str(c).startswith(INTENSITY_PREFIX) for c in model.columns)


def lead0_key(cfg: dict) -> str:
    """The configuration key naming the lead-0 model: `lead0_model_config` when set, else `model_config`."""
    return LEAD0_KEY if cfg.get(LEAD0_KEY) else "model_config"


def lead_model_key(cfg: dict) -> str:
    """The configuration key naming the forecast-lead model: `lead_model_config` when set, else `model_config`."""
    return LEAD_KEY if cfg.get(LEAD_KEY) else "model_config"


def reads_lead0_inputs(model) -> bool:
    """True for a model with rain-intensity or static inputs (v4): a forecast lead needs `lead_intensity` to score it."""
    return uses_intensity(model) or bool(set(model.columns) & set(static_w5.STATIC_COLUMNS))


def lead_inputs_configured(cfg: dict, deps: LiveDeps) -> bool:
    return deps.lead_sources is not None or bool(cfg.get("lead_intensity"))


def load_forecast_model(cfg: dict, deps: LiveDeps, model: hm.HazardModel) -> hm.HazardModel:
    """The model of the forecast leads: handed in, else the frozen model `lead_model_config` (or `model_config`) names when
    it is not lead 0's, else `model`. A model with rain-intensity inputs is a forecast-lead model only when
    `lead_intensity` says where the leads' intensity comes from (W7, `live.lead_intensity`); one with static inputs only
    (v4-static) joins the static table at every lead."""
    if deps.forecast_model is not None:
        forecast = deps.forecast_model
    elif deps.model is None and cfg[lead_model_key(cfg)] != cfg[lead0_key(cfg)]:
        forecast = load_live_model({**cfg, "model_config": cfg[lead_model_key(cfg)]})
    else:
        forecast = model
    if uses_intensity(forecast) and not lead_inputs_configured(cfg, deps):
        raise LiveRunError("the forecast-lead model reads rain-intensity inputs, which no forecast lead has observed, or "
                           "static inputs, which only lead 0 joins; `model_config` must name a model without them "
                           "(or `lead_intensity` must say where the forecast leads' intensity comes from)")
    return forecast


def load_incumbent(cfg: dict, deps: LiveDeps, forecast: hm.HazardModel) -> hm.HazardModel:
    """The model the forecast leads (and lead 0) fall back to while an intensity day is missing: `forecast` itself when it
    reads none, else handed in, else the frozen model `model_config` names, which must read neither intensity nor static
    inputs."""
    if not reads_lead0_inputs(forecast):
        return forecast
    if deps.incumbent_model is not None:
        incumbent = deps.incumbent_model
    elif deps.model is not None or deps.forecast_model is not None:
        raise LiveRunError("a handed-in lead model with intensity inputs needs a handed-in incumbent model")
    else:
        incumbent = load_live_model(cfg)
    if reads_lead0_inputs(incumbent):
        raise LiveRunError("`model_config`, the incumbent the forecast leads fall back to, reads intensity or static inputs")
    return incumbent


class ExpectedModel:
    """The expected scores of a forecast lead over scenarios of its rain (the ensemble's percentile fields, or members):
    every score is the weighted mean of `base`'s scores of the same cells in each scenario frame. Scenarios are scored one
    at a time, so memory holds one scenario's scores beside the sum whatever their number. Rows are matched by `cell_id`;
    the explanation (`contributions`) stays the base model's on the rows it is given (the mean-rain features)."""

    def __init__(self, base, scenarios: dict[str, tuple[float, pd.DataFrame]]) -> None:
        self.base = base
        self.scenarios = {name: (float(w), frame.set_index("cell_id", drop=False)) for name, (w, frame) in scenarios.items()}
        total = sum(w for w, _ in self.scenarios.values())
        if not np.isclose(total, 1.0):
            raise ValueError(f"scenario weights sum to {total}, not 1")

    def __getattr__(self, name):
        if name == "base":
            raise AttributeError(name)
        return getattr(self.base, name)

    @staticmethod
    def _rows(frame: pd.DataFrame, rows: pd.DataFrame) -> pd.DataFrame:
        return frame.loc[rows["cell_id"].to_numpy()].reset_index(drop=True)

    def score(self, rows: pd.DataFrame) -> pd.DataFrame:
        total = None
        for weight, frame in self.scenarios.values():
            part = self.base.score(self._rows(frame, rows)) * weight
            total = part if total is None else total + part
        return total.set_axis(rows.index)

    def ensemble_percentile(self, rows: pd.DataFrame, percentile: float) -> np.ndarray:
        return sum(w * np.asarray(self.base.ensemble_percentile(self._rows(f, rows), percentile))
                   for w, f in self.scenarios.values())

    def raw_score(self, rows: pd.DataFrame) -> np.ndarray:
        return sum(w * np.asarray(self.base.raw_score(self._rows(f, rows))) for w, f in self.scenarios.values())

    def contributions(self, rows: pd.DataFrame, *args, **kwargs):
        return self.base.contributions(rows, *args, **kwargs)


def default_lead_sources(cfg: dict) -> Callable:
    """(day, GfsData | None) -> `lead_intensity.LeadSources` from the `lead_intensity` block: the quantile maps file, the
    Late and Early roots (default the intensity store) and the GFS cycle files the run kept (`<data>/raw/gfs/live/`). The
    Early live window of day D is fetched when its day file is missing (never waiting out an outage)."""
    from ..config import data_root
    spec = cfg["lead_intensity"]
    maps = forecast_map.ForecastMaps.load(project_path(spec["maps_file"]), forecast_map.pixel_regions_of(cfg))
    late = project_path(spec["late_root"]) if spec.get("late_root") else ii.default_root()
    early = project_path(spec["early_root"]) if spec.get("early_root") else ii.default_root()
    raw_root = project_path(spec["gfs_raw_root"]) if spec.get("gfs_raw_root") else data_root()
    bbox = load_config_file(PROJECT_ROOT / "configs" / "live.yaml")["domain_bbox"]

    def make(day: date, gfs) -> li.LeadSources:
        if ii.load_day(early, li.EARLY, day) is None:
            try:
                imerg_hh.fetch_live_window_days([day], early)
            except Exception as exc:      # a failing source never stops the run: the window is then incomplete
                log.warning("Early live window of %s not fetched: %s", day, exc)
        cycle = gfs.forecast.cycle if gfs is not None and gfs.forecast is not None else None
        stored = li.live_raw_day(raw_root, day, cycle, bbox) if cycle is not None else None
        cache: dict = {}

        def forecast_maps(target: date):
            if stored is None:
                return None
            if target not in cache:
                cache[target] = li.day_maps_on_grid(stored, target)
            return cache[target]
        return li.LeadSources(late, early, forecast_maps, maps)
    return make


def lead_inputs(day: date, cfg: dict, deps: LiveDeps, cells: pd.DataFrame, model, gfs) -> tuple[dict | None, dict]:
    """({lead: the intensity and static inputs of that lead, in cells order}, status) for a lead model that reads them;
    (None, status with the reason) when any day of any lead's window, or the static table, is missing. A model with static
    but no intensity inputs (v4-static) reads no window: its lead inputs are the static table only."""
    ground, static = static_inputs(cells, model, deps)
    if static is not None and not static["used"]:
        return None, {"used": False, "reason": static["reason"]}
    if not uses_intensity(model):
        return ({lead: ground.reset_index(drop=True) for lead in (1, 2, 3)},
                {"used": True, "reason": None, "rule": "static inputs only: the forecast-lead model reads no rain-intensity input"})
    try:
        sources = (deps.lead_sources or default_lead_sources(cfg))(day, gfs)
    except (OSError, ValueError, KeyError) as exc:
        return None, {"used": False, "reason": f"lead intensity sources unavailable ({type(exc).__name__}: {str(exc)[:160]})"}
    out, leads = {}, {}
    cell_ids = cells["cell_id"].to_numpy(dtype=np.int64)
    for lead in (1, 2, 3):
        frame, status = li.lead_frame(day, lead, cell_ids, sources)
        leads[str(lead)] = status
        if frame is None:
            return None, {"used": False, "reason": f"lead {lead}: {status['reason']}", "leads": leads}
        parts = ([frame] if uses_intensity(model) else []) + ([ground.reset_index(drop=True)] if ground is not None else [])
        out[lead] = pd.concat(parts, axis=1)
    return out, {"used": True, "reason": None, "leads": leads,
                 "rule": "lag 1: Late days before D as they are; the Early live window of D and the GFS 3-hour days after D "
                         "mapped onto IMERG Late by the quantile maps of `lead_intensity.maps_file`"}


def intensity_inputs(day: date, cells: pd.DataFrame, model: hm.HazardModel, deps: LiveDeps) -> tuple[pd.DataFrame | None, dict]:
    """The six `iint_` inputs of IMD day `day` for lead 0, built as training built them: from the complete Late day files of
    the model's lag (`card.intensity.lag_days`), fetched when missing. None, with the reason, while a day is missing."""
    lag = int(model.card.get("intensity", {}).get("lag_days", 0))
    root = Path(deps.intensity_root or ii.default_root())
    days = ii.window_days([day], lag)
    status = {"run": ii.RUN, "lag_days": lag, "days": [d.isoformat() for d in days]}
    problems: dict = {}
    if ii.missing_days(root, days, ii.RUN):
        try:
            problems = (deps.intensity_fetch or imerg_hh.fetch_complete_days)(ii.RUN, days, root)
        except Exception as exc:      # a failing source never stops the run
            problems = {d: f"{type(exc).__name__}: {str(exc)[:160]}" for d in days}
    missing = ii.missing_days(root, days, ii.RUN)
    if missing:
        why = "; ".join(f"{d.isoformat()}: {problems.get(d, 'no day file')}" for d in missing)
        return None, {**status, "used": False, "reason": f"half-hourly Late days missing ({why})"}
    frame = ii.cell_features(day, cells["cell_id"].to_numpy(dtype=np.int64), root, ii.RUN, lag)
    return frame, {**status, "used": True, "reason": None}


def static_inputs(cells: pd.DataFrame, model: hm.HazardModel, deps: LiveDeps) -> tuple[pd.DataFrame | None, dict | None]:
    """The per-cell W5 static inputs the lead-0 model reads (none: (None, None)), joined at the cell as training joined
    them. (None, status) when the table cannot be read."""
    names = [c for c in model.columns if c in static_w5.STATIC_COLUMNS]
    if not names:
        return None, None
    try:
        table = deps.static_table if deps.static_table is not None else static_w5.static_table()
        frame = static_w5.join_static(cells[["cell_id"]], table)[names]
    except (OSError, ValueError, KeyError) as exc:
        return None, {"used": False, "inputs": names, "reason": f"static table unavailable ({type(exc).__name__}: {str(exc)[:160]})"}
    return frame, {"used": True, "inputs": names, "reason": None, "cells_without_a_value": int(frame.isna().any(axis=1).sum())}


def imd_lon_offset(cfg: dict) -> int:
    """Columns the live IMD sampling is moved east (`imd_lon_offset_columns`, 0 when absent)."""
    return int(cfg.get("imd_lon_offset_columns", 0))


SECOND_OPINION_WINDOW = 3            # days of the source-disagreement ratio the confidence logic reads (dis_ratio_3)
SECOND_OPINION_PARAMETERS = ("dis_ratio_lo", "dis_ratio_hi", "agree_abs_mm", "agree_rel")


def second_opinion(day: date, grids: dict, horizon: datetime, latency_h: float, config: AlertConfig) -> tuple[date | None, dict]:
    """(the check day, its run.json record) of the second-opinion rain check (`alerts.confidence`).

    The check day is the newest IMD day with a real-time file that is no older than the newest day due by `horizon` (the
    run time, or the backtest cut-off) under the declared latency `latency_h` (`sources.imd_due_day`): D-1 at the 11:00
    IST run, D when its file is already there. None when IMD is later than its latency (no file for a due day or a newer
    one: `late`) or has no file at all (`missing`); every cell is then `imd_missing`. The record names the days the
    check used and the parameters the confidence logic judged them with, so the audit can re-derive it."""
    due = imd_due_day(day, horizon, latency_h)
    candidates = [d for d in grids if due <= d <= day]
    check = max(candidates) if candidates else None
    window = None if check is None else [check - timedelta(days=SECOND_OPINION_WINDOW - 1 - k)
                                         for k in range(SECOND_OPINION_WINDOW)]
    state = "on_time" if check is not None else ("late" if grids else "missing")
    return check, {
        "source": "imd_rt", "latency_h": float(latency_h), "due_day": due.isoformat(),
        "check_day": None if check is None else check.isoformat(), "lag_days": None if check is None else (day - check).days,
        "window": None if window is None else [window[0].isoformat(), window[-1].isoformat()],
        "days_present": [] if window is None else [d.isoformat() for d in window if d in grids], "state": state,
        "parameters": {name: getattr(config, name) for name in SECOND_OPINION_PARAMETERS},
        "rule": ("confidence compares IMD real-time with IMERG on the 1- and 3-day totals ending on the check day, the newest "
                 "IMD day due by the run time under the declared latency (or day D when already published); a day still "
                 "inside its latency is not a degradation, IMD later than that is `imd_missing`")}


def load_post_rules(cfg: dict, deps: LiveDeps) -> pr.PostRules:
    """The post-model rules of the run: handed in, else the file `cfg["post_rules"]` names, else none."""
    if deps.post_rules is not None:
        return deps.post_rules
    path = cfg.get("post_rules")
    if not path:
        return pr.NO_RULES
    try:
        return pr.load_rules(project_path(path))
    except (OSError, ValueError) as exc:
        raise LiveRunError(f"post-model rules {path} cannot be loaded: {exc}") from exc


def card_thresholds(model: hm.HazardModel, regions) -> lv.Thresholds | lv.RegionThresholds:
    """The risk thresholds the model's risk is compared with: its calibration decides. A model calibrated per region
    (v3) is compared with the card's `risk_by_region` thresholds of each of `regions`, the pooled ones for any other
    region; a pooled model with the pooled card thresholds."""
    pooled = lv.thresholds_from_card(model.card, alerts_settings()["v1_card_fallback"])
    if model.region_calibrator is None:
        return pooled
    return lv.RegionThresholds(lv.card_region_thresholds(model.card, regions), pooled)


def pooled_thresholds(thresholds: lv.Thresholds | lv.RegionThresholds) -> lv.Thresholds:
    return thresholds.pooled if isinstance(thresholds, lv.RegionThresholds) else thresholds


def load_cells(cfg: dict) -> pd.DataFrame:
    """The scored cells: terrain table cells of the scored regions with their `stat_*` model inputs."""
    terrain = pd.read_parquet(project_path(cfg["terrain_table"]), columns=["cell_id", "lat", "lon", *STAT_COLUMNS])
    regions = pd.read_parquet(project_path(cfg["region_table"]), columns=["cell_id", "region"])
    cells = terrain.merge(regions, on="cell_id", how="inner", validate="one_to_one")
    cells = cells[cells["region"].isin(cfg["scored_regions"])].sort_values("cell_id").reset_index(drop=True)
    cells = cells.rename(columns={c: f"stat_{c}" for c in STAT_COLUMNS})
    return cells.astype({f"stat_{c}": np.float32 for c in STAT_COLUMNS})


def load_candidate_cells(cfg: dict) -> tuple[pd.DataFrame, dict]:
    """The cells the model was trained and evaluated on, with their `stat_*` inputs, and the counts for the bulletin.

    The candidate cells of the frozen samples (`features.sampling.candidate_cells`): own-terrain cells of a region in
    scope whose mean slope is at or above the slope floor stored in the samples manifest. The other cells of the scored
    regions are not assessed and not written. Returns (cells, {assessed, in_scope, not_assessed, slope_floor_deg,
    definition}).
    """
    everything = load_cells(cfg)
    manifest = json.loads(project_path(cfg["samples_manifest"]).read_text(encoding="utf-8"))
    floor = float(manifest["report"]["slope_floor"]["floor"])
    terrain = everything[["cell_id", "stat_slope_mean"]].rename(columns={"stat_slope_mean": "slope_mean"})
    wanted = candidate_cells(terrain, everything[["cell_id", "region"]], floor)["cell_id"]
    cells = everything[everything["cell_id"].isin(wanted)].reset_index(drop=True)
    return cells, {"assessed": int(len(cells)), "in_scope": int(len(everything)),
                   "not_assessed": int(len(everything) - len(cells)), "slope_floor_deg": floor,
                   "definition": CELL_SET_DEFINITION}


def scorable_mask(frame: pd.DataFrame, columns) -> np.ndarray:
    """Rows whose every model rain input (`irain_*`, `iapi_*`, `inbr_*` among `columns`) is finite.

    A model scores a NaN input anyway, along default branches it never saw as a pattern, so a cell with any missing rain
    input gets no score. Exception: `irain_share1_3` is NaN by definition when the 3-day rain is under 1 mm. (Terrain
    inputs are static and may be NaN; `irain_days_since_10mm` is NaN exactly when the 90-day window has a gap, so it
    needs no exception.)
    """
    ok = np.ones(len(frame), dtype=bool)
    for name in (c for c in columns if c in RAIN_INPUTS):
        known = np.isfinite(frame[name].to_numpy(dtype=np.float64))
        if name == SHARE_COLUMN:
            acc3 = frame[CORE_COLUMN].to_numpy(dtype=np.float64)
            with np.errstate(invalid="ignore"):
                known |= acc3 < MIN_SHARE_ACC3_MM
        ok &= known
    return ok


def lead_scorable(frame: pd.DataFrame, columns, scorable_on_day_d: np.ndarray) -> np.ndarray:
    """Forecast-lead rows that can be scored: complete rain inputs, and the cell was scorable on day D (a forecast
    built on observed days that are missing is not a forecast)."""
    return scorable_mask(frame, columns) & np.asarray(scorable_on_day_d, dtype=bool)


def load_climatology(cfg: dict, store, flat_pixels: np.ndarray) -> ClimTable:
    """Train-range IMERG climatology of the cells' pixels, cached under `<live_dir>/cache/` (it never changes)."""
    train = imerg_build.build_config()["climatology"]
    pixels = np.unique(flat_pixels[flat_pixels >= 0])
    cache = live_root(cfg) / "cache" / "imerg_climatology.npz"
    if cache.is_file():
        with np.load(cache, allow_pickle=False) as data:
            if (str(data["first_day"]), str(data["last_day"])) == (train["first_day"], train["last_day"]) \
                    and np.isin(pixels, data["pix"]).all():
                return ClimTable(data["pix"], data["values"])
    log.info("building the IMERG climatology of %d pixels (%s..%s)", len(pixels), train["first_day"], train["last_day"])
    clim = F.imerg_climatology(store, pixels, date.fromisoformat(train["first_day"]), date.fromisoformat(train["last_day"]))
    cache.parent.mkdir(parents=True, exist_ok=True)
    part = cache.with_name(cache.name + ".part.npz")
    np.savez(part, pix=clim.pix, values=clim.values, first_day=train["first_day"], last_day=train["last_day"])
    os.replace(part, cache)
    return clim


def _widening_payload(cfg: dict, deps: LiveDeps) -> tuple[dict | None, str | None]:
    payload = deps.widening
    path = project_path(cfg["forecast_widening"])
    if payload is None:
        if not path.is_file():
            return None, f"{cfg['forecast_widening']} not found (the forecast-skill step has not been run)"
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            return None, f"{cfg['forecast_widening']} is unreadable ({type(exc).__name__})"
    return payload, None


def _factors(leads: dict) -> dict[int, tuple[float, float]]:
    factors = {int(k): (float(v["lo"]), float(v["hi"])) for k, v in leads.items()}
    if sorted(factors) != [1, 2, 3] or not all(np.isfinite(f).all() and min(f) > 0 for f in factors.values()):
        raise ValueError
    return factors


def load_widening(cfg: dict, deps: LiveDeps) -> tuple[dict | None, str | None]:
    """(factors by lead {1: (lo, hi), ...}, reason it is absent). The file is
    {"leads": {"1": {"lo": f, "hi": f}, "2": ..., "3": ...}}: risk_lo and risk_hi of lead k are multiplied by lo / hi. They
    are the factors of the forecast configuration the file names (section 12); `fallback.leads` holds those of the GFS fallback."""
    payload, why = _widening_payload(cfg, deps)
    if payload is None:
        return None, why
    try:
        return _factors(payload["leads"]), None
    except (KeyError, TypeError, ValueError, AttributeError):
        return None, f"{cfg['forecast_widening']} does not hold positive finite lo/hi factors for leads 1, 2 and 3"


def load_fallback_widening(cfg: dict, deps: LiveDeps) -> dict | None:
    """The factors of the GFS fallback (`fallback.leads` of the widening file); None when the file has none, in which case the
    configuration's own factors are used for a fallback lead too."""
    payload, _ = _widening_payload(cfg, deps)
    try:
        return _factors(payload["fallback"]["leads"])
    except (KeyError, TypeError, ValueError, AttributeError):
        return None


# --------------------------------------------------------------------------------------------- alert tables

def _split(text: str) -> list[str]:
    return text.split(";") if text else []


def _join(parts) -> str:
    return ";".join(dict.fromkeys(p for p in parts if p))


def finalize_alerts(alerts: pd.DataFrame, level: np.ndarray, unscorable: np.ndarray) -> pd.DataFrame:
    """The engine table (run without hysteresis) with the live levels and the cells without a score marked.

    `level` is the level after hysteresis; rows in `unscorable` lose their placeholder risk, get confidence
    Insufficient with cause `model_input_missing`, and keep their reasons consistent with that.
    """
    out = alerts.copy()
    raw = out["raw_level"].to_numpy()
    out["level"] = level.astype(np.int8)
    out["level_name"] = np.array(lv.LEVEL_NAMES, dtype=object)[level]
    for column in RISK_COLUMNS:
        out.loc[unscorable, column] = np.nan
    out.loc[unscorable, "uncertain_high"] = False
    out.loc[unscorable, "shap_json"] = "[]"
    out.loc[unscorable, "confidence"] = CONFIDENCE[2]
    changed = np.flatnonzero((level != raw) | unscorable)
    codes, causes = out["reason_codes"].tolist(), out["confidence_causes"].tolist()
    reasons = out["reasons_json"].tolist()
    for i in changed:
        held = level[i] > raw[i]
        codes[i] = _join([*_split(codes[i]), "hysteresis_hold" if held else "", CAUSE_MODEL_INPUT if unscorable[i] else ""])
        if unscorable[i]:
            causes[i] = _join([*_split(causes[i]), CAUSE_MODEL_INPUT])
        detail = json.loads(reasons[i])
        detail["level"], detail["codes"] = lv.level_name(level[i]), _split(codes[i])
        if unscorable[i]:
            detail["risk"] = dict.fromkeys(detail["risk"])
            detail["confidence"] = {"state": CONFIDENCE[2], "causes": _split(causes[i])}
        reasons[i] = json.dumps(detail, allow_nan=False)
    out["reason_codes"], out["confidence_causes"], out["reasons_json"] = codes, causes, reasons
    return out


def cap_to_degraded(alerts: pd.DataFrame, config: AlertConfig, cause: str) -> pd.DataFrame:
    """Lower every `High` cell of an engine table (run without hysteresis) to `Degraded` with confidence cause `cause`.

    The blind-escalation rule depends on confidence, so it is applied again to the cells that just stopped being High:
    heavy rain in any source (the engine's own test on the evidence columns) raises their level to at least Watch, with
    reason code `<cause>_heavy_rain`. Rows that were not High are left as they are.
    """
    out = alerts.copy()
    capped = (out["confidence"] == CONFIDENCE[0]).to_numpy()
    if not capped.any():
        return out
    with np.errstate(invalid="ignore"):
        day = np.fmax.reduce([out[c].to_numpy(dtype=np.float64) for c in ("imd_acc_1", "chirps_acc_1", "station_max_1")])
        three = np.fmax.reduce([out[c].to_numpy(dtype=np.float64) for c in ("imd_acc_3", "chirps_acc_3", "station_trw_3")])
        heavy = (day >= config.heavy_acc1_mm) | (three >= config.heavy_acc3_mm)
    newly_blind = capped & heavy & ~out["blind"].to_numpy()
    blind_code = f"{cause}_heavy_rain"
    raw = out["raw_level"].to_numpy()
    out["blind_escalated"] = out["blind_escalated"].to_numpy() | (newly_blind & (raw < lv.WATCH))
    out["blind"] = out["blind"].to_numpy() | newly_blind
    out["raw_level"] = np.where(newly_blind, np.maximum(raw, lv.WATCH), raw).astype(np.int8)
    out["level"] = out["raw_level"]
    out["level_name"] = np.array(lv.LEVEL_NAMES, dtype=object)[out["level"].to_numpy()]
    out.loc[capped, "confidence"] = CONFIDENCE[1]
    codes, causes, reasons = out["reason_codes"].tolist(), out["confidence_causes"].tolist(), out["reasons_json"].tolist()
    for i in np.flatnonzero(capped):
        causes[i] = _join([*_split(causes[i]), cause])
        if newly_blind[i]:
            codes[i] = _join([*_split(codes[i]), blind_code])
        detail = json.loads(reasons[i])
        detail["confidence"] = {"state": CONFIDENCE[1], "causes": _split(causes[i])}
        detail["codes"], detail["raw_level"], detail["level"] = _split(codes[i]), lv.level_name(out["raw_level"].iat[i]), \
            lv.level_name(out["level"].iat[i])
        reasons[i] = json.dumps(detail, allow_nan=False)
    out["reason_codes"], out["confidence_causes"], out["reasons_json"] = codes, causes, reasons
    return out


def previous_state(live_dir: Path, day: date, days: int) -> pd.DataFrame:
    """(cell_id, date, raw_level, risk) of the live alert tables of the consecutive days before `day`. A day counts only
    once it finished (its run.json exists): a run that stopped after writing alerts.parquet is no state to continue."""
    frames = []
    for k in range(1, days + 1):
        path = live_dir / (day - timedelta(days=k)).isoformat() / "alerts.parquet"
        if not path.is_file() or not (path.parent / "run.json").is_file():
            break
        frames.append(pd.read_parquet(path, columns=["cell_id", "date", "raw_level", "risk"]))
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(
        {"cell_id": pd.Series(dtype="int64"), "date": pd.Series(dtype="datetime64[ns]"),
         "raw_level": pd.Series(dtype="int8"), "risk": pd.Series(dtype="float64")})


def previous_thresholds(live_dir: Path, day: date, days: int) -> dict[pd.Timestamp, lv.Thresholds | lv.RegionThresholds]:
    """The thresholds of the model that scored lead 0 on each day `previous_state` reads (its run.json). They differ from
    today's when one of the days fell back to another model."""
    out = {}
    for k in range(1, days + 1):
        before = day - timedelta(days=k)
        folder = live_dir / before.isoformat()
        if not (folder / "alerts.parquet").is_file() or not (folder / "run.json").is_file():
            break
        record = json.loads((folder / "run.json").read_text(encoding="utf-8")).get("model") or {}
        if record.get("thresholds"):
            out[pd.Timestamp(before)] = lv.thresholds_from_record(record)
    return out


def live_hysteresis(today: pd.DataFrame, history: pd.DataFrame, thresholds: lv.Thresholds | lv.RegionThresholds,
                    config: AlertConfig) -> np.ndarray:
    """Levels of `today` after the hysteresis state machine run over the previous days' live state, then today.

    The history rows carry the raw level and risk the previous runs published, so a cell that was at Warning keeps
    stepping down by the same rules; a NaN risk (no score) never qualifies for a step down. Thresholds by region apply
    to a cell with the region it has today (a history cell that is not scored today gets the pooled ones)."""
    both = pd.concat([history, today[["cell_id", "date", "raw_level", "risk"]]], ignore_index=True)
    region = (both["cell_id"].map(dict(zip(today["cell_id"], today["region"]))).to_numpy(dtype=object)
              if isinstance(thresholds, lv.RegionThresholds) else None)
    levels = lv.apply_hysteresis(both["cell_id"].to_numpy(), both["date"], both["raw_level"].to_numpy(),
                                 both["risk"].to_numpy(), thresholds, config.exit_factor, config.exit_days, region)
    return levels[len(history):]


def count_levels(level) -> dict:
    counts = Counter(np.asarray(level).tolist())
    return {name: int(counts.get(i, 0)) for i, name in enumerate(lv.LEVEL_NAMES)}


def count_confidence(confidence) -> dict:
    counts = Counter(np.asarray(confidence).tolist())
    return {name: int(counts.get(name, 0)) for name in CONFIDENCE}


def count_causes(causes) -> dict:
    counts = Counter(c for text in causes for c in _split(text))
    return dict(sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])))


def _reason_texts(contribution: list[dict], limit: int = 3) -> list[str]:
    return [f"{c['feature']}" + ("" if c["value"] is None else f"={c['value']:.4g}") + f" ({c['contribution']:+.2f})"
            for c in contribution[:limit]]


def top_cells(table: pd.DataFrame, contributions: Callable[[pd.DataFrame], list[list[dict]]], n: int) -> list[dict]:
    """The `n` cells at Watch or above with the highest level, then risk (no score last), with their top reasons."""
    flagged = table[table["level"] >= 1]
    top = flagged.sort_values(["level", "risk"], ascending=[False, False], na_position="last", kind="stable").head(n)
    reasons = contributions(top) if len(top) else []
    rows = []
    for (_, row), why in zip(top.iterrows(), reasons):
        rows.append({"cell_id": int(row["cell_id"]), "lat": float(row["lat"]), "lon": float(row["lon"]),
                     "region": str(row["region"]), "level": int(row["level"]), "level_name": row["level_name"],
                     "risk": None if not np.isfinite(row["risk"]) else float(row["risk"]),
                     "risk_lo": None if not np.isfinite(row["risk_lo"]) else float(row["risk_lo"]),
                     "risk_hi": None if not np.isfinite(row["risk_hi"]) else float(row["risk_hi"]),
                     "confidence": row["confidence"], "confidence_causes": _split(row["confidence_causes"]),
                     "codes": _split(row["reason_codes"]) if "reason_codes" in row.index else [],
                     "reasons": why})
    return rows


def lead_table(day: date, lead: int, frame: pd.DataFrame, scores: pd.DataFrame | None, level: np.ndarray,
               confidence: np.ndarray, causes: list[str], uncertain: np.ndarray, widened: bool,
               certainty: tuple[np.ndarray, np.ndarray, np.ndarray] | None = None) -> pd.DataFrame:
    """One risk_D{lead} table. `scores` is indexed like `frame` (NaN risk where a cell has no score). `certainty` is
    `postrules.scenario_certainty` of a forecast lead; lead 0 has none (its `level_min` / `level_max` are its level)."""
    out = pd.DataFrame({"cell_id": frame["cell_id"].to_numpy(dtype=np.int64),
                        "date": pd.Timestamp(day + timedelta(days=lead)), "lead": np.int8(lead),
                        "lat": frame["lat"].to_numpy(), "lon": frame["lon"].to_numpy(),
                        "region": frame["region"].to_numpy()}, index=frame.index)
    for column in RISK_COLUMNS:
        out[column] = scores[column].to_numpy(dtype=np.float64)
    out["level"], out["level_name"] = level.astype(np.int8), np.array(lv.LEVEL_NAMES, dtype=object)[level]
    out["confidence"], out["confidence_causes"] = confidence, causes
    out["uncertain_high"], out["widened"] = uncertain, widened
    kind, low, high = certainty if certainty is not None else (np.full(len(out), None, dtype=object), level, level)
    out["certainty"], out["level_min"], out["level_max"] = kind, np.asarray(low, dtype=np.int8), np.asarray(high, dtype=np.int8)
    return out[LEAD_COLUMNS]


# ---------------------------------------------------------------------------------------------------- publishing

def publish_replay_day(root: Path, set_name: str, alerts: pd.DataFrame, extra: dict, sensors: pd.DataFrame | None = None,
                       sensor_gap: str | None = None) -> dict:
    """Add the alert table (and the gauge table, when there is one) of one day to the replay-store set `set_name`; a
    rewrite replaces the day (stage, then replace). A day without a gauge table keeps `sensor_gap`, why there is none, in
    the entry's `sensor_gaps` and drops a table an earlier run of the day wrote; `sensor_dates` lists the days that have one."""
    root = Path(root)
    day = iso(alerts["date"].iloc[0])
    stage = root / REPLAY_STAGE
    shutil.rmtree(stage, ignore_errors=True)
    write_set(stage, set_name, alerts, sensors)
    folder = root / set_name / ALERTS_DIR
    folder.mkdir(parents=True, exist_ok=True)
    os.replace(stage / set_name / ALERTS_DIR / f"{day}.parquet", folder / f"{day}.parquet")
    sensor_folder = root / set_name / SENSORS_DIR
    sensor_folder.mkdir(parents=True, exist_ok=True)
    if sensors is not None:
        os.replace(stage / set_name / SENSORS_DIR / f"{day}.parquet", sensor_folder / f"{day}.parquet")
    else:
        (sensor_folder / f"{day}.parquet").unlink(missing_ok=True)
    shutil.rmtree(stage, ignore_errors=True)
    files = sorted(folder.glob("*.parquet"))
    sensor_dates = [p.stem for p in sorted(sensor_folder.glob("*.parquet"))]
    manifest_path = root / MANIFEST_FILE
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.is_file() else {"sets": {}}
    previous = manifest["sets"].get(set_name, {})
    gaps = {d: why for d, why in previous.get("sensor_gaps", {}).items() if d not in sensor_dates}
    if sensor_gap is not None:
        gaps[day] = sensor_gap
    entry = {"dates": [p.stem for p in files], "n_rows": int(sum(pq.ParquetFile(p).metadata.num_rows for p in files)),
             "n_cells": max(int(alerts["cell_id"].nunique()), int(previous.get("n_cells", 0))),
             "has_sensors": bool(sensor_dates), "sensor_dates": sensor_dates, "sensor_gaps": dict(sorted(gaps.items())),
             **extra}
    manifest["sets"][set_name] = entry
    write_json_atomic(manifest_path, manifest)
    return entry


def write_parquet_atomic(frame: pd.DataFrame, path: Path, compression: str = "snappy") -> None:
    part = path.with_name(path.name + ".part")
    frame.to_parquet(part, index=False, compression=compression)
    os.replace(part, path)


# ----------------------------------------------------------------------------------------------------- the run

def with_uncertain_bound(scored: pd.DataFrame, model, rows: pd.DataFrame, config: AlertConfig, widen: float = 1.0
                         ) -> pd.DataFrame:
    """`scored` (the model's scores of `rows`) plus the column of the ensemble percentile that `uncertain_high` tests when
    that is not the model's own `risk_hi`; `widen` multiplies it (never below the point risk), as the forecast leads
    widen `risk_hi`."""
    percentile = config.uncertain_percentile
    if percentile is None or percentile == DEFAULT_UNCERTAIN_PERCENTILE:
        return scored
    bound = model.ensemble_percentile(rows, percentile) * widen
    return scored.assign(**{upper_column(percentile): np.maximum(bound, scored["risk"].to_numpy())})


def forecast_codes(table: pd.DataFrame, thresholds, extra_codes=None) -> list[str]:
    """`reason_codes` of a forecast lead (`;`-joined per cell, as lead 0's): the level tier of the risk alone, the
    uncertain-high code, then `extra_codes` (the post-model rule codes, one `;`-joined string per row)."""
    risk = table["risk"].to_numpy(dtype=np.float64)
    known = np.isfinite(risk)
    point = np.zeros(len(table), dtype=np.int8)
    if known.any():
        region = table["region"].to_numpy()[known] if isinstance(thresholds, lv.RegionThresholds) else None
        point[known] = lv.level_from_risk(risk[known], thresholds, region)
    extra = extra_codes if extra_codes is not None else [""] * len(table)
    return [";".join(c for c in (TIER_CODES[p], lv.UNCERTAIN_HIGH if u else "", x) if c)
            for p, u, x in zip(point, table["uncertain_high"], extra)]


def forecast_reasons(table: pd.DataFrame, contributions: list[list[dict]], codes: list[str], rain_source: str,
                     annotations: list[dict] | None = None) -> list[str]:
    """`reasons_json` of a forecast lead, built by the same function as lead 0's. A forecast has no rain evidence of the
    target day (no IMD grid, gauges or satellite for a future day) and no stations, so those fields are empty.
    `codes` are the lead's `forecast_codes`, `rain_source` the forecast it was built from; `annotations` ({median, agreement, ok, capped} per row) add the `ensemble`
    and `rain_rule` entries."""
    evidence = dict.fromkeys(EVIDENCE, np.nan)
    out = table.assign(raw_level=table["level"], reason_codes=codes, rain_source=rain_source, n_stations=0, n_trusted=0,
                       n_flagged_7d=0, n_ood_stations=0, flagged_types="", **evidence)
    details = reason_details(out, contributions)
    if annotations is not None:
        details = [pr.annotate(d, a["median"], a["agreement"], a["ok"], False, a["capped"]) for d, a in zip(details, annotations)]
    return [json.dumps(detail, allow_nan=False) for detail in details]


def gfs_rain_columns(cell_ids: np.ndarray, forecast_days: np.ndarray, lead: int) -> dict[str, np.ndarray]:
    """`gfs_rain_d1..gfs_rain_d<lead>`: the forecast IMD-day rain (mm) at each cell's IMERG pixel for D+1..D+lead (NaN for a
    cell outside the domain grid). The columns keep their original name; since section 12 they hold the rain of the source the
    lead is built from (`forecast.source` in run.json), bias-corrected when that configuration says so."""
    flat = F.cell_pixels(cell_ids)
    inside = flat >= 0
    columns = {}
    for k in range(1, lead + 1):
        values = np.full(len(flat), np.nan, dtype=np.float32)
        values[inside] = forecast_days[k - 1][flat[inside] // imerg_grid.COLS, flat[inside] % imerg_grid.COLS]
        columns[f"gfs_rain_d{k}"] = values
    return columns


def lead_scores(model, frame: pd.DataFrame, scorable: np.ndarray, thresholds, alert_config: AlertConfig, rules: pr.PostRules,
                factor: tuple[float, float] | None) -> tuple[pd.DataFrame, np.ndarray, np.ndarray]:
    """(scores, raw level, uncertain_high) of one forecast lead's rows: the model's scores with the interval widened by the
    lead's `factor` (lo, hi) (risk_hi capped at 1), and the level of the point risk with the `uncertain_high` test of the rules, before the rain
    cap. Rows that are not `scorable` have NaN scores and level Normal."""
    scores = pd.DataFrame(np.nan, index=frame.index, columns=[*RISK_COLUMNS, *pr.ENSEMBLE_COLUMNS])
    level = np.zeros(len(frame), dtype=np.int8)
    uncertain = np.zeros(len(frame), dtype=bool)
    if scorable.any():
        scored = model.score(frame[scorable])
        # a copy: the widening below assigns risk_hi in place, and with the default percentile with_uncertain_bound
        # returns `scored` itself, which would turn the unwidened bound into the widened one
        unwidened = with_uncertain_bound(scored.copy(), model, frame[scorable], alert_config)
        lo, hi = factor if factor else (1.0, 1.0)
        scored["risk_lo"] = np.minimum(scored["risk_lo"] * lo, scored["risk"])
        scored["risk_hi"] = np.maximum(np.minimum(scored["risk_hi"] * hi, 1.0), scored["risk"])    # a probability: at most 1
        scores.loc[scorable] = scored.reindex(columns=[*RISK_COLUMNS, *pr.ENSEMBLE_COLUMNS])
        widened = with_uncertain_bound(scored, model, frame[scorable], alert_config, hi)
        bound = pr.lead_bound(rules, scored["risk"], uncertain_bound(unwidened, alert_config),
                              uncertain_bound(widened, alert_config))
        level[scorable], uncertain[scorable] = lv.raw_level(
            scores["risk"].to_numpy()[scorable], bound, thresholds,
            frame["region"].to_numpy()[scorable] if isinstance(thresholds, lv.RegionThresholds) else None)
    return scores, level, uncertain


def scenario_level(model, cells: pd.DataFrame, day: date, lead: int, view, clim: ClimTable, rain: np.ndarray,
                   base_scorable: np.ndarray, thresholds, alert_config: AlertConfig, rules: pr.PostRules,
                   factor: tuple[float, float] | None, extra: list | None = None) -> np.ndarray:
    """The published level of every cell of lead `lead` when the IMD-day rain after day D is `rain` ((lead, rows, cols) mm):
    the same features, model, `uncertain_high` test and rain cap as the forecast row itself (`extra`: the lead's
    intensity and static inputs, which no rain scenario changes)."""
    features = forecast_features.lead_features(cells, day, lead, view, rain, clim)
    frame = pd.concat([cells, features, *(extra or [])], axis=1)
    scorable = lead_scorable(frame, model.columns, base_scorable)
    _, level, _ = lead_scores(model, frame, scorable, thresholds, alert_config, rules, factor)
    ok = pr.rain_ok(frame, rules) | ~scorable
    return pr.capped_levels(level, ok, np.zeros(len(frame), dtype=bool), rules)[0]


def forecast_products(gfs: GfsData | None, ecmwf_forecast) -> dict[str, forecast_choice.ProductDay]:
    """The forecast sources of the run as `forecast_choice.ProductDay`s."""
    products: dict[str, forecast_choice.ProductDay] = {}
    if gfs is not None and gfs.forecast is not None:
        products["gfs"] = forecast_choice.ProductDay(gfs.forecast.days, gfs.forecast.day_valid, gfs.forecast.cycle)
    if ecmwf_forecast is not None:
        if ecmwf_forecast.hres is not None:
            products["ecmwf_hres"] = forecast_choice.ProductDay(ecmwf_forecast.hres, ecmwf_forecast.hres_valid,
                                                                ecmwf_forecast.hres_cycle, ecmwf_forecast.ens_p90,
                                                                ecmwf_forecast.ens_mean)
        if ecmwf_forecast.ens_mean is not None:
            products["ecmwf_ens_mean"] = forecast_choice.ProductDay(ecmwf_forecast.ens_mean, ecmwf_forecast.ens_valid,
                                                                    ecmwf_forecast.ens_cycle, ecmwf_forecast.ens_p90,
                                                                    ecmwf_forecast.ens_mean,
                                                                    forecast_choice.ensemble_quantiles(ecmwf_forecast))
    return products


def load_choice_and_maps(cfg: dict, deps: LiveDeps) -> tuple[forecast_choice.ForecastChoice, forecast_map.ForecastMaps | None]:
    """The forecast configuration of the run (handed in, else the file `forecast_selection` names, else GFS everywhere) and
    the bias-correction curves it needs."""
    choice = deps.choice
    if choice is None:
        try:
            choice = forecast_choice.load_choice(project_path(cfg["forecast_selection"]) if cfg.get("forecast_selection") else None)
        except (OSError, ValueError, KeyError) as exc:
            raise LiveRunError(f"forecast selection {cfg.get('forecast_selection')} cannot be loaded: {exc}") from exc
    if not any(c.mapped for c in (*choice.leads.values(), choice.fallback)):
        return choice, None
    if deps.maps is not None:
        return choice, deps.maps
    try:
        return choice, forecast_map.ForecastMaps.load(project_path(choice.maps_file), forecast_map.pixel_regions_of(cfg))
    except (OSError, ValueError, KeyError) as exc:
        raise LiveRunError(f"forecast mapping {choice.maps_file} cannot be loaded: {exc}") from exc


def count_certainty(certainty) -> dict:
    counts = Counter(c for c in np.asarray(certainty, dtype=object).tolist() if c)
    return {kind: int(counts.get(kind, 0)) for kind in (pr.CERTAINTY_FIRM, pr.CERTAINTY_DEPENDS)}


def _absent_lead(lead: int, target: date, statuses: dict[str, SourceStatus]) -> dict:
    reasons = [f"{label} forecast day D+{lead} not available: {statuses[name].error or 'no valid forecast'}"
               for name, label in (("gfs", "GFS"), ("ecmwf", "ECMWF")) if name in statuses]
    return {"lead": lead, "date": target.isoformat(), "published": False,
            "reason": "; ".join(reasons) or f"no forecast source for D+{lead}"}


def _write_scenarios(path: Path, frames: dict[str, pd.DataFrame], target: date, columns: list[str]) -> dict:
    """Store the model inputs under every ensemble scenario; returns the `expected_risk` record of the lead."""
    parts = [frame[["cell_id"]].assign(date=pd.Timestamp(target), scenario=name, weight=EXPECTED_WEIGHTS[name])
             .join(frame[["region", *columns]]) for name, frame in frames.items()]
    write_parquet_atomic(pd.concat(parts, ignore_index=True), path)
    return {"scenarios": list(frames), "weights": [EXPECTED_WEIGHTS[n] for n in frames], "file": path.name,
            "rule": "risk, interval and ensemble columns are the weighted mean over the ensemble's stored "
                    "10th / 50th / 90th percentile rain (Swanson's rule); the explanation and the dry / wet "
                    "certainty use the model at the ensemble mean"}


def _explain_lead(table: pd.DataFrame, frame: pd.DataFrame, scores: pd.DataFrame, scorable: np.ndarray, model, thresholds,
                  rules: pr.PostRules, rule_codes: list[str], rain_source: str) -> None:
    """Add `shap_json`, `reason_codes` and `reasons_json` to the table of a forecast lead."""
    contributions: list[list[dict]] = [[] for _ in range(len(frame))]
    if scorable.any():
        for position, one in zip(np.flatnonzero(scorable), model.contributions(frame[scorable])):
            contributions[position] = one
    ok = pr.rain_ok(frame, rules) | ~scorable
    annotations = [{"median": m, "agreement": a, "ok": o, "capped": bool(c)} for m, a, o, c in
                   zip(scores["member_median_risk"].to_numpy(), scores["ensemble_agreement"].to_numpy(), ok, rule_codes)]
    table["shap_json"] = [json.dumps(c, allow_nan=False) for c in contributions]
    table["reason_codes"] = forecast_codes(table, thresholds, rule_codes)
    table["reasons_json"] = forecast_reasons(table, contributions, table["reason_codes"].tolist(), rain_source, annotations)


def _forecast_leads(day: date, cfg: dict, deps: LiveDeps, model, thresholds, alert_config: AlertConfig,
                    cells: pd.DataFrame, view, clim: ClimTable, products: dict, choice: forecast_choice.ForecastChoice, maps,
                    statuses: dict[str, SourceStatus], base: pd.DataFrame, base_scorable: np.ndarray, run_dir: Path,
                    rules: pr.PostRules, extras: dict | None = None, expected: bool = False) -> tuple[dict, dict]:
    """Write risk_D1..3 and return ({lead: summary}, widening info). `extras` ({lead: frame in cells order}) are the
    intensity and static inputs of a lead model that reads them; with `expected` a lead whose rain is the ECMWF ensemble is
    scored as the expectation over the ensemble's percentile scenarios (`ExpectedModel`, `scenarios_D<k>.parquet`)."""
    factors, why_absent = load_widening(cfg, deps)
    fallback_factors = load_fallback_widening(cfg, deps)
    widening = {"applied": factors is not None, "path": cfg["forecast_widening"], "reason": why_absent}
    summaries: dict[int, dict] = {}
    base_confidence = dict(zip(base["cell_id"].to_numpy(), base["confidence"]))
    for lead in (1, 2, 3):
        target = day + timedelta(days=lead)
        path, features_path, scenarios_path = (run_dir / f"{name}_D{lead}.parquet" for name in ("risk", "features", "scenarios"))
        for old in (path, features_path, scenarios_path):
            old.unlink(missing_ok=True)
        field = forecast_choice.resolve_lead(products, choice, maps, lead)
        if field is None:
            summaries[lead] = _absent_lead(lead, target, statuses)
            continue
        lead_factors = fallback_factors if (field.fallback and fallback_factors) else factors
        factor = lead_factors[lead] if lead_factors else None
        extra = [] if extras is None else [extras[lead]]
        features = forecast_features.lead_features(cells, day, lead, view, field.days, clim)
        frame = pd.concat([cells, features, *extra], axis=1)
        scorable = lead_scorable(frame, model.columns, base_scorable)
        scorer, scene_frames, expected_info = model, None, None
        if expected and field.scenarios is not None:
            scene_frames = {name: pd.concat([cells, forecast_features.lead_features(cells, day, lead, view, rain, clim), *extra],
                                            axis=1) for name, rain in field.scenarios.items()}
            for scene in scene_frames.values():
                scorable &= lead_scorable(scene, model.columns, base_scorable)
            scorer = ExpectedModel(model, {name: (EXPECTED_WEIGHTS[name], f) for name, f in scene_frames.items()})
        scores, level, uncertain = lead_scores(scorer, frame, scorable, thresholds, alert_config, rules, factor)
        state = [base_confidence.get(int(cell), CONFIDENCE[2]) for cell in frame["cell_id"].to_numpy()]
        confidence, causes = pr.lead_confidence(state, scorable, lead_factors is not None)
        level, confidence, causes, rule_codes = pr.apply_lead_rules(frame, scores, level, confidence, causes, rules,
                                                                    thresholds, scorable)
        scenes = forecast_choice.scenario_fields(field, factor[1] if factor else 1.0)
        others = {name: scenario_level(model, cells, day, lead, view, clim, scenes[name], base_scorable, thresholds,
                                       alert_config, rules, factor, extra) for name in ("dry", "wet")}
        certainty = pr.scenario_certainty(level, others["dry"], others["wet"], scorable)
        table = lead_table(day, lead, frame, scores, level, confidence, causes, uncertain, lead_factors is not None, certainty)
        _explain_lead(table, frame, scores, scorable, model, thresholds, rules, rule_codes, field.config.source)
        detail = (frame[["cell_id"]].assign(date=pd.Timestamp(target)).join(frame[["lat", "lon", "region", *model.columns]])
                  .assign(**gfs_rain_columns(frame["cell_id"].to_numpy(), field.days, lead)))
        write_parquet_atomic(table, path, compression="zstd")
        write_parquet_atomic(detail, features_path)
        if scene_frames is not None:
            expected_info = _write_scenarios(scenarios_path, scene_frames, target, model.columns)

        def contributions(top: pd.DataFrame, frame=frame) -> list[list[dict]]:
            return [_reason_texts(c) for c in model.contributions(frame.loc[top.index])]
        summaries[lead] = {
            "lead": lead, "date": target.isoformat(), "published": True, "reason": None, "file": path.name,
            "n_cells": int(len(table)), "n_scored": int(scorable.sum()), "levels": count_levels(table["level"]),
            "confidence": count_confidence(table["confidence"]), "confidence_causes": count_causes(table["confidence_causes"]),
            "forecast": {"source": field.config.source, "mapped": field.config.mapped, "label": field.label,
                         "fallback": field.fallback, "cycle": None if field.cycle is None else field.cycle.isoformat(),
                         "wet_bound": "ensemble_spread" if field.spread is not None else "high_factor"},
            "certainty": count_certainty(table["certainty"]), "expected_risk": expected_info,
            "top_cells": top_cells(table, contributions, int(cfg["top_cells"]))}
    return summaries, widening


def model_files(cfg: dict, handed: bool, key: str = "model_config") -> dict:
    """Where the model `cfg[key]` names lives and its card checksum (None for a model handed in directly)."""
    if handed:
        return {"dir": None, "card_sha256": None}
    model_dir = hm.configured_model_dir(hm.hazard_config(project_path(cfg[key])))
    return {"dir": hm.display_path(model_dir), "card_sha256": sha256_file(model_dir / hm.CARD_FILE)}


def model_record(cfg: dict, handed: bool, key: str, model: hm.HazardModel, thresholds) -> dict:
    """run.json's record of one scoring model: its files, inputs, calibration (`measured_max`: the highest chance it
    measured, per region) and the thresholds its risk is compared with."""
    regions = model.region_calibrator.by_region if model.region_calibrator else {}
    return {**model_files(cfg, handed, key), "n_columns": len(model.columns),
            "calibration": "per_region" if model.region_calibrator else "pooled",
            "measured_max": {name: c.measured_max() for name, c in {"pooled": model.calibrator, **regions}.items()},
            "thresholds": pooled_thresholds(thresholds).to_dict(),
            "thresholds_by_region": thresholds.to_dict() if isinstance(thresholds, lv.RegionThresholds) else None}


def run_day(day: date, cfg: dict, force: bool = False, backtest: bool = False, deps: LiveDeps | None = None) -> dict:
    """Run, publish and return the summary (also written as run.json). See the module doc. A run of a published day that
    fails, or without `force` comes out less complete, leaves the published day as it was (`live.republish`)."""
    with lock.writing(live_root(cfg)):
        restore_stopped(cfg)
        return _guarded_run(day, cfg, force, backtest, deps or LiveDeps())


def restore_stopped(cfg: dict) -> list[str]:
    days = republish.restore_all(live_root(cfg), project_path(cfg["report_dir"]) / "audit")
    for day in days:
        log.warning("%s: a rerun was stopped half-way; the published files are restored", day)
    return days


def _guarded_run(day: date, cfg: dict, force: bool, backtest: bool, deps: LiveDeps) -> dict:
    run_dir = live_root(cfg) / day.isoformat()
    audit_file = project_path(cfg["report_dir"]) / "audit" / f"{day.isoformat()}.json"
    published = None
    if (run_dir / "run.json").is_file():
        published = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
        if not force and not republish.retry_reasons(published):
            return {**published, "skipped": True}
        republish.set_aside(run_dir, audit_file)            # without a copy to fall back on the day is not touched again
    try:
        summary = _run_day(day, cfg, force, backtest, deps, None if force else published)
    except republish.LessComplete as worse:
        republish.put_back(run_dir, audit_file)
        log.warning("%s; the published one stays", worse)
        return {**republish.note_discarded(run_dir, worse.summary, worse.summary["finished_utc"]), "discarded": True}
    except BaseException:
        republish.put_back(run_dir, audit_file)
        raise
    republish.discard(run_dir)
    return summary


@dataclass(frozen=True)
class Scorer:
    """A model in one role of the run: its thresholds, the configuration key that names it, and whether it was handed in."""
    model: object
    thresholds: lv.Thresholds | lv.RegionThresholds
    key: str
    handed: bool


def _run_cells(cfg: dict, deps: LiveDeps) -> tuple[pd.DataFrame, dict]:
    if deps.cells is None:
        return load_candidate_cells(cfg)
    cells = deps.cells.reset_index(drop=True)
    return cells, deps.cell_set or {"assessed": int(len(cells)), "in_scope": None, "not_assessed": None,
                                    "slope_floor_deg": None, "definition": "cells handed to the run"}


def _scorers(cfg: dict, deps: LiveDeps, model, forecast, incumbent, regions) -> tuple[Scorer, Scorer, Scorer]:
    """The models of lead 0, of the forecast leads, and the one that replaces them when an input of theirs is missing."""
    lead0 = Scorer(model, deps.thresholds or card_thresholds(model, regions), lead0_key(cfg), deps.model is not None)
    forecast_thresholds = (lead0.thresholds if forecast is model else
                           deps.forecast_thresholds or card_thresholds(forecast, regions))
    leads = Scorer(forecast, forecast_thresholds, lead_model_key(cfg), deps.forecast_model is not None or lead0.handed)
    fallback_thresholds = (forecast_thresholds if incumbent is forecast else
                           deps.incumbent_thresholds or card_thresholds(incumbent, regions))
    return lead0, leads, Scorer(incumbent, fallback_thresholds, "model_config", deps.incumbent_model is not None or leads.handed)


def _join_lead0_inputs(day: date, cells: pd.DataFrame, irain: pd.DataFrame, deps: LiveDeps, lead0: Scorer, leads: Scorer,
                       incumbent: Scorer) -> tuple[Scorer, pd.DataFrame, dict, dict | None, str | None]:
    """(the scorer of lead 0, its inputs, the `intensity` and `static` records of run.json, why its own model could not be used).

    Without an input that lead 0's own model needs, the leads' model scores it, unless that one reads the same intensity days
    or misses its own static inputs too; then the incumbent does."""
    intensity = {"used": False, "reason": "the lead-0 model reads no rain-intensity input"}
    extras, needed = [], []
    if uses_intensity(lead0.model):
        extra, intensity = intensity_inputs(day, cells, lead0.model, deps)
        extras.append(extra)
        needed.append(intensity)
    ground, static = static_inputs(cells, lead0.model, deps)
    if static is not None:
        extras.append(ground)
        needed.append(static)
    if all(extra is not None for extra in extras):
        return lead0, pd.concat([irain, *extras], axis=1), intensity, static, None

    why = next(s["reason"] for s in needed if s.get("reason") and not s["used"])
    scorer, label = incumbent, "the incumbent model"
    if not uses_intensity(leads.model):
        lead_ground, lead_static = static_inputs(cells, leads.model, deps)
        if lead_static is None or lead_static["used"]:
            scorer, label = leads, "the forecast-lead model"
            if lead_ground is not None:                # a static-only leads' model (v4-static) joins its static inputs
                irain = pd.concat([irain, lead_ground], axis=1)
    log.warning("lead 0 scored with %s: %s", label, why)
    intensity = {**intensity, "used": False, "fallback": f"lead 0 scored with {label}", "fallback_reason": why}
    return scorer, irain, intensity, static, why


def _join_lead_inputs(day: date, cfg: dict, deps: LiveDeps, cells: pd.DataFrame, gfs, leads: Scorer, incumbent: Scorer,
                      lead0_why: str | None) -> tuple[Scorer, dict | None, dict]:
    """(the scorer of the forecast leads, {lead: extra inputs}, the `lead_intensity` record): the incumbent without them."""
    if not reads_lead0_inputs(leads.model):
        return leads, None, {"used": False, "reason": "the forecast-lead model reads no rain-intensity input"}
    if lead0_why is not None and uses_intensity(leads.model):   # a static-only lead model reads no Late window
        extras, status = None, {"used": False, "reason": f"lead 0's intensity or static inputs are missing ({lead0_why})"}
    else:
        extras, status = lead_inputs(day, cfg, deps, cells, leads.model, gfs)
    if extras is not None:
        return leads, extras, status
    log.warning("forecast leads scored with the incumbent model: %s", status["reason"])
    return incumbent, None, {**status, "fallback": "forecast leads scored with the incumbent model (`model_config`)"}


def _check_gauges(cfg: dict, deps: LiveDeps, gauges: GhcnData | None, view, imd_grids: dict, features: pd.DataFrame,
                  ) -> tuple[dict, pd.DataFrame | None, pd.DataFrame | None]:
    """The integrity engine on the recent gauges: (the `integrity` record, station outputs, `integ_` columns of the cells)."""
    record = {"ran": False, "reason": None, "n_stations_observed": None, "note": None}
    if not cfg["integrity"]["enabled"]:
        return {**record, "reason": "disabled in configs/live_run.yaml"}, None, None
    if gauges is None:
        return {**record, "reason": "GHCN-Daily gauges unavailable"}, None, None
    runner = deps.integrity or adapter.LiveIntegrity(project_path(cfg["integrity"]["engine_dir"]), live_root(cfg) / "cache")
    try:
        outputs = adapter.station_outputs_with_causal_flags(runner(gauges, view, imd_grids))
        columns = adapter.integ_columns(outputs, gauges, features, features["irain_acc_1"])
        observed = int(gauges.values.iloc[-1:].notna().any().sum())
    except Exception as exc:
        reason = f"{type(exc).__name__}: {str(exc)[:200]}"
        log.warning("integrity engine did not run: %s", reason)
        return {**record, "reason": reason}, None, None
    return {**record, "ran": True, "n_stations_observed": observed, "note": INTEGRITY_NOTE}, outputs, columns


def _score_lead0(lead0: Scorer, alert_input: pd.DataFrame, unscorable: np.ndarray, alert_config: AlertConfig,
                 ) -> tuple[pd.DataFrame, list[list[dict]]]:
    """(scores, contributions) of every cell: zeros and no contribution where an input is missing."""
    scores = pd.DataFrame({"risk": 0.0, "risk_lo": 0.0, "risk_hi": 0.0, "risk_per_100k": 0.0}, index=alert_input.index)
    contributions: list[list[dict]] = [[] for _ in range(len(alert_input))]
    if unscorable.all():
        return scores, contributions
    rows = alert_input[~unscorable]
    scored = with_uncertain_bound(lead0.model.score(rows), lead0.model, rows, alert_config)
    for column in scored.columns.difference(scores.columns):
        scores[column] = 0.0
    scores.loc[~unscorable, scored.columns] = scored
    for position, contribution in zip(np.flatnonzero(~unscorable), lead0.model.contributions(rows)):
        contributions[position] = contribution
    return scores, contributions


def _lead0_alerts(day: date, cfg: dict, lead0: Scorer, alert_input: pd.DataFrame, unscorable: np.ndarray,
                  station_outputs: pd.DataFrame | None, gauges: GhcnData | None, alert_config: AlertConfig, year_round,
                  rules: pr.PostRules, persisted_tail: bool) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(the published alert table of day D, the earlier states its hysteresis used)."""
    scores, contributions = _score_lead0(lead0, alert_input, unscorable, alert_config)
    table = run_alerts(alert_input, scores, station_outputs, stations=None if station_outputs is None else gauges.meta,
                       thresholds=lead0.thresholds, config=yr.lead0_config(alert_config, year_round),
                       contributions=contributions, hysteresis=False)
    if persisted_tail:
        table = cap_to_degraded(table, alert_config, CAUSE_NOWCAST_TAIL)
    table = pr.apply_post_rules(alert_input, scores, table, rules, lead0.thresholds, ~unscorable)
    live_dir, history_days = live_root(cfg), int(cfg["hysteresis_history_days"])
    history = previous_state(live_dir, day, history_days)
    level = pr.live_hysteresis(table.assign(risk=np.where(unscorable, np.nan, table["risk"])), history,
                               pr.previous_rain_ok(live_dir, day, history_days, rules), lead0.thresholds, alert_config, rules,
                               previous_thresholds(live_dir, day, history_days))
    return pr.mark_blind_holds(finalize_alerts(table, level, unscorable), unscorable), history


def _write_lead0(day: date, cfg: dict, run_dir: Path, alert_input: pd.DataFrame, alerts: pd.DataFrame, n_scored: int) -> dict:
    """Write the files of lead 0 and return its entry of run.json."""
    run_dir.mkdir(parents=True, exist_ok=True)
    write_parquet_atomic(alert_input, run_dir / "features_D0.parquet")
    write_parquet_atomic(alerts, run_dir / "alerts.parquet")
    write_parquet_atomic(lead_table(day, 0, alert_input, alerts, alerts["level"].to_numpy(),
                                    alerts["confidence"].to_numpy(dtype=object), alerts["confidence_causes"].tolist(),
                                    alerts["uncertain_high"].to_numpy(), False), run_dir / "risk_D0.parquet")

    def reasons(top: pd.DataFrame) -> list[list[str]]:
        return [_reason_texts(json.loads(text)) for text in top["shap_json"]]
    return {"lead": 0, "date": day.isoformat(), "published": True, "reason": None, "file": "alerts.parquet",
            "n_cells": int(len(alerts)), "n_scored": n_scored, "levels": count_levels(alerts["level"]),
            "confidence": count_confidence(alerts["confidence"]), "confidence_causes": count_causes(alerts["confidence_causes"]),
            "n_blind": int(alerts["blind"].sum()), "n_blind_escalated": int(alerts["blind_escalated"].sum()),
            "post_rules": post_rule_counts(alerts["reason_codes"], alerts["confidence_causes"]),
            "top_cells": top_cells(alerts, reasons, int(cfg["top_cells"]))}


def _model_records(cfg: dict, lead0: Scorer, leads: Scorer) -> dict:
    """run.json's `model`, and `forecast_model` when the forecast leads use another one."""
    records = {"model": model_record(cfg, lead0.handed, lead0.key, lead0.model, lead0.thresholds)}
    if leads.model is not lead0.model:
        records["forecast_model"] = model_record(cfg, leads.handed, leads.key, leads.model, leads.thresholds)
    return records


def _source_records(day: date, cfg: dict, statuses: dict[str, SourceStatus]) -> dict:
    states = {name: source_state(status, day, cfg) for name, status in statuses.items()}
    return {"sources": {name: {**status.to_dict(), "state": states[name]} for name, status in statuses.items()},
            "failed_sources": [n for n in SOURCE_NAMES if states[n] == "failed"],
            "late_sources": [n for n in SOURCE_NAMES if states[n] == "late"]}


def _run_files(run_dir: Path) -> list[str]:
    return sorted(p.name for p in run_dir.iterdir() if p.is_file() and p.name != "run.json") + ["run.json"]


def _publish_replay(day: date, cfg: dict, alerts: pd.DataFrame, thresholds, station_outputs: pd.DataFrame | None,
                    gauges: GhcnData | None, alert_config: AlertConfig, no_gauges: str | None) -> dict:
    """Add the day to the replay set of the dashboard, with its gauge table when the integrity engine ran."""
    about = {"source": "live runner", "thresholds": pooled_thresholds(thresholds).to_dict()}
    if isinstance(thresholds, lv.RegionThresholds):
        about["thresholds_by_region"] = thresholds.to_dict()
    sensors = None if station_outputs is None else adapter.day_sensor_table(station_outputs, gauges, alert_config, day)
    entry = publish_replay_day(project_path(cfg["replay_dir"]), cfg["replay_set"], alerts, about, sensors,
                               None if sensors is not None else f"No gauge table for {day.isoformat()}: {no_gauges}.")
    return {"set": cfg["replay_set"], "dates": len(entry["dates"])}


def _write_bulletin(day: date, cfg: dict, summary: dict) -> None:
    path = project_path(cfg["report_dir"]) / f"{day.isoformat()}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    top_ids = [c["cell_id"] for info in summary["leads"].values() if info["published"] for c in info["top_cells"]]
    places = bulletin.place_labels(project_path(cfg["places_table"]) if cfg.get("places_table") else None, top_ids)
    summary["bulletin"] = path.name
    part = path.with_name(path.name + ".part")
    part.write_text(bulletin.render(summary, places), encoding="utf-8")
    os.replace(part, path)


@dataclass(frozen=True)
class RainInputs:
    """What the sources delivered for a day (None or empty where one failed) and the satellite series assembled from it."""
    statuses: dict[str, SourceStatus]
    ctx: object
    gfs: GfsData | None
    ecmwf: object
    imd_grids: dict
    gauges: GhcnData | None
    view: LiveRainView
    basis: dict                     # the product behind each of the last two IMD days
    late_store: object


def _fetch_inputs(day: date, cfg: dict, deps: LiveDeps, now: datetime, backtest: bool, run_dir: Path) -> RainInputs:
    """Ask every source, assemble the satellite series and write `freshness.json`."""
    sources = deps.sources if deps.sources is not None else default_sources(cfg)
    statuses = fetch_all(day, cfg, sources=sources, now=now, backtest=backtest, raw_dir=run_dir / "raw")
    ctx = make_context(day, cfg, now, backtest, run_dir / "raw")

    def payload(name: str, empty):
        if name not in statuses or not statuses[name].usable or not hasattr(sources.get(name), "load"):
            return empty
        try:
            return sources[name].load(ctx)
        except Exception as exc:                 # stored a moment ago and unreadable now: a missing source, not a stopped run
            log.exception("%s could not be read back", name)
            statuses[name] = failed(name, f"could not be read back: {describe_error(exc)}")
            return empty
    gfs = payload("gfs", None)
    late, early = (sources[name] if isinstance(sources.get(name), ImergSource) and statuses[name].usable else None
                   for name in ("imerg_late", "imerg_early"))
    view = LiveRainView(day, late, early, ctx, gfs.first_hours if gfs else None, gfs.first_hours_product if gfs else PERSIST)
    basis = view.imd_day_inputs()
    rain = RainInputs(statuses, ctx, gfs, payload("ecmwf", None), payload("imd_rt", {}), payload("ghcn", None), view, basis,
                      sources["imerg_late"].store if isinstance(sources.get("imerg_late"), ImergSource) else None)
    write_json_atomic(run_dir / "freshness.json", freshness_record(day, cfg, statuses, now, backtest, basis))
    return rain


def _run_day(day: date, cfg: dict, force: bool, backtest: bool, deps: LiveDeps, published: dict | None) -> dict:
    """`run_day` for a day that has to be computed; `published` is the summary it must not fall short of."""
    started = time.monotonic()
    now = (deps.now() if deps.now else datetime.now(UTC)).astimezone(UTC)
    live_dir = live_root(cfg)
    run_dir = live_dir / day.isoformat()
    model = deps.model or load_live_model({**cfg, "model_config": cfg[lead0_key(cfg)]})
    forecast_model = load_forecast_model(cfg, deps, model)
    incumbent_model = load_incumbent(cfg, deps, forecast_model)
    alert_config = deps.alert_config or load_alert_config(project_path(cfg["alert_config"]))
    rules = load_post_rules(cfg, deps)
    cells, cell_set = _run_cells(cfg, deps)
    lead0, leads, incumbent = _scorers(cfg, deps, model, forecast_model, incumbent_model, cells["region"])
    cells = cells.assign(date=pd.Timestamp(day))

    rain = _fetch_inputs(day, cfg, deps, now, backtest, run_dir)
    view, gauges, imd_grids = rain.view, rain.gauges, rain.imd_grids

    # ---- inputs of the models
    clim = (deps.clim if deps.clim is not None else
            load_climatology(cfg, rain.late_store, F.cell_pixels(cells["cell_id"].to_numpy(dtype=np.int64))))
    irain = F.build_imerg_features(cells[["cell_id", "date"]], view, clim)
    lead0, irain, intensity, static, lead0_why = _join_lead0_inputs(day, cells, irain, deps, lead0, leads, incumbent)
    leads, lead_extras, lead_status = _join_lead_inputs(day, cfg, deps, cells, rain.gfs, leads, incumbent, lead0_why)
    if leads.model is lead0.model:
        leads = replace(leads, thresholds=lead0.thresholds)
    features = pd.concat([cells, irain], axis=1)

    # ---- the alerts of day D
    integrity, station_outputs, integ = _check_gauges(cfg, deps, gauges, view, imd_grids, features)
    check_day, opinion = second_opinion(day, imd_grids, rain.ctx.horizon, float(cfg["imd_rt"]["latency_h"]), alert_config)
    alert_input = adapter.alert_frame(features, adapter.imd_cell_series(imd_grids, cells["cell_id"], day,
                                                                          lon_offset_columns=imd_lon_offset(cfg)),
                                      adapter.imerg_cell_series(view, cells["cell_id"], day), integ,
                                      adapter.check_columns(imd_grids, view, cells["cell_id"], day, check_day,
                                                            imd_lon_offset(cfg)))
    unscorable = ~scorable_mask(alert_input, lead0.model.columns)
    year_round = yr.day_record(yr.load(cfg), day)      # the adopted per-season treatment of lead 0 (live.year_round)
    persisted_tail = rain.basis["D"]["utc_day_0.125"] == PERSIST
    alerts, history = _lead0_alerts(day, cfg, lead0, alert_input, unscorable, station_outputs, gauges, alert_config, year_round,
                                    rules, persisted_tail)
    published_leads = {0: _write_lead0(day, cfg, run_dir, alert_input, alerts, int((~unscorable).sum()))}
    phase = precip_phase.step(day, cfg, deps.phase_stores, view, cells, irain, alerts, run_dir)
    measured = station_check.step(day, cfg, view, alerts, run_dir, now, deps.station_fetch)

    # ---- forecast leads
    expected = bool(deps.expected_risk if deps.expected_risk is not None
                    else (cfg.get("lead_intensity") or {}).get("expected_risk", False))
    choice, maps = load_choice_and_maps(cfg, deps)
    forecast_leads, widening = _forecast_leads(day, cfg, deps, leads.model, leads.thresholds, alert_config, cells, view, clim,
                                               forecast_products(rain.gfs, rain.ecmwf), choice, maps, rain.statuses, alerts,
                                               ~unscorable, run_dir, rules, lead_extras, expected and lead_extras is not None)
    published_leads.update(forecast_leads)
    validity = season.season_record(day, cfg)
    for key, info in published_leads.items():
        info["outside_validated_season"] = validity["leads"][str(key)]

    # ---- summary, audit, publication
    seconds = time.monotonic() - started
    summary = {
        "schema": SCHEMA, "date": day.isoformat(), "backtest": backtest, "forced": force, "status": "complete",
        "started_utc": now.isoformat(timespec="seconds"),
        "finished_utc": (now + timedelta(seconds=seconds)).isoformat(timespec="seconds"),
        "seconds": round(seconds, 1), "run_time_local": now.astimezone(local_tz(cfg)).isoformat(timespec="minutes"),
        "retry_recommended": False, "retry_reason": None,
        **_model_records(cfg, lead0, leads),
        "intensity": intensity, "lead_intensity": lead_status,
        **({"static": static} if static is not None else {}),
        **_source_records(day, cfg, rain.statuses),
        "cell_set": cell_set, "imd_day_inputs": rain.basis, "imerg_gaps": [d.isoformat() for d in view.coverage_gaps()],
        "second_opinion": opinion, "season_of_validity": validity, "precip_phase": phase,
        "station_check": measured,
        "nowcast_tail": {"product": rain.basis["D"]["utc_day_0.125"], "persisted": persisted_tail},
        "integrity": integrity, "forecast_widening": widening,
        "forecast_rain": {"choice": choice.to_dict(), "leads": {str(k): v["forecast"] for k, v in forecast_leads.items()
                                                                if v["published"]}},
        "post_rules": {"source": rules.source, "parameters": rules.to_dict()},
        "hysteresis": {"previous_days_used": int(history["date"].nunique()),
                       "first_previous": None if history.empty else history["date"].min().date().isoformat()},
        "leads": {str(k): v for k, v in sorted(published_leads.items())}, "files": _run_files(run_dir),
        "notes": ["Alert-engine thresholds (source-disagreement range, heavy-rain amounts, station agreement) were derived "
                  "on the v2 development data (IMD final grid and CHIRPS), not on IMERG."],
        "year_round": year_round}
    summary["audit"] = audit_run(run_dir, rules, summary, project_path(cfg["report_dir"]) / "audit", cfg, lead0.model,
                                 alert_config, leads.model if leads.model is not lead0.model else None)
    reasons = republish.retry_reasons(summary)
    summary.update(retry_recommended=bool(reasons), retry_reason="; ".join(reasons) or None)
    if published is not None and republish.completeness(summary) < republish.completeness(published):
        raise republish.LessComplete(summary)
    summary["replay"] = _publish_replay(day, cfg, alerts, lead0.thresholds, station_outputs, gauges, alert_config,
                                        integrity["reason"])
    record_issue(day, cfg, summary, live_dir, now + timedelta(seconds=time.monotonic() - started))
    summary["files"] = _run_files(run_dir)
    _write_bulletin(day, cfg, summary)
    write_json_atomic(run_dir / "run.json", summary)
    return summary


def record_issue(day: date, cfg: dict, summary: dict, live_dir: Path, issued: datetime) -> None:
    """The district warnings, the CAP drafts and the line of the issue log of this publication. Each reports its own failure
    in `summary` (`district_warnings`, `cap`, `issue`) and none stops the publication; `live.health` turns a failure into
    an exit code. A backtest is no publication: it gets no message and no line."""
    built, said, issuer = None, None, issue_log.current_issuer()
    try:
        issue_log.finish_last_line(issue_log.log_dir(live_dir, issuer) / issue_log.LOG_FILE)
    except OSError as exc:
        log.warning("the last line of the issue log could not be checked (%s)", type(exc).__name__)
    (live_dir / day.isoformat() / alert_evidence.FILE).unlink(missing_ok=True)      # that of an earlier run would stand beside other levels
    if cfg.get("district_warnings"):
        try:
            built = district_warnings.build(day, summary, live_dir, district_warnings.DistrictRule.load(cfg), issued)
            write_json_atomic(live_dir / day.isoformat() / district_warnings.FILE, built)
            summary["district_warnings"] = {"status": "ok", "file": district_warnings.FILE, **built}
        except Exception as exc:
            log.exception("district warnings failed")
            summary["district_warnings"] = {"status": "failed", "reason": f"{type(exc).__name__}: {str(exc)[:200]}"}
    if built and cfg.get("alert_evidence"):
        try:
            evidence = alert_evidence.build(built, live_dir, district_warnings.DistrictRule.load(cfg), *alert_evidence.load(cfg))
            write_json_atomic(live_dir / day.isoformat() / alert_evidence.FILE, evidence)
            summary["alert_evidence"] = {"status": "ok", "file": alert_evidence.FILE, **evidence}
            said = alert_evidence.beside(built, evidence)
        except Exception as exc:
            log.exception("the evidence behind the warnings failed")
            summary["alert_evidence"] = {"status": "failed", "reason": f"{type(exc).__name__}: {str(exc)[:200]}"}
    if summary["backtest"]:
        summary["issue"] = {"status": "none", "reason": "a backtest is not issued"}
        return
    try:
        messages, drafts = [], cfg.get("cap")
        if drafts and built:
            today = issued.astimezone(issue_log.IST).date()
            why = ("the audit of the run found violations" if summary["audit"]["total_violations"] else
                   f"the run of {day} was made on {today}" if day != today else None)
            if why is None:
                messages = cap.messages(said or built, issue_log.entries(live_dir, issuer), issued, drafts["sender"], drafts["status"], issuer)
            summary["cap"] = {"status": "withheld" if why else "ok", "reason": why, "messages": [m["identifier"] for m in messages]}
        entry = issue_log.append(live_dir, issuer, summary, issued, messages=messages, commit=issue_log.code_commit())
        summary["issue"] = {"status": "ok", **{k: entry[k] for k in ("issuer", "seq", "issued_utc", "hash", "previous")}}
    except Exception as exc:
        log.exception("the issue log was not extended")
        summary["issue"] = {"status": "failed", "reason": f"{type(exc).__name__}: {str(exc)[:200]}"}
        return
    try:
        if closed := issue_log.closed_months(live_dir):
            summary["issue"]["closed_month"] = {k: closed[-1][k] for k in ("month", "hash")}
    except issue_log.IssueLogError:
        log.exception("the closed months of the running score cannot be read")


def post_rule_counts(codes, causes) -> dict:
    """How many published cells each post-model rule touched."""
    codes, causes = pd.Series(codes, dtype=object).fillna(""), pd.Series(causes, dtype=object).fillna("")
    return {pr.CODE_NO_RECENT_RAIN: int(codes.str.contains(pr.CODE_NO_RECENT_RAIN, regex=False).sum()),
            pr.CODE_HELD_WHILE_BLIND: int(codes.str.contains(pr.CODE_HELD_WHILE_BLIND, regex=False).sum()),
            pr.CAUSE_ENSEMBLE: int(causes.str.contains(pr.CAUSE_ENSEMBLE, regex=False).sum())}


def audit_run(run_dir: Path, rules: pr.PostRules, summary: dict, out_dir: Path, cfg: dict | None = None, model=None,
              alert_config: AlertConfig | None = None, forecast_model=None) -> dict:
    """Audit the rows the run just published (`live.audit`, with the integrity checks of spec section 13: the inputs `cfg`
    names, and the stored features scored again with `model`), write `<out_dir>/<D>.json` and return its totals for
    run.json; a violation is logged, never raised (the day stays published and the bulletin says so)."""
    context = (audit.context_from_config(cfg, rescore=True, model=model, alert_config=alert_config, forecast_model=forecast_model)
               if cfg is not None else None)
    result = audit.audit_day(run_dir, rules, summary, context)
    out_dir.mkdir(parents=True, exist_ok=True)
    write_json_atomic(out_dir / f"{summary['date']}.json", result)
    if result["total_violations"]:
        log.warning("audit of %s: %d violations %s", summary["date"], result["total_violations"],
                    {k: v for k, v in result["violations"].items() if v})
    return {"violations": result["violations"], "total_violations": result["total_violations"], "rows": result["rows"],
            "file": f"audit/{summary['date']}.json", "rescore_seconds": result.get("rescore", {}).get("seconds")}


# --------------------------------------------------------------------------------------------------------- CLI

def issue_log_command(args) -> int:
    live_dir = live_root(load_run_config(args.config))
    if args.action == "import":
        try:
            issue_log.import_days(live_dir)
        except issue_log.IssueLogError as exc:
            print(exc, file=sys.stderr)
            return 1
    results = [issue_log.verify(live_dir, issuer) for issuer in issue_log.issuers(live_dir)]
    for r in results:
        print(f"{r['issuer']}: {r['entries']} lines, head {r['head']}, " + ("intact" if not r["problems"] else f"{len(r['problems'])} problems"))
        for problem in r["problems"]:
            print(f"  {problem}")
    return int(any(r["problems"] for r in results))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m aetherguard.live", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="run one day")
    run.add_argument("--date", default="today", help="today (the IST date) or YYYY-MM-DD")
    run.add_argument("--force", action="store_true", help="recompute a day that is already complete")
    run.add_argument("--backtest", action="store_true", help="use only inputs issued before the data cut-off of the date")
    run.add_argument("--config", type=Path, default=None, help="configs/live_run.yaml")
    record = sub.add_parser("log", help="the issue log: verify the chain, or import the days from before it")
    record.add_argument("action", choices=("verify", "import"))
    record.add_argument("--config", type=Path, default=None)
    check = sub.add_parser("health", help="what is wrong with the service on a day; exit 1 when something is")
    check.add_argument("--date", default="today")
    check.add_argument("--deadline", default="00:00", help="HH:MM IST; before it a missing run or lead is only a warning")
    check.add_argument("--laptop", action="store_true", help="also expect the copy from the cloud run and the written record")
    check.add_argument("--config", type=Path, default=None)
    restore = sub.add_parser("restore", help="put back the published files of days whose rerun was stopped half-way")
    restore.add_argument("--config", type=Path, default=None)
    args = parser.parse_args(argv)
    if args.command == "restore":
        cfg = load_run_config(args.config)
        with lock.writing(live_root(cfg)):
            print(f"restored: {', '.join(restore_stopped(cfg)) or 'nothing'}")
            left = republish.unrestored(live_root(cfg))
        if left:
            print(f"not restored: {', '.join(left)}", file=sys.stderr)
        return int(bool(left))
    if args.command == "log":
        return issue_log_command(args)
    if args.command == "health":
        cfg = load_run_config(args.config)
        return health.main(live_root(cfg), resolve_day(args.date, cfg), args.deadline, laptop=args.laptop)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        cfg = load_run_config(args.config)
        day = resolve_day(args.date, cfg)
        summary = run_day(day, cfg, force=args.force, backtest=args.backtest)
    except (LiveRunError, lock.Locked, ValueError, OSError) as exc:
        print(str(exc) if isinstance(exc, (LiveRunError, lock.Locked)) else f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    published = [k for k, v in summary["leads"].items() if v["published"]]
    state = ("skipped (already complete)" if summary.get("skipped") else
             "kept as published (the new run was less complete)" if summary.get("discarded") else "published")
    print(f"{summary['date']}: {state}; "
          f"leads {','.join(published)}; failed sources: {', '.join(summary['failed_sources']) or 'none'}")
    issue = summary.get("issue") or {}
    if issue.get("status") == "ok":
        print(f"issue log: {issue['issuer']} line {issue['seq']}, sha256 {issue['hash']}")
    return EXIT_RETRY if summary["retry_recommended"] and not summary.get("skipped") else 0


if __name__ == "__main__":
    raise SystemExit(main())
