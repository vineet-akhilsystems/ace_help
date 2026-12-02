# Own Start Time and Lunch Break Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Timesheet drafts start at the user's own time (or when the PC was switched on) and include an optional 60-minute lunch gap while keeping 9:00–9:30 of work.

**Architecture:** Rules live in `backend/app_rules.py` (start time, window, lunch placement, validation) and are mirrored in `frontend/src/plan.js`. The planner places rows with the lunch gap; the launcher's watcher records the day's first-seen time and times the evening draft from the day's start.

**Tech Stack:** Python 3.11, FastAPI, pydantic, pytest; React 19, vitest.

**Spec:** `docs/superpowers/specs/2026-12-01-start-time-and-lunch-design.md` — read it first.

## Global Constraints

- Settings: `ACE_START=HH:MM` (07:00–12:00; unset → `ACE_SHIFT` `'9'` → `08:45`, else `09:45`); `ACE_START_FROM_PC` `'1'` on, default off; `ACE_LUNCH=HH:MM` (12:00–14:00, 15-minute steps) or `off`, **default `off`**. Read with `backend.config.setting()`.
- First-row window: `[start, start + 15]`; with `ACE_START_FROM_PC` on: `[07:00, 12:15]`.
- Recorded start: first watcher run at or after 05:00 each day, rounded **up** to 5 minutes, clamped 07:00–12:00, in `runtime/day_start.json` `{"YYYY-MM-DD": "HH:MM"}`, entries older than 30 days dropped.
- Lunch in drafts: one 60-minute gap at the task boundary closest to the lunch time among boundaries within 12:00–14:00 (ties → earlier); none there → split the task spanning the lunch time into two rows (same description, ticket, task name, evidence, matchReason) with the gap between.
- Valid day: rows in order, no overlaps; at most one gap; a gap lasts 30–60 minutes, starts ≥ 12:00 and ends ≤ 15:00; work total = sum of rows, ≥ 09:00 and < 09:30; `totalHours` = that sum.
- Evening draft due at day start + 9 h 15 min (`ACE_DAILY_WATCH_AT` overrides); catch-up from day start − 30 min.
- Backend tests one file at a time: `.venv/bin/python -m pytest -q -p no:cacheprovider tests/<file>.py`. In this worktree, failures in test_activity_gatherer, test_agent_context, test_agent_drafts, test_browser_fill, test_safe_fs, test_ticket_ideas, test_work_context and the 2 Windows-only launcher tests already fail before this plan (folder name / macOS) — compare against `git stash`-free baseline runs, never "fix" them.
- No text under 12 px; spacing 4/8/12/16/24/32/40 px; plain modest copy.

## Review Focus

