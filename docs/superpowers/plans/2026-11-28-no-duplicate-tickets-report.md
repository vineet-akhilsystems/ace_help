# No Duplicate Tickets: Implementation Report

Status: DONE_WITH_CONCERNS (all tests green; the concerns below are about behaviour choices, not failures)

## What changed

### backend/app_tasks.py
- `description_key(text)` (line 357): module-level key, `re.sub(r'\W+', ' ', normalize(text)).strip().casefold()`.
- `same_description(listed, wanted)` (line 362): equal keys, or a listed key of 40+ characters that the draft key
  starts with. An empty listed key never matches.
- `match_new_tickets` (line 368) now uses these two helpers instead of its inner `key()`. Its behaviour is the same,
  except that an empty ACE description no longer matches an empty draft description.
- `TaskCreator.reload_saved()` (line 437): merges `tasks_saved.json` from disk into memory (`{**disk, **memory}`).
- `remember_saved` re-reads the file (via `reload_saved`), merges, then writes, so `creator` and `assigner` no longer
  overwrite each other's entries.
- `duplicate_of(draft, known)` (line 550): re-reads the record, then collects earlier tickets whose `descriptionKey`
  equals the draft's key (both `saved` and `unconfirmed`), plus `known` tickets matched by `same_description`.
  It returns `[number]`, choosing the first match that has a number, or `[None]`. When nothing matches it returns None.
- `fill_one(index, draft, save=False, known=())`: the fingerprint check is unchanged. Then, only when `save`, a
  description match returns `{index, keyword, status: 'duplicate', ticket, message}` before any ACE page is opened,
  and audits `task_duplicate` (submitted False). The messages are exactly the ones in the plan.
- Each saved/unconfirmed result is now stored with `descriptionKey` (line 596). Older entries without it are ignored
  by the description check.
- `fill(..., known=())` (lines 618, 626) passes `known` (as a list) to every `fill_one`.

### backend/main.py
- `/tasks/create` (line 257): `mine = optional_tickets()[0]`, and `creator.fill(drafts, save=True, known=mine)`.
  `known` (the list of numbers used by `match_new_tickets`) now comes from the same list. Before, it came from
  `portal.ticket_cache or []`. Now the cached file is loaded when the in-memory cache is empty.

### backend/app_assign.py
- Ledger loop (line 237): `duplicate` results are recorded like `saved`/`unconfirmed`, with status `duplicate` and
  the existing number. `pending` already includes every result that has a ticket, so the existing number is written to
  the sheet. The ledger key then blocks any retry, from `create` (the "already got" error) and from runs.

### Frontend
- `frontend/src/tasks.jsx:110`: `finished` includes `duplicate`, so a duplicate is never sent again.
- `frontend/src/tasks.jsx:326`: badge reads "Duplicate — already exists as ASPL-…" (or "Duplicate — already exists").
- The Timesheet "Create & save tickets" flow (`sendNow`) already tags the row with any result that carries a `ticket`,
  so a duplicate's existing number tags the row. No change was needed.
- `frontend/src/ticket-assign.jsx:191`: `done` includes `duplicate`. Line 438-440: badge reads "Duplicate — already
  exists as …". In the run history, lines in the `failed` list now also show the sheet write message.
- These are label and list changes only, so no new .js module or vitest test was added.

### Tests
- `tests/test_tasks.py` (new, from line 280): helper `stub_creator` (fakes open_form/fill_page/read_values/
  save_page/differences and patches `RUNTIME` to tmp_path) and `create`. New tests:
  `test_same_description_is_not_saved_twice` (311), `test_description_matches_ignore_case_spacing_punctuation` (321),
  `test_known_ace_ticket_blocks_save` (328), `test_two_same_drafts_in_one_batch_create_one_ticket` (342),
  `test_saved_record_is_shared_between_creators` (349), `test_duplicate_of_a_save_without_a_number_says_so` (363).
- `tests/test_tasks.py::test_one_failed_ticket_does_not_stop_the_rest`: the stub `one()` now accepts `known=()`,
  because of the new `fill_one` signature.
- `tests/test_assign.py::test_a_row_whose_description_already_has_a_ticket_gets_that_number` (174): uses the real
  `TaskCreator` (no page is opened). The test checks four things: the row is recorded as `duplicate` in the ledger
  with ASPL-175450; that number is written to K2; a second create raises "already got ASPL-175450"; and a Run now
  creates nothing.

## RED (before the implementation)

