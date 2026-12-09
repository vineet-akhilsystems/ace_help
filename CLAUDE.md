# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A local Windows app (FastAPI + React) that drafts the user's ACE (`http://ace.akhilsystems.com`) daily task report
and ACE tickets from their real work, then drives ACE in a Playwright-controlled Chrome. ACE is the user's real
company portal: every action there is outward-facing.

## Commands

All commands from the repo root in PowerShell unless noted. Python is always the project venv.

| What | Command |
|---|---|
| First run / full start (installs deps, builds frontend, serves on :8765) | `.\start.ps1` |
| Backend only | `.\.venv\Scripts\python.exe -m backend.run` (picks the next free port if 8765 is taken and writes it to `runtime/port.json`) |
| Frontend dev server (hot reload, proxies API to the port in `runtime/port.json`) | `cd frontend; npm run dev` → http://127.0.0.1:5174 |
| Frontend build (served by the backend from `frontend/dist`) | `cd frontend; npm run build` |
| Frontend tests | `cd frontend; npm test` (vitest; one file: `npx vitest run src/plan.test.js`) |
| Backend tests, one file | `.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/test_tasks.py` |
| One backend test | `.\.venv\Scripts\python.exe -m pytest -q tests/test_tasks.py::test_keywords_fit_ace_25_characters` |
| Register the `ace-timesheet` MCP server + skill with Claude Code / Antigravity / Codex | `.\setup_agents.ps1` |
| Get the latest `main` (skips on other branches, local edits, or while the app runs) | `.\update.ps1` |
| New PC for a non-technical user | `setup\ACE Assistant Setup.exe` (build: `ISCC.exe setup\ace-assistant.iss`): checks the internet, then runs `setup\run-step.ps1` per step (git, download latest `main`, then `install.ps1 -Step prereqs/build/agents/shortcuts`); a failure leaves a plain message in `%LOCALAPPDATA%\ACE Assistant Setup\error.txt` (log: `install.log`). `setup\Install ACE Assistant.cmd` runs `install.ps1` (all steps) without the wizard |