1. A one-task day (one long row) with lunch on → the task is split around the gap and both rows keep the ticket prefix (Task 1 `test_lunch_splits_a_task_without_a_boundary`).
2. A user-edited day with a 45-minute lunch, or no lunch at all → still valid; two gaps or a 10:00 gap → invalid (Task 1 `test_validate_day_gap_rules`, Task 4 vitest mirror).
3. Lunch off (colleagues' default) → output identical to today's contiguous rows (Task 1 `test_lunch_off_keeps_rows_contiguous`).
4. PC switched on at 11:58 → start 12:00 (rounded up, clamped); at 06:10 → 07:00; a second run the same day keeps the first time (Task 2 `test_record_day_start_*`).
5. Old page/settings without the new keys → saved values unchanged (Task 3 `test_old_page_keeps_start_and_lunch`).

---

### Task 1: Rules and planner

**Files:** Modify `backend/app_rules.py`, `backend/services/planner.py`; tests in `tests/test_rules.py` (+ the planner test file that covers `build_day_plan`, find it with grep).

**Interfaces — Produces:**
- `start_setting() -> int` (minutes); `day_start(day: date) -> int` (recorded PC time when `ACE_START_FROM_PC` on and recorded, else `start_setting()`); `DAY_START_FILE = RUNTIME / 'day_start.json'`.
- `shift_window(day: date | None = None) -> tuple[int, int]` — per Global Constraints (existing callers without a day keep working).
- `lunch_time() -> int | None`.
- `with_lunch(rows: list[tuple[str, str]], lunch: int | None) -> list[tuple[int, str, str]]` — input contiguous per-item rows; output `(item_index, start, end)` with the gap inserted (later rows shifted by 60) or one item split.
- `allocate(...)` and `allocate_natural(...)` gain keyword `start: int | None = None` (default `shift_window()[0]`).
- `validate_day(plan)` enforces the valid-day rules.
- `planner.build_day_plan` uses `start=day_start(day)`, `with_lunch(..., lunch_time())`, `totalHours` = sum of rows; the "final task was extended" warning compares each item's summed rows with its duration.

- [ ] **Step 1: failing tests** — `test_start_setting_defaults_from_shift` (unset + `ACE_SHIFT=9` → 525; unset → 585; `ACE_START=08:30` → 510); `test_window_with_pc_start` (→ (420, 735)); `test_lunch_off_keeps_rows_contiguous`; `test_lunch_goes_at_the_nearest_boundary` (rows 09:45–11:45, 11:45–13:15, 13:15–15:30, 15:30–19:00 with lunch 13:00 → gap 13:15–14:15, later rows +60); `test_lunch_splits_a_task_without_a_boundary` (one row 09:45–19:00 → 09:45–13:00 and 14:00–20:00, both index 0); `test_validate_day_gap_rules` (no gap ok; 45-min gap at 13:00 ok; gap 10:00–11:00 rejected; two gaps rejected; 90-min gap rejected; total counts rows only); `test_build_day_plan_with_lunch` (ticket prefix on both split rows, `totalHours` 09:xx, plan validates).
- [ ] **Step 2: run** `tests/test_rules.py` → FAIL.
- [ ] **Step 3: implement.**
- [ ] **Step 4: run** `tests/test_rules.py`, the planner test file, `tests/test_api.py` → PASS.
- [ ] **Step 5: commit** `feat(rules): own start time and a lunch gap in timesheet rows`.

### Task 2: Day start record and watcher timing

**Files:** Modify `backend/app_rules.py` (record), `backend/daily_watch.py`, `backend/launcher.py`; tests `tests/test_rules.py`, `tests/test_daily_watch.py`, `tests/test_launcher.py`.

**Interfaces — Consumes:** Task 1 `day_start`, `DAY_START_FILE`, `clock`. **Produces:**
- `record_day_start(now: datetime, path: Path = DAY_START_FILE) -> None` per Global Constraints.
- `daily_watch.shift_end(start: str, override: str = '') -> time` (start + 9:15), `catchup_start(start: str) -> time` (start − 0:30); `due_items(now, today, start: str, state, override='')`, `run_once(client, now, today, start: str, state, preferred_agent, override='')` — `start` is `"HH:MM"` (replaces the old shift code).
- Launcher `watch_tick`: calls `record_day_start(now())` first (errors logged), then passes `clock(day_start(today))`.

- [ ] **Step 1: failing tests** — `test_record_day_start_rounds_up_and_clamps` (11:58 → "12:00"; 06:10 → "07:00"; 09:21 → "09:25"; 04:30 → nothing), `test_record_day_start_keeps_the_first_time`, `test_record_day_start_drops_old_days`; daily_watch tests updated to `start` strings (`'08:45'` → evening 18:00, catch-up 08:15; `'09:45'` → 19:00 / 09:15; `'10:30'` → 19:45 / 10:00); launcher test that `watch_tick` records the day start and passes the day's start.
- [ ] **Step 2–4:** run each file → FAIL, implement, PASS.
- [ ] **Step 5: commit** `feat(daily-watch): record when the PC was switched on; time drafts from the day's start`.

### Task 3: Settings, /health, docs

**Files:** Modify `backend/app_settings.py`, `backend/main.py` (`/health`), `CLAUDE.md`, `.claude/skills/testing-daily-watch/SKILL.md`; tests `tests/test_settings.py`, `tests/test_api.py` (or `tests/test_review_api.py` for /health).

**Interfaces — Produces:**
- `SettingsUpdate`: `start: str | None` (pattern `^([01]\d|2[0-3]):[0-5]\d$`, 07:00–12:00 else 422), `startFromPc: bool | None`, `lunch: str | None` (`'off'` or HH:MM 12:00–14:00 in 15-min steps); omitted → unchanged. `read_settings` returns `start` (HH:MM, effective), `startFromPc`, `lunch` (`'off'` or HH:MM). Existing `shift` stays accepted.
- `/health.shift`: `{start, earliest, latest, lunch}` for today (`lunch` null when off).
- `CLAUDE.md`: the timesheet day rules line (first task start, contiguous rows, total) rewritten to the new rules with today's date and the user's request; settings bullet lists `ACE_START`, `ACE_START_FROM_PC`, `ACE_LUNCH`; note the ACE gap risk.

- [ ] **Step 1: failing tests** — save/read round trip of the three settings; invalid start `06:00` → 422; lunch `12:10` → 422; `test_old_page_keeps_start_and_lunch`; `/health.shift.lunch`.
- [ ] **Step 2–4:** FAIL, implement, PASS (`tests/test_settings.py`, `tests/test_api.py`, `tests/test_review_api.py`).
- [ ] **Step 5: commit** `feat(settings): start time, start from PC switch-on, lunch break`.

### Task 4: Frontend

**Files:** Modify `frontend/src/plan.js` (+ `plan.test.js`), `frontend/src/settings.js` (+ `settings.test.js`), `frontend/src/settings.jsx`, `frontend/src/welcome.jsx`, `frontend/src/main.jsx`.

**Interfaces — Consumes:** Task 3 settings keys and `/health.shift`. **Produces:**
- `validation(plans, window)` applies the valid-day rules (one 30–60 min gap within 12:00–15:00; sum 9:00–9:30). `adjustLongDay` trims using the work sum (gaps excluded) and leaves gapped days alone only when they are not over 9:30.
- Settings and welcome: replace the 9/10 radio with **Your start time** (`<input type="time" step="300">`, 07:00–12:00), a checkbox **Start from when my PC is switched on** (help: `ACE Assistant notes the first time it runs each morning and starts that day's timesheet then.`), and **Lunch break** select (`No lunch break`, `12:00` … `14:00` in 15-minute steps; help: `A 60-minute gap in your timesheet. You still get 9 hours of work rows.`). Existing help text about 08:45/09:45 replaced by `Your first row starts at this time.`
- `settings.js` normalise/payload carry `start`, `startFromPc`, `lunch`.

- [ ] **Step 1: failing vitest** — validation: no-gap day ok; 13:00–14:00 gap ok; 10:00 gap error; two gaps error; total counts rows only; settings payload round trip.
- [ ] **Step 2–4:** FAIL, implement, `npm test` PASS, `npm run build` OK.
- [ ] **Step 5: commit** `feat(ui): start time, PC switch-on and lunch break settings; validation with a lunch gap`.
