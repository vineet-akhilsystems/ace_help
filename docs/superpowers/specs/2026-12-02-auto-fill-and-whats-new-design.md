# Fill overdue days by 10:30, and "What's new" — design (small change)

Asked for by the user on 2026-12-01/02: "it should fill yesterday ACE before 11 am morning … if the laptop is on it
should do it" (chosen: fill **and save** without review), and "release the next version; in the settings or somewhere
we should show what I have updated".

## Why
A day left unfilled in ACE can affect salary. The morning catch-up already drafts yesterday, but nothing reaches ACE
until the user reviews and presses Fill. Colleagues also get updates silently; today the app shows only the last
commit's subject after an update.

## Auto-fill decisions
- Setting `ACE_AUTO_FILL` (`'1'` on, **default off**), Settings checkbox **"Fill and save my timesheet myself if it
  isn't done by 10:30"**, help: `Only past days that are still empty in ACE and already have a draft. Needs "Save
  timesheets in ACE automatically".` The box is disabled while auto-save is off. Time `ACE_AUTO_FILL_AT` (default
  `10:30`, `.env` only).
- In each watcher tick, after drafting (`run_once`), when the setting and auto-save are on and the time is ≥ the fill
  time: for the last 3 working days before today (oldest first) that are not done, the launcher calls the backend
  `POST /fill/auto {day}`. The backend re-checks ACE (only `missing`/`failed` days are filled), loads the stored
  agent draft, runs `validate_day`, and fills with `save=True` (the usual verified fill, audit log, zero-length-row
  clean-up, re-read). Laptop switched on after the fill time → draft then fill in the same tick.
- Results → one notification: saved (`Your ACE timesheet for {dates} {was} filled and saved from the draft. You can
  change {it} in ACE.`), invalid draft (`The draft for {dates} breaks the day rules, so it was not filled. Review
  {it} and press Fill.`), not saved after 4 tries (`ACE Assistant could not save {dates} in ACE. Open ACE Assistant
  and fill {it}.`). Busy (409) → stop this tick, count nothing. Already filled / no draft → done quietly.
- Item ids `autofill:<today>:<day>` in `runtime/daily_watch.json` (same done/tries/MAX_TRIES as the other items).
- Never fills today; never touches a day with saved rows (the fill skips those anyway).
- A day the user is working on in the app is left alone: the open page reports only days with edited rows, a fill
  running or waiting to resume, a recording or a draft run (a plan that is only loaded, such as the morning review,
  is not reported, so it is still filled). The backend checks this before reading ACE and answers `in_use` (no try).
  A day still `in_use` 60 minutes after the fill time gets one notice per morning: `{dates} {is} open in ACE
  Assistant with your changes, so {they} {was} not filled automatically. Press Fill when you're done.`
- The switch is disabled while the daily draft ("Draft my day at the end of my shift and catch up on missed days")
  or auto-save is off, since the fill runs in the daily draft's tick and saves through auto-save.

## What's new decisions
- A tracked list `frontend/src/whats-new.js`: `WHATS_NEW = [{date: 'YYYY-MM-DD', title, items: [plain sentences]}]`,
  newest first. Every user-facing release adds an entry (rule added to CLAUDE.md).
- Settings gets a **What's new** section: the latest 5 entries (date, title, bullets).
- The existing "ACE Assistant was updated" note shows the titles of entries listed before the newest entry the person
  last saw (`ace-seen-whats-new` in localStorage = that entry's date and title, next to `ace-seen-version`; an update
  with no stored key shows the latest entry) and a "See what's new" link that opens Settings; with no newer entry it
  keeps today's one-line note.
- Release: merge `feat/daily-auto-draft` into `main` and push; the version number (1.<commits>) goes up by itself.

## Approaches
1. **Chosen — backend endpoint does the fill** (one place with validation, audit and the ACE lock; the launcher only
   decides when). 2. Launcher posts the plan to `/fill` — rejected: validation and the draft lookup would be split.
3. "What's new" from git commit subjects — rejected: commit text is developer wording, not user wording.

## Risk
Fills and saves without the user reading the draft. Mitigations: off by default, only already-empty past days, only
drafts that pass the day rules, the usual verified save, a notification naming each day.

Known limit: only work in this app's open page is seen. A day the user is editing in their own browser (directly in
ACE, not in the app's ACE tab), or a day merely picked in the Timesheet tab with no plan built yet, is not detected
and may be filled and saved from its draft at the fill time. Leave and holidays must be marked on the Dashboard to be
skipped.
