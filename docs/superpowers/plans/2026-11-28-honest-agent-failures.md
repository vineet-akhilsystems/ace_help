# Honest Agent Failures and Fallback Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Stop reporting a broken agent run as "No work found"; report the reason and retry the day with the other installed agents.

**Architecture:** `run_for_day` already holds the built day context (`run.context`). When a run ends without a draft and the context has evidence, it raises `ProviderError` with the evidence summary and the agent's last words. A new `draft_with_fallback` wraps `run_for_day` and tries the next agent on any `ProviderError`. `/agent/draft-stream` uses it and returns failed days in its result instead of aborting.

**Tech Stack:** Python 3 / FastAPI / asyncio (backend), pytest; React 19 + Vite (frontend), vitest.

**Spec:** `docs/superpowers/specs/2026-11-28-honest-agent-failures-design.md`

## Global Constraints

- Run Python with `.\.venv\Scripts\python.exe` from the repo root; run backend tests **one file at a time** (`-p no:cacheprovider`). `tests/test_agent_runner.py` takes ~90 s.
- Nothing is ever saved to ACE by this change. Agents stay read-only; do not change any `RECIPES` command line.
- The agent's output tail is kept in memory only (never written to disk or `runtime/`).
- Fallback candidates are only agents that are installed **and** in `VERIFIED`; the chosen agent goes first, the others in `available_agents()` order; no agent is tried twice for a day.
- Do not commit. The user commits/releases separately (merging to `main` releases to colleagues). Leave changes in the working tree.
- Use the Edit tool (not shell heredocs) for code containing backslashes.

## Review Focus

- Codex prints only JSON lines (`exec --json`), so its plain-text tail is empty → the error must still read cleanly, without an empty "Its last message:" (test in Task 1).
- A day whose only evidence is browsing, recent documents or personal AI sessions (`project: null`) is still "No work found", not a failure (test in Task 1).
- The chosen agent is not installed or Antigravity is not read-only → `run_for_day` raises before starting; fallback must move on to the next agent (test in Task 2).
- Every agent fails on one day of a multi-day range → that day is in `failed`, the next day still runs, and the stream ends with a `result`, not an `error` (test in Task 2).
- Huge or non-UTF-8 agent output → tail bounded to 400 characters, decoded with `errors='replace'` (covered by the Task 1 implementation; reviewer checks it).

---

### Task 1: Runner reports a draftless run on a day with evidence as a failure

**Files:**
- Modify: `backend/services/agent_context.py` (add `evidence_summary`)
- Modify: `backend/services/agent_drafts.py:94-107` (`ActiveRun.last_output: str = ''`)
- Modify: `backend/services/agent_runner.py:132-169` (`_watch_cli` keeps the text tail), `:241-245` (raise instead of `return None`)
- Modify: `tests/fake_agent.py` (new mode `giveup`)
- Test: `tests/test_agent_context.py`, `tests/test_agent_runner.py`

**Interfaces:**
- Produces: `agent_context.evidence_summary(context: dict) -> str | None`; `ActiveRun.last_output: str`; `run_for_day` raises `ProviderError` whose message starts with `f'{recipe.label} finished without a draft although the day has work ('`.

- [ ] **Step 1: Write the failing tests**

In `tests/test_agent_context.py`:

```python
def test_evidence_summary_counts_real_work_only():
    from backend.services.agent_context import evidence_summary
    assert evidence_summary({'browsing': [{'title': 'x'}], 'recentDocuments': [{'name': 'y'}],
                             'aiSessions': [{'project': None}], 'commits': [], 'files': []}) is None
    summary = evidence_summary({'userNotes': 'met the team', 'commits': [{}, {}], 'files': [{}],
                                'aiSessions': [{'project': 'billing'}, {'project': None}],
                                'emails': [{}], 'meetings': []})
    assert summary == 'notes, 2 commits, 1 changed-file group, 1 AI session, 1 email'
```

