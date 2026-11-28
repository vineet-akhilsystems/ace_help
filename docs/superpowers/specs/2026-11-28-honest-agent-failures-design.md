# Honest agent failures and fallback — design (small change)

Approved by the user on 2026-11-28 (step 1 of: honest failures → real durations → daily auto-draft → auto-save).

## Why
A drafting run that ends without a draft is always reported as "No work found for <date>; dictate the day
instead", even when the agent broke. From 25 to 28 Nov every Antigravity run failed (it could not read its saved
day context) and the user saw only "No work found" for days full of commits, files and AI sessions.

## Goals
- "No work found" only when the day truly has no evidence.
- A run that ends without a draft on a day with evidence is a failure, reported with the reason (the agent's last
  words) and the evidence it ignored.
- A failed day is retried once with each other installed, verified agent (Claude Code, Codex, Antigravity, default
  first) before it is reported as failed.
- One failed day never stops the other days of a multi-day run.

## Non-goals
- No change to how drafts are written, checked or filled. Nothing is saved to ACE.
- No retry of the same agent.

## Approaches
1. **Chosen — evidence check in the runner, fallback around it.** `run_for_day` already holds the built day context
   (`run.context`). If no draft came back and the context has evidence, raise `ProviderError`. A new
   `draft_with_fallback` tries the next agent on any `ProviderError`. The draft stream reports failed days in the
   result instead of aborting.
2. Ask the agent to report "blocked" vs "no work" in its reply and parse it — rejected: agents phrase it differently
   and silently fail, which is exactly the case to catch.
3. Pre-check evidence in the stream before starting any agent and skip the agent when there is none — rejected for
   now: notes and context building live in the run; it would build the context twice.

## Design
- `agent_context.evidence_summary(context) -> str | None`: counts notes, daily note, commits, changed-file groups,
  work AI sessions (with a project), meetings and emails; returns e.g. "4 commits, 3 file groups, 6 AI sessions,
  1 email" or None when all are empty.
- `_watch_cli` keeps the last ~400 characters of the agent's plain-text output in memory (`run.last_output`), never
  written to disk.
- `run_for_day`: where it now returns None, raise `ProviderError("<Agent> finished without a draft although the day
  has work (<summary>). Its last message: <tail>")` when the summary is not None.
- `agent_runner.draft_with_fallback(agent, day, notes, on_progress, base_url)`: candidates = chosen agent, then the
  other installed verified agents in `available_agents()` order. On `ProviderError`, report "<Agent> failed: <reason>.
  Trying <next>." and continue. Returns the plan, or None (no work), or raises `ProviderError` joining every
  agent's reason.
- `/agent/draft-stream`: uses `draft_with_fallback`; a day whose agents all failed goes into `failed:
  [{date, message}]` and the run moves to the next day. The frontend shows failed days with their reasons next to
  the existing "No work found" line.
- Tests: fake agent mode that reads the context and exits quietly with a message; runner raises when context has
  evidence; fallback tries the next agent and reports; stream returns `failed` and keeps going.
