# Daily Auto-Draft Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** At the end of the user's shift, and on the first start each morning, the app drafts any unfilled working day in the background, then notifies and opens the app on that day for review and Fill.

**Architecture:** A watcher thread in the launcher (`backend/launcher.py`) runs the OS-neutral `backend/daily_watch.py` every 5 minutes; it talks to the backend over HTTP (`/status/check-day`, `/agent/drafts`, `/agent/agents`, `/agent/draft-stream`, `/health`, new `/review`). OS-specific bits are two small modules: `backend/notify.py` (notifications) and `backend/autostart.py` (start at sign-in). The page opens on the day via `?review=YYYY-MM-DD` or, when already open, via `pendingReview` in `/health`.

**Tech Stack:** Python 3.11 stdlib (`urllib`, `json`, `winreg`, `plistlib`), FastAPI, pytest; React 19 + vitest.

**Spec:** `docs/superpowers/specs/2026-12-01-daily-auto-draft-design.md` — read it first.

## Global Constraints

- Every backend test file runs on its own: `.venv/bin/python -m pytest -q -p no:cacheprovider tests/<file>.py` (on Windows `.\.venv\Scripts\python.exe -m pytest …`). Never run the whole suite in one go.
- On this Mac, `tests/test_launcher.py::test_git_never_asks_for_credentials` and `::test_only_one_launcher_at_a_time` already fail (Windows-only); every other test must pass.
- Tests never read the real PC, ACE, agents, registry or home folder: stub them (temp dirs, fake clients, fake `winreg`).
- Read settings with `backend.config.setting()`, never `os.environ`.
- Every request to the backend sends header `X-ACE-Client: 1`.
- Any child process the launcher starts passes `**NO_WINDOW`.
- User-facing text is plain and modest; no text under 12 px; spacing 4/8/12/16/24/32/40 px.
- Setting key stays `ACE_REMINDER` (default on); `Settings.reminder` keeps its name.
- Shift end: 18:00 when `ACE_SHIFT` is `'9'`, else 19:00; `ACE_DAILY_WATCH_AT=HH:MM` overrides it (test hook).
- Catch-up start: 08:15 when `ACE_SHIFT` is `'9'`, else 09:15. Catch-up looks at the last 3 working days before today.
- Tick: every 300 s, first tick 60 s after the server is up. At most 4 tries per item per day.
- State file `runtime/daily_watch.json`; entries older than 14 days dropped.
- Never commit `.env`, `runtime/`, or the user's unrelated working-tree changes (`backend/app_tasks.py`, `backend/services/excel_online.py`, `tests/test_tasks.py`, `tests/test_excel_online.py`, `.gitignore`, `.vscode/tasks.json`, `.ignore`).

## Review Focus

1. PC asleep at shift end, woken at 22:30 the same day → the evening item still runs. Woken after midnight → no evening item for yesterday; the morning catch-up covers it (Task 1 test `test_evening_due_until_midnight_only`).
2. The draft stream drops mid-run (backend restarted for an update, agent crash) → counts as a failed try and is retried on a later tick, never marked done silently (Task 2 test `test_stream_error_is_a_retry`).
3. Monday morning: catch-up must reach back over Sunday to Saturday and skip leave days (Task 1 test `test_catchup_days_skip_sunday`; leave comes back from check-day as `leave` → Task 2 `test_leave_and_filled_are_quiet`).
4. Several days missing at once → one notification naming them all, the app opened on the earliest (Task 2 test `test_one_notification_for_several_days`).
5. The user is in the middle of an ACE fill when the watcher ticks (check-day returns 409) → no notification, retried later (Task 2 test `test_busy_ace_is_retried`).

---

### Task 1: Watch decisions (`backend/daily_watch.py`, pure part)

**Files:**
- Create: `backend/daily_watch.py`
- Test: `tests/test_daily_watch.py`

