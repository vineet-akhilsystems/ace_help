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


def _antigravity_db(path: Path, text: str, hour: int, workspace: str | None) -> None:
    """An Antigravity CLI conversation: the prompt is nested like the real one, so the outer message decodes to
    '\\n' + a printable length byte + the text."""
    seconds, out = int(datetime(DAY.year, DAY.month, DAY.day, hour).timestamp()), b''
    while True:
        out += bytes([seconds & 0x7F | (0x80 if seconds >> 7 else 0)])
        seconds >>= 7
        if not seconds:
            break
    db = sqlite3.connect(path)
    db.execute('create table steps (idx integer, step_type integer, metadata blob, step_payload blob)')
    db.execute('create table trajectory_metadata_blob (id text, data blob)')
    db.execute('insert into steps values (0, 14, ?, ?)', (_proto(1, b'\x08' + out), _proto(3, _proto(1, text.encode()))))
    if workspace:
        uri = 'file:///' + workspace.replace('\\', '/').replace(' ', '%20')
        db.execute("insert into trajectory_metadata_blob values ('main', ?)", (_proto(1, _proto(1, uri.encode())),))
    db.commit()
    db.close()


def test_antigravity_cli_sessions_get_their_project_and_skip_own_runs(tmp_path):
    _antigravity_db(tmp_path / 'a.db', 'review the coding files and folder architecture', 9,
                    str(WORK / 'e2e testing'))
    _antigravity_db(tmp_path / 'b.db', 'Turn these notes into tickets for me please', 10,
                    str(ROOT / 'agent' / 'agy-workspace'))

    sessions = wc.antigravity_sessions(DAY, [tmp_path])

    assert [(s['tool'], s['project'], [p['text'] for p in s['prompts']]) for s in sessions] == \
        [('Antigravity', 'e2e testing', ['review the coding files and folder architecture'])]


def test_opencode_sessions_read_user_text_parts(tmp_path):
    db = sqlite3.connect(tmp_path / 'opencode.db')
    db.execute('create table session (id text, directory text, title text, parent_id text, time_created integer)')
    db.execute('create table message (id text, session_id text, time_created integer, data text)')
    db.execute('create table part (id text, message_id text, session_id text, time_created integer, data text)')
    at = int(datetime(DAY.year, DAY.month, DAY.day, 14, 5).timestamp() * 1000)
    db.execute('insert into session values (?, ?, ?, ?, ?)', ('s1', str(WORK / 'reports'), 'Facility filter', None, at))
    db.execute('insert into session values (?, ?, ?, ?, ?)', ('s2', str(WORK / 'reports'), 'Subagent', 's1', at))
    rows = [('m1', 's1', 'user', {'type': 'text', 'text': 'add a facility filter to the reports page'}),
            ('m2', 's1', 'assistant', {'type': 'text', 'text': 'assistant reply text here'}),
            ('m3', 's1', 'user', {'type': 'text', 'text': 'tool output added by opencode', 'synthetic': True}),
            ('m4', 's2', 'user', {'type': 'text', 'text': 'subagent prompt written by the model'})]
    for message, session, role, part in rows:
        db.execute('insert into message values (?, ?, ?, ?)', (message, session, at, json.dumps({'role': role})))
        db.execute('insert into part values (?, ?, ?, ?, ?)', ('p' + message, message, session, at, json.dumps(part)))
    db.commit()
    db.close()

    sessions = wc.opencode_sessions(DAY, tmp_path / 'opencode.db')

    assert [(s['tool'], s['project'], s['title'], s['start'], [p['text'] for p in s['prompts']]) for s in sessions] == \
        [('OpenCode', 'reports', 'Facility filter', '14:05', ['add a facility filter to the reports page'])]


def test_kiro_sessions_read_user_messages(tmp_path):
    folder = tmp_path / 'abc' / 'sess_1'
    folder.mkdir(parents=True)
    (folder / 'session.json').write_text(json.dumps({'title': 'Video blur', 'workspacePaths': [str(WORK / 'video')]}),
                                         encoding='utf-8')
    write_jsonl(folder / 'messages.jsonl', [
        {'timestamp': stamp(11), 'payload': {'type': 'user', 'content': 'blur the mobile number in part one'}},
        {'timestamp': stamp(11), 'payload': {'type': 'assistant', 'content': 'model reply text here'}},
    ])

    sessions = wc.kiro_sessions(DAY, tmp_path)

    assert [(s['tool'], s['project'], s['title'], [p['text'] for p in s['prompts']]) for s in sessions] == \
        [('Kiro', 'video', 'Video blur', ['blur the mobile number in part one'])]


def test_gemini_cli_sessions_read_chat_logs(tmp_path):
    project = tmp_path / 'reports'
    (project / 'chats').mkdir(parents=True)
    (project / '.project_root').write_text(str(WORK / 'reports'), encoding='utf-8')

    def user(text, hour, ident):
        return {'id': ident, 'timestamp': stamp(hour), 'type': 'user', 'content': [{'text': text}]}
    write_jsonl(project / 'chats' / 'session-1.jsonl', [
        {'sessionId': 'x', 'startTime': stamp(9)},
        {'$set': {'messages': [user('<session_context>\nThis is the Gemini CLI.', 9, 'a')]}},
        {'$set': {'messages': [user('<session_context>\nThis is the Gemini CLI.', 9, 'a'),
                               user('explain the age calculation in the report', 9, 'b')]}},
        {'id': 'c', 'timestamp': stamp(10), 'type': 'gemini', 'content': 'model reply text here'},
    ])

    sessions = wc.gemini_sessions(DAY, tmp_path)

    assert [(s['tool'], s['project'], [p['text'] for p in s['prompts']]) for s in sessions] == \
        [('Gemini CLI', 'reports', ['explain the age calculation in the report'])]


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


