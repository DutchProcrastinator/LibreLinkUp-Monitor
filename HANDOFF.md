# HANDOFF.md

## Completed
- Fixed dashboard forgetting the paged period (←/→) on the 60s auto-refresh: offset kept in `sessionStorage` (`dashboard.py`).
- Added `summary.py` (daily/weekly TIR, avg, min/max, GMI, CV%; table or `--json`) + `tests/test_summary.py`.
- Added `export.py` (stdlib-only CSV of readings and meals/notes) + `tests/test_export.py`.
- Decided: no Excel/PDF export (no new dependencies); CSV only.
- Corrected license mention to GPL-3.0-or-later (`DECISIONS.md`, `README.md`).
- Added 3 new tasks to `TASKS.md`; docs updated.

## Current State
- Clean working tree on `main` (`a85ca92`), in sync with `origin`.
- 14 tests pass (pytest not installed system-wide; use a throwaway venv).
- Summary/export verified on demo data only, not on the real `glucose.jsonl`.

## Next Step
- Pick one (ask user which first): daily meal summary (carbs per day), start/end date-time range picker with calendar, or research a free phone meal-logging app with an API.
- Files: `TASKS.md`, `dashboard.py`, `meals.py`.
