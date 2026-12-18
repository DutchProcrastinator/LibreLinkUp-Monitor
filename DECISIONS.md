# DECISIONS.md — Architecture Decision Log

- [2026-12-11] **Python 3.11+ as primary language** — Matches `librelinkup-importer` and provides strong data/CLI tooling.
- [2026-12-11] **Phased roadmap: Dashboard -> CLI Summaries -> Exports -> (Later) DB/Home Assistant** — Delivers immediate visual and analytical value from `glucose.jsonl` before adding external integrations.
- [2026-12-11] **GPL-3.0-or-later license** — Chosen for public repository sharing.
- [2026-12-11] **Zero-dependency Python + Chart.js HTML dashboard** — `dashboard.py` reads `glucose.jsonl` / `glucose.json1` from `~/Documents/.librelink` (read-only, with `.cache/` fallback) and generates a self-contained interactive `dashboard.html`.
- [2026-12-11] **JSONL schema v2: Meal (`type: 5`) and Note (`type: 6`) markers** — Glucose records (`type` `0`/`1`) deduplicate on `(timestamp[:16], type)` and meals/notes (`5`/`6`) on `(timestamp[:16], type, notes)`; `dashboard.py` renders meals and notes as distinct chart markers with tooltips.
- [2026-12-11] **Systemd user timer (1-minute interval) for dashboard regeneration** — Installed `librelinkup-monitor.service` (`Type=oneshot`, `/usr/bin/python3 dashboard.py`) and `librelinkup-monitor.timer` (`OnCalendar=*-*-* *:*:00`, `AccuracySec=5s`, `Persistent=true`) under `~/.config/systemd/user/` (with copies tracked in `systemd/`), matching `librelinkup-importer`.
- [2026-12-11] **Continuous `--serve` mode in `dashboard.py`** — Replaced the 1-minute timer approach with a long-running Python process (`dashboard.py --serve`) that refreshes `dashboard.html` every `--interval` seconds (default 60s) with structured logging and serves it via `ThreadingHTTPServer` at `http://127.0.0.1:<port>/dashboard.html` (default port `8000`). Updated `systemd/librelinkup-monitor.service` to `Type=simple`.

## 2026-12-15 — Meal recovery definition and i18n
- Recovery: baseline = median glucose in the 15 min before the meal; recovered = first reading after the post-meal peak that is ≤ baseline + 0.5 mmol/L and stays there for 30 min; window capped at 4h or the next meal. No published standard tolerance exists (sources use 2h/4h windows or return-to-baseline); 0.5 mmol/L is a project choice. Shown only in the meal-dot tooltip; the blue bar stays at a fixed 2h.
- i18n: English strings are the keys; `i18n.py` holds the Dutch map, injected as JSON. Static text/attributes are translated by a DOM walker, dynamic strings via `t()`. Language is stored in localStorage (`llu_lang`).

## 2026-12-15 — CLI summary
- `summary.py` reuses `dashboard.compute_stats` so CLI and dashboard numbers match. Groups by local calendar day or ISO week; default shows the last 7 days / 4 weeks (`--last`, `--all`). Plain table by default, `--json` for scripting. Selected-period `pageOffset` in the dashboard is kept in sessionStorage so auto-refresh doesn't reset it.
- CSV export is stdlib-only (`export.py`). Excel/PDF would add dependencies (openpyxl, reportlab), which breaks the zero-dependency design. Decision (2026-12-15): no Excel/PDF export; CSV only.

## 2026-12-18 — Refresh without losing UI state
- Replaced `<meta http-equiv="refresh">` (kept only inside `<noscript>`) with a JS countdown that calls `location.reload()` and is paused while a dialog is open or a text input is focused (status bar shows "paused").
- State that must survive a reload: preferences in localStorage (`llu_agp`), per-tab view state in sessionStorage (`llu_meal_draft`, `llu_legend_hidden`, `llu_scroll_y`, disclaimer dismissal). Legend state is keyed by canvas id + dataset label, so it resets on unit/language switch.
