# No Duplicate Tickets Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:subagent-driven-development. Steps use `- [ ]`.

**Goal:** The app never saves a second ACE ticket whose description is the same as a ticket it already saved or a ticket already known in ACE.

**Why (user, 2026-11-28):** "make sure we are [not] create duplicate tickets <same description> .. make sure that this logic should be there". Today `TaskCreator` dedupes only by a fingerprint of the whole draft (`draft_key`), so the same description with any other field changed (target date, priority, status) is saved again, and existing ACE tickets are never consulted.

**Architecture:** One guard inside `TaskCreator.fill_one` (backend/app_tasks.py), used by every save path: Create tasks (`/tasks/create`), Timesheet "Create & save tickets" (same endpoint), and Ticket assignment (`AssignService` → `assigner.fill(save=True)`).

## Global Constraints

- "Same description" = equal after `description_key(text)`: `re.sub(r'\W+', ' ', normalize(text)).strip().casefold()` — the same key `match_new_tickets` uses (move it to a module-level `description_key` and reuse it there). A known ACE ticket whose key is ≥ 40 characters also matches when the draft's key starts with it (the Assigned grid shortens long descriptions) — same rule as `match_new_tickets`.
- New status `duplicate`; result carries `ticket` = the existing number (or None when the earlier save had no number) and message `Not created: a ticket with the same description already exists as {ticket}.` (or `... already exists (saved earlier by this app; number not known).` when None).
- The guard runs only when `save=True`, before any ACE page is opened for that draft. Fill-only (`/tasks/fill`) is unchanged.
- Never touch the real ACE portal in tests. Python `.\.venv\Scripts\python.exe`, tests one file at a time with `-p no:cacheprovider`. Do not commit. Edit tool for backslashes.

## Task 1: Description guard, shared saved-ticket record, callers and UI

**Files:** `backend/app_tasks.py`, `backend/main.py` (`/tasks/create`), `backend/app_assign.py` (result handling), `frontend/src/*` (Create tasks result card; Timesheet "Create & save tickets" tagging), tests `tests/test_tasks.py`, `tests/test_assign.py` (+ vitest if frontend logic is added to plan.js / a .js module).

- [ ] **Failing tests first** (record RED):
  - `test_same_description_is_not_saved_twice`: a draft saved (stub the page work as existing tests do), then a second draft with the same description but a different target date/priority → status `duplicate`, ticket = first number, Save not clicked again.
  - `test_description_matches_ignore_case_spacing_punctuation`: "Fixed the OCR upload." vs "fixed  the ocr upload" → duplicate.
  - `test_known_ace_ticket_blocks_save`: `fill(..., known=[Ticket(ticket='ASPL-175450', description=<same text>)])` → `duplicate` with ASPL-175450; and a known ticket whose description is a ≥40-char prefix of the draft's → duplicate; a short (<40) prefix → not.
  - `test_two_same_drafts_in_one_batch_create_one_ticket`.
  - `test_saved_record_is_shared_between_creators`: two `TaskCreator` instances on the same `saved_file`; one saves; the other then refuses the same description (the record is re-read from disk before checking and merged before writing, so neither instance overwrites the other's entries).
  - `tests/test_assign.py`: a sheet row whose description matches → no ticket created, the row is recorded in the ledger with status `duplicate` and the existing number (so later runs skip it), and that number is written to the sheet like a created ticket's number.
- [ ] **Implement:**
  - `TaskCreator.fill(drafts, save=False, proceed=None, close_saved=False, known=())` → `fill_one(index, draft, save, known)`. `known` = iterable of `Ticket`-like objects with `.ticket` and `.description`.
  - Saved record (`tasks_saved.json`, fingerprint → result) also stores `descriptionKey` in each result. `remember_saved` re-reads the file, merges, writes. The duplicate check re-reads the file first. Existing entries without `descriptionKey` are ignored by the description check (fingerprint check unchanged).
  - In `fill_one`, when `save` and the fingerprint is not already saved: if a saved record or a `known` ticket matches the description → return `{index, keyword, status:'duplicate', ticket, message}` and audit `task_duplicate` (submitted False). Both `saved` and `unconfirmed` earlier results block (an unconfirmed Save may have created it).
  - `/tasks/create`: pass `known=` the user's tickets (`portal.ticket_cache` and/or `optional_tickets()[0]`, whichever main.py already uses for the user's own tickets).
  - `app_assign.py`: pass `known=` nothing new is required (the assign account's tickets are in the shared saved record); treat `duplicate` results as above (ledger entry with status `duplicate` + ticket; number written to the sheet when present; never retried).
  - Frontend: show `duplicate` results clearly ("Duplicate — already exists as ASPL-…"); the Timesheet "Create & save tickets" flow tags the row with the existing number when a duplicate carries one. Keep logic in a .js module with a vitest test if it's more than a label.
- [ ] **Verify:** `tests/test_tasks.py`, `tests/test_assign.py`, `tests/test_api.py`, `tests/test_planner.py` (separately); `cd frontend; npm test; npm run build`.
