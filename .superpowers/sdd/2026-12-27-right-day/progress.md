# Right-day study: ledger

- 2026-12-27 Worktree AtherGuard-wt-paper, branch paper-case-crossover from 275f9b0. Design declared in 48b716c before any number.
- Run with AETHERGUARD_DATA_DIR set to the main checkout's data folder and PYTHONPATH to this worktree's src.
  Resume: `python -m aetherguard.hazard.right_day tables`, then `fit --seed N` for N in 0..4 (each finished seed file is kept).
  Output and logs: data/processed/hazard/right_day/.
- Tables built 27 Dec (inputs reproduced, difference 0). Fits: `sh rd.sh seed0 fit --seed 0` ... seeds 0-4, then `--with-bipad` seed 0.
- Stage two (spec section 10): `mod.sh limits right_day_limits`, `mod.sh panel right_day_panel` (= python -m aetherguard.hazard.<module>), both resumable. Boosters saved in right_day/boosters.
- LHASA: `mod.sh lhasa right_day_lhasa fetch` (resumable, one small file a day), then `right_day_lhasa report`.
- Results 27 Dec: C1 supported (94%), C2 supported (+0.006), C3 supported (+0.008); 10.1 only `after` informative (+0.015); D1 rejected (705 vs 903 hits); C4 not supported (T-AUC moved 0.0118, P-AUC order unchanged but one scorer moved 0.30); C5 supported (2.2% / 2.6%). Reports: phase11_right_day.md, phase11_right_day_alerts.md.
- Paper: C:/.../paper/kdd27 (outside git). LHASA fetch running; then `mod.sh lhasa_report right_day_lhasa report`.
- BIPAD seeds 1-4: `for s in 1 2 3 4; do sh S/rd.sh bipad$s fit --seed $s --with-bipad; done`, logs right_day/bipad*.log

## 27 December, after the review
- C6 failed as declared: 6 of 8 cases within 5%, worst 6.5% (Western Ghats, 10% of season place-days). Kernel not retuned.
- The calendar-only alert ends below 20 in all eight cases.
- BIPAD, 5 seeds: C2 +0.004 [-0.001, +0.009], C3 +0.005 [-0.001, +0.012]. Neither supported; C1 94%.
- The published volume is described on season days only (section 12).
- LHASA fetch resumes with `python -m aetherguard.hazard.right_day_lhasa fetch`; the report refuses an unfinished download.
- LHASA v2 report done on all 913 days, 434 of 441 slides. L1 failed as declared (55%, bar 80%). L2: no interval off 0 (minus conditional +0.005 [-0.017, +0.029], minus rain1 +0.009 [-0.013, +0.032]).
