# HANDOFF.md

## Completed
- Added **Active Sensor Time (%)** next to reading count (`kpi-count`, target ≥70%) and **Last 14d** filter button (`data-range="14d"`) in `dashboard.py`.
- Split TIR bar into **5 clinical bands** (Very Low `<3.0`, Low `3.0–3.8`, In Range `3.9–10.0`, High `10.1–13.9`, Very High `>13.9`) with `%` and `h m/day` hover tooltips.
- Added **Latest Glucose Trend** arrow (`↑↑`..`↓↓`) and rate of change (`mmol/L/min`) next to latest reading.
- Added **Day / Night Split** (06:00–22:00 vs 22:00–06:00 TIR & avg) and **Episodes (≥15 min)** (distinct Low/High events) KPI cards.
- Added **AGP Median & IQR (25th–75th)** toggle to the 24-Hour Overlay chart.
- Verified `python3 dashboard.py` generation and pushed to `origin/main` (`beed2bf`).

## Current State
- Clean working tree on `main`.

## Next Step
- Continue Milestone 2: build the CLI summary script for daily/weekly stats (TIR, average glucose, estimated GMI, CV%, min/max) using `TASKS.md` and `dashboard.py` as reference.
