# Task 1 report: each person's own ACE timesheet fields

Plan: `docs/superpowers/plans/2026-11-28-for-everyone-ace-fields-and-claude-key.md` (Task 1 only; Task 2 untouched).
Nothing committed. `.env` and `runtime/` untouched. ACE portal not contacted.

## Changes (file:line)

### Backend
- `backend/app_models.py:6-26` — `TASK_NAMES` (the 23 ACE timesheet Task Names from docs/ace-portal-reference.md
  §4.2), `TaskName = Literal[TASK_NAMES]`, `DEFAULT_CLIENT/MODULE/TASK_NAME` (today's developer values), and
  `ts_client()`, `ts_module()`, `ts_task_name()` reading `ACE_TS_CLIENT` / `ACE_TS_MODULE` / `ACE_TS_TASKNAME`
  through `config.setting()`. A saved task name that is not one of the 23 falls back to `New Requirement`.
- `backend/app_models.py:34-36` — `Task.client` / `Task.module` are `str` (1-200 chars) with default factories from
  the settings; `Task.taskName` is `TaskName` (one of the 23) with a default factory.
- `backend/app_settings.py:48-51` — `SettingsUpdate.tsClient`, `tsModule` (optional, min 1 char), `tsTaskName`
  (optional). Omitted (old page) = the saved value stays, same pattern as `shift`.
- `backend/app_settings.py:54-69` — `ace_lists()` reads client/module names from the cached ACE task form
  (`app_tasks.load_form` + `option_texts`; `{}` when not cached), `ace_option()` matches case/spacing-insensitively
  and returns ACE's own spelling (ends trimmed only, so `findItemByText` in the fill still matches exactly).
- `backend/app_settings.py:101-106` — `GET /settings` adds `tsClient`, `tsModule`, `tsTaskName`, `taskNames` (23),
  `clients`, `modules` (cached lists, empty when not loaded).
- `backend/app_settings.py:130-140, 157-160` — save validation before any write: task name must be one of the 23
  ("Unknown task name"); client/module must be in the cached lists when those lists exist ("... is not an ACE
  client/module. Pick one from the list."); with no cached lists any non-empty name is accepted. Writes only fields
  that were sent.
- `backend/app_tasks.py:312-316, 338-345` — `TIMESHEET_DEFAULTS` constant replaced by `timesheet_defaults()` whose
  client/module are the person's settings; `ticket_drafts_for_timesheet` uses it.
- `backend/main.py:36, 259` — `/task-options` (and `/task-options/refresh`) return
  `ownWork: {client, module}` from the settings.
- `backend/services/planner.py:22, 79-81` — `PlannedItem.taskName` (optional); `build_day_plan` passes it to `Task`
  only when set, otherwise the person's default applies.
- `backend/services/agent_drafts.py:9, 22, 54` — `AgentTask.taskName: TaskName | None` (enum in the JSON schema),
  passed through `accept_draft`.
- `backend/services/agent_context.py:8, 159-160` — the day context `rules` now also carry `taskNames` and
  `defaultTaskName`, so the agent knows the list (the MCP `submit_draft` takes `list[dict]`, so it has no schema).
- `backend/mcp_server.py:115` — `submit_draft` docstring mentions the optional `taskName`.
- `agent/ace-timesheet/SKILL.md:62-65` — step 7: add `taskName` (one of `rules.taskNames`) only when a task clearly
  is another kind of work; otherwise leave it out for `rules.defaultTaskName`.

### Frontend
- `frontend/src/plan.js:149-154` — `OWN_WORK` moved here (exported) + `ownWorkDefaults(own)` (person's client/module
  over the fixed own-work defaults).
- `frontend/src/tasks.jsx:3, 40, 46, 60, 71, 128, 159` — `OWN_WORK` constant replaced by `ownWork` state filled from
  `/task-options` `ownWork`; re-read after Settings are saved (`settingsAt` prop, passed from `Root` in
  `main.jsx:626`).
- `frontend/src/settings.js:17-18, 26-27, 35-37` — `formFrom` reads `tsClient/tsModule/tsTaskName` (developer
  defaults when missing), `settingsPayload` sends them trimmed, `settingsProblems` asks for a client and a module when
  they are blank.
- `frontend/src/settings.jsx:114-128` — Timesheet section: "Name of Client" and "Module" inputs with datalists from
  the cached ACE lists, "Task Name" select (23 names), short help text; guards for an older backend (missing lists).
- `frontend/src/main.jsx:44-45, 60-63, 332, 476-481, 626` — App reads `/settings` (on mount and after Settings save);
  "Tasks are <b>{taskName}</b> · {module}" shows the person's values; each row shows an editable Task Name select
  (the 23 names, plus the row's own value if somehow not in the list) and the row's module.
- `frontend/src/style.css:571-576` — small style for the row's Task Name select.

### Tests
- `tests/conftest.py:8-11` — pins `ACE_TS_CLIENT/MODULE/TASKNAME` to the developer defaults (autouse), so a developer
  `.env` with other values never breaks tests.
- `tests/test_settings.py` — `env` fixture stubs `app_settings.ace_lists`; new: saved only when sent + ACE spelling
  kept; unknown task name / client / module save nothing; any client kept when lists not loaded; blank client refused;
  read reports fields and choices (follows env).
- `tests/test_rules.py` — Task defaults follow settings (monkeypatched env); bad saved task name falls back;
  `Conduct Interview` validates, unknown task name and empty client rejected.
- `tests/test_agent_drafts.py` — draft with/without `taskName` (Meeting / default New Requirement); unknown task name
  rejected and the enum is in the schema.
- `tests/test_tasks.py` — timesheet ticket drafts use the person's client/module; `/task-options` returns `ownWork`.
- `frontend/src/settings.test.js` — ACE field defaults, trimmed payload, problems for blank client/module.
- `frontend/src/plan.test.js` — `ownWorkDefaults`.

## RED (before implementation)

```
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/test_settings.py
  10 passed, 20 errors   (AttributeError: app_settings has no attribute 'ace_lists')
tests/test_rules.py        2 failed, 41 passed  (client still 'Augastam (New Product)'; taskName literal_error
                                                 "Input should be 'New Requirement'" for 'Conduct Interview')
tests/test_agent_drafts.py 2 failed, 12 passed  (extra key taskName forbidden; 'Conduct Interview' not in schema)
tests/test_tasks.py        2 failed, 33 passed  (client/module still Augastam defaults; KeyError: 'ownWork')
cd frontend; npx vitest run src/settings.test.js src/plan.test.js
  3 failed | 62 passed  (tsClient undefined; problems [] instead of client/module; ownWorkDefaults missing)
```

## GREEN (after implementation)

Backend, one file per run (`.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/<file>`):

| File | Result |
|---|---|
| test_settings.py | 30 passed |
| test_rules.py | 43 passed |
| test_agent_drafts.py | 14 passed |
| test_planner.py | 7 passed |
| test_browser_fill.py | 25 passed |
| test_tasks.py | 35 passed |
| test_api.py | 11 passed |
| test_agent_context.py | 17 passed |
| test_mcp_server.py | 10 passed |
| test_agent_runner.py | 35 passed |
| test_activity_gatherer.py | 4 passed |
| test_assign.py 25, test_assign_rules.py 6, test_launcher.py 25, test_safe_fs.py 11, test_status.py 13, test_ticket_ideas.py 4, test_user_tickets.py 6, test_work_context.py 31 | all passed |

Full file-by-file run of all 19 `tests/test_*.py` files: 0 failures, 0 errors.

Frontend: `npm test` → 5 files, 90 passed. `npm run build` → built (index ~333 kB).

## Self-review
- Defaults unchanged: with no `ACE_TS_*` in `.env`, `Task` gets exactly `Augastam (New Product)` / `Augastam ai` /
  `New Requirement`; own-work ticket defaults are the same as before; the Settings page pre-fills those values.
- Settings read only through `config.setting()`; `save_setting` updates `FILE_ENV`, so new values apply to the
  next draft without a restart.
- Saved client/module text is ACE's option text (ends trimmed), because the fill selects options by exact text
  (`set_widget` → `findItemByText`). `Task` already strips ends (`str_strip_whitespace`).
- Agent drafts: `taskName` is optional; an unknown name is a validation error the agent sees on `submit_draft`.
- Old stored drafts/plans with the Augastam values still validate (they are plain strings now).

## Concerns
- The Settings page always sends the three fields, so the first save after this change writes
  `ACE_TS_CLIENT/MODULE/TASKNAME` (the current values) into `.env`. Behaviour is identical; just new lines.
- When the ACE lists are cached and the saved client/module was later removed from ACE, Settings cannot be saved
  until a listed name is picked (clear message). With no cache, any name is accepted and a wrong name surfaces only
  at fill time ("ACE option unavailable: ...").
- `employee_remark` still says "for the <module> product" — fine for developers; for HR/admin modules the wording
  ("for the Recruitment product") is a little odd. Not changed (outside the plan).
- Ticket defaults `taskType 'New Requirement'` and the client-remark text are still developer-oriented for
  own-work tickets (plan only asked for client/module).
- A stale backend with the new frontend rejects the Settings save (`tsClient: Extra inputs are not permitted`);
  restarting the backend fixes it (known pattern in CLAUDE.md).

## Fix round 1

Same constraints: nothing committed; `.env`, `runtime/` and the real ACE portal untouched.

1. **Option texts with extra spaces** (`'Cloud LIS '`, `' Medtrial Interface'`, ...).
   `backend/app_timesheet.py:78-90`: in `set_widget`, when `findItemByText` finds nothing, the code goes through
   `widget.get_items()` (`get_count`/`getItem`) and compares texts with spaces collapsed and ends trimmed (NBSP too).
   One match is selected. More than one throws `ACE option is ambiguous: X`. None throws
   `ACE option unavailable: X`. `app_timesheet.py:114`: the "did ACE keep it" check now compares normalized text,
   so `'Cloud LIS '` counts as `'Cloud LIS'`. This applies to every `set_widget` combo (timesheet and task form).
   Test: the fake widget in `tests/test_browser_fill.py:20-31` now has an `ITEMS` list with padded and duplicate
   texts, plus `get_items()`. `test_option_with_stray_spaces_in_ace_is_still_picked` (:683) fills `'Cloud LIS'`
   and checks that the `'Cloud LIS '` item was selected. `test_unknown_or_ambiguous_option_is_refused` (:701)
   covers the two error cases.
2. **Pre-fill check.** `backend/app_settings.py:72-81` adds `unknown_ace_field(plans)`, which checks each
   task's client and module against the cached ACE lists (`ace_option`, so case and spacing are ignored). It
   checks nothing when no lists are cached. `backend/main.py:254-256`: `/fill` runs it after `validate` and before
   the browser starts. The fill path, with or without save, goes through this one endpoint. A failure returns 422
   `'X' is not an ACE client/module. Choose it again in Settings.` Test: `tests/test_api.py:222`
   (`test_fill_refuses_a_client_or_module_ace_does_not_have`): an unknown client or module gets 422 and the fill
   never starts; a padded match passes; with no lists, anything passes.
   Settings: `frontend/src/settings.jsx:39-46, 136-141` adds a **Load lists from ACE** button, shown while no
   lists are cached. It calls the existing `POST /task-options/refresh`, then reads `/settings` again and keeps
   the user's unsaved edits. Before an ACE login is saved, the button is disabled and a hint explains why. I chose
   a button over loading the lists automatically because the refresh opens the ACE New Task form in the visible
   browser, so it should run only when the user clicks.
   `tests/conftest.py:14-18`: a new autouse fixture stubs `app_settings.ace_lists` to `{}`, so no test reads the
   real `runtime/ace_task_form.json`. Tests that need lists set their own.
3. **Remark wording.** `backend/app_tasks.py:199`: `" for {module}"` replaces `" for the {module} product"`. Two
   expectations in `tests/test_tasks.py:81, 129` changed to match. I also updated
   `.claude/skills/creating-ace-tickets/SKILL.md:28`, which quoted the old fallback text.
4. **Header fallback.** `frontend/src/main.jsx:60-64`: `setAceFields` keeps the current module, task name and
   list when `/settings` (from an older backend) omits them.
5. **Own fields reach the fill.** `tests/test_browser_fill.py:672`
   (`test_persons_own_client_task_name_and_module_are_filled`) checks that `Akhil HR` / `Conduct Interview` /
   `Recruitment` reach `set_widget` for `ddlClientName` / `ddlTaskName` / `ddlModule`. It also checks that the
   grid rows the fill compares through `expected_rows` carry those values, with status `filled`.
6. **SKILL.md.** Step 7 in `agent/ace-timesheet/SKILL.md:62-66` is re-wrapped to the file's usual line length.

### RED (fix round 1)
```
pytest tests/test_browser_fill.py -k "own_client or stray or ambiguous"
  2 failed, 1 passed   (stray: status 'interrupted' "ACE interaction failed"; ambiguous: got
                        "ACE option unavailable: Dup" instead of "ambiguous". The own-fields test passed at once:
                        it covers the Task 1 behaviour)
pytest tests/test_api.py      1 failed, 11 passed   (unknown client: 200 instead of 422)
pytest tests/test_tasks.py    2 failed, 33 passed   (remark still "for the EMR product")
```

### GREEN (fix round 1), one file per run
| File | Result |
|---|---|
| test_api.py | 12 passed |
| test_settings.py | 30 passed |
| test_tasks.py | 35 passed |
| test_rules.py | 43 passed |
| test_agent_drafts.py | 14 passed |
| test_agent_context.py | 17 passed |
| test_mcp_server.py | 10 passed |
| test_browser_fill.py | 28 passed |
| test_assign.py (shares set_widget) | 25 passed |

Frontend: `npm test`: 5 files, 90 passed. `npm run build`: built.

### Remaining concerns
- The ambiguous case (two ACE options that read the same once spaces are collapsed) stops the fill with a clear
  error. The user would then have to pick the exact option text, which Settings cannot do, because it saves the
  text with its ends trimmed. No such pair is known in the real lists.
- The task-form fill (`app_tasks`) also uses `set_widget`, so it now accepts padded option texts as well. This
  only adds matches; it does not change any match that already worked.

## Extra (user, 2026-11-28): the Dashboard turns green after a fill

The user asked: "when I filled a day and come back to the dashboard, it should update in real time and mark it
green". This is not committed.

- **Cause:** the Dashboard colours days from `runtime/status_cache.json`, which only an ACE check writes. When the
  app saves a day itself (autosave), it confirms the rows and writes a `saved` event to `audit.jsonl`, but
  `month_status` never read that event. The day stayed "Not filled" until "Check ACE". Days the user saves by hand
  in ACE were already covered: the Timesheet tab re-checks filled-but-unsaved days every 15 s with
  `/status/check-day`.
- **Fix, `backend/app_status.py`:** `FILL_EVENTS` now includes `saved`. In `month_status`, a `saved` event newer
  than the day's last ACE check counts as that check, with minutes taken from the rows the save confirmed. A save
  older than the last ACE check does not override what ACE showed.
- **Fix, `frontend/src/dashboard.jsx` and `main.jsx` (Root):** the Dashboard gets an `active` prop and reloads
  `/status` as soon as it is shown again, instead of waiting for the next 15 s poll.
- **Test:** `tests/test_status.py::test_day_the_app_saved_shows_filled_without_a_new_ace_check`. RED: `missing`
  instead of `filled`. GREEN: test_status 14 passed, test_api 13, test_agent_context 17. `npm test`: 91 passed.
  `npm run build`: built.
- **Note:** another change was in progress in the same tree at the same time (ACE activity bar / Stop:
  `app_session`, `app_status` scan locking, `ace-activity.jsx`). My edits are in separate places
  (`month_status`, `FILL_EVENTS`, the Dashboard) and leave that work untouched.
