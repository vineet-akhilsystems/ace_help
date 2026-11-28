# ACE Assistant for Everyone — Own ACE Fields + Company Claude Key — Plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:subagent-driven-development. Steps use `- [ ]`.

**Why (user, 2026-11-28):** the app becomes a daily tool for developers *and* non-developers (HR, admin, others).
Today every timesheet row is hard-coded to the developer project (`app_models.py`: `Literal['Augastam (New
Product)']`, `Literal['Augastam ai']`, `Literal['New Requirement']`), and drafting needs an AI coding CLI that
non-developers won't have. Decisions (user): drafting uses a **company Claude API key** that each person enters in
**Settings** (stored only in their local `.env`; the GitHub repo is public, so never in code); model
**Claude Opus 5.5** (`claude-opus-5-5`).

## Global Constraints
- Defaults keep today's behaviour exactly: client `Augastam (New Product)`, module `Augastam ai`, task name
  `New Requirement`. A user who never opens Settings sees no change.
- Settings are read only via `backend.config.setting()`; secrets are write-only in the Settings API (like the Sarvam key).
- Python `.\.venv\Scripts\python.exe`, backend tests one file at a time with `-p no:cacheprovider`; frontend
  `cd frontend; npm test` / `npm run build`. Do not commit. Never touch the real ACE portal or call the real Claude API
  in tests. Edit tool for backslashes. Keep logic in `plan.js`/pure functions where the frontend needs it.

## Task 1: Each person's own ACE fields
- Settings (backend + UI): `tsClient` → `ACE_TS_CLIENT`, `tsModule` → `ACE_TS_MODULE`, `tsTaskName` →
  `ACE_TS_TASKNAME` (optional fields; save only when sent, like `shift`). Client/Module choices come from the cached
  ACE task-form option lists (`/task-options` → `options.client` / `options.module`, same lists as the timesheet page);
  Task Name choices are the fixed ACE timesheet list (constant, from docs/ace-portal-reference.md §4, 23 names:
  Analyzing, Application Deployment, Bug, Conduct Interview, Configuration, Critical Issue, Data Import, Demo, Design,
  Discussion Only, Documentation, Enhancement, HIS Enquiry, HTML, Machine Interface, Meeting, Merging, New Requirement,
  News Update, Online/Offline Support, Testing, Through Change Request, Training). Validate on save: task name must
  be in the list; client/module must be in the cached lists when those lists are available.
- `app_models.Task`: `client`, `module`, `taskName` become `str` with defaults from the settings (default factories),
  `taskName` validated against the 23-name list. Everything that builds rows (planner / agent drafts / validation /
  fill) uses them; fill already sets the widgets by text.
- Agent drafts may set a per-task `taskName` (one of the 23); missing → the person's default. Add the optional field
  to the draft schema in `services/agent_drafts.py` and mention it (one line) in `agent/ace-timesheet/SKILL.md`.
- Ticket defaults for own work (`app_tasks.TIMESHEET_DEFAULTS`, frontend `OWN_WORK` in tasks.jsx) use the person's
  `ACE_TS_CLIENT` / `ACE_TS_MODULE` (exposed via `/settings` or `/task-options`).
- Timesheet tab: the hard-coded "New Requirement · Augastam ai" labels (main.jsx ~326, ~471) show the person's
  values; each row's Task Name is an editable select (23 names) in review.
- Tests first (RED recorded): settings save/read/validation; Task defaults follow settings (monkeypatch env); a row
  with `taskName='Conduct Interview'` validates and an unknown one is rejected; agent draft with/without taskName;
  frontend tests for any new pure logic. Run test_settings, test_rules, test_agent_drafts, test_planner,
  test_browser_fill, test_tasks, test_api (separately) + npm test/build.

## Task 2: CANCELLED (user, 2026-11-28)
No API key of any kind: people use the AI subscriptions they already have through terminal tools (Claude Code,
Codex, Antigravity, …); the app auto-detects installed tools and offers them. The text below is kept only as a record
of what was considered.

### (cancelled) Draft with the company Claude key
- Read the claude-api skill files first: `python/claude-api/README.md` and `python/claude-api/tool-use.md`
  (structured outputs section) under the skill base dir given in the dispatch. Use the official `anthropic` Python SDK
  (add a pinned version to `requirements.txt`), never raw HTTP.
- Settings: `claudeKey` (write-only) → `ACE_CLAUDE_API_KEY` (NOT `ANTHROPIC_API_KEY` — that would switch Claude Code
  CLIs on the PC to API billing); `/settings` returns `claudeKeySaved: bool`. Pass the key explicitly:
  `anthropic.Anthropic(api_key=...)`. Never log or return the key.
- New `backend/services/claude_drafter.py`: `async def draft_day_with_claude(day, notes, on_progress) -> DayPlan | None`:
  build the day context the same way the agent's `/agent/context` does (reuse `agent_context.day_context` and its
  instructions/rules text), one Messages call with model `claude-opus-5-5`, `output_config` effort `medium` and a
  JSON-schema structured output for `{summary, tasks:[{description, ticket|null, evidence, durationMinutes|null,
  taskName|null}]}`; streaming + `get_final_message()` if the SDK docs say so for this size. Handle
  `stop_reason == "refusal"` (raise ProviderError with a plain message) and empty task lists (→ None = no work).
  Convert via the same acceptance path agent drafts use (`agent_drafts.accept_draft` or its equivalent) so all
  checks and `humanize` apply; on rejection raise ProviderError with the errors. Log usage (input/output/cache tokens,
  model, date, duration) to `runtime/claude_usage.jsonl` — no context text.
- Wire it as agent id `claude-api`, label `Claude (company key)`: listed in `available_agents()` as installed only
  when the key is saved, verified; `run_for_day('claude-api', ...)` dispatches to the drafter; it takes part in
  `draft_with_fallback` like the CLIs (last in the fallback order unless chosen). Settings "AI helper" can select it;
  for a PC with no CLI installed and a key saved, it is the default.
- Tests (stub the SDK client — no network): structured result → DayPlan; refusal → ProviderError; rejected draft →
  ProviderError with errors; no key → not available; usage line written without context text; key never appears in
  `/settings` output or logs.
