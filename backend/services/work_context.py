"""Extra evidence of a day's work beyond files and commits: AI coding sessions, email, browser history and
recently opened documents. Every collector is best effort: a missing or unreadable source gives an empty list.

Turn sources off with AGENT_CONTEXT_SOURCES (comma list of claude, codex, antigravity, opencode, kiro, gemini, email,
calendar, browser, edge, recent; the Settings tab writes it).
"""
import asyncio
import json
import os
import re
import shutil
import sqlite3
import tempfile
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from urllib.parse import unquote, urlparse

from backend.config import ROOT, setting
from backend.services.safe_fs import is_excluded

SOURCES = ('claude', 'codex', 'antigravity', 'opencode', 'kiro', 'gemini', 'email', 'calendar', 'browser', 'edge',
           'recent')
HOME = Path(os.path.expanduser('~'))
PROMPT_CHARS = 300
PROMPTS_PER_SESSION = 8
SESSIONS_MAX = 25
# The assistant's own drafting runs, and automated harness prompts, are not the user's work.
OWN_RUN = re.compile(r'^Draft my ACE timesheet', re.I)
# This assistant is never the user's work, even when a prompt from another folder mentions it.
THIS_APP = re.compile(r'[ _-]?'.join(map(re.escape, re.split(r'[ _-]+', ROOT.name))) + r'|\bACE (timesheet )?assistant\b',
                      re.I)
HARNESS = re.compile(r'^\s*(<(environment_context|session_context|user_instructions|permissions|system-reminder|local-command|'
                     r'command-message|INSTRUCTIONS|task-notification|bash-|tool_use_error)|# AGENTS\.md|Base directory for this skill|Caveat:)', re.I)
# Group 1 (kept) is the label; the value after it is hidden. A value follows a label after ":" / "=" / "is", or, with
# only a space, when it looks like a secret (has a digit or symbol), so "password reset flow" stays readable.
_LABEL = r'(?:password|passwd|pwd|passcode|pass|otp|pin|secret|token|api[ _-]?key)'
SECRET = re.compile(r'(?i)(\b' + _LABEL + r'\b(?:\s*[:=]\s*|\s+(?:is|are|was)\s+))\S+|'
                    r'(\b' + _LABEL + r'\s+)(?=\S*[\d@#$%!^&*])\S+|'
                    r'(\bauthorization\s*[:=]\s*)(?:(?:bearer|basic|token)\s+)?\S+|'
                    r'(\bbearer\s+)[\w.~+/=-]{6,}|'
                    r'\b(?:sk|pk|ghp|gho|xox[bp])[-_][A-Za-z0-9_-]{12,}|'
                    r'\b(?=[A-Za-z0-9+/_-]*\d)(?=[A-Za-z0-9+/_-]*[A-Za-z])[A-Za-z0-9+/_-]{32,}')
URI_LOGIN = re.compile(r'(\b[a-z][a-z0-9+.-]*://)[^\s/@]+@', re.I)  # scheme://user:password@host
URL = re.compile(r'https?://\S+')
AUTOMATED_SENDER = re.compile(r'no-?reply|notification|mailer-daemon|postmaster|\b(alerts?|legal|info|news|newsletter|'
                              r'marketing|promotions?|offers?|updates?|digest|hello|team|billing|support)@', re.I)
# Chat, social, shopping and entertainment sites are never timesheet evidence.
PERSONAL_SITES = re.compile(r'(^|\.)((whatsapp|youtube|instagram|facebook|netflix|primevideo|hotstar|spotify|'
                            r'amazon|flipkart|myntra|swiggy|zomato|reddit|telegram|snapchat|pinterest|cricbuzz)\.\w|'
                            r'(x|twitter)\.com$)', re.I)
# Work after midnight usually continues the previous day: a work day runs from this hour to the same hour next day.
DAY_START_HOUR = 5


def enabled(source: str) -> bool:
    chosen = setting('AGENT_CONTEXT_SOURCES', ','.join(SOURCES))
    return source in {s.strip().lower() for s in chosen.split(',')}


