# Final pass: ledger

User, 27 December 2026: go through the whole code base, clean it, fill the gaps, make it fit for a research paper, update the build.

Environment for every command here: AETHERGUARD_DATA_DIR = the main checkout's data folder, PYTHONPATH = this worktree's src.

- Whole-code review on 290c47a: 4 lists that together hold all 236 source files, the dashboard and the scripts, one reviewer each,
  a ledger line per file.
- `python -m aetherguard.verify.reproduce`: 36,611 numbers in 6 files computed again, difference 0 (6 minutes).
- Models of all five seeds trained again (resume: the same command with the seeds still missing in reports/phase13_reproduction.json):
  `python -m aetherguard.verify.reproduce --fit-seed 0 --fit-seed 1 --fit-seed 2 --fit-seed 3 --fit-seed 4`
