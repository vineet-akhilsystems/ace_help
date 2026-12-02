# Fill Overdue Days and What's New Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Past working days still empty in ACE are filled and saved from their draft from 10:30 (opt-in), and users see what changed in each release.

**Architecture:** The launcher's watcher decides when; a new backend endpoint `POST /fill/auto` does the check, validation and verified fill. "What's new" is a tracked frontend list shown in Settings and in the update note.

**Tech Stack:** Python 3.11, FastAPI, pytest; React 19, vitest.

**Spec:** `docs/superpowers/specs/2026-12-02-auto-fill-and-whats-new-design.md` — read it first; its copy strings are exact.

## Global Constraints

- `ACE_AUTO_FILL` `'1'` on, default off; `ACE_AUTO_FILL_AT` default `10:30`; both read with `backend.config.setting()`. Auto-fill also needs `timesheet_autosave()` on.
- Only days before today, last 3 working days (`CATCHUP_DAYS`), ACE status `missing` or `failed`, with a stored agent draft that passes `app_rules.validate_day`.
- Item ids `autofill:<today>:<day>`; `MAX_TRIES` 4; a busy ACE (409 starting `ACE is busy`) stops the tick and counts nothing.
- Notification copy exactly as in the spec, singular/plural like the existing `SENTENCES` (`{s}`, `{is}`, `{it}`; add `{was}` → was/were).
- Every POST sends `X-ACE-Client: 1`; long work must show in `app_busy` (the fill holds `session.lock`, which already counts).
- Backend tests one file at a time: `.venv/bin/python -m pytest -q -p no:cacheprovider tests/<file>.py`. Known baseline failures in this worktree (folder name / macOS): test_activity_gatherer, test_agent_context, test_agent_drafts (1), test_browser_fill, test_safe_fs, test_ticket_ideas, test_work_context, 2 Windows-only test_launcher tests.
- Tests never touch ACE or the real PC (stub `portal.fill`, `check_day`, the draft store).
- No text under 12 px; spacing 4/8/12/16/24/32/40 px; plain, modest copy.

## Review Focus

1. The user filled the day themselves at 10:20 → at 10:30 auto-fill sees `filled` and does nothing (Task 1 `test_auto_fill_skips_filled_day`).
2. Draft under 9 hours or with an overlap → not filled, "breaks the day rules" notice once (Task 1 `test_auto_fill_invalid_draft`).
3. Auto-save off but auto-fill on → nothing is filled (Task 1 `test_auto_fill_needs_autosave`).
4. Laptop on at 12:00 with yesterday undrafted → draft and fill in the same tick (Task 1 launcher test).
5. Update from a version with no newer What's new entry → the old one-line note, no empty list (Task 2 vitest).

---

### Task 1: Backend auto-fill

**Files:** Modify `backend/main.py` (endpoint), `backend/app_settings.py` (`autoFill` key), `backend/daily_watch.py`, `backend/launcher.py`, `CLAUDE.md` (the "Timesheets are saved by the app only when…" rule gets the auto-fill exception with the date and the user's words; settings list gains `ACE_AUTO_FILL`, `ACE_AUTO_FILL_AT`), `.claude/skills/testing-daily-watch/SKILL.md`. Tests: `tests/test_daily_watch.py`, `tests/test_launcher.py`, `tests/test_settings.py`, `tests/test_review_api.py` (or a new `tests/test_auto_fill_api.py`).

**Interfaces — Produces:**
- `POST /fill/auto` body `{day: date}` → `{status: 'saved'|'filled'|'invalid'|'no_draft'|'not_empty'|'not_saved', message}`; 409 with `busy_message` while ACE is busy; refuses (422) a day ≥ today. `saved` only when `portal.fill(..., save=True)` reports the day saved; `filled` when auto-save is off.
- `app_settings`: `SettingsUpdate.autoFill: bool | None` (omitted → unchanged) → `ACE_AUTO_FILL`; `read_settings()['autoFill']`.
- `daily_watch.fill_overdue(client, now, today, state, at: time) -> list[Outcome]` with kinds `auto_saved`, `auto_invalid`, `auto_failed`; `BackendClient.auto_fill(day) -> dict | None` (`{'status': 'busy'}` on a busy 409, None when unreachable); `SENTENCES` gain the three spec sentences. `review_day` also returns `auto_invalid` days.
- Launcher `watch_tick`: after `run_once`, when `ACE_AUTO_FILL` and auto-save are on, calls `fill_overdue(..., time.fromisoformat(setting('ACE_AUTO_FILL_AT', '10:30')))` (bad value → 10:30), merges its outcomes into the one notification.

- [ ] **Step 1: failing tests** — endpoint: saved path (stub `portal.fill` returns `{'days': [{'status': 'saved'}], 'saved': True}`), invalid draft, no draft, day already filled, today refused, busy 409. daily_watch: before 10:30 nothing; 10:30 fills oldest first; `test_auto_fill_skips_filled_day`; `test_auto_fill_invalid_draft` (done after one notice); unreachable counts tries and gives `auto_failed` at 4; busy stops. Launcher: `test_auto_fill_needs_autosave`; setting off → no call; same tick drafts then fills; bad `ACE_AUTO_FILL_AT` → 10:30. Settings: `autoFill` round trip, omitted unchanged. Messages: singular and plural for each new kind.
- [ ] **Step 2: run** each file → FAIL.
- [ ] **Step 3: implement.**
- [ ] **Step 4: run** each file → PASS (baseline failures only).
- [ ] **Step 5: commit** `feat(daily-watch): fill and save overdue days from their draft by 10:30 (opt-in)`.

### Task 2: Frontend — auto-fill switch and What's new

**Files:** Create `frontend/src/whats-new.js` (+ `whats-new.test.js`); modify `frontend/src/settings.js` (+ test), `frontend/src/settings.jsx`, `frontend/src/main.jsx` (update note), `CLAUDE.md` (rule: every user-facing release adds a `WHATS_NEW` entry; mention the file in the frontend section).

**Interfaces — Consumes:** Task 1 `autoFill` in `GET/POST /settings`; `/health.version` `{number, date, commit, note}`. **Produces:**
- `WHATS_NEW` (newest first). First entry dated `2026-12-02`, title `Timesheets that fill themselves`, items (plain, modest, one sentence each): the daily draft after your day ends and the morning check of missed days, with a notification that opens the day; your own start time or start from when the PC is switched on; an optional 60-minute lunch break; filling and saving past empty days by 10:30 when you switch it on; this What's new list.
- `newEntries(list, seenDate) -> entries` (dated after `seenDate`; none when `seenDate` is empty).
- Settings: the auto-fill checkbox (copy from the spec) disabled while auto-save is off; a **What's new** section with the latest 5 entries.
- Update note: when `newEntries` is non-empty, `ACE Assistant was updated to version {number}.` + the entry titles + a `See what's new` button that opens Settings; else today's note. `ace-seen-version-date` stored with try/catch next to `ace-seen-version`.

- [ ] **Step 1: failing vitest** — `newEntries` (older/equal/newer dates, empty seen date), settings payload `autoFill`, the update note falls back with no new entries.
- [ ] **Step 2–4:** FAIL, implement, `npm test` PASS, `npm run build` OK.
- [ ] **Step 5: commit** `feat(ui): auto-fill switch and a What's new list`.
