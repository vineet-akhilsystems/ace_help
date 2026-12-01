# Daily auto-draft at shift end, with next-morning catch-up — design

Asked for by the user on 2026-12-01: "after 7 pm it will automatically pop my screen and draft me for that day … if not
filled, next when they start, the first thing will be filling it … otherwise my salary may be affected."
Approach 1 (a watcher in the launcher) and cross-OS scope A were chosen by the user in the conversation.

## Why
A working day with nothing saved in ACE can cost salary. Today the app only shows a tray reminder about the last
working day, an hour into the shift, and only if the user started the app by hand. The user wants the app to make the
day's draft by itself and put it in front of them, every working day, so filling ACE is one review and one click.

## What the user sees
1. **Evening.** At the end of their shift (18:00 on the 9 am shift, 19:00 on the 10 am shift, from `ACE_SHIFT`), if
   today is a working day and is not filled in ACE, the app drafts today in the background with the user's AI helper.
   Only when the draft is finished does a notification appear — "Your ACE timesheet for Mon 01 Dec is drafted. Review
   it and press Fill." — and the app opens in the browser on the Timesheet tab with that date's draft loaded.
2. **Next morning / next start.** The app starts by itself when the user signs in to the PC (quietly, in the tray, no
   browser). If a recent working day is not filled, it drafts that day (if no draft exists yet), then notifies and
   opens the app on it, as above.
3. **Review and Fill.** The user reads and edits the rows and presses Fill. Fill fills ACE, checks every row and — with
   "Save timesheets in ACE automatically" on (it is on for this user) — saves and re-reads the day. This is the
   existing Fill; nothing about filling or saving changes.

## Goals
- Every working day gets a finished draft and a prompt to review it, without the user starting anything.
- A missed day is caught the next time the PC/app starts, before anything else.
- The draft is complete before the user is interrupted; no "drafting…" pop-ups.
- The watcher logic and start-at-login work on Windows, macOS and Linux; shipped and tested on Windows now.

## Non-goals
- Saving in ACE without the user's review. Fill stays a user click; saving still follows `ACE_TIMESHEET_AUTOSAVE`.
- Making the whole app (installer, launcher splash, Outlook reads, `start.ps1`) run on macOS/Linux. Separate project.
- Drafting when the PC is off or asleep at shift end — the morning catch-up covers that.

## Anti-goals (a failure even if it "works")
- A browser tab popping up while the user is mid-way through something with nothing to review (no draft, day already
  filled, on leave).
- The same day prompted again and again in one day, or redrafted over the user's edits.
- Browser windows or agent runs started by developer runs of `backend.run` or by tests.
- A self-update restart cutting off a background draft.

## Approaches (user picked 1)
1. **Chosen — a daily watcher thread in the launcher** that talks to the backend over HTTP, replacing
   `watch_reminders`. Runs only in the real app (not dev runs/tests); its HTTP calls make `app_busy` true, so the
   self-update waits; logic in an OS-neutral module.
2. A timer in the backend's `lifespan` (like Ticket assignment) — rejected: fires in dev runs and needs its own busy
   flag.
3. OS scheduled jobs (Task Scheduler / launchd / cron) at shift end — rejected: three schedulers to install, update on
   shift change and remove; still needs the morning catch-up.

## Design

### New module `backend/daily_watch.py` (no Windows-only imports)
Pure decisions, unit-tested with a fake clock and fake backend:
- `shift_end(shift) -> time`: 18:00 for `'9'`, else 19:00.
- `days_to_check(now, shift, state) -> list[(date, slot)]`:
  - `evening`: today, when today is a working day and `now >= shift_end` and the evening slot for today is not done.
  - `catch-up`: the last **3** working days before today (oldest first). Due once per calendar day, on the first
    tick at or after **30 minutes before the shift start** (08:15 / 09:15), whether the app was just started at
    sign-in or kept running overnight (ticks continue after sleep/wake, so the first tick after waking counts). Never
    due between midnight and that time, so a PC left on overnight is not prompted with nobody there. *(Builder-check
    answer, my call.)*
  - Days use `app_rules.is_working_day`; "today" is `app_rules.today_ist()`; the clock time is local time (users are in
    India, where both agree).
- `run_once(client, now, state)` for each due day, in order:
  1. `POST /status/check-day`. `filled` / `leave` / `weekend` → mark done, nothing shown. ACE busy or unreachable
     (`None` / HTTP error / `unchecked`) → leave not done, try on a later tick (at most 4 tries per day per slot, as
     the reminder does today). When the 4th try fails: mark done and notify "ACE Assistant could not check
     {Mon 01 Dec} in ACE (sign-in or network). Open ACE Assistant to check it." — no draft, no tab. *(My call: a
     missed day is never silent, but no agent run on a guess.)*
  2. `partial` (some hours already saved): no draft — Fill skips days with saved entries and `skip_reason` skips
     drafting them. Notify "{Mon 01 Dec} is only partly filled in ACE. Finish it in ACE." and open nothing.
     *(My call.)*
  3. `missing` / `failed`: if `GET /agent/drafts` already lists a draft for that date → skip drafting.
     Otherwise pick the agent (`AGENT_DEFAULT` if installed and verified, else the first installed and verified from
     `GET /agent/agents`) and run `POST /agent/draft-stream` for that one date, reading the stream to the end.
  4. Outcome → message (one notification per watcher run, listing every day it found):
     - draft ready: "Your ACE timesheet for {Mon 01 Dec} is drafted. Review it and press Fill."
     - no AI helper / every agent failed: "{Mon 01 Dec} isn't filled in ACE. Open ACE Assistant and type or speak
       your day." (today's reminder text)
     - no work found: "No work was found for {Mon 01 Dec}. If you were on leave, mark it on the Dashboard; otherwise
       type or speak your day."
  5. Mark the (date, slot) done, then notify and open the app on the earliest day that needs the user.
