# Self-update While Running: Implementation Report

**Status:** DONE_WITH_CONCERNS (all tests green; concerns are runtime edge cases that only a real restart can show).
Nothing committed. No git command that changes repo state was run; the real launcher and the live backend were not touched.

## Changes

### `backend/main.py`
- `:119` new `app_busy()` returns True while `session.lock` or `agent_session.lock` (the assignment account) is held,
  `planning_lock` is held, `agent_drafts.current is not None`, or `assign_service.running` is truthy.
- `:129` `/health` adds `'busy': app_busy()`; existing keys unchanged.

### `backend/launcher.py`
- `:27-31` constants: `FIRST_CHECK, CHECK_EVERY, BUSY_RETRY = 600, 3600, 60`, `NOTIFY_SECONDS = 3`,
  `UPDATING_MESSAGE`, `UPDATED_MESSAGE` (exact texts from the plan), module-level `RESTART = False`.
- `:34` `note()` prints `<timestamp> [self-update] ...` (stdout is `runtime/app.log` under pythonw).
- `:38` `git(*args) -> (code, stdout)`: `subprocess.run` with `cwd=ROOT`, timeout 120 s, `**NO_WINDOW`; returns
  `(1, '')` when git is missing.
- `:47` `update_waiting(run=git)`: False unless branch is `main`, `git status --porcelain --untracked-files=no` is
  empty, `git fetch --quiet origin main` succeeds, `HEAD != origin/main`, and `git merge-base --is-ancestor HEAD
  origin/main` succeeds (see Deviations).
- `:64` `app_busy(url) -> bool | None`: reads `/health`; None on any error or a missing/non-bool `busy`.
- `:74` `next_step(update_available, busy)`: `'wait'` / `'retry'` (busy or unknown) / `'restart'` (busy is False).
- `:80` `restart_command(after_update=True)`: `[pythonw.exe next to sys.executable, else sys.executable, '-m',
  'backend.launcher', '--after-update']`.
- `:87` `wait_while_serving(server, seconds)`: 1-second sleeps, False as soon as `server.should_exit`.
- `:97` `watch_updates(server, url, icon_holder, pause=wait_while_serving)`: first wait 600 s, then each cycle runs
  `update_waiting()`; asks `/health` only when an update is waiting; logs each decision; next wait 3600 s (`wait`) or
  60 s (`retry`). On `restart`: tray `notify(UPDATING_MESSAGE)` (best effort), 3 s pause, `RESTART = True`,
  `server.should_exit = True`, `icon.stop()`.
- `:195` `serve(open_browser=True, notice=None, watch=False)`: the browser opens only when `open_browser`; the tray
  icon is kept in `icon_holder` and run with a `setup` that makes it visible and shows `notice` once; the watch
  thread starts only when `watch=True` (tests and other callers are unaffected).
- `:259` `main()`: accepts `--after-update`. In that mode it does not open a browser even if an app answers; it notes
  HEAD before and after `prepare()` (same splash), serves with `open_browser=False`, and shows `UPDATED_MESSAGE` only
  if HEAD actually changed. Normal and after-update starts both call `serve(..., watch=True)`. After `serve()` returns
  with `RESTART`, it starts `restart_command()` detached (`cwd=ROOT`, std streams to DEVNULL, `close_fds=True`,
  `creationflags = CREATE_NO_WINDOW | DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP`) and returns. The old process
  has already removed `runtime/port.json` in `serve()`'s `finally`, so the new launcher's `running_url()` and
  `update.ps1`'s running-app check both see the app as stopped and `update.ps1` pulls.

### Tests
- New `tests/test_launcher.py` (14 tests): `update_waiting` (ahead, off main, local changes, fetch fails, up to
  date, own commits, git missing; fetch not attempted off main / with changes), `next_step` table,
  `restart_command` (pythonw preferred, fallback, `after_update=False`), `app_busy` (true/false/missing key/down),
  `watch_updates` (busy, busy, idle -> waits 600/60/60, notifies, sets RESTART and should_exit, stops icon; no update
  -> 600/3600/3600 and never asks `/health`), message texts. Git and HTTP are stubbed throughout.
- `tests/test_api.py::test_health_reports_busy`: `busy` False idle; True while `planning_lock` is acquired; True while
  `agent_drafts.current` is set; True while `assign_service.running` is set; other keys kept.

### Docs
- `update.ps1:3-5` header comment: the desktop launcher now restarts itself for a waiting update.
- `CLAUDE.md:32-34` (launcher bullet): describes the update watch and that long-running work must appear in
  `main.app_busy`.

## RED

