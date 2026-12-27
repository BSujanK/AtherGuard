# NASA LHASA v2 under the same-place scores, April 2015 to December 2017

434 of the 441 reported slides of the period (the others lie in cells that are not scored), in 326 storm clusters, 913 archived days. LHASA v2 was trained on 2015-2018 records of the same global catalogue, and its day may hold rain that falls after the 08:30 IST cut of the other scores. Both favour LHASA. Declared first: `docs/superpowers/specs/2026-12-27-aetherguard-right-day.md` section 11.

| score | T-AUC | S-AUC | P-AUC |
|---|---|---|---|
| lhasa | 0.736 [0.704, 0.766] | 0.790 [0.766, 0.814] | 0.875 |
| lhasa_map |  |  | 0.706 |
| pooled | 0.727 [0.693, 0.760] | 0.911 [0.898, 0.924] | 0.946 |
| conditional | 0.731 [0.698, 0.762] |  |  |
| rain1 | 0.727 [0.696, 0.758] | 0.772 [0.747, 0.796] | 0.859 |
| lhasa_day_before | 0.710 [0.678, 0.740] |  |  |
| lhasa_day_after | 0.665 [0.637, 0.693] |  |  |

- L1: LHASA's own place map reaches 55% of its P-AUC gain (declared 80%): **not supported**. Gains do not add up: rain1 reaches 96% of the same gain.
- L2: T-AUC of LHASA minus conditional: +0.005 [-0.017, +0.029].
- L2: T-AUC of LHASA minus pooled: +0.009 [-0.016, +0.035] (not declared).
- L2: T-AUC of LHASA minus rain1: +0.009 [-0.013, +0.032].

S-AUC, and LHASA one day earlier and later (fewer days to compare, since neighbouring months were not fetched), are descriptive.