def available(source: str) -> bool:
    """True when this PC has the source at all (the Settings tab greys out the rest)."""
    if source == 'email':
        return email_python().exists() or outlook_installed()
    if source == 'calendar':
        return outlook_installed()
    if source == 'antigravity':
        return any(folder.exists() for folder in ANTIGRAVITY)
    return {'claude': HOME / '.claude' / 'projects', 'codex': HOME / '.codex' / 'sessions',
            'opencode': HOME / '.local' / 'share' / 'opencode' / 'opencode.db', 'kiro': HOME / '.kiro' / 'sessions',
            'gemini': HOME / '.gemini' / 'tmp',
            'browser': BROWSERS['browser'], 'edge': BROWSERS['edge'],
            'recent': HOME / 'AppData' / 'Roaming' / 'Microsoft' / 'Windows' / 'Recent'}[source].exists()


def clean(text: str, limit: int = PROMPT_CHARS) -> str:
    text = URI_LOGIN.sub(r'\1[hidden]@', text if isinstance(text, str) else '')
    text = SECRET.sub(lambda m: ''.join(g for g in m.groups() if g) + '[hidden]', URL.sub('[link]', text))
    text = re.sub(r'\s+', ' ', text).strip()
    return text[:limit] + ('…' if len(text) > limit else '')


def _local(stamp: str) -> datetime | None:
    try:
        return datetime.fromisoformat(stamp.replace('Z', '+00:00')).astimezone()
    except (ValueError, AttributeError):
        return None


def _own_folder(cwd: str) -> bool:
    if not cwd:
        return True
    path = Path(cwd)
    temp = Path(tempfile.gettempdir())
    return not (is_excluded(path) or path == temp or temp in path.parents)


def work_day(when: datetime) -> date:
    return (when - timedelta(hours=DAY_START_HOUR)).date()


def _clock(when: datetime, day: date) -> str:
    return when.strftime('%H:%M') + (' (after midnight)' if when.date() > day else '')


