---
name: testing-daily-watch
description: Use when testing or changing the end-of-shift auto-draft, the morning catch-up, start at sign-in or the review pop-up
---

# Testing the daily watcher

## How the pieces fit

The launcher runs `watch_daily` (`backend/launcher.py`) in a thread; every 5 minutes `watch_tick` asks
`backend/daily_watch.py` (`due_items`, `run_once`) which days are due: today 30 minutes before the day ends (`evening_at`; the end `day_end` is day start + 9:15, +1 h when a lunch break is set, asked 2026-12-01; `ACE_DAILY_WATCH_AT` sets the draft time), and the last 3
working days from day start − 0:30. The day start is `app_rules.day_start` (the start setting, or with
`ACE_START_FROM_PC` the switch-on time the watcher recorded in `runtime/day_start.json`). Each day is checked and drafted through the backend over HTTP. `message()` is
shown with `backend/notify.py`; then `review_day()` picks the day to look at: if `/health` says `pageOpen` the watcher
calls `POST /review` (the page reads `pendingReview`), otherwise it opens `/?review=DATE`. The page
(`frontend/src/main.jsx`, `reviewFromSearch` / `reviewAction` in `agent.js`) loads the stored draft and the user
presses Fill. `daily_wanted()` (login saved and `ACE_REMINDER` on) also decides whether `backend/autostart.py` keeps
the sign-in entry, which runs `ace_assistant.pyw --background` (no browser). State: `runtime/daily_watch.json`.

## Reminders until a past day is filled

After the drafts (and auto-fill), `watch_tick` calls `daily_watch.remind_unfilled`: for each of the last 3 working
days it reads ACE once a slot (`remind_slot`: every 30 min from day start − 0:30 until `FILL_BY` 11:00, then hourly,
none after the shift ends) and reports `remind_draft`/`remind_empty` (before 11:00) or `overdue_draft`/`overdue_empty`
(after), or `partial` (once a day). State items: `remind:<today>:<day>@HH:MM` per slot, `quiet:<today>:<day>` once
a day is filled/leave/partial (no more reads that day), `opened:<today>:<day>` once its review page was opened. Days
the same tick already reported count as reminded. Busy ACE: nothing counted; unreadable ACE: the whole slot is spent
(one sign-in per slot). With no app page open, the first reminder of a day opens `/?review=DAY`; later ones only
notify, and an open page is never switched. Tests: the `remind` tests in `test_daily_watch.py` and `test_launcher.py`.

## Reminders to fill today before the day ends

`daily_watch.remind_today` (asked 2026-12-09): after today's draft (outcome `today_drafted`, "Your day ends at 19:00 …
press Fill before you leave"), each 15-minute slot up to `day_end` reads today once and reports `today_draft` /
`today_empty` while it is still empty, or `partial` once. State: `remind:<today>:<today>@HH:MM`, `quiet:<today>:<today>`
once filled/leave. A busy ACE spends no slot. For a 09:45 start: draft and notice 18:30, reminders 18:45 and 19:00.
Tests: the `today` tests in `test_daily_watch.py` and `test_launcher.py`.

## Auto-fill (opt-in, `ACE_AUTO_FILL`)

After `run_once`, `watch_tick` calls `daily_watch.fill_overdue` when `ACE_AUTO_FILL` and auto-save are both on and the
time is at or past `ACE_AUTO_FILL_AT` (default 10:30; a bad value means 10:30). It asks `POST /fill/auto {day}` for the
last 3 working days (oldest first). The backend re-checks ACE (only `missing`/`failed`), loads the stored draft
(`DraftStore.load`, which applies the day rules; `has_record` tells a rule-breaking draft from none), then
`portal.fill(save=True)`. Answers: `saved`, `filled`, `invalid`, `no_draft`, `not_empty`, `not_saved`, `in_use`; a busy
ACE is 409 and stops the tick. `in_use` (the page reported the day via `/health?page=1&day=…`, checked before any ACE
read, or an open tab of ours) counts no try; 60 minutes after the fill time it gives one `auto_in_use` notice per day
per morning (`inuse:<today>:<day>`). Items `autofill:<today>:<day>` share `done`/`tries`/`MAX_TRIES` with the others;
outcomes `auto_saved`, `auto_invalid`, `auto_failed`, `auto_in_use` join the tick's one notification. `/fill/auto` is a
background poll (it does not keep `app_busy` true). Tests: `tests/test_auto_fill_api.py`
(endpoint, stubbed `scanner.scan_day` / `portal.fill`), plus the auto-fill tests in `test_daily_watch.py`,
`test_launcher.py`, `test_settings.py`.

## Unit tests (repo root, one file at a time)

| File | Covers |
|---|---|
| `tests/test_daily_watch.py` | due items, state, run_once, fill_overdue, message |
| `tests/test_auto_fill_api.py` | `POST /fill/auto` |
| `tests/test_notify_autostart.py` | notifications, Run key / plist / .desktop (stubbed) |
| `tests/test_review_api.py` | `/review`, `/review/seen`, `/health` fields |
| `tests/test_launcher.py` | `watch_tick`, `watch_daily`, `--background` |

Run: `.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests\test_daily_watch.py` (see `verifying-ace-app`).
Frontend: `cd frontend; npm test; npm run build`. Tests must stub the clock, registry and home folder.

## Manual check on Windows

1. In `.env` set `ACE_DAILY_WATCH_AT=HH:MM` a few minutes ahead; delete `runtime\daily_watch.json`.
2. Start from the desktop shortcut; watch `runtime\app.log` for `[daily-watch]` lines.
3. Expect: a notification, then a tab on `/?review=DATE` (or the open tab switching to that day), the draft loaded,
   then press Fill. Remove the setting afterwards.
4. Start at sign-in: Run key `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`, value `ACE Assistant`
   (`reg query` it; its command is `...\pythonw.exe ...\ace_assistant.pyw --background`). Switching the daily draft
   off in Settings removes it at once (an `.env` edit: within a tick); an entry with an old command is rewritten. For autostart only: macOS
   `~/Library/LaunchAgents/com.akhilsystems.ace-assistant.plist`, Linux `~/.config/autostart/ace-assistant.desktop`.
5. macOS: `launchctl print gui/$(id -u)/com.akhilsystems.ace-assistant` shows `state = running`. launchd caches the
   loaded plist, so after it changes run `launchctl bootout gui/$(id -u)/com.akhilsystems.ace-assistant` and
   `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.akhilsystems.ace-assistant.plist` (`kickstart` reruns
   the old definition). To see a crash before the log opens, add a `StandardErrorPath` key for one run.

## Pitfalls

| Symptom | Cause |
|---|---|
| A second tab opens although one is open | the page is not polling `/health?page=1`, so `pageOpen` is false |
| Nothing happens on a re-run the same day | `runtime/daily_watch.json` records the day (4 tries max); delete it |
| Nothing at all | `ACE_REMINDER` off, no saved login, or the old backend is running (no auto-reload) |
