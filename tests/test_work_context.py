import pytest
import json
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from backend.config import ROOT
from backend.services import work_context as wc

DAY = date.today()
# Sessions run from the temp folder are the app's own agent runs, so test sessions use a normal project path.
WORK = Path.home() / 'work-projects'


def stamp(hour: int, minute: int = 0, day: date = DAY) -> str:
    return datetime(day.year, day.month, day.day, hour, minute).astimezone().astimezone(timezone.utc) \
        .isoformat().replace('+00:00', 'Z')


def write_jsonl(path: Path, entries: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('\n'.join(json.dumps(e) for e in entries), encoding='utf-8')


def claude_user(text, hour, cwd, **extra):
    return {'type': 'user', 'timestamp': stamp(hour), 'cwd': cwd, 'entrypoint': 'cli',
            'message': {'role': 'user', 'content': text}, **extra}


def test_claude_sessions_keep_own_prompts_only(tmp_path):
    work = str(WORK / 'clinic-app')
    write_jsonl(tmp_path / 'p1' / 'a.jsonl', [
        {'type': 'ai-title', 'aiTitle': 'Vitals chart fix'},
        claude_user('fix the vitals chart axis on the dashboard', 10, work),
        claude_user([{'type': 'tool_result', 'content': 'ok'}], 10, work),
        claude_user('Base directory for this skill: C:\\x', 10, work),
        claude_user('internal skill text that is long enough', 10, work, isMeta=True),
        claude_user('<task-notification><task-id>x</task-id></task-notification>', 11, work),
        claude_user('yes', 11, work),
        claude_user('my password: hunter22 please use it to log in', 11, work),
        claude_user('yesterday work that is not today', 9, work) | {'timestamp': stamp(9, day=DAY - timedelta(1))},
    ])
    write_jsonl(tmp_path / 'p2' / 'b.jsonl', [claude_user('change the ACE assistant drafts', 12, str(ROOT))])
    write_jsonl(tmp_path / 'p3' / 'c.jsonl', [
        claude_user('Draft my ACE timesheet for 2026-11-19. First call get_day_context', 13, work)])
    write_jsonl(tmp_path / 'p4' / 'd.jsonl', [
        claude_user('headless run prompt text here', 14, work, entrypoint='sdk-cli')])

    sessions = wc.claude_sessions(DAY, tmp_path)

    assert len(sessions) == 1
    session = sessions[0]
    assert (session['tool'], session['project'], session['title'], session['promptCount']) == \
        ('Claude', 'clinic-app', 'Vitals chart fix', 2)
    texts = [p['text'] for p in session['prompts']]
    assert texts[0] == 'fix the vitals chart axis on the dashboard'
    assert 'hunter22' not in texts[1] and '[hidden]' in texts[1]


def test_codex_sessions_skip_exec_runs_and_harness_text(tmp_path):
    folder = tmp_path / f'{DAY:%Y}' / f'{DAY:%m}' / f'{DAY:%d}'

    def message(text, hour):
        return {'timestamp': stamp(hour), 'type': 'response_item',
                'payload': {'type': 'message', 'role': 'user', 'content': [{'type': 'input_text', 'text': text}]}}

    write_jsonl(folder / 'rollout-1.jsonl', [
        {'type': 'session_meta', 'payload': {'cwd': str(WORK / 'billing'), 'originator': 'codex-tui'}},
        message('# AGENTS.md instructions\n<INSTRUCTIONS>...', 10),
        message('<environment_context>cwd</environment_context>', 10),
        message('add GST rounding to the invoice totals', 10),
    ])
    write_jsonl(folder / 'rollout-2.jsonl', [
        {'type': 'session_meta', 'payload': {'cwd': str(WORK / 'billing'), 'originator': 'codex_exec'}},
        message('automated run prompt text', 11),
    ])

    sessions = wc.codex_sessions(DAY, tmp_path)

    assert [(s['project'], [p['text'] for p in s['prompts']]) for s in sessions] == \
        [('billing', ['add GST rounding to the invoice totals'])]


def _proto(number: int, payload: bytes) -> bytes:
    def varint(value):
        out = b''
        while True:
            byte = value & 0x7F
            value >>= 7
            if value:
                out += bytes([byte | 0x80])
            else:
                return out + bytes([byte])
    return varint(number << 3 | 2) + varint(len(payload)) + payload


def test_antigravity_sessions_read_user_steps(tmp_path):
    seconds = int(datetime(DAY.year, DAY.month, DAY.day, 15, 30).timestamp())
    seconds_varint = b''
    value = seconds
    while True:
        byte = value & 0x7F
        value >>= 7
        seconds_varint += bytes([byte | 0x80]) if value else bytes([byte])
        if not value:
            break
    metadata = _proto(1, b'\x08' + seconds_varint)
    payload = _proto(5, _proto(2, 'please run and test the OCR upload flow'.encode()))
    db = sqlite3.connect(tmp_path / 'conv.db')
    db.execute('create table steps (idx integer, step_type integer, metadata blob, step_payload blob)')
    db.execute('insert into steps values (0, 14, ?, ?)', (metadata, payload))
    db.execute('insert into steps values (1, 98, ?, ?)', (metadata, _proto(1, b'model reply text here')))
    db.commit()
    db.close()

    sessions = wc.antigravity_sessions(DAY, tmp_path)

    assert [(s['tool'], s['start'], [p['text'] for p in s['prompts']]) for s in sessions] == \
        [('Antigravity', '15:30', ['please run and test the OCR upload flow'])]


def test_emails_drop_notifications_and_hide_links():
    local = datetime(DAY.year, DAY.month, DAY.day, 12, 49).astimezone()
    found = [
        {'folder': 'INBOX', 'from': 'Hr <hr@example.com>', 'subject': 'Interview Feedback - AI/ML Engineer',
         'date': local.strftime('%a, %d %b %Y %H:%M:%S %z'),
         'preview': 'Thanks for taking the interview. Join https://teams.example.com/x Passcode: b68sr7VW',
         'attachments': ['image001.png', 'Feedback_Form.xlsx']},
        {'folder': 'Sent', 'from': 'me@example.com', 'subject': 'Re: release plan',
         'date': local.strftime('%a, %d %b %Y %H:%M:%S %z'), 'preview': 'Done'},
        {'folder': 'INBOX', 'from': 'no-reply@greythr.com', 'subject': 'Attendance',
         'date': local.strftime('%a, %d %b %Y %H:%M:%S %z'), 'preview': ''},
    ]
    seen = []

    mails = wc.emails(DAY, search=lambda arguments: seen.append(arguments) or found)

    assert seen[0]['since'] == DAY.isoformat() and seen[0]['folder'] == 'ALL'
    assert [(m['direction'], m['subject']) for m in mails] == \
        [('received', 'Interview Feedback - AI/ML Engineer'), ('sent', 'Re: release plan')]
    assert mails[0]['attachments'] == ['Feedback_Form.xlsx']
    assert 'b68sr7VW' not in mails[0]['preview'] and 'https' not in mails[0]['preview']


def test_sources_can_be_switched_off(monkeypatch):
    monkeypatch.setenv('AGENT_CONTEXT_SOURCES', 'claude,codex')
    assert wc.emails(DAY, search=lambda arguments: [{'subject': 'x'}]) == []
    assert wc.browser_history(DAY) == [] and wc.recent_documents(DAY) == []


def test_browser_history_groups_titles(tmp_path):
    profile = tmp_path / 'Default'
    profile.mkdir()
    db = sqlite3.connect(profile / 'History')
    db.execute('create table urls (id integer, url text, title text)')
    db.execute('create table visits (url integer, visit_time integer)')
    db.execute("insert into urls values (1, 'https://docs.sarvam.ai/api?key=1', 'Sarvam API Docs')")
    db.execute("insert into urls values (2, 'https://old.example.com/', 'Yesterday page')")
    at = wc._chrome_stamp(datetime(DAY.year, DAY.month, DAY.day, 10, 5).astimezone())
    db.executemany('insert into visits values (?, ?)', [(1, at), (1, at + 60_000_000),
                                                        (2, at - 86_400_000_000)])
    db.commit()
    db.close()

    assert wc.browser_history(DAY, tmp_path) == \
        [{'time': '10:05', 'site': 'docs.sarvam.ai', 'title': 'Sarvam API Docs', 'visits': 2}]


def test_recent_documents_skip_shell_links_and_this_app(tmp_path):
    for name in ('Release notes.docx.lnk', 'ms-screenclip---source=PrintScreen.lnk',
                 f'{ROOT.name}.lnk', 'notes.txt'):
        (tmp_path / name).write_text('x', encoding='utf-8')

    assert [d['name'] for d in wc.recent_documents(DAY, tmp_path)] == ['Release notes.docx']


def test_after_midnight_prompts_belong_to_the_previous_work_day(tmp_path):
    work = str(WORK / 'support')
    next_day = DAY + timedelta(days=1)
    write_jsonl(tmp_path / 'p' / 'a.jsonl', [
        claude_user('evening work on the auto assign worker', 22, work),
        claude_user('still fixing the auto assign worker at night', 1, work) | {'timestamp': stamp(1, day=next_day)},
        claude_user('next morning work starts on reports', 10, work) | {'timestamp': stamp(10, day=next_day)},
    ])
    (session,) = wc.claude_sessions(DAY, tmp_path)
    assert [p['time'] for p in session['prompts']] == ['22:00', '01:00 (after midnight)']
    assert session['end'] == '01:00 (after midnight)'


def test_sessions_outside_a_project_have_no_project(tmp_path):
    write_jsonl(tmp_path / 'p' / 'a.jsonl', [claude_user('free up space on the C drive please', 11, str(Path.home()))])
    assert wc.claude_sessions(DAY, tmp_path)[0]['project'] is None


def test_personal_sites_and_newsletters_are_dropped(tmp_path):
    profile = tmp_path / 'Default'
    profile.mkdir()
    db = sqlite3.connect(profile / 'History')
    db.execute('create table urls (id integer, url text, title text)')
    db.execute('create table visits (url integer, visit_time integer)')
    at = wc._chrome_stamp(datetime(DAY.year, DAY.month, DAY.day, 10, 5).astimezone())
    for i, (url, title) in enumerate([('https://web.whatsapp.com/', 'WhatsApp'), ('https://www.youtube.com/w', 'Song'),
                                      ('https://x.com/home', 'Home / X'), ('https://github.com/a/b', 'PR 12'),
                                      ('https://xyz.example.com/', 'Docs')], 1):
        db.execute('insert into urls values (?, ?, ?)', (i, url, title))
        db.execute('insert into visits values (?, ?)', (i, at))
    db.commit()
    db.close()
    assert [p['site'] for p in wc.browser_history(DAY, tmp_path)] == ['github.com', 'xyz.example.com']

    local = datetime(DAY.year, DAY.month, DAY.day, 12).astimezone().strftime('%a, %d %b %Y %H:%M:%S %z')
    found = [{'folder': 'INBOX', 'from': 'Zed <legal@mail.zed.dev>', 'subject': 'Terms', 'date': local},
             {'folder': 'INBOX', 'from': 'Steam Lead <steam@client.com>', 'subject': 'Patient records', 'date': local}]
    assert [m['subject'] for m in wc.emails(DAY, search=lambda a: found)] == ['Patient records']


def test_prompts_about_this_assistant_are_dropped_even_outside_its_folder(tmp_path):
    work = str(WORK / 'support')
    write_jsonl(tmp_path / 'p' / 'a.jsonl', [
        claude_user('push every branch including ace_portal_automation to the remote', 10, work),
        claude_user('improve the ACE assistant drafts with more context', 11, work),
        claude_user('push the support dashboard branch to the remote', 12, work),
    ])
    (session,) = wc.claude_sessions(DAY, tmp_path)
    assert [p['text'] for p in session['prompts']] == ['push the support dashboard branch to the remote']


@pytest.mark.parametrize('text, hidden, kept', [
    ('my password is hunter22', 'hunter22', 'my password is'),
    ('OTP is 482913', '482913', 'OTP is'),
    ('pass Welcome@123', 'Welcome@123', 'pass'),
    ('pin: 4821', '4821', 'pin:'),
    ('postgres://admin:S3cret@db.local/x', 'S3cret', 'db.local/x'),
    ('Authorization: Bearer abc.def-123', 'abc.def-123', 'Authorization:'),
])
def test_secret_values_are_hidden(text, hidden, kept):
    out = wc.clean(text)
    assert hidden not in out and kept in out and '[hidden]' in out


@pytest.mark.parametrize('text', ['fix the password reset flow', 'spotprice tokens', 'the passport page'])
def test_ordinary_words_are_not_damaged(text):
    assert wc.clean(text) == text


def test_emails_tolerate_missing_fields_and_odd_attachments():
    local = datetime(DAY.year, DAY.month, DAY.day, 12).astimezone().strftime('%a, %d %b %Y %H:%M:%S %z')
    found = [{'folder': 'INBOX', 'from': None, 'subject': None, 'preview': None, 'date': local,
              'attachments': [None, 42, 'Plan.xlsx']}, 'junk']
    mails = wc.emails(DAY, search=lambda a: found)
    assert len(mails) == 1 and mails[0]['from'] == '' and mails[0]['preview'] == ''
    assert mails[0]['attachments'] == ['Plan.xlsx']


def test_browser_history_skips_a_malformed_url_and_keeps_x_ai(tmp_path):
    profile = tmp_path / 'Default'
    profile.mkdir()
    db = sqlite3.connect(profile / 'History')
    db.execute('create table urls (id integer, url text, title text)')
    db.execute('create table visits (url integer, visit_time integer)')
    at = wc._chrome_stamp(datetime(DAY.year, DAY.month, DAY.day, 10, 5).astimezone())
    for i, (url, title) in enumerate([('http://[::1', 'Broken'), ('https://x.ai/docs', 'Grok docs'),
                                      ('https://x.com/home', 'Home / X'), ('https://github.com/a/b', 'PR 12')], 1):
        db.execute('insert into urls values (?, ?, ?)', (i, url, title))
        db.execute('insert into visits values (?, ?)', (i, at))
    db.commit()
    db.close()
    assert sorted(p['site'] for p in wc.browser_history(DAY, tmp_path)) == ['github.com', 'x.ai']