def _project(cwd: str) -> str | None:
    """None for sessions started outside any project (home, Desktop, a drive root, system32)."""
    if not cwd:
        return None
    path = Path(cwd)
    general = {HOME, HOME / 'Desktop', Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32'}
    if path.parent == path or any(path.resolve() == g.resolve() for g in general):
        return None
    return path.name


def _session(tool: str, cwd: str, title: str | None, prompts: list[tuple[datetime, str]], day: date) -> dict:
    prompts.sort()
    return {'tool': tool, 'project': _project(cwd), 'title': title, 'start': _clock(prompts[0][0], day),
            'end': _clock(prompts[-1][0], day), 'promptCount': len(prompts),
            'prompts': [{'time': _clock(t, day), 'text': text} for t, text in prompts[:PROMPTS_PER_SESSION]]}


def _recent_files(folder: Path, pattern: str, day: date):
    start = datetime.combine(day, time()).timestamp()
    for path in folder.glob(pattern):
        try:
            if path.stat().st_mtime >= start:
                yield path
        except OSError:
            continue


def _user_text(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return ' '.join(part.get('text', '') for part in content
                        if isinstance(part, dict) and part.get('type') in ('text', 'input_text'))
    return ''


def _prompt(text: str) -> str | None:
    command = re.search(r'<command-name>(/?[\w:-]+)</command-name>.*?(?:<command-args>(.*?)</command-args>)?', text, re.S)
    if command:
        text = f'{command.group(1)} {command.group(2) or ""}'
    if len(text.strip()) < 12 or HARNESS.match(text) or OWN_RUN.match(text) or THIS_APP.search(text):
        return None
    return clean(text)


def claude_sessions(day: date, base: Path | None = None) -> list[dict]:
    """Claude Code / Claude desktop sessions: what the user asked, in which project, that day."""
    base = base or HOME / '.claude' / 'projects'
    sessions = []
    for path in _recent_files(base, '*/*.jsonl', day):
        cwd, title, prompts, skip = '', None, [], False
        try:
            with path.open(encoding='utf-8', errors='replace') as handle:
                for line in handle:
                    try:
                        entry = json.loads(line)
                    except ValueError:
                        continue
                    if entry.get('type') == 'ai-title':
                        title = entry.get('aiTitle') or title
                    if entry.get('type') != 'user' or entry.get('isMeta') or entry.get('isSidechain'):
                        continue
                    cwd = entry.get('cwd') or cwd
                    if str(entry.get('entrypoint', '')).startswith('sdk'):
                        skip = True
                    when = _local(entry.get('timestamp'))
                    text = _prompt(_user_text((entry.get('message') or {}).get('content')))
                    if when and work_day(when) == day and text:
                        prompts.append((when, text))
        except OSError:
            continue
        if prompts and not skip and _own_folder(cwd):
            sessions.append(_session('Claude', cwd, title, prompts, day))
    return sessions


def codex_sessions(day: date, base: Path | None = None) -> list[dict]:
    """Interactive Codex sessions (automated `codex exec` runs are skipped)."""
    base = base or HOME / '.codex' / 'sessions'
    sessions = []
    folders = {base / f'{d:%Y}' / f'{d:%m}' / f'{d:%d}' for d in (day - timedelta(days=1), day, day + timedelta(days=1))}
    for folder in folders:
        for path in _recent_files(folder, '*.jsonl', day):
            cwd, prompts, skip = '', [], False
            try:
                with path.open(encoding='utf-8', errors='replace') as handle:
                    for line in handle:
                        try:
                            entry = json.loads(line)
                        except ValueError:
                            continue
                        payload = entry.get('payload') or {}
                        if entry.get('type') == 'session_meta':
                            cwd = payload.get('cwd') or ''
                            skip = payload.get('originator') == 'codex_exec' or payload.get('source') == 'exec'
                        elif payload.get('type') == 'message' and payload.get('role') == 'user':
                            when = _local(entry.get('timestamp'))
                            text = _prompt(_user_text(payload.get('content')))
                            if when and work_day(when) == day and text:
                                prompts.append((when, text))
            except OSError:
                continue
            if prompts and not skip and _own_folder(cwd):
                sessions.append(_session('Codex', cwd, None, prompts, day))
    return sessions


def _proto_fields(data: bytes):
    """Yields (field number, wire type, value) from one protobuf message; stops quietly on bad data."""
    i = 0
    while i < len(data):
        key, i = _varint(data, i)
        number, wire = key >> 3, key & 7
        if wire == 0:
            value, i = _varint(data, i)
        elif wire == 2:
            size, i = _varint(data, i)
            value, i = data[i:i + size], i + size
        elif wire in (1, 5):
            value, i = data[i:i + (8 if wire == 1 else 4)], i + (8 if wire == 1 else 4)
        else:
            return
        yield number, wire, value


def _varint(data: bytes, i: int) -> tuple[int, int]:
    result = shift = 0
    while True:
        if i >= len(data):
            raise ValueError('truncated')
        byte = data[i]
        result |= (byte & 0x7F) << shift
        i += 1
        if not byte & 0x80:
            return result, i
        shift += 7


def _strings(data: bytes, depth: int = 0):
    try:
        for _, wire, value in _proto_fields(data):
            if wire != 2 or not value:
                continue
            try:
                text = value.decode('utf-8')
                if text.isprintable() or '\n' in text:
                    yield text
            except UnicodeDecodeError:
                pass
            if depth < 6:
                yield from _strings(value, depth + 1)
    except ValueError:
        return


def _proto_seconds(data: bytes) -> int | None:
    """Antigravity step metadata: field 1 is a Timestamp whose field 1 is seconds."""
    try:
        for number, wire, value in _proto_fields(data or b''):
            if number == 1 and wire == 2:
                for inner, inner_wire, seconds in _proto_fields(value):
                    if inner == 1 and inner_wire == 0:
                        return seconds
    except ValueError:
        pass
    return None


ANTIGRAVITY_USER_STEP = 14
# The Antigravity IDE and the Antigravity CLI (agy) keep conversations in the same database format.
ANTIGRAVITY = (HOME / '.gemini' / 'antigravity' / 'conversations', HOME / '.gemini' / 'antigravity-cli' / 'conversations')


def _longest_text(strings: list[str]) -> str | None:
    """The user's text among a step's strings. A nested message also decodes as '\\n' + a length byte + the text,
    so a string that is just another one with a short prefix is dropped."""
    words = [s for s in strings if ' ' in s and not re.fullmatch(r'[\w-]{36}', s)]

    def framed(s: str) -> bool:  # tag byte + one-byte length + another string
        raw = s.encode()
        return len(raw) > 2 and raw[1] == len(raw) - 2 and raw[2:].decode(errors='replace') in words
    words = [s for s in words if not framed(s)]
    return max(words, key=len) if words else None


def _antigravity_workspace(db) -> str:
    try:
        rows = db.execute('select data from trajectory_metadata_blob').fetchall()
    except sqlite3.Error:  # the IDE's older databases have no workspace
        return ''
    for (data,) in rows:
        for text in _strings(data or b''):
            if text.startswith('file:///'):
                return unquote(text[len('file:///'):]).replace('/', os.sep)
    return ''


def antigravity_sessions(day: date, base: Path | list[Path] | None = None) -> list[dict]:
    """Antigravity IDE and CLI conversations: the user's typed requests (step type 14) on that day."""
    bases = [base] if isinstance(base, Path) else (base or ANTIGRAVITY)
    sessions = []
    for path in (p for folder in bases for p in _recent_files(folder, '*.db', day)):
        prompts = []
        try:
            db = sqlite3.connect(f'file:{path}?mode=ro', uri=True)
            try:
                rows = db.execute('select metadata, step_payload from steps where step_type = ?',
                                  (ANTIGRAVITY_USER_STEP,)).fetchall()
                cwd = _antigravity_workspace(db)
            finally:
                db.close()
        except sqlite3.Error:
            continue
        for metadata, payload in rows:
            seconds = _proto_seconds(metadata)
            if seconds is None:
                continue
            when = datetime.fromtimestamp(seconds)
            text = _longest_text(list(_strings(payload or b'')))
            text = _prompt(text) if text else None
            if work_day(when) == day and text:
                prompts.append((when, text))
        if prompts and _own_folder(cwd):
            sessions.append(_session('Antigravity', cwd, None, prompts, day))
    return sessions


def _day_bounds_ms(day: date) -> tuple[int, int]:
    start = datetime.combine(day, time(DAY_START_HOUR))
    return int(start.timestamp() * 1000), int((start + timedelta(days=1)).timestamp() * 1000)


def opencode_sessions(day: date, db_path: Path | None = None) -> list[dict]:
    """OpenCode sessions: the user's typed text in top-level sessions (subagent sessions are the model's own)."""
    db_path = db_path or HOME / '.local' / 'share' / 'opencode' / 'opencode.db'
    if not db_path.exists():
        return []
    try:
        db = sqlite3.connect(f'file:{db_path}?mode=ro', uri=True)
        try:
            rows = db.execute(
                "select s.id, s.directory, s.title, p.time_created, p.data from part p "
                "join message m on m.id = p.message_id join session s on s.id = p.session_id "
                "where s.parent_id is null and json_extract(m.data, '$.role') = 'user' "
                "and p.time_created >= ? and p.time_created < ? order by p.time_created", _day_bounds_ms(day)).fetchall()
        finally:
            db.close()
    except sqlite3.Error:
        return []
    found = {}
    for session, cwd, title, created, data in rows:
        try:
            part = json.loads(data)
        except ValueError:
            continue
        text = _prompt(part.get('text') or '') if part.get('type') == 'text' and not part.get('synthetic') else None
        if text:
            found.setdefault(session, (cwd, title, []))[2].append((datetime.fromtimestamp(created / 1000), text))
    title_of = lambda title: None if not title or title.startswith('New session') else title
    return [_session('OpenCode', cwd, title_of(title), prompts, day)
            for cwd, title, prompts in found.values() if _own_folder(cwd)]


def kiro_sessions(day: date, base: Path | None = None) -> list[dict]:
    """Kiro IDE chat sessions: the user's messages, with the session's workspace and title."""
    base = base or HOME / '.kiro' / 'sessions'
    sessions = []
    for path in _recent_files(base, '*/sess_*/messages.jsonl', day):
        try:
            meta = json.loads((path.parent / 'session.json').read_text(encoding='utf-8'))
        except (OSError, ValueError):
            meta = {}
        cwd = ((meta.get('workspacePaths') or meta.get('rootPaths') or ['']) + [''])[0] or ''
        prompts = []
        try:
            with path.open(encoding='utf-8', errors='replace') as handle:
                for line in handle:
                    try:
                        entry = json.loads(line)
                    except ValueError:
                        continue
                    payload = entry.get('payload') or {}
                    if payload.get('type') != 'user':
                        continue
                    when = _local(entry.get('timestamp'))
                    text = _prompt(_user_text(payload.get('content')))
                    if when and work_day(when) == day and text:
                        prompts.append((when, text))
        except OSError:
            continue
        if prompts and _own_folder(cwd):
            sessions.append(_session('Kiro', cwd, meta.get('title'), prompts, day))
    return sessions


def gemini_sessions(day: date, base: Path | None = None) -> list[dict]:
    """Gemini CLI chats (~/.gemini/tmp/<project>/chats): the user's messages, by message id (logs repeat them)."""
    base = base or HOME / '.gemini' / 'tmp'
    sessions = []
    for path in [*_recent_files(base, '*/chats/*.jsonl', day), *_recent_files(base, '*/chats/*.json', day)]:
        try:
            cwd = (path.parent.parent / '.project_root').read_text(encoding='utf-8').strip()
        except OSError:
            cwd = ''
        messages = {}
        try:
            raw = path.read_text(encoding='utf-8', errors='replace')
        except OSError:
            continue
        lines = [raw] if path.suffix == '.json' else raw.splitlines()
        for line in lines:
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if not isinstance(entry, dict):
                continue
            for message in [entry, *((entry.get('$set') or {}).get('messages') or []), *(entry.get('messages') or [])]:
                if isinstance(message, dict) and message.get('type') == 'user':
                    messages[message.get('id') or len(messages)] = message
        prompts = []
        for message in messages.values():
            content = message.get('content')
            text = ' '.join(c.get('text', '') for c in content if isinstance(c, dict)) if isinstance(content, list) \
                else content if isinstance(content, str) else ''
            when, text = _local(message.get('timestamp')), _prompt(text)
            if when and work_day(when) == day and text:
                prompts.append((when, text))
        if prompts and _own_folder(cwd):
            sessions.append(_session('Gemini CLI', cwd, None, prompts, day))
    return sessions


def ai_sessions(day: date) -> list[dict]:
    found = []
    for source, collect in (('claude', claude_sessions), ('codex', codex_sessions),
                            ('antigravity', antigravity_sessions), ('opencode', opencode_sessions),
                            ('kiro', kiro_sessions), ('gemini', gemini_sessions)):
        if enabled(source):
            try:
                found += collect(day)
            except Exception:  # a changed log format must never break drafting
                continue
    # 'after midnight' times sort after the day's own ones.
    return sorted(found, key=lambda s: ('after' in s['start'], s['start']))[:SESSIONS_MAX]


# ---- Email (through the akhil-email MCP server already set up on this PC) ----

def email_python() -> Path:
    return Path(setting('AGENT_EMAIL_PYTHON', str(HOME / 'AppData' / 'Roaming' / 'uv' / 'tools' / 'akhil-email-mcp'
                                                   / 'Scripts' / 'python.exe')))


async def _search_mail(arguments: dict) -> list[dict]:
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    server = StdioServerParameters(command=str(email_python()), args=['-m', 'akhil_email_mcp', 'serve'])
    emails, offset = [], 0
    with open(os.devnull, 'w') as quiet:
        async with stdio_client(server, errlog=quiet) as (read, write):
            async with ClientSession(read, write) as client:
                await client.initialize()
                for _ in range(3):
                    result = await client.call_tool('search_emails', arguments | {'offset': offset})
                    data = json.loads(result.content[0].text) if result.content else {}
                    emails += data.get('emails') or []
                    offset = data.get('next_offset')
                    if not offset:
                        break
    return emails


def _mail_time(text: str) -> datetime | None:
    from email.utils import parsedate_to_datetime
    try:
        return parsedate_to_datetime(text).astimezone()
    except (TypeError, ValueError):
        return None


def emails(day: date, search=None) -> list[dict]:
    """Mail sent and received that day, without automated notifications. Read through the email helper when it is
    set up on this PC, else from the classic Outlook app."""
    if not enabled('email'):
        return []
    if search is None:
        if email_python().exists():
            search = lambda arguments: asyncio.run(asyncio.wait_for(_search_mail(arguments), 60))
        elif outlook_installed():
            search = lambda arguments: outlook_mail(day)
        else:
            return []
    arguments = {'folder': 'ALL', 'since': day.isoformat(), 'before': (day + timedelta(days=1)).isoformat(),
                 'limit': 50}
    try:
        found = search(arguments)
    except Exception:
        return []
    result = []
    for mail in found:
        if not isinstance(mail, dict):
            continue
        when = _mail_time(mail.get('date') or '')
        sender = mail.get('from') or ''
        if not when or when.date() != day or AUTOMATED_SENDER.search(str(sender)):
            continue
        result.append({'time': when.strftime('%H:%M'),
                       'direction': 'sent' if 'sent' in str(mail.get('folder') or '').lower() else 'received',
                       'from': clean(str(sender), 80), 'subject': clean(str(mail.get('subject') or ''), 160),
                       'preview': clean(str(mail.get('preview') or ''), 240),
                       'attachments': [clean(a, 80) for a in (mail.get('attachments') or [])
                                       if isinstance(a, str) and not re.match(r'image\d+\.', a)][:3]})
    return sorted(result, key=lambda m: m['time'])[:40]


# ---- Classic Outlook on this PC (through COM): mail when the email helper is missing, and meetings ----
# Only the drafting day is read. Fields Outlook guards (addresses, bodies) are never touched, so no security prompt.

OUTLOOK_TIMEOUT_SECONDS = 45
INBOX, SENT, CALENDAR = 6, 5, 9  # Outlook default folder numbers
CANCELLED = {5, 7}  # olMeetingCanceled, olMeetingReceivedAndCanceled
DECLINED, FREE = 4, 0  # olResponseDeclined, olFree


def outlook_installed() -> bool:
    if os.name != 'nt':
        return False
    import winreg
    try:
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                       r'SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\OUTLOOK.EXE'))
        return True
    except OSError:
        return False