```
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/test_tasks.py
FAILED tests/test_tasks.py::test_same_description_is_not_saved_twice - AssertionError: assert ('saved', 'ASPL-175002') == ('duplicate', 'ASPL-175001')
FAILED tests/test_tasks.py::test_description_matches_ignore_case_spacing_punctuation - (same: saved as ASPL-175002)
FAILED tests/test_tasks.py::test_known_ace_ticket_blocks_save - TypeError: TaskCreator.fill() got an unexpected keyword argument 'known'
FAILED tests/test_tasks.py::test_two_same_drafts_in_one_batch_create_one_ticket - At index 1 diff: ('saved', 'ASPL-175002') != ('duplicate', 'ASPL-175001')
FAILED tests/test_tasks.py::test_saved_record_is_shared_between_creators - AssertionError
FAILED tests/test_tasks.py::test_duplicate_of_a_save_without_a_number_says_so - AttributeError: module 'backend.app_tasks' has no attribute 'description_key'
6 failed, 19 passed, 1 warning in 1.48s

.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/test_assign.py
FAILED tests/test_assign.py::test_a_row_whose_description_already_has_a_ticket_gets_that_number - AttributeError: ... no attribute 'description_key'
1 failed, 19 passed, 1 warning in 1.44s
```

The RED output shows the stubs worked: the second draft really was "saved" again as ASPL-175002.

## GREEN (each file run on its own)

```
tests/test_tasks.py        : 25 passed, 1 warning in 1.06s
tests/test_assign.py       : 20 passed, 1 warning in 1.22s
tests/test_api.py          : 7 passed, 1 warning in 1.00s
tests/test_planner.py      : 7 passed in 0.20s
tests/test_assign_rules.py : 6 passed in 0.16s
frontend npm test          : 5 files, 84 tests passed
frontend npm run build     : built in 1.15s
```

The warning is the existing Starlette `httpx` deprecation notice. No test touches the real ACE portal or `runtime/`:
the new tests patch `app_tasks.RUNTIME` to tmp_path.

## Self-review

- The guard sits in `fill_one`, so all three save paths go through it: Create tasks, Timesheet "Create & save tickets"
  and Ticket assignment (manual and timer). It runs only when `save=True`, and before `open_form`. Fill-only is
  unchanged.
- The fingerprint check still comes first, so a retry of the exact same draft still returns its earlier result
  ("Already saved in ACE; not saved again.").
- Both `saved` and `unconfirmed` earlier results block a new save.
- `known` is used only by `/tasks/create`. The assignment path relies on the shared record, as the plan says.
- The plan's fallback message wording is used.

## Concerns

1. **Ticket assignment: identical sheet descriptions across rows.** Two sheet rows with the same Description text
   (for example a generic "UI issue" for two different people) now get one ticket. The second row is marked
   `duplicate`, and the first row's number is written into it. This is what "same description → no second ticket"
   means, but it may not be what the user expects for different assignees. Sheet descriptions usually carry an
   "[Assigned by …]" suffix, which helps only when that differs.
2. In a Ticket assignment run record, `duplicate` results are listed under `failed`, so the run line reads
   "1 failed". The message itself says why: "Not created: … already exists as ASPL-…", and it is followed by the
   sheet write result. A separate `duplicate` list would need a frontend change for older records, so it was left out.
3. When ACE shows no number and `/tasks/create` finds it afterwards with `match_new_tickets`, the saved record still
   keeps `ticket: None`. A later duplicate then says "number not known" unless the user's cached Assigned tickets
   (`known`) also contain it. When both match, the version with a number is preferred.
4. The Timesheet link notice still says "Tagged N tasks with your new tickets" when the number came from a duplicate.
5. The backend has no auto-reload, so the user must restart it for this to take effect.

---

# Fix round 1

Status: DONE_WITH_CONCERNS. Round-0 concerns 2 and 3 are resolved by this round.

## Changes

### backend/app_tasks.py
- **1. Save click recorded before it happens.** `save_page(page, before_click=None)` (572) calls `before_click()`
  (586) after the blank-form check and just before the click. In `fill_one`, `before_click` (623) records
  `{status: 'unconfirmed', ticket: None, descriptionKey, assignee}` under the draft fingerprint. The real result
  overwrites it after the save. Any `PortalError`/`PlaywrightError` after the click (`if clicked:`, 663) now returns
  `unconfirmed` with `Save was clicked but ACE did not confirm it. Check ACE before trying again.` and audits
  `task_save_unconfirmed` (submitted True). The session-expired-after-save case is also covered here; its detail
  goes to the audit log.
- **2. Numbers found later are written back.** `record_number(description, ticket, assignee=None)` (485) sets
  `ticket` on entries with the same `descriptionKey` (and the same person, when an assignee is given) whose ticket is
  None. `reload_saved` (461) merges as follows: the file wins over this instance's in-memory copy, except that an
  in-memory entry with a number is never replaced by a file entry without one. So a stale None never overwrites a
  number.
