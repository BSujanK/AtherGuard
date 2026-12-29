# Reproducing the study

The right-day study and the alert evidence are computed from stored out-of-fold scores of 2007-2017. One command computes every
number again and compares it with the committed reports:

```bash
.venv/Scripts/python -m aetherguard.verify.reproduce                # about 6 minutes on the test laptop (16 GB)
.venv/Scripts/python -m aetherguard.verify.reproduce --fit-seed 0   # trains the models of one seed again first
```

It writes `reports/phase13_reproduction.{md,json}` and ends with exit code 1 when a number differs. On 27 December 2026 it compared
36,611 numbers and none differed. The models of all five seeds were trained again, and each gave the same 3,324,820 scores. The report
names the versions of Python and of the libraries. Other versions, or another processor, can change the last digits.

## What can be repeated without our data

| You have | You can repeat |
|---|---|
| A clone | The test suite, which needs no data and no network |
| A clone and an Earthdata login | A live run, with the public run kit ([running.md](running.md#the-run-kit)) |
| The data tree built by the pipeline | Everything on this page |

The study's scores and tables are not published. Three of the inputs behind them cannot be passed on by us, and you have to fetch or
request them yourself:

- the IMD rainfall grids, whose terms do not allow redistribution without checking with IMD;
- the Nepal BIPAD register, which states no licence. Only the runs named `--with-bipad` use it, and they decide nothing;
- the GRIP4 road density, for which public listings name different licences. No model reads it; the study uses it for the roads
  table and the simulation of uneven reporting.

The models of the study read NASA IMERG rain, rain intensity and static columns. The frozen samples they start from were built by the
pipeline, whose stages also download IMD, CHIRPS and NASA POWER.

## Building the study from the start

1. Build the data tree: `python -m aetherguard.pipeline run` ([running.md](running.md#the-pipeline)). The half-hourly
   rain intensity tables come next, once `python -m aetherguard.ingest.imerg_hh --run late` has fetched every month of 2007-2017 and
   June to December of 2018-2025:

   ```bash
   python -m aetherguard.ingest.imerg_hh --run late --start 2018-05-22 --end 2025-05-31 --days 05-22:05-31    # warm-up days
   python -m aetherguard.ingest.imerg_hh --run early --live-window --start 2024-06-01 --end 2024-12-31
   python -m aetherguard.features.imerg_intensity gap       # reports/phase7_rain_intensity_gap.json
   python -m aetherguard.features.imerg_intensity tables
   ```

2. Fetch the landslide records: `python -m aetherguard.verify sources fetch gfld`, and the same for the other sources that command
   lists. The Global Fatal Landslide Database is free to use with an acknowledgement
   ([data.md](data.md)).
3. Run the study in this order. Each step resumes where it stopped.

```bash
python -m aetherguard.hazard.right_day tables                    # landslide days, the other days of their month, same-day places
for s in 0 1 2 3 4; do python -m aetherguard.hazard.right_day fit --seed $s; done    # about a minute each
python -m aetherguard.hazard.right_day_panel                     # every day of 2007-2017 at the sampled places
python -m aetherguard.hazard.right_day_limits                    # reports/phase11_right_day_limits
python -m aetherguard.hazard.right_day_lhasa fetch               # NASA LHASA v2, April 2015 to December 2017
python -m aetherguard.hazard.right_day_lhasa report              # reports/phase11_right_day_lhasa
python -m aetherguard.hazard.right_day_report                    # reports/phase11_right_day
python -m aetherguard.hazard.right_day_alerts                    # reports/phase11_right_day_alerts and configs/storm_calendar.json
python -m aetherguard.verify.district_cap counts --window jun_dec    # the published levels per district; the longest step
python -m aetherguard.verify.district_cap counts --window jan_may
python -m aetherguard.verify.alert_evidence                      # reports/phase12_alert_evidence
```

`right_day_report` also reads the sensitivity scores of `fit --seed N --with-bipad`, so those need the BIPAD records.

## What was declared, and when

The questions, the scores and the pass marks were written before the results in
[the right-day design](superpowers/specs/2026-12-27-aetherguard-right-day.md) and
[the alert-evidence design](superpowers/specs/2026-12-27-aetherguard-alert-evidence.md). Comparisons added later are marked as not
declared in the reports. The failed claims are listed in the [model card](model-card.md#declared-claims-that-failed).

The right-day study did not read the years 2018-2025. Earlier model decisions had looked at them, at 2018 more than once. On 28 December 2026 they were used
for one final test of the study's findings: [plan](superpowers/specs/2026-12-28-aetherguard-final-test.md),
[report](../reports/phase14_final_test.md), program `aetherguard.hazard.final_test`. The program writes a file first and refuses to run
a second time. `rehearse` runs the same calculation on made-up slides. The one command above does not repeat the final test.
