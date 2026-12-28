# Final pass: ledger

User, 27 December 2026: go through the whole code base, clean it, fill the gaps, make it fit for a research paper, update the build.

Environment for every command here: AETHERGUARD_DATA_DIR = the main checkout's data folder, PYTHONPATH = this worktree's src.

- Whole-code review on 290c47a: 4 lists that together hold all 236 source files, the dashboard and the scripts, one reviewer each,
  a ledger line per file.
- `python -m aetherguard.verify.reproduce`: 36,611 numbers in 6 files computed again, difference 0 (6 minutes).
- Models of all five seeds trained again (resume: the same command with the seeds still missing in reports/phase13_reproduction.json):
  `python -m aetherguard.verify.reproduce --fit-seed 0 --fit-seed 1 --fit-seed 2 --fit-seed 3 --fit-seed 4`

Fixes and checks, evening of 27 December (commits 5610a2a to the newest on this branch):

- Four code lists worked through: dashboard, server and scripts, live chain, hazard and verification, pipeline reports. Reports rebuilt
  from stored results, with no model fitted and no held-out outcome read.
- **A rebuilt report would have stopped the live run.** `reports/phase7_static_susceptibility.json` is one of the files the live v4 is
  frozen with; its new time stamp changed the digest and `load_live_model` refuses a changed file. Found by re-scoring live days before
  the merge. The file is restored, and `tests/test_hazard_freeze.py` now pins the six files the live models are frozen with. Never write
  these again: configs/hazard_v3.yaml, configs/hazard_model_v4_live.yaml, configs/hazard_model_v4_static_live.yaml,
  reports/phase6_v3_cv_report.json, reports/phase7_static_susceptibility.json, reports/phase8_leads_v5_heldout.json.
  The generator of the phase 7 text says "as recorded in the spec, section 6" where the committed page does not; left so.
- Audit with re-scoring of the live days 26 and 27 December by this branch: 183,960 rows each, 0 violations.
- Full suite in 47 batches: 3 tests expected behaviour that these commits changed (report written once; report wording; a day counts when
  its run.json exists). They were changed to the new rule and pass.
- 55 dashboard screenshots are no longer tracked (`dashboard/scripts/screenshots.ts` writes them; they stay in the history).
- Full replay of 26 December in backtest mode, code of `main` against this branch, separate scratch copies: every probability, level,
  feature and district warning is identical for all four days. New: `alert_evidence.json`. Changed: the reasons of D+2 and D+3 name the forecast that was used
  (`ecmwf_ens_mean`) where they always said `gfs`. 160 s against 144 s.
- Independent review of the code diff: approved with fixes. Done: a copy of the cloud days into another folder no longer writes this
  tree's replay store; the integ stage of the pipeline reuses its verified tables again; the bulletin and health.json are written
  completely or not at all. Left: one day whose gauge tables fail stops the later days of a cloud copy (it is reported and retried).

Merge and laptop update, 27 December:

- The calibration's top step is exactly 1 (every development case there was a slide), so the dashboard showed "1 in 1". `run.json` now
  records `measured_max` per region, and the dashboard and the bulletin write "more than" it. Runs before this one do not have it.
- 26 December replayed with the merged code: every probability, level and feature identical to the replay before it; 99 s.
- `main` fast-forwarded f629d12 -> 20bb958 -> 5919e06. The checks passed on 20bb958.
- The laptop moved b865d72 -> 666ed30 at 22:53 IST (branch `hide-task-windows`: `main` plus the tasks without a console window).
  Its three models load. To go back: `git revert -m 1 666ed30 973cbe0` on that branch, then `npm run build` in `dashboard`.
- Not run: the 62 `realdata` tests, because some open the 2018 files.

Final test on 2018-2025 (approved by the user on 28 December 2026; one look):

- Spec `docs/superpowers/specs/2026-12-28-aetherguard-final-test.md`, code `src/aetherguard/hazard/final_test.py`. Steps, each `python -m aetherguard.hazard.final_test <step>`:
  development (done), fit (resumable), rehearse, independent review, preflight, look. Outputs in `data/processed/hazard/final_test/`.
- Independent review of 9a7a5a9 (28 December): no error in the calculation; four corrections to the plan's text (F1 is a repeat, F4 and F5 partly known, list of earlier uses,
  rain's share beside the map's) and guards (F3 needs F1, F2 needs v4 P-AUC above 0.5, input tolerance, commit and data checksums). Made before the look. Development and rehearsal rerun, unchanged.
- Next: preflight, look. A failed start is handled as in section 5 of the spec.
- Preflight at a52d826 stopped before any slide was read: the slide loader looked for the data tree inside the worktree. Its locations are now passed in, and an empty table of reported events is an error.
- Preflight at c2a3688 passed: 91 licence-clean slides in 71 storm clusters, 1,421 with Nepal's register in 703; largest score difference 3e-8. The plan said 72: one record lies in a cell that is
  not scored. One 2018 record (16 and 17 August, same cell) is a duplicate in the wider table and kept in the deciding one; both days are in one storm cluster. Known before the look, nothing changed.
- LOOK started from c2a3688: `python -m aetherguard.hazard.final_test look`, log `final_look.txt` in the session scratchpad.
- LOOK finished, exit 0, 28 December 00:43 IST: F1, F4, F5 supported; F2 (0.860 [0.774, 0.956]) and F3 (-0.026 [-0.060, +0.006]) not supported. `reports/phase14_final_test.md`. These years are
  spent for these questions; no second form of a claim. Next: documents, memory.
- Documents, memory and the paper draft updated. Full suite: 3,597 passed, two new tests failed under the newer pandas of CI (`dayofyear` renamed); renamed in `final_test.py` after the look,
  development and rehearsal rerun with identical files. The look itself ran from c2a3688 and is not repeated.
- Second independent review (9a7a5a9..d87e41f): merge after fixes. Added: the day-trained model scored below rain on these slides, what was known before, archived rain, 2018 used more than once,
  71 against 72 clusters, a test of the F2 guard. No result changed. The owner asked to update the repo (28 December); fast-forward of `main`, no squash.