def _windows_time(moment: datetime) -> str:
    """moment as this user's Windows short date and time, the only form Outlook's Restrict reliably understands."""
    import ctypes
    from ctypes import wintypes

    class SYSTEMTIME(ctypes.Structure):
        _fields_ = [(name, wintypes.WORD) for name in ('wYear', 'wMonth', 'wDayOfWeek', 'wDay', 'wHour', 'wMinute',
                                                      'wSecond', 'wMilliseconds')]
    st = SYSTEMTIME(moment.year, moment.month, 0, moment.day, moment.hour, moment.minute, 0, 0)
    date_text, time_text = ctypes.create_unicode_buffer(80), ctypes.create_unicode_buffer(80)
    ctypes.windll.kernel32.GetDateFormatEx(None, 1, ctypes.byref(st), None, date_text, 80, None)  # DATE_SHORTDATE
    ctypes.windll.kernel32.GetTimeFormatEx(None, 2, ctypes.byref(st), None, time_text, 80)  # TIME_NOSECONDS
    return f'{date_text.value} {time_text.value}'


def _outlook(read):
    """read(namespace) on its own COM thread with a time limit; [] when Outlook is missing, busy or blocked."""
    import threading
    found = []

    def run():
        try:
            import pythoncom
            import win32com.client
            pythoncom.CoInitialize()
            try:
                found.extend(read(win32com.client.Dispatch('Outlook.Application').GetNamespace('MAPI')))
            finally:
                pythoncom.CoUninitialize()
        except Exception:  # Outlook not set up, closed mid-read, or no COM: no evidence, never a failure
            pass

    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    worker.join(OUTLOOK_TIMEOUT_SECONDS)
    return [] if worker.is_alive() else list(found)