```
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/test_launcher.py
FAILED ... (all 14) - AttributeError: module 'backend.launcher' has no attribute 'update_waiting' / 'UPDATING_MESSAGE' ...
14 failed in 0.32s

.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/test_api.py -k health_reports_busy
FAILED tests/test_api.py::test_health_reports_busy - KeyError: 'busy'
1 failed, 7 deselected, 1 warning in 1.34s
```

## GREEN (each file separately)

```
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/test_launcher.py   -> 14 passed in 0.08s
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/test_api.py        -> 8 passed, 1 warning in 1.23s
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/test_planner.py    -> 7 passed in 0.21s
.\.venv\Scripts\python.exe -c "import backend.launcher"                               -> import ok
```
(The warning is the existing Starlette httpx deprecation notice.)

## Deviations from the plan
1. `update_waiting` also requires `git merge-base --is-ancestor HEAD origin/main`. Without it, a copy with its own
   commits on `main` would see `HEAD != origin/main` every hour, restart, have `update.ps1` refuse the non-fast-forward
   merge, and repeat hourly. Covered by `test_no_update_when_this_copy_has_its_own_commits`.
2. `UPDATED_MESSAGE` is shown only when HEAD changed across `prepare()`, so the message is never shown when
   `update.ps1` skipped (for example GitHub unreachable at that moment).
3. While busy, each 60 s retry re-runs the full `update_waiting()` (including `git fetch`) rather than only `/health`,
   so branch/dirty-tree changes made in the meantime are respected. Cost: one quiet fetch a minute while busy.

## Self-review
- Only `backend.launcher` self-updates; `backend.run` and `start.ps1` are unchanged (update.ps1 comment only).
- Every git child process passes `**NO_WINDOW`; the restart Popen ORs `CREATE_NO_WINDOW` with the detached flags
  (Windows ignores it alongside `DETACHED_PROCESS`, harmless).
- `serve()` without `watch` behaves as before apart from the tray `setup` callback (which sets `visible = True`, the
  same thing pystray does when no setup is given).
- Not verified end to end: no real restart was performed (per the constraints: real launcher and live app untouched).

## Concerns
- **Busy window of about 3 s**: between the idle check and `server.should_exit` the launcher pauses 3 s so the
  "Updating…" toast is seen. A request started in that window is still allowed to finish by uvicorn's graceful
  shutdown, but a browser fill that starts then would be cut off by the restart afterwards. Set `NOTIFY_SECONDS = 0`
  to remove the window at the cost of the toast vanishing almost at once.
- **Long tasks not in `busy`**: e.g. ticket ideas scan, transcription, Excel Online writes outside an assign run,
  or an SSE stream open in the browser are not counted. Only the five signals from the plan are used.
- **Pip upgrading in-use files**: the old process exits right after `Popen`, while the new launcher's `prepare()`
  takes seconds to reach `pip install`, so a locked `.pyd` in `.venv` is unlikely but not impossible.
- **Open browser tab**: after a restart the old tab talks to the new server (same port 8765 in the normal case);
  if the port changed, the page has to be opened again from the tray. The toast tells the user to refresh.
- The first check is 10 minutes after the watch thread starts, which is a few seconds before uvicorn reports started.

(The 3 s window and the "long tasks" concern above are partly addressed in Fix round 1.)

---

# Fix round 1