- Colleagues start the app from the desktop/Start-menu shortcut: `pythonw -m backend.launcher` (splash while
  `start.ps1 -PrepareOnly` updates/builds, then uvicorn + a pystray tray icon with Open/Quit; output in
  `runtime/app.log`). With no console, every child process the backend starts must pass `**NO_WINDOW`
  (`backend.config`) or a console window flashes. Icon: `assets/ace.ico`; favicon: `frontend/public/favicon.png`.
  While serving, the launcher checks `origin/main` (10 min after start, then hourly); when an update is waiting and
  `/health` says `busy: false`, it stops and starts a fresh `backend.launcher --after-update` (lines `[self-update]`
  in `runtime/app.log`). `main.app_busy` also counts open visible ACE tabs and any request in the last 15 minutes
  (except the page's background polls, `BACKGROUND_POLLS`); anything long-running must show up there or a restart
  can cut it off. A version the restart could not apply is kept in `runtime/self_update.json` and not retried.
  Daily watcher (`backend/daily_watch.py`, started by the launcher as `watch_daily`, a tick every 5 min, first one
  60 s after start): drafts today 30 minutes before the shift ends (`evening_at`; the shift ends at day start + 9:15 (`day_end`, or the override + 30 min), +1 h when a lunch break is set (asked 2026-12-01);
  the 30 minutes asked 2026-12-09; `ACE_DAILY_WATCH_AT=HH:MM` sets the draft time for tests), then `remind_today` notifies every 15
  minutes until the shift ends while today is still empty in ACE, and catches up the last 3 working days from day start − 0:30 (day start: `app_rules.day_start`, the recorded PC time in `runtime/day_start.json` or the start setting). It notifies (`backend/notify.py`),
  then opens `/?review=DATE` in the browser, or sets `pendingReview` (`POST /review`) when an app page is open
  (`/health` `pageOpen`, kept alive by the page's `/health?page=1` poll). State: `runtime/daily_watch.json` (max 4 tries per
  item per day; ACE busy with another job counts none, and when ACE cannot be read the tick stops after one sign-in
  and counts a try for every waiting day). The launcher also keeps a start-at-sign-in entry (`backend/autostart.py`: Run key / LaunchAgent /
  `.desktop`; it runs the script `ace_assistant.pyw --background`, which opens no browser — a script path, not `-m`,
  because Windows starts it in System32) in step with `ACE_REMINDER`, rewriting an entry from another folder or an
  older version (`autostart.is_current`); switching the setting off in Settings removes it at once. Saving rules are
  unchanged: the watcher only drafts; the user reviews and fills.
  Reminders (asked 2026-12-08: "yesterday must be in ACE before 11 am"): `daily_watch.remind_unfilled` checks the
  last 3 working days once a slot — every 30 min from day start − 0:30 until `FILL_BY` (11:00), then hourly until
  the shift ends — and notifies while one is still empty ("You have not filled ACE for …"; after 11:00 "still not
  filled … due by 11:00"), opening `/?review=DATE` once per day (`first_reminder_day`) and only when no app page is
  open (an open page is never switched). A filled or leave day is not checked again that day, a partly filled one is
  told once (`quiet:` in the state file); an unreadable ACE spends the slot (one sign-in per slot).
  macOS/Linux (`launcher.WINDOWS` false): a lock file in `runtime/` replaces the mutex; no `start.ps1`, splash, tray
  icon or self-update (the copy runs as it is); errors become notifications; on macOS the launcher takes PATH from
  the interactive login shell (`login_path`, `zsh -ilc`, so `~/.zshrc` additions such as `~/.local/bin` count), because launchd gives only `/usr/bin:/bin:/usr/sbin:/sbin`. launchd caches a loaded
  LaunchAgent: after the plist changes, `launchctl bootout gui/$UID/com.akhilsystems.ace-assistant` then `bootstrap`
  it (a `kickstart` reruns the old definition); the new file is read anyway at the next sign-in.
- `start.ps1` runs `update.ps1` first and only reinstalls/rebuilds when `HEAD` differs from `runtime/built.txt` or the
  tree is dirty (`-Rebuild` forces it, `-Open` opens the browser). Colleagues' copies track `main`, so merging to
  `main` is a release. Never put personal settings in tracked files: they belong in `.env` / `runtime/`.

- Run backend tests **file by file** (e.g. a loop over `tests/test_*.py` with a timeout). A single `pytest` run of the
  whole suite has hung for many minutes in this environment while each file passes in seconds;
  `tests/test_agent_runner.py` (~50 s) and `tests/test_browser_fill.py` (~20 s) are the slow ones.
- The backend has no auto-reload. After backend changes the user must restart `start.ps1` / `backend.run`; a stale
  backend with a fresh frontend shows errors like `agent: Extra inputs are not permitted`.
- No linter is configured.

## Architecture

**Backend (`backend/`)** — one FastAPI app in `main.py` holding singletons: `Session` (ACE browser), `Timesheets`
(daily report), `TaskCreator` (ACE New Task), `StatusScanner` (month status). A middleware only accepts
localhost origins and requires the `X-ACE-Client: 1` header on POSTs, `/tasks*`, `/status`, `/agent/*` — every
frontend/agent call must send it. Long operations stream Server-Sent Events (`*-stream` endpoints; the frontend
reads them with `streamEvents` in `frontend/src/api.js`).

- `app_session.py` — Playwright with the system Chrome (`ACE_BROWSER_CHANNEL`, default `chrome`). A **visible**
  browser for tabs the user must see (fills) and a **headless reader** (`session.background(path)`) for ticket and
  status reads. Login state is cached in `runtime/storage_state.json`; ACE's login form has to be submitted twice.
  `session.lock` serialises all ACE work; take it with `app_session.work(session, label, stoppable)` so busy
  messages, `/health.ace` and the Stop bar (`ace-activity.jsx`, `POST /ace/stop`) name the job. Stoppable jobs check
  `should_stop(session)` between days/tickets/pages, never inside one.
- `app_timesheet.py` — Daily Task Report (`/TimeSheet/TimeSheet.aspx?Mpg=P3`): fills rows, verifies the grid, keeps
  one tab per date, saves a day only with `ACE_TIMESHEET_AUTOSAVE` on, after a verified fill (otherwise the user saves). After filling, removes ACE's unsaved zero-length rows (`hdnRowId=0`,
  start == end, total 00:00; `remove_injected`; saved rows are never touched). Also scrapes the user's Assigned tickets (`tickets()`, cached in
  `runtime/tickets_cache.json`).
- `app_tasks.py` — ACE New Task form (`/Tasks/TaskPageN.aspx?Mpg=P171`, field ids prefixed `T =
  'ctl00_ContentPlaceHolder1_Tasks1_'`; option lists cached in `runtime/ace_task_form.json`). Drafting
  (`make_task_drafts` → coding agent), deterministic drafts for untagged timesheet rows, filling, verifying every
  field, and saving (`save=True` only via `POST /tasks/create`). `TaskCreator.saved` remembers each saved draft so a
  retry never creates a duplicate ticket. Each ticket is processed independently; one failure doesn't stop the rest.
