# HANDOFF.md

## Completed
- Added and enabled systemd user service and 1-minute timer (`systemd/librelinkup-monitor.service` and `systemd/librelinkup-monitor.timer`, installed in `~/.config/systemd/user/`) to run `/usr/bin/python3 dashboard.py` every minute; documented in `README.md` and logged in `DECISIONS.md`.
- Updated `dashboard.py` to support the new `glucose.jsonl` schema:
  - Glucose (`type` `0`/`1`, or `"value"`), Meal (`type: 5`), and Note (`type: 6`, skipping empty notes).
  - Deduplication keys: `(timestamp[:16], type)` for glucose and `(timestamp[:16], type, notes)` for meals/notes, sorted chronologically.
  - Renders meals (amber dots at `y=2.3`) and notes (purple dots at `y=1.9`) under the glucose curve with hover tooltips.
- Added `tests/test_dashboard.py` and verified `test_parse_glucose_meals_and_notes` and `python dashboard.py --demo`.
- Logged schema decision in `DECISIONS.md`.

## Current State
- Clean working tree on `main` (`origin` synced).

## Next Step
- Build Milestone 2: a CLI summary script for daily/weekly stats (TIR, average glucose, estimated HbA1c/GMI, glycemic variability CV%, min/max), reusing `dashboard.py` parsing/stats helpers.
