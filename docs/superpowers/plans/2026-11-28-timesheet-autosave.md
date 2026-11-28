# Timesheet Auto-save Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** When `ACE_TIMESHEET_AUTOSAVE` is on, Fill clicks ACE's Save after a fully verified fill and confirms the saved rows on a fresh page.

**Architecture:** `Timesheets.fill_one` gains a save step after its existing row verification and injected-row removal; verification re-reads the date through `session.background`. A setting gates it; `/fill` and `/health` read the setting; the Settings tab and Timesheet tab show it.

**Tech Stack:** Python / FastAPI / Playwright (backend), pytest; React 19 + Vite, vitest.

**Spec:** `docs/superpowers/specs/2026-11-28-timesheet-autosave-design.md`

## Global Constraints

- Python `.\.venv\Scripts\python.exe`; backend tests one file at a time with `-p no:cacheprovider` (`tests/test_browser_fill.py` ~35 s).
- Never click Save unless every check of that day passed; a day that is `skipped` or `interrupted` is never saved.
- Setting name `ACE_TIMESHEET_AUTOSAVE`; on when its value (case-insensitive) is one of `1`, `true`, `yes`, `on`; default off. Read with `backend.config.setting()`.
- Statuses: `saved` (message starts `Saved in ACE.`), `unconfirmed` (message starts `Save not confirmed`), plus the existing `filled`, `skipped`, `interrupted`.
- Never touch the real ACE portal in tests; tests use the fake page in `tests/test_browser_fill.py`.
- Do not commit. Use the Edit tool for code with backslashes.

## Review Focus

- ACE keeps an injected zero-length row or the grid differs after removal → `remove_injected` raises → `interrupted`, Save never clicked (test in Task 1).
- After Save, the fresh page shows fewer rows than the plan (ACE dropped one) → `unconfirmed`, not `saved` (test in Task 1).
- Retry of a day whose rows are already in the open draft tab (no rows to add) still saves once (test in Task 1).
- The fresh verification page also shows ACE's injected zero-length rows → they are ignored in the comparison (test in Task 1).
- Settings saved from the Settings tab with the switch off writes `ACE_TIMESHEET_AUTOSAVE=0` (test in Task 2).

---

### Task 1: Save and verify in the fill

**Files:**
- Modify: `backend/app_timesheet.py` (`audit`, `fill_one`, `fill`; new `save_day`)
- Modify: `backend/config.py` (new `timesheet_autosave()`)
- Modify: `backend/main.py:119-122` (`/health` saveEnabled), `:198-202` (`/fill`)
- Test: `tests/test_browser_fill.py`

**Interfaces:**
- Produces: `config.timesheet_autosave() -> bool`; `Timesheets.fill(plans, save: bool = False) -> {'days': [...], 'notStarted': [], 'saved': bool}` where `saved` is True when every day's status is `saved`; day results with status `saved` / `unconfirmed` carry `gridRows` (the rows read back) and `message`.

- [ ] **Step 1: Write the failing tests** in `tests/test_browser_fill.py`