Exact wording: items in this order — `notes` (userNotes or dailyNote non-empty), `N commit(s)`, `N changed-file group(s)`, `N AI session(s)` (only sessions with a project), `N meeting(s)`, `N email(s)`; zero counts omitted; joined by `', '`; singular when 1.

In `tests/fake_agent.py` add mode `giveup`: it fetches the context and posts the 'Reading notes' event like `silent` (add `'giveup'` to that tuple), then prints `I am blocked from reading the get_day_context output.` to stdout and exits 0.

In `tests/test_agent_runner.py`:

```python
def test_run_without_draft_on_a_working_day_is_a_failure(monkeypatch, tmp_path, backend):
    from backend import main
    monkeypatch.setattr(main, 'agent_day_context', lambda day: {
        'isWorkingDay': True, 'alreadyFilled': False, 'onLeave': False, 'commits': [{}], 'files': [{}]})
    fake(monkeypatch, tmp_path, 'giveup')
    with pytest.raises(ProviderError, match=r'Fake agent finished without a draft although the day has work '
                                            r'\(1 commit, 1 changed-file group\)\. Its last message: I am blocked'):
        run(backend)
    fake(monkeypatch, tmp_path, 'silent')  # prints nothing: no "Its last message" part
    with pytest.raises(ProviderError) as error:
        run(backend)
    assert 'Its last message' not in str(error.value)
```

The existing `test_run_without_submit_reports_no_work` (fixture context has no evidence) must still return `None`.

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/test_agent_context.py -k evidence_summary` → FAIL (ImportError).
Run: `.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/test_agent_runner.py -k "failure or no_work"` → the new test FAILS (returns None, no raise).

- [ ] **Step 3: Implement**

- `evidence_summary(context: dict) -> str | None` in `backend/services/agent_context.py`, per Step 1 wording.
- `ActiveRun.last_output: str = ''` in `backend/services/agent_drafts.py`.
- In `_watch_cli.observe(line)`: when the line is not a JSON object, decode with `errors='replace'`, strip it, and if non-empty set `run.last_output = (run.last_output + ' ' + text).strip()[-400:]`. Only stdout lines count (stderr carries CLI noise): give `drain` a flag.
- In `run_for_day`, replace the final `return None` with: `summary = evidence_summary(run.context or {})`; if `summary` is not None raise `ProviderError(f'{recipe.label} finished without a draft although the day has work ({summary}).' + (f' Its last message: {run.last_output}' if run.last_output else '') + ' Trying another agent may help.')`; otherwise `return None`.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/test_agent_context.py` → all pass.
Run: `.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/test_agent_runner.py` → all pass (~90 s).

---

### Task 2: Fallback to other agents, and failed days in the draft stream

**Files:**
- Modify: `backend/services/agent_runner.py` (add `draft_with_fallback`)
- Modify: `backend/main.py:539-562` (draft-stream worker)
- Test: `tests/test_agent_runner.py`

**Interfaces:**
- Consumes: `run_for_day(agent, day, notes, on_progress, base_url=None, timeout=None)` raising `ProviderError` (Task 1).
- Produces: `async def draft_with_fallback(agent: str, day: date, notes: str, on_progress, base_url: str | None = None, others: list[str] | None = None) -> DayPlan | None`. `others=None` means `[a['id'] for a in available_agents() if a['installed'] and a['verified'] and a['id'] != agent]`. Stream result gains `'failed': [{'date': 'YYYY-MM-DD', 'message': str}]`.

- [ ] **Step 1: Write the failing tests** in `tests/test_agent_runner.py`