- Ticket assignment: `app_assign.py` (`AssignService`: read the bug sheet, create tickets for other people as the
  `ACE_ASSIGN_ACCOUNT` login with its own `Session`, find numbers in that account's Sent list, ledger, 30-minute
  timer started in `main.lifespan`), `assign_rules.py` (sheet row → draft; mirrors `frontend/src/assign.js`, both
  checked against `tests/fixtures/assign_cases.json`), `services/xlsx.py` (stdlib .xlsx reader),
  `services/excel_online.py` (downloads the OneDrive workbook and types numbers via the Name Box in a hidden Chrome).
  Settings, ledger and timer state live in `runtime/assign_*.json`.
- `app_settings.py` — the Settings tab (`GET/POST /settings`, `/settings/pick-folder`): ACE login, `ACE_ASSIGNEE`,
  `AGENT_CONTEXT_SOURCES` (`none` when all are off), `AGENT_SCAN_ROOT`, `AGENT_DEFAULT`, Sarvam key, the start time (`ACE_START`), start from the PC switch-on time (`ACE_START_FROM_PC`) and the lunch
  break (`ACE_LUNCH`, `off` or 12:00–14:00 in 15-minute steps), written to `.env`
  with `save_setting` (values quoted so passwords survive; `.env` is read with `interpolate=False`). Secrets are
  write-only. Also `ACE_HIDDEN_TABS` (ideas/tasks/assign a person does not use), `ACE_AUTO_FILL` / `ACE_AUTO_FILL_AT` (fill and save overdue days from their draft; the time is `.env` only) and `ACE_REMINDER` (the daily
  watcher and start at sign-in; default on). Until a login and name are saved the frontend shows the three-step
  `welcome.jsx` instead of the tabs; `POST /settings/test-login` signs in once in a throwaway hidden browser.
  Without an AI helper, `POST /plan/notes` (`planner.notes_to_items`) turns notes into rows, one per line.
  A new PC starts with Documents, Desktop and Downloads (`app_settings.known_folder`) and every source on; whole
  drives are optional. Every scan goes through `safe_fs.walk` (fast `os.scandir`; skips `SYSTEM_DIRS` such as AppData
  and Program Files at any depth and `DRIVE_TOP_DIRS` such as Windows at a drive's top), and `allowed_path` refuses
  the same folders to agents. A folder inside a chosen drive is scanned once (`scan_tops`).
  AI helpers (`services/ai_tools.py`, `ai-tools.jsx` in the welcome and Settings): `GET /agent/tools`,
  `POST /agent/tools/{id}/install|sign-in|test` — npm install for Claude Code/Codex, the tool's own sign-in window,
  and a one-question test whose failure is classified (not signed in, plan limit, offline). No API keys.
- `app_rules.py` — business rules (see below). `app_models.py` — pydantic models (`StrictModel` forbids extra keys).
- `services/providers.py` — `agent_json(agent, prompt, schema)` gets structured JSON from a local coding agent CLI
  (`agy`, `claude -p --json-schema`, `codex exec --output-schema`) with no tools; Codex is a `.cmd` shim, so its prompt
  goes through stdin and its schema through `strict_schema`. Also Sarvam speech-to-text. There is no Gemini API use.
- Timesheet drafting by agent: `services/agent_runner.py` spawns the chosen CLI headless with a read-only recipe; the
  agent talks to the `ace-timesheet` MCP server (`ace_timesheet_mcp.py` → `backend/mcp_server.py`), which reads
  files/git under `AGENT_SCAN_ROOT` via `services/safe_fs.py` and calls back into the backend over HTTP (URL from
  `runtime/port.json`). `services/agent_context.py` builds the day context; `services/agent_drafts.py` validates a
  submitted draft and turns it into a `DayPlan` via `services/planner.build_day_plan` (time allocation, ticket
  prefix, `humanize` strips file names/paths/hashes). The agent instructions live in `agent/ace-timesheet/SKILL.md`.
- `services/work_context.py` adds more day evidence to the agent context: the user's Claude Code, Codex and
  Antigravity session prompts (from `~/.claude/projects`, `~/.codex/sessions`, `~/.gemini/antigravity`; sessions
  run from the temp folder, `sdk`/`codex exec` runs and this repo are skipped; prompts before 05:00 count toward
  the previous work day), email via the `akhil-email` MCP
  server (`AGENT_EMAIL_PYTHON`) or, when that is missing, classic Outlook through COM (`outlook_mail`), Outlook
  calendar `meetings` (COM; declined/cancelled/free/all-day skipped; `Restrict` dates use the Windows short-date
  format), Chrome and Edge history titles (`BROWSERS`) and Windows Recent documents. Outlook reads never touch
  guarded fields (bodies, addresses) so no security prompt appears. Secrets and links are masked;
  `AGENT_CONTEXT_SOURCES` turns sources off. Tests must stub these so they never read the real PC.
- `services/ticket_ideas.py` scans local files/commits for a date range; `services/user_tickets.py` reads the user's
  tickets from the sibling `ace_mcp` reporting DB (`ACE_MCP_PATH`), falling back to the scraped Assigned list.

**Frontend (`frontend/src/`)** — React 19 + Vite, no router. `main.jsx` `Root` keeps all five tabs mounted
(Dashboard, Timesheet `App`, Ticket ideas, Create tasks `TaskApp`, Ticket assignment `TicketAssign` in
`ticket-assign.jsx`) so switching never loses state; cross-tab flows
pass `{..., at: Date.now()}` props through `Root` (e.g. Timesheet "Create tickets" → `ticketJob` → Create tasks;
saved tickets → `linked` → Timesheet rows tagged). Pure logic lives in `plan.js` / `agent.js` / `whats-new.js` with vitest tests;
keep new logic there rather than in components.
Every tab renders the `modeSwitch` prop first (the shared `TopBar` in `layout.jsx`: brand, tabs, Help, ACE account)
and then a `PageHeader` (title, one-line purpose, main actions). Styles follow `design/ace_design.pen`: spacing only
4/8/12/16/24/32/40 px, no text under 12px (the "Design system" block at the end of `style.css`).

## Rules that must hold

- **Timesheets are saved by the app only when the user turns on `ACE_TIMESHEET_AUTOSAVE`** (Settings → Save timesheets in ACE automatically; asked for by the user on 2026-11-28). It saves a day only after every filled row was verified and ACE's zero-length rows were removed, then re-reads the date to confirm; otherwise the user saves each day in ACE.
  Exception, asked for by the user on 2026-12-01/02 ("it should fill yesterday ACE before 11 am morning … if the laptop
  is on it should do it", fill and save without review): with `ACE_AUTO_FILL` on (default off) **and** auto-save on, the
  launcher watcher (`daily_watch.fill_overdue`, from `ACE_AUTO_FILL_AT`, default 10:30) asks `POST /fill/auto` for each of
  the last 3 working days before today. The backend fills and saves only a day still `missing`/`failed` in ACE that has a
  stored draft passing the day rules (the usual verified fill and audit log), never today, and the user gets one
  notification naming each day. A day the user is changing in the app (the page's poll reports it: `daysInUse` in
  `agent.js`) is left alone (`in_use`); a merely loaded plan, such as the morning review, is still filled.
- **ACE tickets are saved only** for drafts the user reviewed, ticked, and sent with "Create selected in ACE"
  (`/tasks/create`); "Fill only" (`/tasks/fill`) never saves. Every fill/save is appended to `runtime/audit.jsonl`.
  Timesheet → "Review & create tickets" only drafts one ticket per untagged row (status `Completed` unless the text
  says it is still in progress) and opens them on Create tasks; nothing is saved until the user presses "Create
  selected in ACE" (the user asked on 2026-12-08 to review status/client first; this replaced the 2026-11-25 one-click
  save). Once every ticket in that save has its number (`backToTimesheet` in `plan.js`), the app tags the rows and
  goes back to the Timesheet day.
  Exception, asked for by the user: **Ticket assignment** (`app_assign.py`) also saves on its own in the
  30-minute run once the user switches it on, and when the user presses Run now. Which sheet statuses get a ticket,
  and the ACE status each is created with, come only from the tab's Statuses table. The timer never creates rows that
  were waiting when it was switched on (Run now takes every waiting row and can be stopped between tickets); both hold any row whose module or person it cannot match, give no ticket to a row whose Module, Assign To or Status cell is empty (unless the tab's Empty cells rules say otherwise), and record every ticket in `runtime/assign_ledger.json`
  so a row never gets a second ticket. Its only write to the bug sheet is the ASPL number into the ticket column,
  after re-reading that row's description, assignee and status.
- Ticket defaults for the user's own work: Task Type `New Requirement`, Priority `Medium`, Client
  `Augastam (New Product)`, Module `Augastam ai`, FRD `Medium`, Status `Open` (or `Completed` when the user answers
  "Have you completed this?" yes), Client Remarks saying the client gave none because it is a new requirement from our
  side (`client_remark`), Employee Remarks a short first-person note from our side (agent-written, else
  `employee_remark`) plus, for an issue, `Root cause: …` and `Permanent fix: …` when the notes say them (ACE ticket
  guideline of 2026-12-09; `guidelineHints` in `plan.js` reminds, never blocks), Keyword the issue's Title Case name
  for ACE's weekly report (e.g. `Prescription Print Issue`, ≤ 25 chars), assignee `ACE_ASSIGNEE` (default `Vineet Kukreti`)
  ticked in Assign To. Before proposing a ticket for own work, check the user's assigned tickets.
- Timesheet day rules (`app_rules.py`, mirrored in `plan.js`; start time and lunch asked for by the user on 2026-12-01):
  working days Mon–Sat; workplace `Home` on Friday, `Office` otherwise; the first row starts at the user's start time
  (`ACE_START`, 07:00–12:00; unset it comes from `ACE_SHIFT`: 08:45 or 09:45) within 15 minutes after it, or, with
  `ACE_START_FROM_PC`, at the PC switch-on time recorded for that day (`runtime/day_start.json`); rows run in order
  with no overlap and at most one lunch gap (`ACE_LUNCH`, a 30–60 minute gap starting at or after 12:00 and ending by
  15:00; **off by default**); the work total (sum of the rows, gap excluded) is ≥ 9:00 and < 9:30; a tagged row's
  description starts with `[ASPL-NNNNNN] `; descriptions ≤ 500 chars with no file names, paths or commit hashes.
  Risk: ACE has not yet been filled with a day that has a gap; watch the first such fill (`debugging-ace-fills`).
- **Each timesheet row has its own client and module** (asked for by the user on 2026-12-04: one person can work
  for several clients in a day; the single client/module/task name in Settings was removed).
  `services/row_clients.assign_clients` sets them for agent drafts and notes: the row's ticket's client (the
  Assigned grid's Client Name column / the reporting DB), else the agent's `client`/`module` (snapped to ACE's
  cached lists), else a client of the person's own tickets that the description names (only their own clients, so
  a common phrase that is some other ACE client's name does not pick one), else the client their tickets use most,
  else `ACE_TS_CLIENT`/`ACE_TS_MODULE` (older Settings) or the developer default. The review lets the user change
  them; picking a ticket copies its client (`tagTask`); `aceFieldIssues` and `unknown_ace_field` block a fill with
  an unknown name. "Review & create tickets" uses each row's client and module.
- Everything written into ACE (timesheet rows, ticket descriptions, remarks) is the user's record of work, written
  **gently and modestly** — a plain "I fixed …, then I checked …": specific about what and where, but no praise,
  no claims about importance, no sales words (successfully, seamless, robust, proactively, took ownership). The user
  asked for this on 2026-11-26 because the earlier "show ownership and impact" wording read like showing off.
  Strictly factual: no invented results or numbers, no overstating unfinished work. See `VOICE` in
  `services/agent_context.py`, the ticket prompt in `app_tasks.py`, and `planner.soften` (run by `humanize`), which
  drops or rewords the boastful words agents still add.
- Coding agents used by the app stay read-only (no shell, no writes); keep recipes in `agent_runner.py` that way.
- **This repo is never the user's work.** Every scan (git commits, files, ticket ideas, agent `list_dir`/`read_file`/
  `git_*`) must go through `safe_fs.is_excluded`, which skips this folder, any copy named `ace_portal_automation`,
  and `AGENT_EXCLUDE` folders. New scanners must use it too.

- **Every user-facing release adds an entry to `WHATS_NEW` in `frontend/src/whats-new.js`** (newest first, dated, plain modest
  one-sentence items, no version numbers). Settings shows the latest 5; the update note lists entries newer than
  the `ace-seen-whats-new` key (newest entry date + title) in localStorage.

## ACE portal gotchas

- ASP.NET WebForms + Telerik: set dropdowns through `set_widget` (`window.$find(id)`), then `await settle(page)` to
  wait for async postbacks; typing into the RadDateTimePicker is needed for the visible text to stick.
- ACE silently truncates: **Keyword max 25 chars** (`KEYWORD_MAX`). Field checks compare what ACE kept.
- After "Save & Leave Open", ACE shows green "Saved" in `lbltaskMsg` and clears the form; it does **not** show the
  new ASPL number — it is found afterwards in the Assigned list by description (`match_new_tickets`).
- Exploring ACE: use the headless reader (`Session().background(PATH)`) for read-only probes and never click
  Save/Submit while investigating. See `docs/ace-portal-reference.md` for element ids and page behaviour.

## Project skills (`.claude/skills/`)

| Skill | Use for |
|---|---|
| `creating-ace-tickets` | drafting/creating ACE tickets, ticket field rules |
| `driving-ace-portal` | exploring or automating ACE pages safely |
| `debugging-ace-fills` | "ACE did not keep…", failed saves, audit log, screenshots |
| `verifying-ace-app` | running tests, build, UI screenshots with stubbed API |
| `testing-agent-drafts` | deterministic and live tests of the agent drafting paths |
| `testing-voice-transcription` | `/transcribe`, Sarvam, generating test speech |
| `optimizing-agent-prompts` | improving agent prompts with a fixed test set |
| `extending-ace-assistant` | adding endpoints, tabs, cross-tab flows, settings |
| `testing-daily-watch` | the end-of-shift auto-draft, morning catch-up, start at sign-in, review pop-up |
| `creating-project-skills` | adding or updating these skills |

`agent/ace-timesheet/SKILL.md` is not a developer skill: it instructs the read-only drafting agents.

## Working here

- `.env` (gitignored) holds `ACE_USERNAME`/`ACE_PASSWORD`/`ACE_BASE_URL` (legacy `USERNAME`/`PASSWORD`/`BASE_URL`
  still read), `SARVAM_API_KEY`, agent settings (`AGENT_DEFAULT`, `AGENT_*_TIMEOUT_SECONDS`, `AGENT_SCAN_ROOT` — several folders separated by `;`,
  the first is the main one — `AGENT_EXCLUDE`,
  `ACE_MCP_PATH`, `ACE_GIT_AUTHOR`), and for Ticket assignment `ACE_ASSIGN_ACCOUNT` (which `<NAME>_USERNAME`/`_PASSWORD`
  pair creates the tickets, default `ACE_AGENT`) and `ACE_ASSIGN_SHEET_URL` (the Bug List sheet link). Read settings with `backend.config.setting()`, never `os.environ` directly
  (Windows defines `USERNAME` itself).
- `runtime/` (gitignored) holds all state: login, caches, audit log, screenshots, agent drafts, `port.json`.
  Dashboard state (`status_cache.json`, `leave_days.json`) goes through `app_status.read_json`/`write_json`: atomic
  write with a unique temp file, a `.bak` of the last good version, retries while Windows holds the file, and
  `strict=True` for every read-modify-write so a failed read raises `StoredFileError` (503) instead of saving an
  empty start over the data. A failed ACE read keeps the last good reading (`failed_check`).
- PowerShell helpers that run a program with the caller's words (`Invoke-Native`, `Invoke-Git` in
  `setup/run-step.ps1`) must not have a `param()` block: PowerShell binds the program's own switches to it by prefix
  (winget's `-e` became `-Exe`, and Setup stopped at "Git could not be installed" on 2026-12-08). `setup/test-run-step.ps1`
  checks this on Windows PowerShell 5.1 in `.github/workflows/windows.yml`, which also builds Setup.exe (artifact
  `ace-assistant-setup`). Rebuild and commit `setup/ACE Assistant Setup.exe` whenever `run-step.ps1` or the `.iss` changes.
- Setup's installing page (Ace, the step checklist) is Pascal Script in `setup/ace-assistant.iss`, drawn from the
  pictures `setup/make-ace-frames.py` writes to `setup/ace/` (face cell order = the `Face*` constants). The CI's Inno
  Setup (6.7.1) has no `Canvas.Draw` or `HDC` type and no built-in `GetTickCount`; `TickMs / 1000` is integer
  division (0); clicks on the page never arrive while the steps run, so the mouse button is polled.
  `setup/test-setup-ui.ps1` drives the real mouse in CI and measures Ace (pupils, lift, eye white).
- In the Bash tool, heredoc Python with `\b`, `\n` etc. inside string literals gets mangled; use the Edit tool for
  code containing backslashes.
- Design docs and plans live in `docs/superpowers/` (specs, plans).
