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
- Review of the running score: live version rejected, archive approved with fixes. Third form declared in section 14 (commit 41dcd3d) before it was computed.
- C6 with 100,000 histories: 5 of 8 cases within 5%, worst 7.1% (the declared 2,000 gave 6 of 8, worst 6.5%). Failed either way.
- C7 supported: at most 1.0% in all eight cases. C8 failed as declared: 7 of 8, Western Ghats at 16.44% ends at 4.96.
- Alert withdrawn after the slide: second form crosses in 100% of no-skill histories, third form in 0%.
- Live score: only lines logged at issue time, months closed once into `issued/running_score/closed.jsonl`, no score on a broken chain. 21 of 21 mutations caught.
- Full suite on 038d41c: 3,499 passed, 2 skipped, 345 s (4 workers).
- 24 Dec, first cloud issue (seq 18, 05:59 UTC): n_scored 0 for all leads, D+1 to D+3 held at Normal with confidence Insufficient; the retry (seq 19, 12:50 UTC) scored 36,788 cells. The dashboard strip, bulletin, district warnings and record all treat such a lead as not scored. No code change.
- Paper section 6, claims table, abstract and figure rewritten for the third form. Second look by the reviewer is running.
- Second review of the running score (on 038d41c): archive approved, C7 and C8 reproduced independently; live score and paper section approved with fixes. Correction: "21 of 21 mutations caught" covered my own list only; the reviewer found four more that survived. Now 31 of 31 on the joint list.
- Spec section 15: known hosts only, months closed only by `write` on the real day, late reports cannot move a landslide into a closed month, log heads checked, torn line repaired, closed head on the bulletin.
- Resume the suite: `sh <scratchpad>/suite.sh` from this worktree, or `.venv/Scripts/python -m pytest -W error`.
- Full suite on 7716b96: 3,512 passed, 2 skipped, 391 s.
- Third review (on 7716b96): findings 1, 2, 4 to 7 closed; new A, B, C (reports were kept by name only) fixed by keeping whole reports in the closed line; D (page sentence), E (false failure on the bulletin), F (second open weakness) fixed. The reviewer's game3.py rerun by the lead: 3b, 3c, 4, 5 now equal the honest score. 34 of 34 mutations caught.
- Open by design: reports added or re-dated before closing; the closed file or a host's log replaced as a whole with no copy of its hash elsewhere.
- Merge to `main` needs the user's yes. First closing 31 January 2027 if merged by then.
- Full suite on cff79cf: 3,519 passed, 2 skipped, in two halves with 2 workers (610 s); the 4-worker background run was stopped for low memory before any batch ended.