def _outlook_time(value) -> datetime:
    """Outlook times are local wall-clock times (pywin32 may label them UTC): keep the clock, use this PC's zone."""
    return datetime(value.year, value.month, value.day, value.hour, value.minute).astimezone()


def _items_between(folder, field: str, start: datetime, end: datetime, recurrences=False):
    items = folder.Items
    items.Sort(f'[{field}]')
    if recurrences:
        items.IncludeRecurrences = True
    return items.Restrict(f"[{field}] >= '{_windows_time(start)}' AND [{field}] < '{_windows_time(end)}'")


def outlook_mail(day: date, read=None) -> list[dict]:
    """Inbox and Sent Items for the day, in the email helper's shape so emails() filters both the same way."""
    from email.utils import format_datetime
    start = datetime.combine(day, time())

    def collect(namespace):
        rows = []
        for number, folder, field in ((INBOX, 'Inbox', 'ReceivedTime'), (SENT, 'Sent Items', 'SentOn')):
            for item in _items_between(namespace.GetDefaultFolder(number), field, start, start + timedelta(days=1)):
                if len(rows) >= 100:
                    break
                try:
                    rows.append({'date': format_datetime(_outlook_time(getattr(item, field))), 'folder': folder,
                                 'from': item.SenderName if folder == 'Inbox' else 'me', 'subject': item.Subject})
                except Exception:  # meeting responses, reports and other non-mail items
                    continue
        return rows
    return read() if read else _outlook(collect)


