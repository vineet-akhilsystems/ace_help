# Work Shift Setting Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:subagent-driven-development. Steps use `- [ ]`.

**Goal (user, 2026-11-28):** employees pick their shift in Settings — the company has two: 9 am – 6 pm and
10 am – 7 pm. The timesheet start follows the shift. (The app already opens on the Dashboard once Settings has a
login and name — no change needed there.)

## Decisions (approved by the user)
| Shift | Setting value | First task starts at | Allowed first start | Day ends about |
|---|---|---|---|---|
| 10 am – 7 pm (**default**) | `ACE_SHIFT=10` (or unset) | 09:45 (585 min) | 09:45–10:00 (585–600) | 18:45–19:15 |
| 9 am – 6 pm | `ACE_SHIFT=9` | 08:45 (525 min) | 08:45–09:00 (525–540) | 17:45–18:15 |
Both: total ≥ 9:00 and < 9:30, contiguous rows, Mon–Sat, Friday Home — unchanged.

## Global Constraints
- Read the setting only via `backend.config.setting('ACE_SHIFT', '10')`; any value other than `9` means the 10 am
  shift. One helper `shift_window() -> tuple[int, int]` in `backend/app_rules.py` returns (earliest, latest) start
  minutes; everything else derives from it. No other behaviour changes.
- Python `.\.venv\Scripts\python.exe`, backend tests one file at a time with `-p no:cacheprovider`; frontend
  `cd frontend; npm test` and `npm run build`. Do not commit. Edit tool for backslashes.

## Task 1: Shift setting end to end
**Files:** `backend/app_rules.py` (allocate, allocate_natural, validate_day), `backend/main.py` (`/health` adds
`shift: {"start": "09:45", "earliest": "09:45", "latest": "10:00"}` style clock strings), `backend/app_settings.py`
(`SettingsUpdate.shift: str = '10'` validated to `'9'|'10'`; `read_settings` → `'shift'`; `save_settings` →
`save('ACE_SHIFT', ...)`), `frontend/src/plan.js` (`validation(plans, window=[585, 600])` uses the window and the
message `Start between HH:MM and HH:MM.`), `frontend/src/main.jsx` (passes the window from `health.shift` to
`validation`; the header pill `09:45 start` shows the shift's start), `frontend/src/settings.js` / `settings.jsx`
(a "Your shift" choice: `9 am – 6 pm` / `10 am – 7 pm`, help text `Your timesheet starts 15 minutes before your shift:
08:45 or 09:45.`), `CLAUDE.md` (timesheet day rules line), tests `tests/test_rules.py`, `tests/test_settings.py`,
`tests/test_api.py`, `frontend/src/plan.test.js`, `frontend/src/settings.test.js`.

- [ ] **Failing tests first** (record RED):
  - rules: with `ACE_SHIFT=9`, `allocate([...])` rows start at `08:45`; `validate_day` accepts a 08:45 start and
    rejects 09:45 with `The first task must start between 08:45 and 09:00.`; unset/`10` keeps today's behaviour and
    message (`between 09:45 and 10:00`).
  - settings: saving `shift='9'` writes `ACE_SHIFT='9'`; default/omitted writes `'10'`; an invalid value is rejected.
  - api: `/health` returns the shift start/window for both settings.
  - plan.test.js: `validation(plans, [525, 540])` accepts 08:45 and rejects 09:45; default window unchanged.
  - settings.test.js: `formFrom` carries `shift` (default `'10'`) into the payload.
- [ ] **Implement** per the files above; keep existing tests passing.
- [ ] **Verify:** `tests/test_rules.py`, `tests/test_settings.py`, `tests/test_api.py`, `tests/test_planner.py`,
  `tests/test_agent_drafts.py`, `tests/test_browser_fill.py` (separately); `npm test`; `npm run build`.
