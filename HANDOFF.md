# HANDOFF.md

## Completed
- Added 1-minute auto-refresh (`<meta http-equiv="refresh" content="60" />`) and live status bar (`Now`, `Last refresh` + countdown, `Last new data` age) in `dashboard.py`.
- Enabled explicit `user-select: text` on `body` and handled future `latestData` timestamps (`in Xm`/`in Xs` instead of clamping to `0s ago`).
- Expanded `.container` to full viewport width with `20px` padding.
- Changed default range to `Last 24h` and ordered filters as `24h`, `7d`, `1m`, `1y`, `all`.
- Added continuous `--serve` mode in `dashboard.py` and updated `systemd/librelinkup-monitor.service` + `DECISIONS.md`.

## Current State
- Clean working tree on `main` (`origin/main` synced at `6453e1f`).

## Next Step
- Build Milestone 2: a CLI summary script for daily/weekly stats (TIR, average glucose, estimated HbA1c/GMI, glycemic variability CV%, min/max), reusing `dashboard.py` parsing/stats helpers.
