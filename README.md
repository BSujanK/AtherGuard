<p align="center">
  <img src="docs/images/logo.svg" width="120" height="120" alt="AetherGuard logo">
</p>

<h1 align="center">AetherGuard</h1>

<p align="center"><strong>A daily landslide early warning for the Himalaya and the Western Ghats.</strong></p>

<p align="center">
  <a href="https://github.com/BSujanK/AtherGuard/actions/workflows/tests.yml"><img src="https://github.com/BSujanK/AtherGuard/actions/workflows/tests.yml/badge.svg" alt="tests"></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/BSujanK/AtherGuard" alt="licence"></a>
  <img src="https://img.shields.io/python/required-version-toml?tomlFilePath=https%3A%2F%2Fraw.githubusercontent.com%2FBSujanK%2FAtherGuard%2Fmain%2Fpyproject.toml" alt="Python version from pyproject.toml">
  <a href="https://github.com/BSujanK/AtherGuard/commits/main"><img src="https://img.shields.io/github/last-commit/BSujanK/AtherGuard" alt="last commit"></a>
</p>

<p align="center">
  <a href="https://aetherguard-xi.vercel.app"><strong>Open the live map</strong></a> ·
  <a href="#run-it-locally">Run it locally</a> ·
  <a href="#benchmarks">Benchmarks</a> ·
  <a href="#citation">Cite</a>
</p>

[![The live map on 29 December 2026: Emergency and Warning cells across the western Himalaya](docs/images/live-map.png)](https://aetherguard-xi.vercel.app/map)

Every morning AetherGuard scores 36,792 cells of about 5 km for the chance of a rain-triggered landslide, today and on the next
three days, and gives each cell a level: Normal, Watch, Warning or Emergency.

## What makes it different

- **It doubts its own rain data.** Every gauge reading gets a trust score. When the data are missing or disagree, an alert can go
  up a level instead of staying quiet.
- **It explains every alert.** Each cell shows its level, its risk, how far the data can be trusted and what drove the score.
- **It keeps a record it cannot quietly edit.** Each forecast goes into a hash-chained log. Reported landslides are checked
  against that log, and a day without a run counts as a miss.
- **It publishes what failed.** Pass marks were written down before the results, and the claims that missed them are
  [listed](docs/model-card.md#declared-claims-that-failed).

## Benchmarks

**Against NASA's landslide model.** 434 reported landslides, April 2015 to December 2017, in years the model was not trained on
([report](reports/phase11_right_day_lhasa.md)). 1.0 is perfect and 0.5 is chance.

| | AetherGuard | NASA LHASA v2 | One day of rain |
|---|---|---|---|
| Overall (AUC over all places and days) | **0.946** | 0.875 | 0.859 |
| Right place, on the day of the landslide | **0.911** | 0.790 | 0.772 |
| Right day, at the place of the landslide | 0.727 | **0.736** | 0.727 |

AetherGuard is better at saying where. On which day, the three are level: the differences are within the uncertainty.

Most of the skill at saying where is knowing the place and the season. On 2007 to 2017, a model given only the ground
(terrain, land cover, soil) and the month, with no weather, scores 0.881 on the right place, against 0.908 for AetherGuard and 0.771 for one day of rain
([report](reports/phase11_right_day.md)).

**Landslides caught.** 87 independent landslides from 2018 to 2025, kept out of training ([report](reports/phase8_operating_point_options.md)).

| Level | Alert within 10 km and a day | Alert on the exact cell and day | Himalayan cells at this level on a monsoon day |
|---|---|---|---|
| Watch or above | 87 of 87 (100%) | 81 (93%) | 52% |
| Warning or above | 79 of 87 (91%) | 61 (70%) | 20% |
| Emergency | 67 of 87 (77%) | 40 (46%) | 6% |

The last column shows how much of the area is on alert to get there, measured on 2007 to 2017.

**What an alert is worth.** In the Himalayan monsoon, a landslide was recorded on 1 in 228 district-days at Emergency and 1 in 4,129
below Warning, which is 18 times as often ([report](reports/phase12_alert_evidence.md)).

**The final test.** Five claims were declared before one last test on June to December 2018 to 2025, with 91 landslide cell-days that earlier
model decisions had already used. Three were supported and two were not ([report](reports/phase14_final_test.md)).

- Supported: the score knows the day better than chance, Warnings hit 65 of the 91 where the same alert days at random dates of the month
  would hit 49, and the running score of the Emergency alerts passed its mark.
- Not supported: that place and month alone give at least 80% of the skill (86%, interval 77% to 96%), and that the model equals one day
  of rain on the right day. It scored 0.738 against 0.763 for the rain, a gap within the uncertainty.

**Know the limits.** The levels were tested on June to September. Landslide records are few and cluster near roads and towns.
The live service began on 16 October 2026, too recently to judge its hit rate. The [model card](docs/model-card.md) has the full account.

## Run it locally

You need Python 3.13, Node.js 22.12 or newer, and a free [NASA Earthdata login](https://urs.earthdata.nasa.gov/users/new) for the satellite rain.

**1. Install.** On Linux or macOS use `python3.13` for `py -3.13` and `.venv/bin/python` for `.venv/Scripts/python`.

```bash
git clone https://github.com/BSujanK/AtherGuard.git
cd AtherGuard
py -3.13 -m venv .venv
.venv/Scripts/python -m pip install -e ".[live,cloud,serve]"
```

**2. Get the trained models and score today.** Put your Earthdata login in `~/.netrc` (`~/_netrc` on Windows) as one line:
`machine urs.earthdata.nasa.gov login NAME password PASSWORD`.

```bash
.venv/Scripts/python scripts/run_kit.py fetch      # models and rain history, about 0.4 GB
.venv/Scripts/python -m aetherguard.live run       # writes data/live/<date>/
```

Run it after 11:00 IST, when the day's rain is in. Earlier than that, score the day before with `--date YYYY-MM-DD`.

**3. Open the dashboard** at http://127.0.0.1:8790.

```bash
cd dashboard && npm ci && npm run build && cd ..
.venv/Scripts/python -m aetherguard.serve.api
```

To run the tests, which need no data or login: `pip install -e ".[serve,audit,live,challengers,cloud,dev]"`, then `pytest`.

## How it works

1. **Collect.** NASA IMERG satellite rain, GFS and ECMWF forecasts, rain gauges, and maps of terrain, soil and land cover.
2. **Check.** Each gauge reading is checked for faults, with care not to mistake a real cloudburst for one.
3. **Score.** LightGBM models, trained on landslides from 2007 to 2017, turn rain and ground into a risk. More rain or a steeper
   slope can never lower it.
4. **Warn.** The risk becomes a level with its reasons. A separate audit computes the day again.

More: [architecture](docs/architecture.md) · [all commands](docs/running.md) · [data sources and licences](docs/data.md) ·
[repeat the study](docs/reproducing.md)

## Citation

```bibtex
@software{aetherguard2026,
  author  = {B, Sujan Kumar and Hudali, Apeksha Sanjay},
  title   = {AetherGuard: sensor-integrity and landslide early-warning prototype for the Himalaya and the Western Ghats},
  year    = {2026},
  version = {0.1.0},
  url     = {https://github.com/BSujanK/AtherGuard}
}
```

The LHASA v2 benchmark is by [Stanley et al. (2021)](https://doi.org/10.3389/feart.2021.640043).

## Authors

[B Sujan Kumar](https://github.com/BSujanK) and [Apeksha Sanjay Hudali](https://github.com/APEKSHAHUDALI).

Code under the [MIT licence](LICENSE). The data sources keep their own terms.
