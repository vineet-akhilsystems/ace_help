"""Everything a coding agent needs to draft one day's timesheet."""
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path
from backend.app_models import TASK_NAMES, ts_task_name
from backend.services.row_clients import client_brief, usual
from backend.app_rules import is_working_day, workplace
from backend.app_status import CACHE, leave_days, read_json
from backend.config import setting
from backend.services import work_context
from backend.services.activity_gatherer import scan_git_activity
from backend.services.safe_fs import AccessError, _git, git_log, is_excluded, scan_roots, scan_tops, walk
from backend.services.user_tickets import load_user_tickets, rank_for_day

NOTE_NAME = re.compile(r'^(\d{1,2})[-_.](\d{1,2})[-_.](\d{2}|\d{4})$')
VOICE = ('Write each description gently and modestly, the way I would simply tell my manager what I did: '
         '"I fixed ..., then I checked ...". First person ("I"), plain everyday English, past tense, short full '
         'sentences, no bullet points. Say what the task was, what I did and where it stands now (done, in testing, '
         'still in progress), plus any blocker, naming people exactly as the notes do. Be specific about what and '
         'where, but do not praise the work or explain how important it is: no boasting or sales words such as '
         'successfully, seamlessly, robust, significantly, proactively, took ownership, spearheaded, leveraged, '
         'streamlined or "to ensure a smooth experience". '
         'When a task fixed an issue and the evidence shows its cause, say in a few words what caused it and what I '
         'changed so it does not happen again (the ACE guideline asks developers for the root cause and the permanent '
         'fix); never guess a cause. '
         'If little was done, say that honestly with the reason given. Usually two or three short sentences '
         '(about 200-400 characters); never pad. Never invent work, outcomes, numbers, people or blockers, and never '
         'overstate: "worked on" or "looked into" for anything not shown as finished.')
FORBIDDEN = ("file names, extensions, folder or repository names, paths, commit hashes, branch names, "
             "phrases like 'modified X file' or 'committed changes', ticket numbers inside the text, and any work on "
             "the ACE timesheet assistant or ACE portal automation itself (it is never task work)")


def find_daily_note(day: date, folder: Path) -> str | None:
    try:
        candidates = sorted(folder.iterdir())
    except OSError:
        return None
    for path in candidates:
        match = NOTE_NAME.match(path.stem)
        if not match or path.suffix.lower() not in ('.txt', '.md'):
            continue
        d, m, y = (int(g) for g in match.groups())
        try:
            if date(y + 2000 if y < 100 else y, m, d) == day:
                return path.read_text(encoding='utf-8', errors='replace')[:20000]
        except (ValueError, OSError):
            continue
    return None


def scan_project_files(day: date, root: Path, limit: int = 300) -> list[dict]:
    """Files and folders changed or created on day under root (a folder or a whole drive). Windows, program and
    app-data folders are skipped; dates come with the folder listing, so a whole drive takes seconds."""
    found = []
    for _folder, entries in walk(root):
        for entry in entries:
            try:
                stat = entry.stat(follow_symlinks=False)
                kind = 'folder' if entry.is_dir(follow_symlinks=False) else 'file'
            except OSError:
                continue
            modified, created = datetime.fromtimestamp(stat.st_mtime), datetime.fromtimestamp(stat.st_ctime)
            if day in (modified.date(), created.date()):
                stamp = modified if modified.date() == day else created
                found.append({'path': entry.path, 'kind': kind, 'created': created.date() == day,
                              'time': stamp.strftime('%H:%M')})
    return sorted(found, key=lambda f: f['time'])[:limit]


def _excluded(path: Path) -> bool:
    return is_excluded(path)


def is_me(author: str) -> bool:
    return bool(re.search(re.escape(setting('ACE_GIT_AUTHOR', 'vineet')), author or '', re.I))


def _repo_of(path: Path, root: Path, cache: dict) -> Path | None:
    for parent in path.parents:
        if parent == root.parent or root not in (parent, *parent.parents):
            return None
        if parent not in cache:
            cache[parent] = (parent / '.git').exists()
        if cache[parent]:
            return parent
    return None