Give the fake `btnSave` an onclick that marks every data row saved (insert `<input type="hidden" id="..._hdnRowId" value="<n+1000>">` into the row's first cell). Tests (each a sync wrapper running an async body, like the existing ones):
- `test_save_clicks_save_and_confirms_rows`: `portal.fill([sample()], save=True)` → status `saved`, message starts `Saved in ACE.`, 2 `gridRows`; `audit.jsonl` has an event `saved` with `submitted: true` and an event `before_save`.
- `test_without_save_nothing_is_saved`: `save=False` → status `filled`; no `saved`/`before_save` events; no row got a non-zero `hdnRowId`.
- `test_unconfirmed_when_ace_drops_a_row`: fake Save also removes the last data row → status `unconfirmed`, message starts `Save not confirmed`.
- `test_injected_rows_never_saved_when_removal_fails`: use `injected_html(removable=False)` with `save=True` → status `interrupted`, and the Save onclick never ran (no hdnRowId ≥ 1000).
- `test_retry_saves_rows_already_in_draft`: fill with `save=False`, then `save=True` with the same plan → second result `saved`, grid still 2 rows.
- `test_verification_ignores_injected_zero_rows`: the fake Save also appends one injected zero row (hdnRowId 0, `9:57PM`/`9:57PM`/`00:00`) → still `saved`.

Also a unit test in a new or existing settings/config test: `timesheet_autosave()` true for `ACE_TIMESHEET_AUTOSAVE` in `1`/`TRUE`/`yes`/`on`, false for unset/`0`/`off`.

- [ ] **Step 2: Run to verify they fail**

Run: `.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/test_browser_fill.py` → new tests FAIL (`fill()` has no `save`).

- [ ] **Step 3: Implement**

- `audit(plan, event, rows, detail='', submitted=False)` writes `submitted`.
- `save_day(page, plan, expected) -> dict` per the spec's Design bullet: check date; grid must equal plan exactly (`len == len(expected)` and `prefix_matches`) else return `interrupted` without clicking; audit `before_save`; `dom_click(btnSave)`; `settle`; `fresh = await self.session.background(PATH)`; `set_report_date`; `check_date`; read grid; drop rows that `injected_rows`-style detection marks zero-length (reuse that logic on the fresh page: rowId `0`, start == end, total `00:00`); compare; audit `saved` (`submitted=True`) or `save_unconfirmed`; close `fresh` unless it is the same page object as `page`; pop `self.drafts[day]`. Messages: `Saved in ACE. ACE shows all {n} rows for this date.` / `Save not confirmed: ACE shows {k} of {n} rows after Save. Check the date in ACE.`
- `fill_one(plan, save=False)`: after the screenshot step, `if save: return await self.save_day(...)` (keep the screenshot URL in the result); otherwise unchanged.
- `fill(plans, save=False)` passes it through; result `'saved': all(d['status'] == 'saved' for d in results)` when save else False.
- `config.timesheet_autosave()`; `/fill` → `portal.fill(items, save=timesheet_autosave())`; `/health` `saveEnabled: timesheet_autosave()`.

- [ ] **Step 4: Run to verify they pass**

Run each separately: `tests/test_browser_fill.py`, `tests/test_api.py`, `tests/test_planner.py` → all pass.

---

### Task 2: Settings switch, Timesheet tab and project rule

**Files:**
- Modify: `backend/app_settings.py` (`SettingsUpdate.autoSave: bool = False`, `read_settings` → `'autoSave': timesheet_autosave()`, `save_settings` → `save('ACE_TIMESHEET_AUTOSAVE', '1' if update.autoSave else '0')`)
- Modify: `frontend/src/settings.js` (form + payload carry `autoSave`), `frontend/src/settings.jsx` (checkbox), `frontend/src/main.jsx` (statuses, Fill label, bottom warning)
- Modify: `CLAUDE.md` (Rules that must hold: first bullet)
- Test: `tests/test_settings.py`, `frontend/src/settings.test.js`

**Interfaces:**
- Consumes: `timesheet_autosave()`, `/health` `saveEnabled`, day statuses `saved` / `unconfirmed` (Task 1).

- [ ] **Step 1: Write the failing tests**
- `tests/test_settings.py`: saving with `autoSave=True` writes `ACE_TIMESHEET_AUTOSAVE='1'`; with it omitted/False writes `'0'`; `read_settings()['autoSave']` follows the env value.
- `frontend/src/settings.test.js`: `formFrom({... autoSave: true ...}).autoSave === true`, and the payload built from the form includes `autoSave`.

- [ ] **Step 2: Run to verify they fail** — `tests/test_settings.py` and `cd frontend; npx vitest run src/settings.test.js`.

- [ ] **Step 3: Implement**
- Settings tab checkbox label: `Save timesheets in ACE automatically`; help text: `After Fill has checked every row, the app clicks Save in ACE and checks the saved rows. Off: you click Save in ACE yourself.`
- `main.jsx`: read `saveEnabled` from `/health` (find where the App reads health; add it if absent). Day card meta adds `saved: {cls:'ok', label:'Saved in ACE ✓'}` and `unconfirmed: {cls:'bad', label:'Save not confirmed — check ACE'}`. Fill button text `Fill & save in ACE ↗` when `saveEnabled`. The bottom note "Keep the backend and ACE tabs open until you have saved each day. Nothing has been submitted by this app." shows only when `!saveEnabled`.
- `CLAUDE.md` first rule becomes: "**Timesheets are saved by the app only when the user turns on `ACE_TIMESHEET_AUTOSAVE`** (Settings → Save timesheets in ACE automatically; asked for by the user on 2026-11-28). It saves a day only after every filled row was verified and ACE's zero-length rows were removed, then re-reads the date to confirm; otherwise the user saves each day in ACE."

- [ ] **Step 4: Verify** — `tests/test_settings.py` passes; `cd frontend; npm test` and `npm run build` succeed.
