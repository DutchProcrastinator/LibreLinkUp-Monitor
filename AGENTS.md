# AGENTS.md

## Project Overview
`LibreLinkUp-Monitor` — Python CLI and dashboard toolkit for visualizing, summarizing, and exporting FreeStyle Libre 2 glucose data from `glucose.jsonl`.

## Cold-Start Rules
- Read `HANDOFF.md` (if present), `TASKS.md`, and `DECISIONS.md` before exploring or editing files.
- Keep `AGENTS.md` strictly under 60 lines.

## State-Sync Rules
- Verify scripts/tests run cleanly before committing.
- Keep `TASKS.md`, `DECISIONS.md`, `README.md`, and `HANDOFF.md` current as work progresses.

## Coding Standards (Python)
- Target Python 3.11+.
- Keep functions small, single-purpose, and well-typed.
- Support reading `glucose.jsonl` without mutating the source file.

## Verification
- Run `python -m pytest` (once tests are added) or the relevant CLI/dashboard script to verify output before committing.

## Git Hygiene
- Make small, atomic commits after verified changes.
- Always `git push` to `origin` without asking first when a remote is configured.