def at(hour, minute=0, day=DAY):
    return datetime(day.year, day.month, day.day, hour, minute)


def test_meetings_skip_declined_cancelled_free_and_all_day():
    raw = [{'start': at(11), 'end': at(11, 45), 'subject': 'Sprint review https://teams.example/x', 'organizer': 'Asha Rao'},
           {'start': at(9, 30), 'end': at(10), 'subject': 'Daily stand-up', 'organizer': 'Ravi'},
           {'start': at(12), 'end': at(13), 'subject': 'Declined sync', 'response': 4},
           {'start': at(14), 'end': at(15), 'subject': 'Cancelled demo', 'meetingStatus': 5},
           {'start': at(15), 'end': at(16), 'subject': 'Focus time', 'busy': 0},
           {'start': at(0), 'end': at(0, 0, DAY + timedelta(days=1)), 'subject': 'Holiday', 'allDay': True},
           {'start': at(10, 0, DAY - timedelta(days=1)), 'end': at(11), 'subject': 'Yesterday'},
           {'subject': 'No times'}]
    assert wc.meetings(DAY, read=lambda: raw) == [
        {'start': '09:30', 'end': '10:00', 'minutes': 30, 'subject': 'Daily stand-up', 'organizer': 'Ravi'},
        {'start': '11:00', 'end': '11:45', 'minutes': 45, 'subject': 'Sprint review [link]', 'organizer': 'Asha Rao'}]


def test_outlook_mail_goes_through_the_same_email_filters():
    from email.utils import format_datetime
    rows = [{'date': format_datetime(at(10, 5).astimezone()), 'folder': 'Inbox', 'from': 'Asha Rao',
             'subject': 'Patient discharge flow'},
            {'date': format_datetime(at(10, 30).astimezone()), 'folder': 'Inbox', 'from': 'noreply@service.example',
             'subject': 'Your weekly digest'},
            {'date': format_datetime(at(16).astimezone()), 'folder': 'Sent Items', 'from': 'me',
             'subject': 'Re: Patient discharge flow'}]
    mails = wc.emails(DAY, search=lambda arguments: wc.outlook_mail(DAY, read=lambda: rows))
    assert [(m['time'], m['direction'], m['subject']) for m in mails] == [
        ('10:05', 'received', 'Patient discharge flow'), ('16:00', 'sent', 'Re: Patient discharge flow')]


def test_calendar_and_edge_can_be_switched_off(monkeypatch):
    monkeypatch.setenv('AGENT_CONTEXT_SOURCES', 'email')
    assert wc.meetings(DAY, read=lambda: [{'start': at(9), 'end': at(10), 'subject': 'x'}]) == []


def _history(folder: Path, url: str, title: str, hour: int):
    (folder / 'Default').mkdir(parents=True)
    db = sqlite3.connect(folder / 'Default' / 'History')
    db.execute('create table urls (id integer, url text, title text)')
    db.execute('create table visits (url integer, visit_time integer)')
    db.execute('insert into urls values (1, ?, ?)', (url, title))
    db.execute('insert into visits values (1, ?)', (wc._chrome_stamp(at(hour).astimezone()),))
    db.commit()
    db.close()


def test_edge_history_joins_chrome_and_each_has_its_own_switch(tmp_path, monkeypatch):
    _history(tmp_path / 'chrome', 'https://github.com/x', 'Pull request', 10)
    _history(tmp_path / 'edge', 'https://sharepoint.example.com/hr', 'Leave policy draft', 11)
    monkeypatch.setattr(wc, 'BROWSERS', {'browser': tmp_path / 'chrome', 'edge': tmp_path / 'edge'})
    assert [p['title'] for p in wc.browser_history(DAY)] == ['Pull request', 'Leave policy draft']
    monkeypatch.setenv('AGENT_CONTEXT_SOURCES', 'edge')
    assert [p['title'] for p in wc.browser_history(DAY)] == ['Leave policy draft']


def test_outlook_sources_need_outlook(monkeypatch, tmp_path):
    monkeypatch.setattr(wc, 'outlook_installed', lambda: False)
    monkeypatch.setattr(wc, 'email_python', lambda: tmp_path / 'missing.exe')
    assert not wc.available('email') and not wc.available('calendar')
    assert wc.emails(DAY) == [] and wc.meetings(DAY) == []
    monkeypatch.setattr(wc, 'outlook_installed', lambda: True)
    assert wc.available('email') and wc.available('calendar')


def test_teams_meetings_are_marked():
    raw = [{'start': at(11), 'end': at(11, 30), 'subject': 'Weekly HR sync', 'organizer': 'Asha Rao',
            'location': 'Microsoft Teams Meeting'},
           {'start': at(12), 'end': at(12, 30), 'subject': 'Interview', 'organizer': 'Ravi', 'location': 'Room 2'}]
    found = wc.meetings(DAY, read=lambda: raw)
    assert found[0]['online'] == 'Microsoft Teams' and 'online' not in found[1]
