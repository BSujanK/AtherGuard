# What limits the choice of the day

Written by `python -m aetherguard.hazard.right_day_limits`. The conditional model with one added input group at a time, development years only (docs/superpowers/specs/2026-12-27-aetherguard-right-day.md, section 10.1). Intervals: 98.75%, storm clusters. `after` is the rain of the 24 hours after 08:30 IST on the slide's date: an upper bound, not an input that a warning could have had.

| Added inputs | T-AUC | Minus the conditional model |
|---|---|---|
| after | 0.7553 | +0.0148 [+0.0065, +0.0224] |
| intensity | 0.7433 | +0.0028 [-0.0024, +0.0076] |
| area | 0.7417 | +0.0012 [-0.0041, +0.0068] |
| gauge | 0.7430 | +0.0025 [-0.0022, +0.0080] |