**Interfaces:**
- Produces:
  - `shift_end(shift: str, override: str = '') -> datetime.time`
  - `catchup_start(shift: str) -> datetime.time`
  - `due_items(now: datetime, today: date, shift: str, state: dict, override: str = '') -> list[Item]` where `Item = NamedTuple('Item', [('id', str), ('slot', str), ('day', date)])`; `slot` is `'evening'` or `'catchup'`; `id = f'{slot}:{today.isoformat()}:{day.isoformat()}'`. Catch-up items oldest first, then the evening item. Excludes ids in `state['done']` and ids with `state['tries'][id] >= 4`.
  - `load_state(path: Path) -> dict` (missing/unreadable → `{'done': [], 'tries': {}}`), `save_state(path: Path, state: dict, today: date) -> None` (drops ids whose middle date is more than 14 days before `today`).
  - `MAX_TRIES = 4`, `TICK = 300`, `FIRST_TICK = 60`, `STATE_FILE = RUNTIME / 'daily_watch.json'`.

- [ ] **Step 1: Write the failing tests** in `tests/test_daily_watch.py`:
  - `test_shift_end_and_catchup_start`: `shift_end('9') == time(18)`, `shift_end('10') == time(19)`, `shift_end('10', '17:30') == time(17, 30)`, `catchup_start('9') == time(8, 15)`, `catchup_start('10') == time(9, 15)`.
  - `test_evening_due_until_midnight_only`: `today = date(2026, 12, 1)` (Tue). At `18:59` with shift `'10'` → no evening item; at `19:00` and `22:30` → one item `Item('evening:2026-12-01:2026-12-01', 'evening', date(2026,12,1))`. At `00:30` on 12-02 → no evening item for 12-01.
  - `test_no_evening_on_sunday`: `today = date(2026, 12, 6)` at 20:00 → no evening item.
  - `test_catchup_days_skip_sunday`: `today = date(2026, 12, 7)` (Mon) at 09:15, shift `'10'` → catch-up days `[date(2026,12,3), date(2026,12,4), date(2026,12,5)]` (Thu, Fri, Sat), oldest first. At 09:14 → none.
  - `test_done_and_exhausted_items_are_not_due`: an id in `state['done']` and an id with `tries == 4` are both left out.
  - `test_state_roundtrip_and_pruning(tmp_path)`: unreadable file → default; save then load keeps recent ids; an id whose middle date is 15 days old is dropped.

- [ ] **Step 2: Run** `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_daily_watch.py` → FAIL (module missing).

- [ ] **Step 3: Implement** the functions above in `backend/daily_watch.py`. Working days via `backend.app_rules.is_working_day`. No Windows-only imports at module level.

- [ ] **Step 4: Run** the same command → PASS.

- [ ] **Step 5: Commit** `git add backend/daily_watch.py tests/test_daily_watch.py && git commit -m "feat(daily-watch): due evening and catch-up items"`

---

### Task 2: Watch run (`daily_watch.run_once`) and its HTTP client

**Files:**
- Modify: `backend/daily_watch.py`
- Test: `tests/test_daily_watch.py`

**Interfaces:**
- Consumes: Task 1.
- Produces:
  - `class BackendClient(url: str)` with methods (all send `X-ACE-Client: 1`, JSON; any `OSError`/`ValueError`/non-2xx → `None`):
    - `check_day(day: date) -> dict | None` — `POST /status/check-day {"day": iso}`, timeout 180 s.
    - `drafts() -> list[dict] | None` — `GET /agent/drafts`.
    - `agents() -> list[dict] | None` — `GET /agent/agents`.
    - `draft(agent: str, day: date) -> dict | None` — `POST /agent/draft-stream {"fromDate": iso, "agent": agent}`; reads the SSE lines (`data: {...}`) to the end with a 1200 s timeout; returns the `{"type": "result", ...}` event, `None` on an `error` event or a dropped stream.
    - `page_open() -> bool` — `GET /health` → `bool(body.get('pageOpen'))`.
    - `review(day: date) -> bool` — `POST /review {"day": iso}`.
  - `Outcome = NamedTuple('Outcome', [('day', date), ('kind', str)])`, kind ∈ `'drafted'`, `'no_agent'`, `'no_work'`, `'partial'`, `'unreadable'`.
  - `run_once(client, now: datetime, today: date, shift: str, state: dict, preferred_agent: str, override: str = '') -> list[Outcome]` — mutates `state`.
  - `message(outcomes: list[Outcome]) -> str | None`
  - `review_day(outcomes: list[Outcome]) -> date | None` — earliest day whose kind is `drafted`, `no_agent` or `no_work`.

