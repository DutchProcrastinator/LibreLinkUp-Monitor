# HANDOFF.md

## Completed
- Dashboard period pager (←/→) for the selected range; removed meal bars from the 24h overlay (`dashboard.py`).
- Per-meal glucose recovery shown in meal-dot tooltips (baseline = median of 15 min pre-meal; recovered = within +0.5 mmol/L for 30 min; cap 4h/next meal), formatted as h:mm; placeholder value hidden on meal/note tooltips (`dashboard.py`).
- EN/NL language selector, remembered in localStorage (`i18n.py`, `dashboard.py`).
- Docs updated: `README.md`, `TASKS.md`, `DECISIONS.md`.
- Added `CLAUDE.md` (`@AGENTS.md`).

## Current State
- Clean working tree on `main` (`db682cf`), in sync with `origin`.
- No known failing tests or bugs.

## Next Step
- Continue Milestone 2: CLI summary script for daily/weekly stats (TIR, average glucose, GMI, CV%, min/max).
- Files: `TASKS.md`, `dashboard.py` (reuse its stats helpers).
