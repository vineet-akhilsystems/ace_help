# Self-update While Running Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:subagent-driven-development. Steps use `- [ ]`.

**Goal (user, 2026-11-28):** colleagues never have to do anything to get updates. Today `update.ps1` (hourly task and
every start) skips while the app runs, so a copy left open in the tray for days never updates. The desktop launcher
should apply a waiting update by itself when the app is idle.

**Architecture:** `/health` reports `busy`; `backend/launcher.py` runs a background update-watch thread while serving.
When `origin/main` is ahead and the app is idle, it stops the server, starts a fresh detached launcher with
`--after-update`, and exits; the fresh launcher runs the normal `prepare()` (update.ps1 pulls now that the app is
down, then builds) behind the splash, serves without opening the browser, and shows a tray notification.

## Global Constraints
- Only `backend.launcher` self-updates; `backend.run` / `start.ps1` behaviour is unchanged.
- Same safety rules as `update.ps1`: only on branch `main`, only when `git status --porcelain --untracked-files=no` is
  empty, only fast-forward (update.ps1 does the merge; the launcher only *detects* `HEAD != origin/main` after
  `git fetch origin main`). Never restart while busy. Every child process passes `**NO_WINDOW` (`backend.config`).
- `busy` is true while any of: `session.lock` or the assignment account's session lock is held, `planning_lock` is
  held, `agent_drafts.current` is not None, `assign_service.running` is truthy. Find the exact objects in
  `backend/main.py`.
- Timing: first check 10 minutes after the server starts, then every 60 minutes; when an update is waiting but the
  app is busy, re-check every 60 seconds until idle.
- Messages (tray notification via `pystray.Icon.notify`, best effort): before restart `Updating ACE Assistant to the
  latest version…`; after an update start `ACE Assistant was updated. Refresh the page if it is open.`
- Log each decision line to `runtime/app.log` (prefix `[self-update]`). Do not commit. Python
  `.\.venv\Scripts\python.exe`, tests one file at a time with `-p no:cacheprovider`.

## Task 1: busy flag, update watch, restart

**Files:** `backend/main.py` (`/health`), `backend/launcher.py`, new `tests/test_launcher.py`, `tests/test_api.py`.

- [ ] **Failing tests first** (record RED):
  - `tests/test_api.py`: `/health` has `busy: False` when idle; `True` while `planning_lock` is held (acquire it in the
    test) and while `agent_drafts.current` is set.
  - `tests/test_launcher.py` (pure functions, git and HTTP stubbed — never touch the real repo or network):
    - `update_waiting(run=...) -> bool`: False when branch != main, when the tree has changes, when fetch fails, when
      HEAD == origin/main; True when they differ. `run` is an injectable callable returning (code, stdout).
    - `next_step(update_available: bool, busy: bool | None) -> str` returns `'wait'` (no update), `'retry'`
      (update but busy, or busy unknown because /health failed), `'restart'` (update and idle).
    - `restart_command(after_update=True)` builds `[<pythonw next to sys.executable or sys.executable>, '-m',
      'backend.launcher', '--after-update']`.
- [ ] **Implement:**
  - `/health` adds `busy` (keep existing keys).
  - launcher: `update_waiting`, `app_busy(url) -> bool | None`, `next_step`, `restart_command`; a daemon thread in
    `serve()` (`watch_updates(server, url, icon_holder)`) using those; on `'restart'`: notify, set a module-level
    `RESTART = True`, `server.should_exit = True`, stop the tray icon. In `main()`, after `serve()` returns with
    `RESTART`: `subprocess.Popen(restart_command(), cwd=ROOT, creationflags=DETACHED_PROCESS|CREATE_NEW_PROCESS_GROUP,
    close_fds=True, **NO_WINDOW-compatible)` and return.
  - `main()` accepts `--after-update`: run `prepare()` behind the splash as usual, then `serve(open_browser=False)`
    and notify the "was updated" message once the tray icon is up.
  - Keep `serve()` usable without the watch in tests (e.g. a parameter or the thread started only from `main()`).
- [ ] **Verify:** `tests/test_launcher.py`, `tests/test_api.py`, `tests/test_planner.py` (separately); import check
  `.\.venv\Scripts\python.exe -c "import backend.launcher"`.
