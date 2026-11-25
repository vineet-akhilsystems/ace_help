# Auto-save timesheet tickets and drop injected zero-length rows — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One click on Timesheet → Create tickets drafts, saves and tags every untagged row; filling a day removes
ACE's unsaved zero-length rows.

**Architecture:** Frontend chains the existing steps of the Create tasks tab (`/tasks/from-timesheet` → mark done →
`/tasks/create` → `onLinked`), with the decision logic as pure functions in `plan.js`. Backend adds
`Timesheets.remove_injected(page)` at the end of `fill_one`.

**Tech Stack:** React 19 + Vite + vitest; FastAPI + Playwright (pytest).

**Spec:** `docs/superpowers/specs/2026-11-25-auto-save-tickets-design.md`

## Global Constraints

- Timesheets are never saved by the app; no step clicks `btnSave`.
- Only rows with `hdnRowId == '0'`, start == end and total `00:00` are removed. Rows with a real `hdnRowId` are never touched.
- Status: `Completed` unless `stillInProgress(description)` → `Open`.
- Auto-save applies only to the Timesheet → Create tickets job; Ticket ideas and dictated notes keep the review step.
- Edit code with the Edit tool (Bash heredocs turn `\b` into a control byte; `tests/test_planner.py` checks for it).
- Backend tests run file by file: `.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/<file>.py`.

## Review Focus

1. A batch where some drafts fail validation (e.g. a module no longer in ACE): nothing is saved, the issues show, the user can finish by hand. → Task 1 `autoSaveIssues` test.
2. Pressing Create tickets again after a partial failure: already-saved drafts are not re-saved (existing `TaskCreator.saved`), already-tagged rows are not sent (existing `ticketlessRows`). → Task 2 manual check.
3. An injected row whose Remove does not make it disappear (ACE ignores the click): stop instead of looping forever. → Task 3 `test_injected_row_that_will_not_go_stops`.
4. A saved zero-length row (real `hdnRowId`) on the day: left alone. → Task 3 `test_only_unsaved_zero_rows_are_removed`.
5. Description wording like "worked on" / "still needs testing" → Open; "built and delivered" → Completed. → Task 1 table test.

---

### Task 1: Decision logic in `plan.js`

**Files:**
- Modify: `frontend/src/plan.js` (after `markDone`)
- Test: `frontend/src/plan.test.js`

**Interfaces:**
- Produces: `stillInProgress(text: string) -> boolean`;
  `autoMarkDone(tasks: Task[], statuses: string[]) -> Task[]` (each task `markDone(t, !stillInProgress(t.description), statuses)`, `pick: true`);
  `autoSaveIssues(tasks: Task[], options) -> string[]` (= `[...taskIssues(tasks, options), ...completionIssues(tasks)]`).

- [ ] **Step 1: Write failing tests**

```js
describe('stillInProgress', () => {
  it.each([
    ['I worked on the export screen; it still needs testing by QA.', true],
    ['The change is in place, and its running interval still has to be configured.', true],
    ['I investigated the failure; the fix is pending review.', true],
    ['Not yet deployed to UAT.', true],
    ['I built the auto-assign worker and switched it on.', false],
    ['I fixed the label and pushed the code.', false],
  ])('%s → %s', (text, expected) => expect(stillInProgress(text)).toBe(expected));
});
it('autoMarkDone ticks every draft and sets Completed or Open', () => {
  const out = autoMarkDone([{description:'I fixed the label.', status:'Open', employeeRemarks:''},
                            {description:'I worked on the report; still pending.', status:'Open', employeeRemarks:''}],
                           ['Open', 'Completed']);
  expect(out.map(t => [t.pick, t.done, t.status])).toEqual([[true, true, 'Completed'], [true, false, 'Open']]);
});
it('autoSaveIssues reports a missing option so nothing is saved', () => {
  expect(autoSaveIssues([{taskType:'New Requirement', priority:'Medium', client:'X', module:'', status:'Open',
    askDone:true, done:true, description:'d', keyword:'k', effortDays:1, targetDate:'2099-01-01T18:00'}], OPTIONS).length).toBeGreaterThan(0);
});
```
(`OPTIONS`: reuse the options fixture already in `plan.test.js` for `taskIssues`.)

- [ ] **Step 2: Run** `cd frontend; npx vitest run src/plan.test.js` → the new tests FAIL (not exported).
- [ ] **Step 3: Implement** the three functions. `stillInProgress` is a case-insensitive regex over: `still`, `in progress`, `not yet`, `pending`, `remain(s|ing)`, `to be (done|tested|configured|deployed)`, `needs? to`, `has to be`, `will continue`, `ongoing`, `worked on`.
- [ ] **Step 4: Run** the same command → all PASS; `npm test` → all files pass.
- [ ] **Step 5: Commit** `feat(tasks): decide ticket status and readiness for auto-save`.

### Task 2: Auto-save the Timesheet ticket job

**Files:**
- Modify: `frontend/src/tasks.jsx:85-92` (the `ticketJob` effect) and `send` (make it callable with an explicit task list)
- Modify: `frontend/src/main.jsx` (Timesheet button label "Create tickets ↗" → "Create & save tickets ↗"; the bar text says they are saved in ACE)