- **3. Narrower prefix rule for the guard.** `same_description(listed_text, wanted)` (363) takes the raw listed
  description. Equal keys always match. A prefix matches only when the raw text ends with `...` or `…`, its key has
  40+ characters, and `wanted.startswith(listed + ' ')`. `match_new_tickets` again has its original inline rule,
  unchanged except that it uses `description_key`.
- **4. Assignee for Ticket assignment.** Every saved entry stores `assignee` (`assignee_for(draft)`).
  `duplicate_of(draft, known, match_assignee)` (599) and `fill(..., known=(), match_assignee=False)` (675): with
  `match_assignee`, a saved entry must have the same person (`same_person`, 379: case, spacing and punctuation
  ignored). A known Sent ticket must have the same `assignedTo`, or an empty one. Own work keeps the
  description-only rule.
- Minor: `duplicate_message(ticket)` (374) is shared with app_assign.
- **Minor: safe file writes.** `write_saved` (471) writes `tasks_saved.json.tmp`, then calls `os.replace`.
  `load_saved` (447): an unparseable file is renamed to `tasks_saved.json.bak-YYYYmmdd-HHMMSS` and never
  overwritten.

### backend/main.py
- `/tasks/create` (270): calls `creator.record_number(description, ticket)` for each number found by
  `match_new_tickets`.

### backend/app_assign.py
- `_create` (219): the Sent list is read once before the fill. It is passed as `known=sent` with
  `match_assignee=True`; its numbers are still used as `known` for `match_new_tickets`.
- 236: each found number goes to `record_number(..., assignee)`. A `duplicate` result in the same batch with no
  number, the same description key and the same person gets that number and message (242). It is then recorded in
  the ledger and written to the sheet with the rest.
- Run record (362, 417): a new `duplicate` list. Duplicates are no longer counted under `failed`.

### Frontend
- `tasks.jsx:261-263`: the card badge now shows "Duplicate — already exists as ASPL-…" in the `skip` style,
  instead of a red "Check ACE".
- `ticket-assign.jsx:319-321`: the run line adds "N already had a ticket" and lists `(r.duplicate || [])` entries
  with their sheet message, so older run records without the key still render. The `failed` lines are back to the
  message only.

### Tests
- `tests/test_tasks.py`. The `stub_creator` save stub now calls `before_click()` and can return no number
  (`first=None`) or raise after the click (`fail_after_click`). The fake page has `close()`. The stub in
  `test_one_failed_ticket_does_not_stop_the_rest` accepts `match_assignee`. In `test_known_ace_ticket_blocks_save`,
  the shortened known description now ends in "…".
- New tests in `tests/test_tasks.py`:
  - `test_error_after_the_save_click_is_unconfirmed_and_blocks_a_retry` (379)
  - `test_a_full_listed_description_is_not_a_prefix_of_a_longer_one` (388): "…wrong password" vs "… on the mobile
    app" is saved; the same text ending in "..." blocks; a cut mid-word does not block
  - `test_found_number_is_kept_for_later_duplicates` (403): through `/tasks/create`
  - `test_a_stale_copy_never_drops_a_ticket_number` (418)
  - `test_own_work_duplicate_is_by_description_only` (428)
  - `test_assignment_duplicate_needs_the_same_person` (435)
  - `test_an_unreadable_saved_record_is_kept_aside` (444)
- `tests/test_assign.py`. `FakeCreator` accepts `known` and `match_assignee` and has `record_number` and
  `assignee_for`. The round-0 duplicate test's seeded entry now carries `assignee`. New: `real_creator` helper (204:
  the real guard, no number on Save, saved tickets appear in the Sent list), and three tests:
  - `test_same_description_for_two_people_gets_two_tickets` (221)
  - `test_a_duplicate_in_the_same_batch_gets_the_number_found_for_it` (231): K2 and K3 both get ASPL-190001;
    ledger `[(2, saved), (3, duplicate)]`
  - `test_a_ticket_in_the_sent_list_for_the_same_person_is_not_created_again` (243)

## TDD note (honest)
I implemented the `app_tasks.py` changes for items 1, 3 and 4, the merge and the backup before writing their tests.
To make up for it, I ran a mutation check on each of those guards. The script was in the session scratchpad: it
changed one line in `app_tasks.py`, ran the matching test, then restored the file. Line endings were checked
afterwards. Every mutation was caught:

```
unconfirmed after click: CAUGHT (1 failed)
prefix needs ellipsis: CAUGHT (1 failed)
merge prefers disk: CAUGHT (1 failed)
backup unreadable file: CAUGHT (1 failed)
assignee compared: CAUGHT (1 failed)
```

The `main.py` and `app_assign.py` parts were test-first. RED before their implementation:

```
tests/test_tasks.py: test_found_number_is_kept_for_later_duplicates
  AssertionError: assert ('duplicate', None) == ('duplicate', 'ASPL-170003')
tests/test_assign.py: 3 failed, 20 passed
  test_same_description_for_two_people_gets_two_tickets - only row 2 created (row 3 blocked as a duplicate of another person's ticket)
  test_a_duplicate_in_the_same_batch_gets_the_number_found_for_it - KeyError: 'duplicate'
  test_a_ticket_in_the_sent_list_for_the_same_person_is_not_created_again - status 'saved' != 'duplicate'
```

## GREEN (each file run on its own)

```
tests/test_tasks.py        : 32 passed, 1 warning in 1.74s
tests/test_assign.py       : 23 passed, 1 warning in 1.38s
tests/test_api.py          : 7 passed, 1 warning in 1.17s
tests/test_planner.py      : 7 passed in 0.19s
tests/test_assign_rules.py : 6 passed in 0.15s
frontend npm test          : 5 files, 84 tests passed
frontend npm run build     : built in 1.16s
```

## Concerns (round 1)
1. **Two people with the same description in one batch get their tickets, but no numbers.** The Sent list then
   holds two tickets with that description, and `match_new_tickets` links a description only when exactly one
   ticket matches. Both numbers stay unknown and nothing is written to the sheet. This was already true before this
   change. A fix would let `match_new_tickets` also compare `assignedTo` in the assignment path; that was not done
   because the ruling said to keep `match_new_tickets` unchanged.
2. **The ledger fingerprint ignores the assignee.** It is made from Description, Screenshot, Assigned By and Page,
   not Assigned to. Two sheet rows that differ only in Assigned to share one ledger key. The first run handles both
   rows, but the ledger keeps a single entry. The tests vary Page to keep the rows apart.
3. **The prefix rule needs a word boundary.** If ACE cuts a description in the middle of a word ("…passw…"), the
   draft is not blocked by that known ticket. The app's own saved record (exact key) still blocks its own saves.
4. **Sent-list entries without a name.** A Sent-list ticket with an empty `assignedTo` is treated as the same
   person, which is the safer side against duplicates.
5. Unchanged from round 0: the Timesheet link notice wording, and the backend needs a restart.

---

# Fix round 2

Status: DONE_WITH_CONCERNS (the concern is the test leak described below; no data was changed).

- `backend/main.py:271`: `/tasks/create` now calls `creator.record_number(d.description, ticket,
  creator.assignee_for(d))`.
- `backend/app_tasks.py:485` `record_number`: when an assignee is given, it fills only entries whose `assignee` is
  the same person or is empty. Filling a number also sets `status: 'saved'`, because the ticket exists in ACE.
- New test `tests/test_tasks.py:460` `test_a_found_number_goes_only_to_that_persons_entries`. RED before the change:
  `{'mine': ('unconfirmed', 'ASPL-175490')} != ('saved', ...)` and `{'old': ('unconfirmed', None)} != ('saved', ...)`.
  It is GREEN after.
- Storage isolation: each of these tests now patches `app_tasks.RUNTIME` to `tmp_path`:
  - `test_saved_ticket_is_never_saved_twice`
  - `test_one_failed_ticket_does_not_stop_the_rest`
  - `test_save_refuses_a_form_holding_an_existing_ticket`
  - `tests/test_assign.py::test_each_ticket_can_name_its_own_assignee`
- `test_create_finds_ticket_number_when_ace_does_not_show_it` points `main.creator.saved_file` at tmp_path and
  empties `main.creator.saved`.
- Leak found and closed: in round 1, `test_create_finds_ticket_number_when_ace_does_not_show_it` went through the new
  `record_number` call on the real `main.creator`. It rewrote the real `runtime/tasks_saved.json` (last write 14:00:13
  on 2026-11-28, during the round-1 GREEN run). I checked the file read-only: it still holds the same 18 `saved`
  entries. None had a `descriptionKey`, so none was changed and none was added. Only the JSON was re-serialized. After
  this round's runs, the file's timestamp is unchanged, at 14:00:13.

```
tests/test_tasks.py  : 33 passed, 1 warning in 1.25s
tests/test_assign.py : 23 passed, 1 warning in 1.31s
tests/test_api.py    : 7 passed, 1 warning in 0.87s
```
