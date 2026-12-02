# ACE Assistant

A local Windows app that drafts your [ACE](http://ace.akhilsystems.com) **daily task report** and **ACE tickets**
from your real work, then fills them in a Chrome window you can watch.

> **Timesheets are saved only if you turn on "Save timesheets in ACE automatically" in Settings**, and only after
> every row is checked. Otherwise you review and save each day in ACE yourself.
> Tickets are saved only when you tick them and choose **Create selected in ACE** (exceptions are listed under
> [Safety](#safety)).

- [Install](#install)
- [Using the app](#using-the-app)
- [Drafting with your coding agent](#drafting-with-your-coding-agent)
- [Safety](#safety)
- [Settings](#settings)
- [For developers](#for-developers)

---

## Install

### For a colleague (non-technical)

1. Send them `setup\ACE Assistant Setup.exe` (a normal installer with an uninstall entry in Windows Apps), or the
   smaller `setup\Install ACE Assistant.cmd` (zip either if email blocks it). Windows shows "Windows protected your PC"
   once because the file is not signed: **More info → Run anyway**.
2. They run it once. It:
   - installs Git, Python 3.11, Node.js and Chrome where missing (via `winget`),
   - downloads the app to `%USERPROFILE%\ace_portal_automation` and builds it,
   - adds an **ACE Assistant** shortcut to the desktop and Start menu,
   - opens the app on **Settings**.
3. On Settings they enter their ACE login and their name as it appears in ACE, set their start time (or start from when the PC
   is switched on) and an optional lunch break, tick what the app may look at, pick folders or drives, and choose an AI helper.

`setup\ace-assistant.iss` builds the `.exe` (Inno Setup 6: `ISCC.exe setup\ace-assistant.iss`). The `.exe` only starts
the install; app code updates arrive from GitHub by themselves, so rebuild it only when the install steps change.

The shortcut starts the app with no console window. A small "Starting ACE Assistant…" window shows while it updates,
then the app opens in the browser. An icon by the clock offers **Open ACE Assistant** and **Quit** — closing the
browser tab does not stop the app. The log is `runtime\app.log`.

Drafting with an agent needs Claude Code, Codex or Antigravity installed and signed in. Without one, you can still
type or dictate the day.

### For yourself (from the repo)

```powershell
.\start.ps1            # installs deps on first run, builds the frontend, serves the app
.\start.ps1 -Open      # same, and opens the browser
.\setup_agents.ps1     # once: register the ace-timesheet MCP server + skill with your agents
```

Then open <http://127.0.0.1:8765> (if that port is taken, the next free one is used and written to
`runtime\port.json`).

### Updates

Copies follow the `main` branch. Every start, plus an hourly **ACE Assistant update** task, runs `update.ps1`, which
fast-forwards to the latest `main`. An update is skipped (and logged in `runtime\update.log`) while the app is running,
when a code file was edited on that PC, or when GitHub can't be reached.

Your login, choices, drafts and logs live in `.env` and `runtime\`, which are gitignored — updates never touch them.

**Merging to `main` is a release.** Pushing a feature branch reaches nobody.

---

## Using the app

The app has six tabs. Switching tabs never loses what you were doing.

| Tab | What it's for |
|---|---|
| **Dashboard** | Month calendar of your timesheet status in ACE (filled, partial, missing, failed). Mark leave days, check ACE again, or jump to **Fill this day**. |
| **Timesheet** | Draft and fill the daily task report for a day or a range. |
| **Ticket ideas** | Scan a day's work (commits, files) and turn it into ticket drafts. |
| **Create tasks** | Type or speak tickets and create them in ACE. |
| **Ticket assignment** | Create tickets for other people from the Bug List sheet, on a timer or on demand. |
| **Settings** | ACE login, your name, what the app may read, folders, default agent, Sarvam key. |

### Fill a timesheet

1. Pick a date (or range). Describe the day, record a short voice clip, or choose **Draft with agent**.
2. Adjust descriptions, tickets and times in the review table.
3. Tick the review box and choose **Fill in ACE**.
4. Each date opens in its own ACE tab and is filled and checked. **Review and save each tab in ACE yourself.**
   Keep the tabs open until you've saved them.

Dates that already have rows in ACE are skipped. Ranges are at most 63 days and skip Sundays.

**Day rules** (checked before filling): Mon–Sat working days; workplace `Home` on Friday, `Office` otherwise; first task
starts at your start time (or when the PC is switched on); rows run one after another, with an optional
60-minute lunch gap between 12:00 and 15:00; work rows total is at least 9:00 and under 9:30; a ticketed row starts with
`[ASPL-NNNNNN] `; descriptions are at most 500 characters with no file names, paths or commit hashes.

### Tickets for rows without one

When a reviewed timesheet has rows without a ticket:

- **Create & save tickets** — saves one ticket per untagged row in a single click and tags the rows. Status is
  `Completed` unless the text says the work is still in progress. If any draft has a problem, nothing is saved and the
  drafts stay on **Create tasks** for review.
- **Create tickets** — opens the drafts on **Create tasks** so you can review them first. Each saved ticket's number
  goes straight onto its timesheet row. (With **Fill only**, save each tab yourself, then **Link saved tickets**.)

### Create tasks

Type or speak one or more tickets. **Draft tasks** turns them into ACE New Task drafts using ACE's exact option names.
Edit any field, tick the ones you want, tick the review box and choose **Create N selected in ACE**. Each ticket is
filled in its own tab, checked field by field, assigned to you, and saved with **Save & Leave Open**. The app then
finds the new `ASPL-` number in your Assigned list.

- A ticket is never saved twice, even if you retry. If ACE doesn't confirm a save, it shows **Check this ACE tab**.
- **Fill only** fills and checks without saving.
- **Refresh from ACE** re-reads the form's option lists.

Default fields for your own work: Task Type `New Requirement`, Priority `Medium`, Client `Augastam (New Product)`,
Module `Augastam ai`, FRD `Medium`, Status `Open` (or `Completed` if you answer *Yes* to **Have you completed this?**).

### Ticket ideas

Pick a day (today by default) and scan. Items whose commit or file already names an `ASPL-` ticket are left out.
**Create tickets** asks your agent to group the activity into one ticket per piece of work. It checks your assigned
tickets first: work an existing ticket already covers shows **Already covered by ASPL-…** and starts unticked.

The Target Date is always the next working day — ACE rejects a Target Date in the past.

### Ticket assignment

Reads the Bug List sheet and creates ACE tickets for the people named in it, using a separate ACE account
(`ACE_ASSIGN_ACCOUNT`). It then writes each new `ASPL-` number back into the sheet's ticket column.

- Runs every 30 minutes once you switch it on, or immediately with **Run now**.
- The tab's **Statuses**, **Modules**, **People** and **Empty cells** tables decide which rows get a ticket and how.
- Rows it can't match to a module or person are held. A row never gets a second ticket (see `runtime\assign_ledger.json`).

---

## Drafting with your coding agent

Your own coding agent (Antigravity, Claude Code or Codex) investigates the day and writes the draft. It never fills
ACE and cannot write files or run commands.

**What it can read** (each source can be turned off in Settings):

- your notes and voice input,
- your own commits and changed files under the folders chosen in Settings,
- your Claude Code, Codex and Antigravity session prompts,
- email and meetings from Outlook,
- Chrome and Edge history titles, and Windows recent documents,
- your assigned tickets (from the `ace_mcp` reporting database, or the scraped Assigned list).

Secrets and links are masked. `.env` files, `runtime\`, `.git\`, `node_modules\` and key files are always refused.
This repo is never treated as your work.

**Two ways to use it:**

- **One click:** on the Timesheet tab, pick a date, pick an agent and choose **Draft with agent**. The draft lands in
  the review table with a "Based on" line per task.
- **From chat:** with the app running, ask your agent *"fill my ACE for 27 Oct"*. The draft appears on the Timesheet
  tab within about 15 seconds; choose **Load**.

Entries are written plainly and modestly — "I fixed …, then I checked …" — with no praise, sales words or invented
results.

---

## Safety

- **Timesheets are saved only if you turn on "Save timesheets in ACE automatically" in Settings**, after every row is
  checked; the app then re-reads the date to confirm. Otherwise you save each day in ACE yourself.
- **Tickets are saved only** when you tick them and choose **Create selected in ACE**, with two exceptions you
  trigger yourself: **Create & save tickets** on the Timesheet tab, and **Ticket assignment** once it's switched on.
- Every fill and save is recorded in `runtime\audit.jsonl` (fills marked unsubmitted; saves marked submitted, with
  ACE's reply).
- The app checks the ACE grid before adding rows and verifies each new row against the plan.
- A retry resumes only if the live ACE draft exactly matches the start of the plan. If the browser or app closed after
  rows were added, check ACE and the audit log before rebuilding — unsaved browser drafts can disappear.
- The backend listens only on `127.0.0.1` and accepts requests only from the local frontend.
- Keep `.env` and `runtime\` private.

---

## Settings

Most settings are set on the **Settings** tab and saved to `.env`. See `.env.example` for the full list.

| Setting | Meaning |
|---|---|
| `ACE_USERNAME`, `ACE_PASSWORD`, `ACE_BASE_URL` | ACE login (legacy `USERNAME`/`PASSWORD`/`BASE_URL` also work) |
| `ACE_ASSIGNEE` | Your name as it appears in ACE's Assign To list |
| `AGENT_DEFAULT` | `antigravity`, `claude` or `codex` |
| `AGENT_SCAN_ROOT` | Folders the agent may read, separated by `;` (the first is the main one) |
| `AGENT_EXCLUDE` | Folders to skip |
| `AGENT_CONTEXT_SOURCES` | Which day sources the agent may use (`none` turns all off) |
| `AGENT_TIMEOUT_SECONDS`, `AGENT_STARTUP_TIMEOUT_SECONDS`, `AGENT_IDLE_TIMEOUT_SECONDS` | Agent run limits |
| `ACE_MCP_PATH`, `ACE_GIT_AUTHOR` | Reporting DB location; your git author name |
| `SARVAM_API_KEY` | Voice transcription |
| `ACE_ASSIGN_ACCOUNT`, `ACE_ASSIGN_SHEET_URL` | Ticket assignment login prefix and Bug List sheet link |

---

## For developers

**Stack:** FastAPI + Playwright (system Chrome) backend in `backend/`; React 19 + Vite frontend in `frontend/src/`.
Long operations stream Server-Sent Events. See `CLAUDE.md` for architecture, ACE portal gotchas and the rules the
code must keep, and `docs/ace-portal-reference.md` for ACE element ids.

| Task | Command |
|---|---|
| Backend only | `.\.venv\Scripts\python.exe -m backend.run` |
| Frontend dev server (hot reload) | `cd frontend; npm run dev` → <http://127.0.0.1:5174> |
| Frontend build | `cd frontend; npm run build` |
| Frontend tests | `cd frontend; npm test` |
| Backend tests (one file) | `.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/test_tasks.py` |

Run backend tests **one file at a time** — a single run of the whole suite can hang here, while each file passes in
seconds:

```powershell
Get-ChildItem tests\test_*.py | ForEach-Object { .\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider $_.FullName }
```

The backend has no auto-reload: restart it after backend changes.