def _my_repo_files(repo: Path, day: date, root: Path) -> set[Path]:
    """Files I committed that day plus files with uncommitted changes; pulled colleague changes are excluded."""
    mine = set()
    try:
        for commit in git_log(str(repo), day, root):
            if is_me(commit['author']):
                mine.update((repo / f).resolve() for f in commit['files'])
    except AccessError:
        pass
    try:
        status = _git(repo, ['status', '--porcelain', '--untracked-files=all'])
    except AccessError:
        status = ''
    for line in status.splitlines():
        mine.add((repo / line[3:].split(' -> ')[-1].strip('"')).resolve())
    return mine


def work_files(files: list[dict], day: date, root: Path, per_group: int = 15) -> list[dict]:
    """Groups the day's changed files by repository or folder, keeping only the user's own work."""
    repo_cache, mine_cache, groups = {}, {}, {}
    for entry in files:
        path = Path(entry['path'])
        repo = _repo_of(path, root, repo_cache)
        if repo:
            if repo not in mine_cache:
                mine_cache[repo] = _my_repo_files(repo, day, root)
            if path.resolve() not in mine_cache[repo]:
                continue
        elif entry['kind'] == 'folder' and not entry['created']:
            continue
        if not repo:
            parts = path.relative_to(root).parts
            repo = root.joinpath(*parts[:min(2, len(parts) - 1)]) if len(parts) > 1 else root
        groups.setdefault(str(repo), []).append(entry)
    result = []
    for folder, entries in groups.items():
        result.append({'folder': folder, 'files': [e['path'] for e in entries[:per_group]],
                       'more': max(len(entries) - per_group, 0),
                       'firstTime': entries[0]['time'], 'lastTime': entries[-1]['time']})
    return sorted(result, key=lambda g: g['firstTime'])[:40]


def day_context(day: date, user_notes: str | None, fallback_tickets) -> dict:
    roots = scan_roots()
    root = roots[0]
    tops = scan_tops(roots)  # a folder on a chosen drive is read once, with the drive
    entry = read_json(CACHE, {}).get(day.isoformat()) or {}
    # The sources are independent and mostly wait on disk, git or the mail server, so read them side by side.
    with ThreadPoolExecutor(max_workers=8) as pool:
        commits = pool.submit(scan_git_activity, day.isoformat(), tops)
        files = [pool.submit(lambda r: work_files(scan_project_files(day, r, limit=2000), day, r), r) for r in tops]
        extra = {key: pool.submit(collect, day) for key, collect in (
            ('aiSessions', work_context.ai_sessions), ('emails', work_context.emails), ('meetings', work_context.meetings),
            ('browsing', work_context.browser_history), ('recentDocuments', work_context.recent_documents))}
        tickets, ticket_warning = load_user_tickets(fallback_tickets)
    return fit_budget({
        'date': day.isoformat(),
        'isWorkingDay': is_working_day(day),
        'workplace': workplace(day),
        'alreadyFilled': entry.get('rows', 0) > 0,
        'onLeave': day.isoformat() in leave_days(),
        'userNotes': user_notes or None,
        'dailyNote': find_daily_note(day, root / 'my task updates'),
        'commits': [c for c in commits.result() if c['is_user'] and not _excluded(Path(c['repoPath']))],
        'files': sorted((group for f in files for group in f.result()), key=lambda g: g['firstTime'])[:40],
        **{key: _collected(future) for key, future in extra.items()},
        'candidateTickets': [ticket_brief(t) for t in rank_for_day(tickets, day)],
        'ticketWarning': ticket_warning,
        'rules': {'descriptionMaxChars': 480, 'descriptionMinChars': 40, 'voice': VOICE, 'forbidden': FORBIDDEN,
                  'taskNames': list(TASK_NAMES), 'defaultTaskName': ts_task_name(),
                  'clients': client_brief(tickets), 'defaultClient': usual(tickets)[0]},
    })