```python
def test_fallback_tries_the_next_agent_and_reports_why(monkeypatch):
    calls, steps = [], []
    async def runner(agent, day, notes, on_progress, base_url=None):
        calls.append(agent)
        if agent == 'antigravity':
            raise ProviderError('Antigravity finished without a draft although the day has work (1 commit).')
        return 'PLAN'
    monkeypatch.setattr(ar, 'run_for_day', runner)
    result = asyncio.run(ar.draft_with_fallback('antigravity', DAY, '', lambda s, d=None, i=None: steps.append(s),
                                                others=['claude', 'codex']))
    assert result == 'PLAN' and calls == ['antigravity', 'claude']
    assert any(s.startswith('Antigravity failed: Antigravity finished without a draft') and s.endswith(
        'Trying Claude Code.') for s in steps)


def test_fallback_raises_every_reason_when_all_fail(monkeypatch):
    async def runner(agent, day, notes, on_progress, base_url=None):
        raise ProviderError(f'{agent} broke')
    monkeypatch.setattr(ar, 'run_for_day', runner)
    with pytest.raises(ProviderError, match=r'^No agent could draft 2026-10-27\. antigravity broke \| claude broke$'):
        asyncio.run(ar.draft_with_fallback('antigravity', DAY, '', lambda *a: None, others=['claude']))


def test_draft_stream_keeps_going_after_a_failed_day(monkeypatch, tmp_path, backend):
    from backend import main
    monkeypatch.setattr(main, 'agent_day_context', lambda day: {
        'isWorkingDay': True, 'alreadyFilled': False, 'onLeave': False, 'commits': [{}]})
    fake(monkeypatch, tmp_path, 'giveup')
    monkeypatch.setattr(ar, 'VERIFIED', {'fake'})
    monkeypatch.setattr(ar, 'available_agents', lambda: [])
    status, events = stream(backend, {'fromDate': '2026-10-27', 'toDate': '2026-10-28', 'agent': 'fake', 'notes': ''})
    result = events[-1]
    assert status == 200 and result['type'] == 'result' and result['noWork'] == []
    assert [f['date'] for f in result['failed']] == ['2026-10-27', '2026-10-28']
    assert 'finished without a draft' in result['failed'][0]['message']
```

(`draft_with_fallback` must call `run_for_day` through the module attribute so the monkeypatch applies, and pass `base_url` by keyword.) Also extend `test_draft_stream_returns_plans_and_no_work` with `assert events[-1]['failed'] == []` for the silent case.

- [ ] **Step 2: Run to verify they fail**

Run: `.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/test_agent_runner.py -k "fallback or keeps_going"` → FAIL (`draft_with_fallback` missing).

- [ ] **Step 3: Implement**

- `draft_with_fallback` in `backend/services/agent_runner.py`: loop over `[agent, *others]`; on `ProviderError` collect `str(error)`; if a next agent exists call `on_progress(f'{RECIPES[a].label} failed: {error} Trying {RECIPES[next].label}.', None, 'info')`; label lookup falls back to the id for unknown agents. Return the first result (plan or `None`). When all fail raise `ProviderError(f'No agent could draft {day.isoformat()}. ' + ' | '.join(reasons))`.
- `backend/main.py` worker: add `failed = []`; call `agent_runner.draft_with_fallback(request.agent, day, notes, on_progress, base_url=base_url)` inside `try/except ProviderError as error`; on error append `{'date': day.isoformat(), 'message': str(error)}`, emit `on_progress(f'Could not draft {day.isoformat()}: {error}', None, 'info')` and `continue`. Put `'failed': failed` in the result. Other exceptions still end the stream with `error` as today.

- [ ] **Step 4: Run to verify they pass**

Run: `.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/test_agent_runner.py` → all pass.

---

### Task 3: Show failed days on the Timesheet tab

**Files:**
- Modify: `frontend/src/main.jsx:38-39, 161, 168, 336-337`

**Interfaces:**
- Consumes: stream result `failed: [{date, message}]` (Task 2).

- [ ] **Step 1: Implement** — add `const [failed, setFailed] = useState([]);` next to `noWork`; reset it with `setNoWork([])` at line 161; set `setFailed(result.failed || [])` at line 168; under the "No work found" line render, when non-empty, one `<p className="hint warn">` per entry: `` `Could not draft ${f.date}: ${f.message}` `` (add a `.hint.warn` rule in the existing stylesheet using the existing warning/error colour token if one exists, else leave the class unused-styled).

- [ ] **Step 2: Verify**

Run: `cd frontend; npm test` → all vitest suites pass.
Run: `cd frontend; npm run build` → build succeeds with no errors.