def meetings(day: date, read=None) -> list[dict]:
    """Calendar meetings that day, Teams meetings included: subject, time, length, organiser, and 'online' for a
    Teams meeting. Declined, cancelled, free and all-day entries are skipped."""
    if not enabled('calendar') or (read is None and not outlook_installed()):
        return []
    start = datetime.combine(day, time())

    def collect(namespace):
        rows = []
        for item in _items_between(namespace.GetDefaultFolder(CALENDAR), 'Start', start, start + timedelta(days=1),
                                   recurrences=True):
            if len(rows) >= 40:
                break
            try:
                rows.append({'start': item.Start, 'end': item.End, 'subject': item.Subject,
                             'organizer': item.Organizer, 'allDay': item.AllDayEvent, 'busy': item.BusyStatus,
                             'meetingStatus': item.MeetingStatus, 'response': item.ResponseStatus,
                             'location': item.Location})
            except Exception:
                continue
        return rows
    found = []
    for row in (read() if read else _outlook(collect)):
        try:
            begin, finish = _outlook_time(row["start"]), _outlook_time(row["end"])
        except (KeyError, AttributeError, TypeError, ValueError):
            continue
        if (row.get('allDay') or row.get('busy') == FREE or row.get('meetingStatus') in CANCELLED
                or row.get('response') == DECLINED or begin.date() != day or not row.get('subject')):
            continue
        meeting = {'start': begin.strftime('%H:%M'), 'end': finish.strftime('%H:%M'),
                   'minutes': max(int((finish - begin).total_seconds() // 60), 0),
                   'subject': clean(str(row['subject']), 160), 'organizer': clean(str(row.get('organizer') or ''), 60)}
        if 'teams' in str(row.get('location') or '').lower():
            meeting['online'] = 'Microsoft Teams'  # Teams meetings sit in the Outlook calendar too
        found.append(meeting)
    return sorted(found, key=lambda m: m['start'])[:30]


# ---- Chrome and Edge history, and Windows recent documents ----

CHROME_EPOCH = datetime(1601, 1, 1, tzinfo=timezone.utc)
BROWSERS = {'browser': HOME / 'AppData' / 'Local' / 'Google' / 'Chrome' / 'User Data',
            'edge': HOME / 'AppData' / 'Local' / 'Microsoft' / 'Edge' / 'User Data'}


def _chrome_stamp(moment: datetime) -> int:
    return int((moment.astimezone(timezone.utc) - CHROME_EPOCH).total_seconds() * 1_000_000)


def browser_history(day: date, base: Path | None = None, limit: int = 40) -> list[dict]:
    """Page titles visited that day in Chrome and Edge (each its own source), grouped by site and title (no URLs)."""
    if base is not None:
        bases = [base] if enabled('browser') else []
    else:
        bases = [path for source, path in BROWSERS.items() if enabled(source)]
    start = datetime.combine(day, time()).astimezone()
    bounds = (_chrome_stamp(start), _chrome_stamp(start + timedelta(days=1)))
    pages = {}
    for history in (h for b in bases for h in b.glob('*/History')):  # Edge keeps Chrome's history format
        if history.parent.name in ('System Profile', 'Guest Profile'):
            continue
        with tempfile.TemporaryDirectory() as folder:
            copy = Path(folder) / 'History'
            try:
                shutil.copy2(history, copy)  # Chrome keeps the live file locked
                db = sqlite3.connect(f'file:{copy}?mode=ro', uri=True)
                try:
                    rows = db.execute('select u.url, u.title, v.visit_time from visits v join urls u on u.id = v.url '
                                      'where v.visit_time >= ? and v.visit_time < ?', bounds).fetchall()
                finally:
                    db.close()
            except (OSError, sqlite3.Error):
                continue
        for url, title, stamp in rows:
            try:
                site = urlparse(url).hostname or ''
            except (ValueError, TypeError, AttributeError):  # e.g. "http://[::1" — skip just this row
                continue
            if not title or not site or PERSONAL_SITES.search(site) or title.strip().lower() == 'new tab':
                continue
            key = (site, title)
            when = (CHROME_EPOCH + timedelta(microseconds=stamp)).astimezone()
            page = pages.setdefault(key, {'site': site, 'title': clean(title, 120), 'first': when, 'visits': 0})
            page['visits'] += 1
            page['first'] = min(page['first'], when)
    top = sorted(pages.values(), key=lambda p: -p['visits'])[:limit]
    return [{'time': p['first'].strftime('%H:%M'), 'site': p['site'], 'title': p['title'], 'visits': p['visits']}
            for p in sorted(top, key=lambda p: p['first'])]


def recent_documents(day: date, base: Path | None = None, limit: int = 40) -> list[dict]:
    """Documents opened that day (Windows Recent items), by name only."""
    if not enabled('recent'):
        return []
    base = base or HOME / 'AppData' / 'Roaming' / 'Microsoft' / 'Windows' / 'Recent'
    found = []
    try:
        entries = list(os.scandir(base))
    except OSError:
        return []
    for entry in entries:
        name = entry.name.casefold()
        if not name.endswith('.lnk') or name.startswith('ms-') or ROOT.name.casefold() in name:
            continue
        try:
            when = datetime.fromtimestamp(entry.stat().st_mtime)
        except OSError:
            continue
        if when.date() == day:
            found.append({'time': when.strftime('%H:%M'), 'name': clean(entry.name[:-4], 120)})
    return sorted(found, key=lambda d: d['time'])[:limit]