- State in `runtime/daily_watch.json`: `{"<date>": {"evening": "<iso time done>", "catchup": "<iso date checked>",
  "tries": {...}}}`, entries older than 14 days dropped. Replaces `runtime/reminder.json` (ignored if present).
- Tick every 5 minutes (`pause(server, 300)`), first tick 60 s after the server is up.

### Opening the app on the day
- `open_review(url, day)`: `webbrowser.open(f'{url}/?review={day}')` — works on every OS.
- If an app page is already open (the page's `/health` poll was seen in the last 180 s; backend keeps
  `last_page_poll`), do not open a second tab. Instead the watcher calls `POST /review {day}`; the backend keeps it as
  `pendingReview` and `/health` returns it until the page acknowledges it (`POST /review/seen`).
- Review on the page (both paths: `?review=YYYY-MM-DD` on load, or `pendingReview` from the health poll): switch to the
  Timesheet tab and that date and load the stored draft with `GET /agent/drafts/{day}` **regardless of the
  `ace.agentDraftsSeen` marks** (the evening draft may already have been seen). If that date has unsaved edits on the
  Timesheet tab, or a Fill is running, show the existing "A new draft … Load it?" notice instead of replacing the rows.
  Remove `?review=` from the address with `history.replaceState`. The decision logic goes in `plan.js` with vitest
  tests. *(Builder-check answer, my call.)*

### Notifications, per OS (`backend/notify.py`)
- Windows: the tray icon's `icon.notify` (as today).
- macOS: `osascript -e 'display notification "…" with title "ACE Assistant"'`.
- Linux: `notify-send "ACE Assistant" "…"` when present, else nothing.
- Any failure is logged to `runtime/app.log` and ignored; the browser tab is the main signal.

### Start at sign-in, per OS (`backend/autostart.py`)
- `enable()` / `disable()` / `is_enabled()`, called by the launcher on start and when the setting changes:
  - Windows: `HKCU\Software\Microsoft\Windows\CurrentVersion\Run` value `ACE Assistant` =
    `"<repo>\.venv\Scripts\pythonw.exe" -m backend.launcher --background` (via `winreg`; working directory comes from
    `-m` resolution, so the launcher `chdir`s to `ROOT` first).
  - macOS: `~/Library/LaunchAgents/com.akhilsystems.ace-assistant.plist`, `RunAtLoad`, `WorkingDirectory` = repo.
  - Linux: `~/.config/autostart/ace-assistant.desktop`.
- Written by the launcher (not only the installer) so colleagues' existing installs get it on their next update.
- `--background`: the launcher starts as usual (update/build, server, tray) but does not open the browser; the splash
  still shows only while it updates. If another launcher already runs, a `--background` start does nothing.

### Setting
- One switch replaces "Remind me…" (`ACE_REMINDER`, same key so colleagues keep their choice, default on): **"Draft my
  day at the end of my shift and catch up on missed days"**, help text: "ACE Assistant starts when you sign in. After
  your shift it drafts the day with your AI helper and opens it for you to review. Nothing is saved in ACE until you
  press Fill." Turning it off also removes the start-at-sign-in entry. Shown in Settings and the welcome screen where
  the reminder checkbox is today.
- Needs a saved ACE login, like the reminder (`reminder_wanted`).

### Launcher changes
- `watch_reminders` and its helpers are replaced by a thread running `daily_watch` (keep `last_working_day` if still
  used). Started only when `watch` is true, i.e. in the real app.
- On start: `autostart.enable()` or `disable()` per the setting; failures logged, never fatal.

### Busy / self-update
- The watcher's draft is a long `/agent/draft-stream` request; `planning_lock` is held while it runs, so `app_busy` is
  true and the self-update waits. The `/status/check-day` call holds `session.lock`. No new busy flag is needed.
- If the user is already using ACE (lock held), `check-day` raises busy → try on a later tick.

### Rules
- `CLAUDE.md`: under the launcher paragraph, describe the daily watcher, `--background`, autostart and
  `runtime/daily_watch.json`; the saving rules do not change.

## Testing
- `tests/test_daily_watch.py`: due-slot logic (before/after shift end, both shifts, Sunday, Monday catch-up reaching
  Saturday, once per day, retries capped), outcome → message, "draft already exists" skips drafting, no agent →
  reminder text. Fake HTTP client; never real ACE or agents.
- `tests/test_autostart.py`: the file/registry content per OS with a temp home and a fake `winreg`.
- `tests/test_launcher.py`: the reminder tests updated to the watcher; `--background` does not open the browser.
- Frontend: `?review=` parsing in `plan.test.js`; build passes.
- Manual on Windows: set the shift end a few minutes ahead (test hook: `ACE_DAILY_WATCH_AT=HH:MM` overrides the shift
  end, read via `setting()`), confirm draft → notification → tab on that date → Fill.

## Left to the builder
- Exact SSE reading code in the launcher (stdlib `urllib`, line by line, long timeout ~20 min).
- Where `last_page_poll` is recorded (the existing request middleware is the natural place).
- Wording polish of the Settings help text within the plain, modest voice.
