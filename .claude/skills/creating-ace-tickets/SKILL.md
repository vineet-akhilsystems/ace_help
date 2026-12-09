---
name: creating-ace-tickets
description: Use when the user asks to create, draft or fill ACE tickets/tasks (New Task, TaskPageN, ASPL numbers) for their work, or when changing the Create tasks / Ticket ideas ticket flow in this app.
---

# Creating ACE tickets

## Overview

An ACE ticket is created on the New Task form (`/Tasks/TaskPageN.aspx?Mpg=P171`). The user reviews every field
before anything reaches ACE, and ACE gets **saved only for tickets the user ticked and explicitly asked to create**. That includes the Timesheet "Review & create tickets" path (step 6).

## Field values for the user's own work

| Field (ACE id suffix) | Value |
|---|---|
| Task Type (`ddlTaskType`) | `New Requirement` (or `Change/Enhancement`, `Functional`, `Bug` when the work clearly is one) |
| Priority (`ddlPriority`) | `Medium` unless the work says otherwise |
| Client (`ddlTaskClientName`) | `Augastam (New Product)` (ACE text may carry a trailing space; snap to the exact option) |
| Module (`ddlTaskModule`) | `Augastam ai` |
| FRD Nature (`ddlASPLPriority`) | `Medium` (the user calls it "FLD") |
| Status (`ddlstatusset`) | `Open`; `Completed` only when the user answers **yes** to "Have you completed this?" |
| Target date (`RadDateTimePicker1`) | next working day 18:00 (1–3 days for bigger work), `YYYY-MM-DDTHH:MM`. **Never earlier than now:** ACE answers "Target date can not be less than current date" and saves the current time instead. Past work days (`workDate`) are shown to the user only. ACE sets Assigned Date itself on save |
| Effort (`txtEfforts`) | days; from time spent (minutes ÷ 480, min 0.25) or size |
| Keyword (`txtKeyword`) | The name of the issue/work in Title Case, product area + kind, no commas, e.g. `Prescription Print Issue`, **≤ 25 characters** (ACE silently cuts longer text; the guideline's own example "Prescription Printout Issue" is 27). ACE's weekly report groups recurring issues by keyword (ACE ticket guideline, 2026-12-09), so name the same kind of issue the same way |
| Description (`txtNote`) | the field that matters: clear, complete, factual — what, where in the product, what was/must be done. ACE sets no maxLength; the app caps it at 4000 chars |
| Client Remarks (`TextBox1`) | `client_remark`: the client gave none because we raised the work ourselves — New Requirement → "No remarks from the client; this is a new requirement raised from our side." (Bug / other types have their own wording) |
| Employee Remarks (`txtEmployeeRemarks`) | The user's record of work (`employee_remark`): 1–2 short, modest first-person sentences saying plainly what they did — no praise, importance claims or sales words (agent-written from the notes, cleaned by `planner.soften`; fallback "I worked on this for <module> …; the details are in the description."), then, for an issue, `Root cause: …` and `Permanent fix: …` (agent `rootCause` / `permanentFix`, only when the notes say them — never guessed; the ACE guideline asks developers for the RCA and the corrective action, and `guidelineHints` in `plan.js` reminds the user when an issue ticket lacks them), then a status sentence `STATUS_OPEN` / `STATUS_DONE` that `plan.js` `syncStatusNote` swaps when the status changes |
| Assign To (`chlstEmployee` checkbox) | `ACE_ASSIGNEE` (default `Vineet Kukreti`) ticked |

Working days are Monday–Saturday; only Sunday is off.

## Workflow

1. **Check existing tickets first.** Compare the work with the user's assigned tickets (`runtime/tickets_cache.json`,
   or `GET /tickets`). Work an assigned ticket already covers gets no new ticket — report it as "already covered by
   ASPL-…".
2. **Draft** one ticket per distinct piece of work with the values above and show them to the user, with any open
   questions (priority, completed or not).
3. **Wait for the user's review.** They may edit fields and pick some or all tickets.
4. **Create only what they picked**, only after they say to: in the app that is `POST /tasks/create`
   ("Create selected in ACE"); `POST /tasks/fill` ("Fill only") fills and verifies without saving.
5. After Save ACE shows green "Saved" and clears the form, with **no ticket number**. Find the new ASPL number in
   the Assigned list by description (`match_new_tickets`) and report it.
6. **Timesheet → "Review & create tickets"** drafts one ticket per untagged row (`/tasks/from-timesheet`) and opens
   them on Create tasks. Status starts as `Completed` unless `stillInProgress(description)` (`frontend/src/plan.js`)
   says the work is still going on, then `Open`; the user can change anything. Nothing is saved until they press
   "Create selected in ACE". When every row's ticket has its number (`backToTimesheet`), the rows are tagged and the
   app returns to the Timesheet day. (Until 2026-12-08 this saved in one click; the user asked for a review first.)

## Never

- Save a ticket the user didn't select, or save a ticket whose description matches one already saved or in ACE (the duplicate guard in `TaskCreator`
  blocks it). Timesheets are saved only by `/fill` with `ACE_TIMESHEET_AUTOSAVE` on, never from ticket code.
- Re-save a ticket after an unclear result: check the user's Assigned list first, or ACE gets a duplicate.
- Write file names, paths or commit hashes into the description.

## In the code

`backend/app_tasks.py`: `make_task_drafts` (agent drafting, `existingTicket`), `ticket_drafts_for_timesheet`,
`short_keyword`, `TaskCreator.fill(drafts, save)` (`saved` dict prevents duplicates), `match_new_tickets`.
Frontend: `frontend/src/tasks.jsx` (review, pick, create), `frontend/src/ticket-ideas.jsx`, helpers in `plan.js`.
