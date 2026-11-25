# Auto-save tickets from the timesheet, and drop ACE's zero-length rows

Date: 2026-11-25. Status: implemented (feat/auto-save-tickets).

## Why

The user wants the timesheet → ticket loop closed without manual steps: one click on **Create tickets** should end
with every untagged row backed by a saved ACE ticket and tagged `[ASPL-…]`, ready for **Fill in ACE**. ACE also
injects zero-length rows (same start and end time, total 00:00) into the Daily Task Report; the user wants them gone
from the day being filled.

## Decisions (from the user)

| Question | Answer |
|---|---|
| How automatic | One click: **Create tickets** drafts, saves and tags. No review step. |
| Ticket status | `Completed`, unless the task text says the work is still going on → `Open`. |
| Which zero-length rows | Only the unsaved ones ACE injects on page load (`hdnRowId = 0`). Saved rows are never touched. |

## Goals / non-goals

- Goal: Timesheet **Create tickets** → tickets saved in ACE → rows tagged, with no further click.
- Goal: after the app fills a day, no injected zero-length rows remain in that day's ACE draft grid.
- Non-goal: saving the timesheet. Timesheets are still never saved by the app; the user saves each day in ACE.
- Non-goal: auto-creating tickets as soon as an agent draft arrives (rejected: redrafts could create duplicates).
- Non-goal: changing the Ticket ideas / dictated-notes ticket flows. They keep the review step.
- Anti-goal: a duplicate ticket, a ticket for a tagged row, or any change to rows already saved in ACE.

## Approaches considered

1. **Chain the existing steps in the Create tasks tab (chosen).** The `ticketJob` effect in `TaskApp` already drafts
   from `/tasks/from-timesheet`; in auto mode it then answers "completed?" with the rule, ticks every draft and calls
   the existing `send(true)` (`/tasks/create`), which already verifies each field, saves, finds ticket numbers and
   tags the rows through `onLinked`. Reuses every guard (`TaskCreator.saved` against duplicates, `check_drafts`,
   field verification, audit log) and shows each outcome on screen.
2. A new backend endpoint doing draft + save in one call. Same result, but duplicates the frontend's validation and
   outcome display for no gain.
3. Fully automatic on draft arrival. Rejected by the user's choice.

## Design

**Tickets (frontend only, `frontend/src/tasks.jsx` + pure logic in `plan.js`):**
- `stillInProgress(description)` in `plan.js` (with vitest cases): true for phrases such as "still", "in progress",
  "not yet", "pending", "remaining", "needs to be", "will continue", "worked on" (the agent's wording for unfinished
  work). Each draft gets `markDone(task, !stillInProgress(description), statuses)`.
- In the `ticketJob` effect: draft → mark done → all ticked → if `taskIssues` and `completionIssues` are empty, run
  `send(true)` immediately; otherwise stop and show the issues so the user finishes by hand (current screen).
- Everything after that is the current code path: outcomes per ticket, `onLinked` tags the Timesheet rows.
- The Timesheet button text says what will happen: "Create & save tickets".

**Zero-length rows (`backend/app_timesheet.py`):**
- `Timesheets.remove_injected(page)`: while the grid has a row with `hdnRowId == '0'`, start == end and total
  `00:00`, DOM-click that row's `lbtnRemove`, `settle`, `check_date`, re-read the grid and verify the filled rows
  still match the plan exactly (`prefix_matches`, same count). Runs at the end of `fill_one`, before the screenshot.
  On a failed check it stops with a clear message; the filled rows stay.
- Never touches a row with a real `hdnRowId`; never clicks Save.
- Before shipping, one probe on the headless reader (a throwaway page, never saved): Remove one injected row on a
  date that has saved rows, then reload the date and confirm the saved rows and Total Hour are unchanged. Recorded in
  `docs/ace-portal-reference.md` §4.3.

**Rules and docs:** CLAUDE.md "ACE tickets are saved only…" gains the exception for Timesheet → Create tickets;
the user's memory note on ticket saving is updated the same way.

## Left to the builder

Exact phrase list for `stillInProgress`, wording of status messages, and the probe date.