Per due item (spec "run_once"): `check_day` → `None` or status `unchecked` → `tries[id] += 1`; if it reaches 4 → mark done and outcome `unreadable`. `filled`/`leave`/`weekend`/`future` → mark done, no outcome. `partial` → done, outcome `partial`. `missing`/`failed` → if `drafts()` lists the date → outcome `drafted`; else pick agent: `preferred_agent` if in `agents()` with `installed` and `verified`, else the first such; none → `no_agent`. Otherwise `draft()`: `None` → `tries += 1` (at 4 → done + `no_agent`), not done; `result.plans` non-empty → `drafted`; `result.noWork` contains the date → `no_work`; `result.failed` non-empty → `no_agent`; `result.skipped` non-empty → done, no outcome. Mark done whenever an outcome is produced. Each day is handled once per run even if both slots name it.

Exact copy (`message`): one sentence per kind present, in this order, dates formatted `%a %d %b`, joined as `A`, `A and B`, `A, B and C`; sentences joined with a space:
- drafted: `Your ACE timesheet for {dates} is drafted. Review it and press Fill.`
- no_agent: `{dates} isn't filled in ACE. Open ACE Assistant and type or speak your day.`
- no_work: `No work was found for {dates}. If you were on leave, mark it on the Dashboard; otherwise type or speak your day.`
- partial: `{dates} is only partly filled in ACE. Finish it in ACE.`
- unreadable: `ACE Assistant could not check {dates} in ACE (sign-in or network). Open ACE Assistant to check it.`

- [ ] **Step 1: Write the failing tests** (a `FakeClient` with canned answers and a call log):
  - `test_missing_day_is_drafted_and_announced`: check-day `missing`, no stored draft, agents `[{'id':'claude','installed':True,'verified':True}]`, draft result `{'plans':[{...date...}], 'noWork':[], 'failed':[], 'skipped':[]}` → outcomes `[Outcome(day,'drafted')]`, `draft` called with `'claude'`, item in `state['done']`; `message(...) == 'Your ACE timesheet for Tue 01 Dec is drafted. Review it and press Fill.'`.
  - `test_existing_draft_is_not_redrafted`: `drafts()` lists the date → `draft` never called, outcome `drafted`.
  - `test_leave_and_filled_are_quiet`: statuses `leave`, `filled` → no outcomes, both done.
  - `test_partial_day_is_not_drafted`: outcome `partial`, `draft` not called.
  - `test_busy_ace_is_retried`: `check_day` → `None` three times then `missing` → no outcome on the first three runs, `tries == 3`, drafted on the fourth.
  - `test_unreadable_after_four_tries`: `check_day` always `None` → fourth run gives `unreadable`, done.
  - `test_stream_error_is_a_retry`: `draft` → `None` → no outcome, not done, `tries == 1`.
  - `test_no_agent_installed`: `agents()` empty → `no_agent`, `draft` not called.
  - `test_preferred_agent_falls_back`: preferred `antigravity` not installed → first installed+verified used.
  - `test_one_notification_for_several_days`: outcomes drafted for Sat 05 Dec and Mon 07 Dec plus no_work for Fri 04 Dec → `message` is `'Your ACE timesheet for Sat 05 Dec and Mon 07 Dec is drafted. Review it and press Fill. No work was found for Fri 04 Dec. If you were on leave, mark it on the Dashboard; otherwise type or speak your day.'`; `review_day` → `date(2026,12,4)`.
  - `test_backend_client_reads_the_stream(monkeypatch)`: patch `urllib.request.urlopen` to return lines `b'data: {"type":"step"}\n\n'`, `b'data: {"type":"result","plans":[]}\n\n'` → `draft()` returns the result dict; an `error` event → `None`; request has header `X-ACE-Client: 1`.

- [ ] **Step 2: Run** `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_daily_watch.py` → new tests FAIL.
- [ ] **Step 3: Implement** `BackendClient`, `run_once`, `message`, `review_day`.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `git commit -m "feat(daily-watch): check, draft and announce unfilled days"` (only the two files).

---

### Task 3: Notifications and start at sign-in per OS

**Files:**
- Create: `backend/notify.py`, `backend/autostart.py`
- Test: `tests/test_notify_autostart.py`