def evidence_summary(context: dict) -> str | None:
    """Names the real work evidence in a day context (browsing and recent documents don't count), or None."""
    parts = []
    if context.get('userNotes') or context.get('dailyNote'):
        parts.append('notes')
    counts = (
        ('commit', 'commits', len(context.get('commits') or [])),
        ('changed-file group', 'changed-file groups', len(context.get('files') or [])),
        ('AI session', 'AI sessions', sum(1 for s in context.get('aiSessions') or [] if s.get('project'))),
        ('meeting', 'meetings', len(context.get('meetings') or [])),
        ('email', 'emails', sum(1 for e in context.get('emails') or [] if e.get('direction') == 'sent')))
    parts += [f'{n} {one if n == 1 else many}' for one, many, n in counts if n]
    return ', '.join(parts) or None


def _collected(future) -> list:
    """Extra evidence is best effort: one failing collector gives an empty section, never a failed context."""
    try:
        return future.result()
    except Exception:
        return []


def ticket_brief(ticket) -> dict:
    """Only what matching needs; empty, false and repeated default fields are left out (get_ticket has the rest)."""
    data = ticket.model_dump(mode='json', exclude={'client', 'module', 'taskType'})
    if len(data['description']) > TICKET_CHARS:
        data['description'] = data['description'][:TICKET_CHARS].rstrip() + '…'
    return {key: value for key, value in data.items() if value not in (None, False, '')}


TICKET_CHARS = 200  # enough to recognise the work; get_ticket returns the full text


# Claude Code stores a large tool result in a file the agent cannot open (seen at ~58,000 characters; ~42,000 was
# fine), so the context (sent as indented JSON, plus about 6,000 characters of instructions) stays under this size.
CONTEXT_BUDGET = 40_000


def _size(context: dict) -> int:
    return len(json.dumps(context, indent=2, ensure_ascii=False))


def fit_budget(context: dict, budget: int = CONTEXT_BUDGET) -> dict:
    """Trims the weakest evidence first until the context fits: browsing, recent documents, then AI prompts."""
    # (list, how many items to keep), weakest first. Each session keeps its title, project and times.
    cuts = [('browsing', 15), ('recentDocuments', 10), ('prompts', 4), ('browsing', 0), ('recentDocuments', 0),
            ('prompts', 2), ('candidateTickets', 30), ('prompts', 0)]
    for key, keep in cuts:
        if _size(context) <= budget:
            break
        lists = ([s['prompts'] for s in context.get('aiSessions') or []] if key == 'prompts'
                 else [context.get(key) or []])
        for items in lists:
            del items[keep:]
    # Last resorts, so the size limit holds however much evidence there is: each step runs only while it is still too big.
    for step in (_drop_previews, _short_file_groups, _few_file_groups, _few_commits, _few_sessions, _short_notes,
                 _few_emails, _shorter_notes):
        if _size(context) <= budget:
            break
        step(context)
    if _size(context) > budget:
        context['contextTrimmed'] = True  # still over: tell the agent the evidence is incomplete
    return context


def _drop_previews(context: dict) -> None:
    for mail in context.get('emails') or []:
        mail['preview'] = ''


def _short_file_groups(context: dict) -> None:
    for group in context.get('files') or []:
        group['more'] = group.get('more', 0) + max(len(group['files']) - 5, 0)
        del group['files'][5:]


def _few_file_groups(context: dict) -> None:
    del (context.get('files') or [])[15:]


def _few_commits(context: dict) -> None:
    del (context.get('commits') or [])[20:]


def _few_sessions(context: dict) -> None:
    del (context.get('aiSessions') or [])[12:]


def _short_notes(context: dict, limit: int = 8000) -> None:
    for key in ('dailyNote', 'userNotes'):
        if isinstance(context.get(key), str):
            context[key] = context[key][:limit]


def _few_emails(context: dict) -> None:
    del (context.get('emails') or [])[15:]


def _shorter_notes(context: dict) -> None:
    _short_notes(context, 3000)


def skip_reason(day: date) -> str | None:
    """Cheap check before starting an agent, so filled or leave days never cost a run."""
    if (read_json(CACHE, {}).get(day.isoformat()) or {}).get('rows', 0) > 0:
        return f'{day.isoformat()} already has entries in ACE; skipped.'
    if day.isoformat() in leave_days():
        return f'{day.isoformat()} is marked as leave; skipped.'
    return None
