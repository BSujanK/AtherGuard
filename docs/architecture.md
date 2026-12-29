# How AetherGuard works

AetherGuard turns public rain, terrain and landslide data into a daily alert level for every 0.05° cell (about 5 km) of
the Himalaya and the Western Ghats. Two halves share the same code: an offline pipeline that builds the training data and
freezes the models, and a daily live run that scores today and the next three days with those frozen models.

## The daily live run

```mermaid
flowchart LR
    IMERG[NASA IMERG<br/>Late + Early] --> F[Features per cell and day]
    DEM[Terrain and<br/>static layers] --> F
    GH[Rain gauges] --> I[Sensor integrity<br/>trust per reading]
    I --> C[Data confidence]
    IMD[IMD real-time<br/>gauge grid] --> C
    F --> M0[v4 model<br/>today, 41 inputs]
    FC[GFS + ECMWF<br/>forecast rain] --> M1[v4-static model<br/>D+1 to D+3, 35 inputs]
    F --> M1
    M0 --> A[Alert engine]
    M1 --> A
    C --> A
    A --> AU[Audit]
    AU --> O[Bulletin, API, dashboard]
```

1. **Ingest.** Each source (NASA IMERG Late and Early, GFS and ECMWF forecast rain, the IMD real-time grid, rain gauges)
   is fetched, checked for freshness and aligned to the IMD rain day (08:30 to 08:30 IST). A missing source is named in
   the bulletin; the run still publishes.
2. **Integrity.** Gauge readings are scored for faults (stuck, zero, spikes, scale drift) by rules, a LightGBM fault model
   and an arbiter that keeps genuine cloudbursts. Trusted readings and the IMD grid set each cell's data confidence:
   High, Degraded or Insufficient.
3. **Hazard.** LightGBM models with monotone constraints (more rain or a steeper slope never lowers risk), a 20-model
   ensemble for the uncertainty band, and calibration per region.
   - Today (lead 0): the v4 model, 41 inputs (`lead0_model_config` in `configs/live_run.yaml`). If yesterday's
     half-hourly rain is missing it falls back to v4-static.
   - D+1 to D+3: the v4-static model, 35 inputs, no rain intensity (`lead_model_config`).
4. **Alerts.** Risk thresholds set Normal, Watch, Warning and Emergency. A rain rule, hysteresis, a blind-sensor
   escalation and a confidence check are applied on top (`post_rules`), and every cell gets its reasons. From October to
   December the uncertain-high raise to Watch is off (`year_round`). Days outside June to September, the validated
   season, are marked in the run and in its bulletin.
5. **Audit and publish.** The day is re-derived from its stored inputs by an independent audit
   (`src/aetherguard/live/audit*.py`); a broken rule is reported, not hidden. The run then writes `run.json`, the alert
   tables per lead, a bulletin and the API's store under `data/live/<date>/`.

The commands are in [running.md](running.md).

## The offline pipeline

Stages run in the order listed in `configs/pipeline.yaml`: landslide labels, date-based splits, the rain, soil-wetness
and terrain inputs, training samples, features, the sensor-integrity engine and its corrector, hazard training and
freezing, alert derivation and replay, and the reports. Frozen outputs (splits, samples, feature stores, integrity and
corrector tables, models) are checksummed and replaced only by the owning stage's `--force`.

## How a model change is decided

Development uses 2007–2017 with year-blocked cross-validation. Each change has a rule written before its single look at
held-out landslides (2018–2025), and the look is recorded once. The decisions and their reports are listed in the
[model card](model-card.md#how-each-change-was-decided); [the final report](../reports/FINAL_REPORT.md)
covers the offline phases 0-4. The design is in
[the system design](superpowers/specs/2026-09-30-aetherguard-design.md) and
[the accuracy roadmap](superpowers/specs/2026-11-02-aetherguard-accuracy-roadmap.md).

## Code layout

| Path | What is there |
|---|---|
| `src/aetherguard/ingest`, `features`, `splits`, `events` | Downloads, per-cell features, date splits, landslide records |
| `src/aetherguard/integrity`, `corrector` | Gauge fault scoring and the extreme-rain corrector |
| `src/aetherguard/hazard`, `alerts` | Model training, calibration, alert levels and rules |
| `src/aetherguard/live` | The daily run, its audit and the studies behind each live decision |
| `src/aetherguard/verify`, `cases` | Verification against reported landslides, case studies |
| `src/aetherguard/audit` | Data-audit probes, the pipeline's first stage |
| `src/aetherguard/serve` | The read-only API (FastAPI, `127.0.0.1` only) |
| `src/aetherguard/pipeline`, `finalreport` | The stage runner and the final report |
| `dashboard/` | React, Vite and three.js dashboard |
| `configs/` | Stage order, model and live-run settings |
| `reports/` | Reports generated from result files |