**Interfaces:**
- Produces:
  - `notify.send(text: str, title: str = 'ACE Assistant', icon=None, platform: str = sys.platform, run=subprocess.run) -> bool` — Windows (`win32`): `icon.notify(text, title)` when `icon` is given; macOS (`darwin`): `run(['osascript', '-e', f'display notification {q(text)} with title {q(title)}'], **NO_WINDOW, timeout=10)` where `q` quotes for AppleScript (wrap in `"`, escape `\` and `"`); Linux: `run(['notify-send', title, text], …)` when `shutil.which('notify-send')`. Returns False on any exception (logged via `print`).
  - `autostart.sync(on: bool, platform: str = sys.platform, home: Path = Path.home(), registry=None) -> None` — idempotent; `on` writes the entry, off removes it. Command: `[<python>, '-m', 'backend.launcher', '--background']` where `<python>` is `ROOT/.venv/Scripts/pythonw.exe` on Windows (fallback `sys.executable`), else `sys.executable`; working dir `ROOT`.
    - Windows: `registry` defaults to `winreg`; key `HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Run`, value name `ACE Assistant`, value `subprocess.list2cmdline(command)`.
    - macOS: `home/Library/LaunchAgents/com.akhilsystems.ace-assistant.plist` via `plistlib` with `Label`, `ProgramArguments`, `WorkingDirectory`, `RunAtLoad: True`.
    - Linux: `home/.config/autostart/ace-assistant.desktop` with `[Desktop Entry]`, `Type=Application`, `Name=ACE Assistant`, `Exec=` (quoted command), `Path=` ROOT, `X-GNOME-Autostart-enabled=true`.
  - `autostart.is_enabled(platform=…, home=…, registry=None) -> bool`.
  - Note: `--background` is read by Task 5's launcher, so the launcher must `os.chdir(ROOT)` first (the Run key has no working directory).

- [ ] **Step 1: Write the failing tests:** `test_mac_notification_quotes_text` (fake `run` gets `display notification "Say \"hi\"" with title "ACE Assistant"`), `test_windows_notification_uses_tray_icon`, `test_linux_without_notify_send_is_quiet`, `test_send_never_raises`; `test_autostart_mac_plist(tmp_path)` (plist readable, `RunAtLoad` true, args end with `--background`; `sync(False)` removes it), `test_autostart_linux_desktop(tmp_path)`, `test_autostart_windows_registry` (fake registry object recording `SetValueEx`/`DeleteValue`; deleting a missing value is fine), `test_sync_is_idempotent`.
- [ ] **Step 2: Run** `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_notify_autostart.py` → FAIL.
- [ ] **Step 3: Implement** both modules; `import winreg` only inside the Windows branch.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `git commit -m "feat: notifications and start at sign-in on Windows, macOS and Linux"`.

---

### Task 4: Backend — page presence and pending review

**Files:**
- Modify: `backend/main.py` (middleware ~line 95, `/health` ~line 172, new routes next to it; `BACKGROUND_POLLS` ~line 81)
- Test: `tests/test_review_api.py` (use FastAPI `TestClient` as other backend API tests do; look at an existing API test for the fixtures that stub ACE)

**Interfaces:**
- Produces:
  - `GET /health?page=1` records `last_page_poll = clock()`; `/health` returns `pageOpen: bool` (a page poll within the last 60 s) and `pendingReview: str | None`.
  - `POST /review {"day": "YYYY-MM-DD"}` → stores `pending_review = day`; `{"ok": true}`.
  - `POST /review/seen {"day": ...}` → clears `pending_review` when it equals `day`; `{"ok": true}`.
  - Both POSTs added to `BACKGROUND_POLLS` (they say nothing about the user being at work).

- [ ] **Step 1: Write the failing tests:** `test_page_open_only_after_a_page_poll` (monkeypatch `main.clock`; `/health` alone → `pageOpen` False; `/health?page=1` then `/health` → True; 61 s later → False); `test_pending_review_until_seen` (POST `/review` → `/health.pendingReview == '2026-12-01'`; `/review/seen` with another day leaves it; with the same day clears it); `test_review_needs_client_header` (POST without `X-ACE-Client` → 403).
- [ ] **Step 2: Run** `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_review_api.py` → FAIL.
- [ ] **Step 3: Implement.** Request model `ReviewDay(StrictModel)` with `day: date` in `backend/app_models.py`.
- [ ] **Step 4: Run** → PASS; also run `tests/test_launcher.py` (`app_busy` health reads) → only the two known Windows failures.
- [ ] **Step 5: Commit** `git commit -m "feat(api): page presence and pending review in /health"`.

---

### Task 5: Launcher — run the watcher, `--background`, start at sign-in

**Files:**
- Modify: `backend/launcher.py` (docstring point 5; `REMINDER_*`/`NOT_FILLED`, `reminder_due`, `reminder_text`, `checked_day`, `check_day`, `watch_reminders` ~lines 41–284; `serve` ~364–420; `main` ~436–481)
- Test: `tests/test_launcher.py` (replace the reminder tests at ~lines 307–350; keep `test_last_working_day_skips_sunday` only if `last_working_day` stays used, else delete both)

**Interfaces:**
- Consumes: `daily_watch.{due_items, run_once, message, review_day, load_state, save_state, STATE_FILE, TICK, FIRST_TICK, BackendClient}`, `notify.send`, `autostart.sync`.
- Produces:
  - `watch_daily(server, url: str, icon_holder: dict, pause=wait_while_serving, now=datetime.now, client=None, open_url=webbrowser.open, send=notify.send) -> None`: first `pause(server, FIRST_TICK)`, then loop `pause(server, TICK)`. Each tick: `autostart.sync(daily_wanted())` (errors logged); if `daily_wanted()`, call `run_once(...)` with `today_ist()`, `setting('ACE_SHIFT','10')`, `setting('AGENT_DEFAULT','antigravity')`, `setting('ACE_DAILY_WATCH_AT')`; save state; if `message(outcomes)`: `send(text, TITLE, icon_holder.get('icon'))`; `day = review_day(outcomes)`: if `day` → `client.review(day)` when `client.page_open()`, else `open_url(f'{url}/?review={day.isoformat()}')`.
  - `daily_wanted() -> bool` — the former `reminder_wanted` (login saved and `ACE_REMINDER` on).
  - `main()`: `os.chdir(ROOT)` first; `background = '--background' in sys.argv[1:]`; a second launcher with `--background` does nothing (no browser); `serve(open_browser=not (after_update or background), …)`.

- [ ] **Step 1: Write the failing tests:** `test_watch_daily_notifies_and_opens_the_day` (fake client: page closed; `run_once` patched to return `[Outcome(date(2026,12,1),'drafted')]` → `send` got the drafted message, `open_url` got `'http://x/?review=2026-12-01'`); `test_watch_daily_uses_the_open_page` (page open → `client.review` called, `open_url` not); `test_watch_daily_quiet_when_switched_off` (`daily_wanted` False → `run_once` not called, `autostart.sync(False)` called); `test_background_start_does_not_open_the_browser` (patch `acquire_mutex`, `running_url`, `with_splash`, `serve`; argv `['--background']` → `serve` called with `open_browser=False`; with another launcher running → `webbrowser.open` not called).
- [ ] **Step 2: Run** `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_launcher.py` → new tests FAIL.
- [ ] **Step 3: Implement**; start `watch_daily` instead of `watch_reminders` in `serve` (only when `watch`). Delete the reminder code and `runtime/reminder.json` handling. Update the module docstring point 5.
- [ ] **Step 4: Run** → PASS except the two known Windows-only tests; also `tests/test_daily_watch.py`, `tests/test_notify_autostart.py`.
- [ ] **Step 5: Commit** `git commit -m "feat(launcher): daily draft watcher, background start, start at sign-in"`.

---

### Task 6: Frontend — open on the review day, settings wording

**Files:**
- Modify: `frontend/src/agent.js` (pure helpers), `frontend/src/main.jsx` (`Root` ~line 610, `App` jump effect ~line 78), `frontend/src/settings.jsx:169-172`, `frontend/src/welcome.jsx:147-150`
- Test: `frontend/src/agent.test.js` (create if absent; else add to the existing test file for `agent.js`)

**Interfaces:**
- Consumes: Task 4 (`/health?page=1` → `pendingReview`, `POST /review/seen`), `GET /agent/drafts/{day}`.
- Produces:
  - `reviewFromSearch(search: string) -> string | null` — the `review` query value when it matches `^\d{4}-\d{2}-\d{2}$`, else null.
  - `reviewAction({edited: boolean, busy: boolean}) -> 'load' | 'offer'` — `'offer'` when the date has unsaved edits or a fill/draft is running, else `'load'`.
  - `Root`: on mount, `reviewFromSearch(location.search)` → `setJump({date, at: Date.now(), review: true})`, `setMode('timesheet')`, then `history.replaceState(null, '', location.pathname)`. A 15 s poll (skipped while `document.hidden`) of `api('/health?page=1')`; when `pendingReview` is set → same jump + `api('/review/seen', {day})`.
  - `App` jump effect: after setting the date, when `jump.review`: fetch `/agent/drafts/${jump.date}`; `reviewAction(...)` `'load'` → `setPlans(current => mergeIncomingDraft(current, draft, false).plans)` and `markSeen(draft.date, …)`; `'offer'` → `setDraftNotice({draft, createdAt: null, text: \`A new draft from your agent for ${draft.date} is ready. Load it?\`})`. A missing draft (404) is ignored.
  - Settings and welcome checkbox copy: label **`Draft my day at the end of my shift and catch up on missed days`**; help `ACE Assistant starts when you sign in. After your shift it drafts the day with your AI helper and opens it for you to review. Nothing is saved in ACE until you press Fill.`

- [ ] **Step 1: Write the failing vitest tests:** `reviewFromSearch('?review=2026-12-01') === '2026-12-01'`, `reviewFromSearch('?review=x') === null`, `reviewFromSearch('') === null`; `reviewAction({edited:false,busy:false}) === 'load'`, `reviewAction({edited:true,busy:false}) === 'offer'`, `reviewAction({edited:false,busy:true}) === 'offer'`.
- [ ] **Step 2: Run** `cd frontend && npx vitest run src/agent.test.js` → FAIL.
- [ ] **Step 3: Implement** the helpers and the wiring above.
- [ ] **Step 4: Run** `cd frontend && npm test` → PASS, and `npm run build` succeeds.
- [ ] **Step 5: Commit** `git commit -m "feat(ui): open the day to review from the watcher; settings wording"`.

---

### Task 7: Docs and project skill

**Files:**
- Modify: `CLAUDE.md` (launcher paragraph under Commands; the `ACE_REMINDER` mention in the `app_settings.py` bullet)
- Create: `.claude/skills/testing-daily-watch/SKILL.md` (follow `.claude/skills/creating-project-skills` conventions; add a row to the CLAUDE.md "Project skills" table)

**Interfaces:**
- Consumes: everything above (names only).

- [ ] **Step 1: Update `CLAUDE.md`:** replace the tray-reminder wording with: the launcher's daily watcher (`backend/daily_watch.py`, every 5 min) drafts today after the shift end (18:00 / 19:00, `ACE_DAILY_WATCH_AT` overrides for tests) and catches up the last 3 working days from 08:15 / 09:15; it notifies (`backend/notify.py`) and opens `/?review=DATE` or sets `pendingReview` when a page is open; state in `runtime/daily_watch.json`; the launcher keeps a start-at-sign-in entry (`backend/autostart.py`, `--background`: no browser) in step with `ACE_REMINDER`. Saving rules unchanged.
- [ ] **Step 2: Write the skill** `testing-daily-watch`: description "Use when testing or changing the end-of-shift auto-draft, the morning catch-up, start at sign-in or the review pop-up". Body: how the pieces fit (one paragraph); unit tests to run; a manual Windows check (set `ACE_DAILY_WATCH_AT` a few minutes ahead in `.env`, delete `runtime/daily_watch.json`, start from the shortcut, watch `runtime/app.log`, expect notification → tab on `?review=` → draft loaded → Fill); how to check the Run key / plist / .desktop entry; pitfalls (a second tab when `/health?page=1` is not polled; state file blocks a re-run the same day).
- [ ] **Step 3: Verify** with the `verifying-ace-app` skill: every touched backend test file passes on its own; `cd frontend && npm test && npm run build`.
- [ ] **Step 4: Commit** `git commit -m "docs: daily watcher in CLAUDE.md and the testing-daily-watch skill"`.
