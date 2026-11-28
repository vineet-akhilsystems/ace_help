# Work shift setting: report

Status: DONE (uncommitted).

## Changes
- backend/app_rules.py: `shift_window()` (reads `setting('ACE_SHIFT','10')`; `9` -> (525,540), else (585,600)); `allocate`, `allocate_natural` start at `shift_window()[0]`; `validate_day` uses the window and message `The first task must start between HH:MM and HH:MM.`
- backend/main.py `/health`: adds `shift: {start, earliest, latest}` clock strings. Imports `clock as clock_text` (a plain `clock` import clashed with tests that monkeypatch `main.clock` as a time source; this broke 5 test_api tests until renamed).
- backend/app_settings.py: `SettingsUpdate.shift: Literal['9','10'] = '10'`; `read_settings` -> `'shift'`; `save_settings` -> `save('ACE_SHIFT', ...)`.
- frontend/src/plan.js: `validation(plans, window=[585,600])`, message `Start between HH:MM and HH:MM.`
- frontend/src/main.jsx: window from `health.shift`; header pill shows `shift.start` (fallback 09:45). Settings save already re-reads /health.
- frontend/src/settings.js / settings.jsx: `shift` in `formFrom` / `settingsPayload`; "Your shift" radios (`9 am – 6 pm`, `10 am – 7 pm`) in the Timesheet section with the specified help text.
- CLAUDE.md: timesheet day rules line.
- Tests added: tests/test_rules.py (2), tests/test_settings.py (2 + updated expected save dict), tests/test_api.py (1), plan.test.js (2), settings.test.js (1).

## RED (before implementation)
- test_rules: 1 failed, 39 passed (shift 9 allocate gave 09:45).
- test_settings: 3 failed (save dict, shift saved, read shift KeyError).
- test_api: 1 failed (KeyError 'shift').
- vitest plan.test.js + settings.test.js: 2 failed, 60 passed.

## GREEN
- test_rules 40 passed; test_settings 23 passed; test_api 11 passed; test_planner 7 passed; test_agent_drafts 12 passed; test_browser_fill 25 passed (67 s).
- `npm test`: 5 files, 87 tests passed. `npm run build`: OK.

## Self-review
- Only the plan's files changed. Any value other than `9` means the 10 am shift. Hard-coded 585/600 no longer remain in backend rules.
- Existing rules tests rely on ACE_SHIFT being unset/10 in the environment; a developer `.env` with ACE_SHIFT=9 would fail them (the new tests use monkeypatch.setenv/delenv).

## Concerns
- `adjustLongDay` in plan.js uses the day's own start, so it follows the shift without change.
- Pydantic `ValidationError` message from DayPlan includes the shift-specific text (tested).
- Nothing was run against the real ACE portal; runtime/.env untouched. Backend needs a restart to pick up changes.

## Fix round 1
1. Added tests/conftest.py (autouse `monkeypatch.setenv('ACE_SHIFT','10')`); new tests' delenv changed to setenv('ACE_SHIFT','10') (test_rules.py, test_api.py).
2. `SettingsUpdate.shift: Literal['9','10'] | None = None`; `ACE_SHIFT` saved only when not None. Settings test now: '9' and '10' written, omitted not written; the save-dict test no longer expects ACE_SHIFT.
3. Restored the space in `save('ACE_TIMESHEET_AUTOSAVE', ...`.
4. `/health` computes `lo, hi = shift_window()` once.
Results: test_rules 40, test_settings 23, test_api 11, test_planner 7, test_agent_drafts 12, test_browser_fill 25 passed; npm test 87 passed.
