---
name: testing-daily-watch
description: Use when testing or changing the end-of-shift auto-draft, the morning catch-up, start at sign-in or the review pop-up
---

# Testing the daily watcher

## How the pieces fit

The launcher runs `watch_daily` (`backend/launcher.py`) in a thread; every 5 minutes `watch_tick` asks
`backend/daily_watch.py` (`due_items`, `run_once`) which days are due: today at day start + 9:15 (+1 h when a lunch break is set, asked 2026-12-01), and the last 3
working days from day start − 0:30. The day start is `app_rules.day_start` (the start setting, or with
`ACE_START_FROM_PC` the switch-on time the watcher recorded in `runtime/day_start.json`). Each day is checked and drafted through the backend over HTTP. `message()` is
shown with `backend/notify.py`; then `review_day()` picks the day to look at: if `/health` says `pageOpen` the watcher
calls `POST /review` (the page reads `pendingReview`), otherwise it opens `/?review=DATE`. The page
(`frontend/src/main.jsx`, `reviewFromSearch` / `reviewAction` in `agent.js`) loads the stored draft and the user
presses Fill. `daily_wanted()` (login saved and `ACE_REMINDER` on) also decides whether `backend/autostart.py` keeps
the sign-in entry, which runs `ace_assistant.pyw --background` (no browser). State: `runtime/daily_watch.json`.

## Unit tests (repo root, one file at a time)

| File | Covers |
|---|---|
| `tests/test_daily_watch.py` | due items, state, run_once, message |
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

## Pitfalls

| Symptom | Cause |
|---|---|
| A second tab opens although one is open | the page is not polling `/health?page=1`, so `pageOpen` is false |
| Nothing happens on a re-run the same day | `runtime/daily_watch.json` records the day (4 tries max); delete it |
| Nothing at all | `ACE_REMINDER` off, no saved login, or the old backend is running (no auto-reload) |