**Interfaces:**
- Consumes: `autoMarkDone`, `autoSaveIssues` (Task 1); existing `/tasks/from-timesheet`, `/tasks/create`, `onLinked`.

- [ ] **Step 1:** In the `ticketJob` effect: `const list = autoMarkDone(asked(res.tasks), options?.status)`; `load` it; if `autoSaveIssues(list, options)` is empty, call the save path with that list (`send(true, list)`); else `setError('Not saved: ' + groupIssues(issues).join(' '))` and leave the review screen as today.
- [ ] **Step 2:** `send(save, list = tasks)`: use `list` instead of the `tasks` state for `chosen`/`sent`, because state from `load` is not yet applied in the same tick. Busy label for the auto path: `Creating and saving tickets in ACE…`.
- [ ] **Step 3: Verify** `cd frontend; npm test; npm run build` → pass. Then the UI with a stubbed API (skill `verifying-ace-app`): Timesheet → Create & save tickets shows outcomes "Saved in ACE as ASPL-…" and the Timesheet rows tagged. **Do not run it against real ACE**: the first real run is the user's.
- [ ] **Step 4: Commit** `feat(tasks): Create tickets on the Timesheet saves and tags in one click`.

### Task 3: Remove injected zero-length rows after a fill

**Files:**
- Modify: `backend/app_timesheet.py` (new method on `Timesheets`; call it in `fill_one` before the screenshot, both when rows were added and when all were present)
- Test: `tests/test_browser_fill.py`
- Modify: `docs/ace-portal-reference.md` §4.3 and §6 (probe result)

**Interfaces:**
- Produces: `async def remove_injected(self, page, plan, expected) -> int` (rows removed). Raises `PortalError` if a
  removal is not verified.

- [ ] **Step 1: Write failing tests** — extend the fake page: an `INJECTED_HTML` variant whose grid starts with two
  rows that carry `<input id="…_ctl02_hdnRowId" value="0">`, start = end = `9:57PM`, total `00:00`, and an
  `<a id="…_ctl02_lbtnRemove">Remove</a>` whose click removes its row; plus one saved zero row with `hdnRowId` `697281`.
  - `test_only_unsaved_zero_rows_are_removed`: fill `sample()` → status `filled`, both `hdnRowId=0` rows gone, the
    `697281` row still present, `len(await portal.grid(page)) == 2`.
  - `test_injected_row_that_will_not_go_stops`: Remove link that does nothing → status `interrupted`, message contains
    `zero-length`, no endless loop (finishes under 20 s).
- [ ] **Step 2: Run** `pytest tests/test_browser_fill.py` → the two tests FAIL.
- [ ] **Step 3: Implement** `remove_injected`: loop at most `len(rows)+1` times: find the first `tr` in `gvEntries`
  whose `[id$="_hdnRowId"]` value is `'0'` and whose start/end/total cells (indexes 6/7/8) match the zero-length rule
  (`normalize_time(start) == normalize_time(end)`, total `00:00`); none → return; else `dom_click` its
  `[id$="_lbtnRemove"]`, `settle`, `check_date`, re-read `self.grid(page)` and require
  `len(actual) == len(expected) and prefix_matches(actual, expected)`; if the same row is still there, raise
  `PortalError('ACE kept a zero-length row after Remove; the day is filled, remove it yourself before Save.')`.
  Audit `removed_injected` with the count.
- [ ] **Step 4: Run** `pytest tests/test_browser_fill.py` → all PASS (8 old + 2 new).
- [ ] **Step 5: Live probe (read-only reader, never Save):** `Session().background(PATH)` on a date that has saved
  rows and injected rows; record saved rows and `lblShowTotalSum`; Remove one injected row; confirm it is gone and
  the saved rows are unchanged; open the date again on a fresh page and confirm saved rows and Total Hour unchanged.
  Close the page. Write the result into `docs/ace-portal-reference.md` §4.3 (marked **[O, 2026-11-25]**) and remove the
  "whether btnSave persists them" uncertainty only if observed.
- [ ] **Step 6: Commit** `feat(timesheet): remove ACE's unsaved zero-length rows after filling a day`.

### Task 4: Rules, docs, memory

**Files:** `CLAUDE.md` (Rules that must hold → ticket saving exception; architecture line for `remove_injected`),
`.claude/skills/creating-ace-tickets/SKILL.md` (auto-save path), memory `ace-task-form-fill-rules.md`.

- [ ] **Step 1:** CLAUDE.md: "ACE tickets are saved only…" add: "Exception: Timesheet → Create & save tickets saves
  the drafts for untagged rows in one click (status Completed unless the text says it is still in progress) and tags
  the rows." Add under `app_timesheet.py`: "after filling, removes ACE's unsaved zero-length rows (`hdnRowId=0`)".
- [ ] **Step 2:** Same exception in the skill and the memory note.
- [ ] **Step 3: Verify** `tests/test_planner.py` (control-character check over docs and skills) passes; all backend
  test files pass one by one; `npm test` passes.
- [ ] **Step 4: Commit** `docs: ticket auto-save exception and zero-length row removal`.
