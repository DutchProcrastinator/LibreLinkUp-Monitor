# HANDOFF.md

## Completed
- Dashboard auto-refresh no longer closes the meal form or resets UI: reload is JS-driven and paused while a dialog is open or a text field is focused; meal draft, AGP toggle, hidden legend series, scroll and disclaimer dismissal persist (`dashboard.py`).
- Meal form now translated (moved its HTML before the i18n pass; added `paused` to `i18n.py`).
- Verified in browser on demo data (`--demo --serve --port 8765`); 14 tests pass.

## Current State
- Clean working tree on `main`, in sync with `origin`.
- pytest not installed system-wide; use a throwaway venv.

## Next Step
- Pick one (ask user which first): daily meal summary (carbs per day), start/end date-time range picker with calendar, or research a free phone meal-logging app with an API.
- Files: `TASKS.md`, `dashboard.py`, `meals.py`.
