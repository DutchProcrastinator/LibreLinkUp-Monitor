# TASKS.md — Project State & Continuity Tracker

## Current Focus
Initial project bootstrap and Milestone 1: Interactive Dashboard / Daily & Weekly Charts.

## Immediate Next Steps
1. *(Later)* Explore database / Grafana / Home Assistant integration (SQLite/InfluxDB).
2. *(Later)* Expand custom meals (`meals.jsonl`) with more product information (calories, protein, fat, fiber, etc.) and a custom food list for quicker meal entry.
3. Allow user to set a range between two dates and times (with a working calendar).
4. Add a meal summary for the day (carbs, and later other stats like fat, calories).
5. Research: use an external service to add meals from a phone during the day. What is a good free app with an API that supports this?

## Active Bugs / Blockers
- None.

## Recently Completed
- [2026-12-18] Auto-refresh no longer resets the UI: JS-driven reload pauses while the meal form/disclaimer is open or a text field is focused; meal draft, AGP toggle, hidden legend series, scroll position and disclaimer dismissal survive reloads. Meal form is now translated (was rendered after the i18n pass).
- [2026-12-15] Added `export.py` (zero-dependency CSV export of readings and meals/notes) with `tests/test_export.py`.
- [2026-12-15] Added `summary.py` CLI (daily/weekly TIR, avg, min/max, GMI, CV%; table or `--json`) reusing `compute_stats`, with `tests/test_summary.py`. Also fixed dashboard forgetting the paged period on auto-refresh (sessionStorage).
- [2026-12-15] Added per-meal glucose recovery (baseline = median of 15 min pre-meal; recovered = within +0.5 mmol/L for 30 min; cap 4h/next meal) shown only in meal-dot tooltips, plus EN/NL language selector (`i18n.py`, remembered in localStorage).
- [2026-12-15] Removed post-meal bars from 24-hour overlay; added ←/→ pager to step through earlier periods of the selected range (24h/7d/…).
- [2026-12-11] Added and enabled systemd user service + 1-minute timer (`systemd/librelinkup-monitor.{service,timer}`) to regenerate `dashboard.html` automatically.
- [2026-12-11] Added `type: 5` (Meal) and `type: 6` (Note) JSONL schema support, updated deduplication keys, and rendered meal/note dots under the glucose curve in `dashboard.py` + `tests/test_dashboard.py`.
- [2026-12-11] Built `dashboard.py` generating interactive `dashboard.html` with glucose curve, target range band (3.9–10.0 mmol/L), TIR, GMI, CV%, 24-hour overlay, and read-only `~/Documents` import + `.cache/` fallback.
- [2026-12-11] Initialized project scaffold and repository.