**Status:** DONE_WITH_CONCERNS. All 10 items done, with tests where they can be tested. Nothing committed. No git
state changed (the launcher's git is stubbed in tests). The real launcher and the live backend were not touched, and
`runtime/self_update.json` was not created (tests point `FAILED_FILE` at `tmp_path` through an autouse fixture).

## Changes

### 1. `busy` covers ACE tabs and recent use (`backend/main.py`)
- `:76-86` `QUIET_SECONDS = 900`, `BACKGROUND_POLLS`, `clock = time.monotonic`, `last_activity`, `note_activity()`.
- `:88-115` middleware: after the existing checks, a request that is not a background poll stamps `last_activity`
  when it starts. Its `body_iterator` is wrapped so the stamp happens again when the response finishes, which for
  SSE streams means the last event.
- `:148` `ace_tab_open(ace)`: True when `ace.browser` is connected and `ace.context` (the visible context) has any
  page that is not closed. The hidden reader (`reader_context`) is a separate context and is not counted. If
  reading the attributes raises an error, it returns True ("unknown", so no restart).
- `:160` `app_busy()` now also counts `assign_service.lock.locked()`, `ace_tab_open(session)`,
  `ace_tab_open(agent_session)`, and `clock() - last_activity < QUIET_SECONDS`.
- **Deviation from the ruling (b):** `BACKGROUND_POLLS` = GET `/health`, GET `/assign/auto`, GET `/status`,
  GET `/agent/drafts`, POST `/status/check-day` do not count as activity. The frontend keeps all tabs mounted and
  sends these on timers (`ticket-assign.jsx:140` every 30 s even while hidden; `dashboard.jsx:27`,
  `main.jsx:114/142` every 15 s). If every non-/health request counted, the app would never update while its
  page is open. These polls are not the user doing anything. A filled day waiting for the user is still covered
  by (a), the open ACE tab.

### 2. Drain assignment runs (`backend/app_assign.py`, `backend/main.py`)
- `app_assign.py:160` `self.draining = False`. `:343` `start_run` raises while draining. `:364` `run_once` returns
  None while draining, checked inside the lock, so a timer run that slipped in between drain and cancel starts
  nothing. `:425` `due()` (False while draining) is now used by `loop()`. `:437` `drain()` sets draining, awaits
  `self.task` if it is running (its error is swallowed because `run_once` already records it), then waits with
  `async with self.lock: pass`.
- `main.py:64` lifespan: `await assign_service.drain()` before `timer.cancel()` and the session closes.
- `assign_service.lock.locked()` is now in busy (item 1).
- Launcher `watch_updates` (`launcher.py:168`): when the step is restart, it checks `server.should_exit` and then
  `app_busy(url)` once more right before setting RESTART. If the app is busy or the answer is unknown, it goes back
  to retry.

### 3. No restart loop (`backend/launcher.py`)
- `:35` `FAILED_FILE = RUNTIME / 'self_update.json'`. `:76` `failed_target()` treats an unreadable file as absent.
  `:83` `record_failed(target)` writes `{"failedTarget", "at"}` and logs
  `[self-update] update could not be applied; waiting for a newer version`.
- `:56` `update_waiting` returns False while `origin/main == failedTarget`. When origin/main is newer, it removes
  the file and goes on.
- `:96` `after_update_outcome(prepared, before, now, keep_running) -> (action, notice, record_failed)` is a pure
  function. `main()` (`:389-391`) records `git rev-parse origin/main` when it says to, which includes the case
  where HEAD did not change.

### 4. A broken release keeps the app running
- `:32` `FAILED_MESSAGE`. `:91` `can_keep_running(root)` checks for `.venv\Scripts\python.exe` and
  `frontend\dist\index.html`. In after-update mode, a failed `prepare()` (a non-zero code or an exception) still
  serves when both files are there. The message is shown as a tray notice through `serve(notice=...)`, with no
  modal box, and the target is recorded. If the files are missing, the old error box is shown. Normal starts are
  unchanged.

### 5. Quit during the decision
- `watch_updates` checks `server.should_exit` both before and after the last `app_busy` and returns without RESTART.

### 6. Single instance
- `:36-37` `MUTEX_NAME = 'Local\\ACEAssistantLauncher'`, `ERROR_ALREADY_EXISTS = 183`. `:105`
  `acquire_mutex(name=None, wait_seconds=0)` (ctypes `CreateMutexW`; when the mutex already exists it closes its
  own handle and retries every 1 s until the deadline) and `:126` `release_mutex`. `:277` `show_info`
  (MessageBox with the information icon).
- `main()` `:360`: a normal start takes it without waiting. If another launcher holds it, the app opens if
  `running_url()` answers, otherwise `BUSY_STARTING_MESSAGE` is shown. An after-update start waits up to 30 s and
  stops quietly (logged) if it still cannot get the mutex. `:406` the restarting process releases the mutex right
  before `Popen`.

### Minors
- 7: `:405-414` the restart `Popen` is wrapped in `try`. A failure is logged and shows `show_error(... Start it
  again from its shortcut.)`.
- 8: `serve()` `:337-349`, in the `finally` after `server.run()` returns: if RESTART is set it waits
  `NOTIFY_SECONDS`, so the toast stays visible while the server is already down (no busy race any more), then
  `icon.stop()`. The watch no longer stops the icon itself.
- 9: `:47` launcher git runs with `GIT_TERMINAL_PROMPT=0` and `GCM_INTERACTIVE=never` on top of `os.environ`.
- 10: tests below. `test_health_reports_busy` now swaps `planning_lock` for a `FakeLock` through monkeypatch
  (no `asyncio.run`).
- Extra (log and fetch noise, because busy can now last hours while an ACE tab is open): while an update waits,
  each minute only `/health` is asked. Git (`update_waiting`) runs again only once the app is idle, and the
  "busy" line is logged once per busy period, not every minute. "no update waiting" is still logged hourly.
- `CLAUDE.md:32-37` describes the busy signals, `BACKGROUND_POLLS` and `runtime/self_update.json`.

## Tests added or changed
- `tests/test_api.py:85` `test_health_reports_busy` (planning_lock, agent draft, assign running, assign lock,
  agent_session lock; existing keys kept). `:109` `test_health_is_busy_while_an_ace_tab_is_open` (open page, closed
  page, disconnected browser, reader-only page, agent_session tab, attribute error -> busy). `:136`
  `test_health_is_busy_for_15_minutes_after_a_request` (stubbed `main.clock`; polls ignored; 899 s busy, 901 s idle).
  `quiet_app` stubs sessions, locks and activity, so the tests do not depend on order. The fake locks and sessions
  support the lifespan drain and close.
- `tests/test_assign.py:311` `test_drain_waits_for_the_run_in_progress_and_refuses_new_ones` (a fake run holds the
  lock; drain returns only after it; `start_run` raises; `run_once` returns None; `due()` False). `:335`
  `test_drain_survives_a_failed_run`.
- `tests/test_launcher.py`: watch restart (re-ask before restart, icon not stopped by the watch), git asked again
  only when idle with one busy log line, back to hourly when the update went away, busy during the decision ->
  retry, Quit during the decision -> no restart, failedTarget recorded/honoured/cleared by a newer version,
  unreadable failed file, `after_update_outcome` table, `can_keep_running`, git env and NO_WINDOW, mutex
  acquire/second-acquire/release with a test-only name, message texts.

## RED (before the fixes)
```
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/test_launcher.py
9 failed, 13 passed  (AttributeError: no record_failed / FAILED_MESSAGE / after_update_outcome / can_keep_running /
acquire_mutex; KeyError 'env'; watch tests: icon stopped by the watch, no re-ask before restart, restart after Quit)
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/test_api.py
3 failed, 7 passed  (AttributeError: backend.main has no attribute 'last_activity')
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/test_assign.py -k drain
2 failed, 23 deselected  (AttributeError: 'AssignService' object has no attribute 'due' / 'drain')
```
The two watch tests added afterwards for the git and log noise change were written against the new behaviour.

## GREEN (one file per call)
```
tests/test_launcher.py     : 24 passed in 0.14s
tests/test_api.py          : 10 passed, 1 warning in 0.90s
tests/test_assign.py       : 25 passed, 1 warning in 1.38s
tests/test_planner.py      : 7 passed in 0.16s
also, because the middleware changed: test_tasks 33 passed, test_status 13 passed, test_agent_drafts 12 passed,
test_mcp_server 10 passed, test_agent_runner 35 passed (44 s), test_settings 21 passed
.\.venv\Scripts\python.exe -c "import backend.launcher"  -> import ok
```

## Concerns (round 1)
- **Updates now wait for real quiet.** Any open page in the visible ACE Chrome, or any user request in the last
  15 minutes, blocks the restart. A user who keeps an ACE tab open from the app all day only gets the update after
  closing it (or on the next start). This follows the ruling, but it is worth knowing.
- **Drain can make Quit slow.** Quit, or the restart, waits for a running ticket assignment run to finish (up to
  `RUN_LIMIT` tickets). The ruling asked for this; it is not cancelled early.
- **`BACKGROUND_POLLS` must be kept up to date.** A new periodic frontend call that is not listed there would keep
  the app "busy" forever while its page is open.
- `ace_tab_open` answers True when attribute access raises, so a permanently broken session object would block
  updates until the next start.
- Not verified end to end: no real restart, toast, mutex hand-over between two real launcher processes, or
  prepare failure was exercised (by the constraints). The mutex test uses a real Windows mutex with a test-only
  name.

---

# Fix round 2

Pressing Quit after the watch has already decided to restart now cancels the restart. The tray Quit handler moved
out of `serve()` into the module-level `quit_app(server, icon)` (`backend/launcher.py:277`). It sets the global
`RESTART = False`, then stops the icon and sets `server.should_exit`, so `main()` does not start a new launcher.
The tray menu calls it through `on_quit` (`:321`, `:333`). I also fixed the style nit `self.running ={` to
`self.running = {` in `backend/app_assign.py:366`. I wrote the new test
`tests/test_launcher.py::test_quit_after_the_restart_was_decided_cancels_it` first. RED:
`.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/test_launcher.py` gave `1 failed, 24 passed`
(AttributeError: no `quit_app`). GREEN, one file per call: `tests/test_launcher.py` 25 passed in 0.17s,
`tests/test_assign.py` 25 passed, 1 warning in 1.42s, and `import backend.launcher` works. Nothing was committed.
