# HANDOFF.md

## Completed
- Fixed naive timestamp timezone handling in `dashboard.py` (`_parse_timestamp` uses local timezone instead of `timezone.utc`).
- Added **Latest Glucose** KPI card with color thresholds (`<3.9` red, `3.9–10.0` green, `>10.0–13.9` yellow, `>13.9` orange).
- Added clinical color thresholds for **Time in Range**, **Average Glucose**, **Est. GMI**, and **Variability (%CV)**.
- Added hover tooltips with descriptions + color thresholds on all 5 KPI labels, plus calculated duration on TIR bar segments.
- Added first-start **"Not a Medical Tool"** disclaimer modal with `localStorage` "Don't show this again" option.
- Disabled Chart.js animations (`Chart.defaults.animation = false`) so graphs don't move on refresh.

## Current State
- Clean working tree on `main`.
- Fixed `postMealHighlightPlugin` in `dashboard.py` (removed duplicate `plugins` key that was overwriting `postMealHighlightPlugin` with `[targetBandPlugin]`, switched to `beforeDatasetsDraw`, and guarded `pt1.x`/`pt2.x` with `Number.isFinite`).

## Next Step
- Debug `postMealHighlightPlugin` in `dashboard.py` (check browser console / `chart.getDatasetMeta(1).data` when `mealPoints[endIdx]` is `null`, and ensure `--serve` is restarted), then continue Milestone 2 (CLI summary script).
