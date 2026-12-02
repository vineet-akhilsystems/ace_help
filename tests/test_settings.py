import pytest
from dotenv import dotenv_values
from fastapi.testclient import TestClient

from backend import app_settings, main
from backend.config import env_value, save_setting

HEADERS = {'X-ACE-Client': '1'}


@pytest.mark.parametrize('value', ['plain', 'pa ss#word', "it's $HOME", 'a"b\\c\'d', r'C:\Users\me;D:\work',
                                   'https://x.test/a?b=1&c=%20', '${PATH}', ''])
def test_saved_values_read_back_unchanged(tmp_path, value):
    env = tmp_path / '.env'
    env.write_text('OTHER=1\n', encoding='utf-8')
    save_setting('SECRET', value, env)
    assert dotenv_values(env, interpolate=False) == {'OTHER': '1', 'SECRET': value}


def test_a_value_cannot_add_lines_to_env():
    with pytest.raises(ValueError):
        env_value('x\nACE_BASE_URL=http://evil')


@pytest.fixture(autouse=True)
def synced(monkeypatch):
    """Never touch the real start-at-sign-in entry; record what save_settings asks for."""
    calls = []
    monkeypatch.setattr(app_settings.autostart, 'sync', lambda on, **kw: calls.append(on), raising=False)
    return calls


@pytest.fixture
def env(monkeypatch, tmp_path):
    values = {'ACE_USERNAME': 'old', 'ACE_PASSWORD': 'pw'}
    monkeypatch.setattr(app_settings, 'setting', lambda name, default='', legacy='': values.get(name) or default)
    monkeypatch.setattr(app_settings, 'RUNTIME', tmp_path)
    monkeypatch.setattr(app_settings.work_context, 'enabled', lambda s: s == 'email')
    monkeypatch.setattr(app_settings.work_context, 'available', lambda s: s != 'codex')
    monkeypatch.setattr(app_settings.agent_runner, 'available_agents', lambda: [])
    monkeypatch.setattr(app_settings, 'ace_lists', lambda: {'client': ['Augastam (New Product) ', 'Akhil HR'],
                                                            'module': ['Augastam ai', 'Recruitment']})
    return values


def update(tmp_path, **changes):
    data = {'username': 'old', 'name': 'Asha Rao', 'sources': ['email', 'recent'], 'folders': [str(tmp_path)]}
    return app_settings.SettingsUpdate(**(data | changes))


def test_read_never_returns_secrets_and_needs_a_name(env):
    body = app_settings.read_settings()
    assert body['passwordSaved'] is True and 'pw' not in str(body)
    assert body['configured'] is False  # ACE_ASSIGNEE is not set: a new user types their own name
    email = next(s for s in body['sources'] if s['id'] == 'email')
    codex = next(s for s in body['sources'] if s['id'] == 'codex')
    assert email['on'] and email['available'] and not codex['available']


def test_save_writes_only_the_users_choices(env, tmp_path):
    saved = {}
    result = app_settings.save_settings(update(tmp_path), save=lambda k, v: saved.update({k: v}))
    assert saved == {'ACE_USERNAME': 'old', 'ACE_ASSIGNEE': 'Asha Rao', 'AGENT_CONTEXT_SOURCES': 'email,recent',
                     'AGENT_SCAN_ROOT': str(tmp_path), 'ACE_TIMESHEET_AUTOSAVE': '0'}
    assert result == {'restart': False}


def test_no_sources_means_none_not_all(env, tmp_path):
    saved = {}
    app_settings.save_settings(update(tmp_path, sources=[]), save=lambda k, v: saved.update({k: v}))
    assert saved['AGENT_CONTEXT_SOURCES'] == 'none'


def test_new_login_forgets_the_old_accounts_session(env, tmp_path):
    (tmp_path / 'storage_state.json').write_text('{}')
    result = app_settings.save_settings(update(tmp_path, username='new', password='x'), save=lambda k, v: None)
    assert result == {'restart': True} and not (tmp_path / 'storage_state.json').exists()


@pytest.mark.parametrize('changes, message', [({'sources': ['email', 'diary']}, 'Unknown source'),
                                              ({'folders': ['Z:\\no\\such\\folder']}, 'Folder not found'),
                                              ({'folders': ['relative']}, 'Folder not found'),
                                              ({'agent': 'chatgpt'}, 'Unknown AI helper')])
def test_bad_settings_save_nothing(env, tmp_path, changes, message):
    saved = {}
    with pytest.raises(ValueError, match=message):
        app_settings.save_settings(update(tmp_path, **changes), save=lambda k, v: saved.update({k: v}))
    assert saved == {}


def test_first_save_needs_a_password(env, tmp_path):
    env.pop('ACE_PASSWORD')
    with pytest.raises(ValueError, match='password'):
        app_settings.save_settings(update(tmp_path), save=lambda k, v: None)


def test_settings_api_is_local_only_and_saves(env, tmp_path, monkeypatch):
    saved = {}
    monkeypatch.setattr(app_settings, 'save_setting', lambda k, v: saved.update({k: v}))
    monkeypatch.setattr(app_settings.save_settings, '__defaults__', (lambda k, v: saved.update({k: v}),))
    client = TestClient(main.app)
    assert client.get('/settings').status_code == 403
    assert client.get('/settings', headers=HEADERS).json()['username'] == 'old'
    body = {'username': 'old', 'name': 'Asha Rao', 'sources': ['email'], 'folders': [str(tmp_path)]}
    response = client.post('/settings', headers=HEADERS, json=body)
    assert response.status_code == 200 and saved['ACE_ASSIGNEE'] == 'Asha Rao'
    assert client.post('/settings', headers=HEADERS, json=body | {'folders': []}).status_code == 422


def test_autosave_switch_is_saved_and_read_back(env, tmp_path):
    saved = {}
    app_settings.save_settings(update(tmp_path, autoSave=True), save=lambda k, v: saved.update({k: v}))
    assert saved['ACE_TIMESHEET_AUTOSAVE'] == '1'
    saved.clear()
    app_settings.save_settings(update(tmp_path), save=lambda k, v: saved.update({k: v}))
    assert saved['ACE_TIMESHEET_AUTOSAVE'] == '0'


def test_shift_is_saved_only_when_sent(env, tmp_path):
    saved = {}
    app_settings.save_settings(update(tmp_path, shift='9'), save=lambda k, v: saved.update({k: v}))
    assert saved['ACE_SHIFT'] == '9'
    saved.clear()
    app_settings.save_settings(update(tmp_path, shift='10'), save=lambda k, v: saved.update({k: v}))
    assert saved['ACE_SHIFT'] == '10'
    saved.clear()
    app_settings.save_settings(update(tmp_path), save=lambda k, v: saved.update({k: v}))
    assert 'ACE_SHIFT' not in saved
    with pytest.raises(ValueError):
        update(tmp_path, shift='11')


def test_read_settings_reports_shift(env):
    assert app_settings.read_settings()['shift'] == '10'
    env['ACE_SHIFT'] = '9'
    assert app_settings.read_settings()['shift'] == '9'


def test_read_settings_reports_autosave(env, monkeypatch):
    monkeypatch.setattr(app_settings, 'timesheet_autosave', lambda: True)
    assert app_settings.read_settings()['autoSave'] is True
    monkeypatch.setattr(app_settings, 'timesheet_autosave', lambda: False)
    assert app_settings.read_settings()['autoSave'] is False


def test_ace_fields_are_saved_only_when_sent(env, tmp_path):
    saved = {}
    app_settings.save_settings(update(tmp_path), save=lambda k, v: saved.update({k: v}))
    assert not {'ACE_TS_CLIENT', 'ACE_TS_MODULE', 'ACE_TS_TASKNAME'} & set(saved)
    app_settings.save_settings(update(tmp_path, tsClient='akhil  hr', tsModule='Recruitment',
                                      tsTaskName='Conduct Interview'), save=lambda k, v: saved.update({k: v}))
    # Saved with ACE's own spelling of the option.
    assert (saved['ACE_TS_CLIENT'], saved['ACE_TS_MODULE'], saved['ACE_TS_TASKNAME']) == (
        'Akhil HR', 'Recruitment', 'Conduct Interview')


@pytest.mark.parametrize('changes, message', [({'tsTaskName': 'Cooking'}, 'Unknown task name'),
                                              ({'tsClient': 'Nobody Ltd'}, 'not an ACE client'),
                                              ({'tsModule': 'Payroll'}, 'not an ACE module')])
def test_unknown_ace_fields_save_nothing(env, tmp_path, changes, message):
    saved = {}
    with pytest.raises(ValueError, match=message):
        app_settings.save_settings(update(tmp_path, **changes), save=lambda k, v: saved.update({k: v}))
    assert saved == {}


def test_any_client_is_kept_when_ace_lists_are_not_loaded(env, tmp_path, monkeypatch):
    monkeypatch.setattr(app_settings, 'ace_lists', lambda: {})
    saved = {}
    app_settings.save_settings(update(tmp_path, tsClient='Nobody Ltd', tsModule='Payroll'),
                               save=lambda k, v: saved.update({k: v}))
    assert (saved['ACE_TS_CLIENT'], saved['ACE_TS_MODULE']) == ('Nobody Ltd', 'Payroll')


def test_empty_ace_field_is_refused(tmp_path):
    with pytest.raises(ValueError):
        update(tmp_path, tsClient=' ')


def test_read_settings_reports_ace_fields_and_choices(env, monkeypatch):
    body = app_settings.read_settings()
    assert (body['tsClient'], body['tsModule'], body['tsTaskName']) == (
        'Augastam (New Product)', 'Augastam ai', 'New Requirement')
    assert len(body['taskNames']) == 23 and 'Conduct Interview' in body['taskNames']
    assert body['clients'] == ['Augastam (New Product) ', 'Akhil HR'] and body['modules'][-1] == 'Recruitment'
    monkeypatch.setenv('ACE_TS_CLIENT', 'Akhil HR')
    monkeypatch.setenv('ACE_TS_TASKNAME', 'Meeting')
    body = app_settings.read_settings()
    assert (body['tsClient'], body['tsTaskName']) == ('Akhil HR', 'Meeting')


def test_hidden_tabs_and_reminder_are_saved_only_when_sent(env, tmp_path):
    saved = {}
    app_settings.save_settings(update(tmp_path), save=lambda k, v: saved.update({k: v}))
    assert 'ACE_HIDDEN_TABS' not in saved and 'ACE_REMINDER' not in saved
    app_settings.save_settings(update(tmp_path, hiddenTabs=['ideas', 'assign', 'ideas'], reminder=False),
                               save=lambda k, v: saved.update({k: v}))
    assert saved['ACE_HIDDEN_TABS'] == 'ideas,assign' and saved['ACE_REMINDER'] == '0'
    with pytest.raises(ValueError):
        update(tmp_path, hiddenTabs=['dashboard'])  # the Dashboard, Timesheet and Settings always stay


def test_switching_the_daily_draft_off_removes_the_sign_in_entry(env, tmp_path, synced):
    save = lambda k, v: None
    app_settings.save_settings(update(tmp_path), save=save)
    app_settings.save_settings(update(tmp_path, reminder=True), save=save)
    assert synced == []  # switching on is left to the watcher, which checks the login too
    app_settings.save_settings(update(tmp_path, reminder=False), save=save)
    assert synced == [False]


def test_a_sign_in_entry_that_cannot_be_removed_does_not_stop_the_save(env, tmp_path, monkeypatch, capsys):
    def refuse(on, **kw):
        raise PermissionError('denied')
    monkeypatch.setattr(app_settings.autostart, 'sync', refuse)
    saved = {}
    app_settings.save_settings(update(tmp_path, reminder=False), save=lambda k, v: saved.update({k: v}))
    assert saved['ACE_REMINDER'] == '0'
    assert 'start at sign-in' in capsys.readouterr().out


def test_read_settings_reports_hidden_tabs_and_reminder(env):
    assert app_settings.read_settings()['hiddenTabs'] == [] and app_settings.read_settings()['reminder'] is True
    env.update({'ACE_HIDDEN_TABS': 'assign,bogus', 'ACE_REMINDER': '0'})
    body = app_settings.read_settings()
    assert body['hiddenTabs'] == ['assign'] and body['reminder'] is False


def test_test_login_reports_plainly(monkeypatch):
    from backend.app_session import PortalError

    class FakeCheck:
        outcome = None

        def __init__(self, state):
            self.state_file = main.RUNTIME / state

        async def background(self, path):
            if FakeCheck.outcome:
                raise FakeCheck.outcome

        async def close(self):
            pass
    monkeypatch.setattr(main, 'Session', FakeCheck)
    with TestClient(main.app) as client:
        assert client.post('/settings/test-login', headers=HEADERS).json()['ok'] is True
        FakeCheck.outcome = PortalError('ACE login did not complete. Check credentials or finish login in the browser.')
        wrong = client.post('/settings/test-login', headers=HEADERS)
        assert wrong.status_code == 409 and 'did not accept this user name and password' in wrong.json()['detail']
        FakeCheck.outcome = TimeoutError('net::ERR_NAME_NOT_RESOLVED')
        assert 'Could not reach ACE' in client.post('/settings/test-login', headers=HEADERS).json()['detail']


def test_health_says_which_version_runs():
    with TestClient(main.app) as client:
        version = client.get('/health').json()['version']
    assert version is None or (version['commit'] and version['number'].startswith('1.')
                               and not version['note'].lower().startswith('feat'))


def test_version_number_goes_up_with_every_commit():
    info = main.version_info(chr(9).join(['a4f0436', '2026-11-28', 'feat(install): guided setup']), '58')
    assert info == {'number': '1.58', 'date': '2026-11-28', 'commit': 'a4f0436', 'note': 'Guided setup'}


def test_a_new_pc_starts_with_the_everyday_folders(env, tmp_path, monkeypatch):
    for name in ('Documents', 'Desktop', 'Downloads'):
        (tmp_path / name).mkdir()
    monkeypatch.setattr(app_settings, 'known_folder', lambda name: tmp_path / name)
    assert app_settings.suggested_folders() == [str(tmp_path / n) for n in ('Documents', 'Desktop', 'Downloads')]
    env['AGENT_SCAN_ROOT'] = str(tmp_path / 'Desktop')  # once saved, the person's own choice stays
    monkeypatch.setattr(app_settings, 'scan_roots', lambda: [tmp_path / 'Desktop'])
    assert app_settings.suggested_folders() == [str(tmp_path / 'Desktop')]


def test_start_pc_and_lunch_are_saved_only_when_sent(env, tmp_path):
    saved = {}
    save = lambda k, v: saved.update({k: v})
    app_settings.save_settings(update(tmp_path, start='08:20', startFromPc=True, lunch='13:15'), save=save)
    assert (saved['ACE_START'], saved['ACE_START_FROM_PC'], saved['ACE_LUNCH']) == ('08:20', '1', '13:15')
    saved.clear()
    app_settings.save_settings(update(tmp_path, startFromPc=False, lunch='off'), save=save)
    assert (saved['ACE_START_FROM_PC'], saved['ACE_LUNCH']) == ('0', 'off') and 'ACE_START' not in saved
    saved.clear()
    app_settings.save_settings(update(tmp_path), save=save)
    assert not {'ACE_START', 'ACE_START_FROM_PC', 'ACE_LUNCH'} & set(saved)


@pytest.mark.parametrize('changes', [{'start': '06:59'}, {'start': '12:01'}, {'start': '9:00'}, {'start': 'soon'},
                                     {'lunch': '12:10'}, {'lunch': '11:45'}, {'lunch': '14:15'}, {'lunch': 'none'}])
def test_start_and_lunch_outside_their_range_are_refused(tmp_path, changes):
    with pytest.raises(ValueError):
        update(tmp_path, **changes)


@pytest.mark.parametrize('changes', [{'start': '07:00'}, {'start': '12:00'}, {'start': '09:07'},
                                     {'lunch': '12:00'}, {'lunch': '14:00'}, {'lunch': 'off'}])
def test_start_and_lunch_edges_are_accepted(tmp_path, changes):
    update(tmp_path, **changes)


def test_bad_start_is_422_through_the_api(env, tmp_path):
    body = {'username': 'old', 'name': 'Asha Rao', 'sources': ['email'], 'folders': [str(tmp_path)]}
    client = TestClient(main.app)
    assert client.post('/settings', headers=HEADERS, json=body | {'start': '06:00'}).status_code == 422
    assert client.post('/settings', headers=HEADERS, json=body | {'lunch': '12:10'}).status_code == 422


def test_read_settings_reports_start_pc_and_lunch(env, monkeypatch):
    got = app_settings.read_settings()
    assert (got['start'], got['startFromPc'], got['lunch']) == ('09:45', False, 'off')
    monkeypatch.setenv('ACE_START', '08:30')
    monkeypatch.setenv('ACE_START_FROM_PC', '1')
    monkeypatch.setenv('ACE_LUNCH', '13:00')
    got = app_settings.read_settings()
    assert (got['start'], got['startFromPc'], got['lunch']) == ('08:30', True, '13:00')


def test_old_page_keeps_start_and_lunch(env, tmp_path):
    saved = {}
    app_settings.save_settings(update(tmp_path, shift='9'), save=lambda k, v: saved.update({k: v}))
    assert saved['ACE_SHIFT'] == '9'
    assert not {'ACE_START', 'ACE_START_FROM_PC', 'ACE_LUNCH'} & set(saved)
    assert app_settings.read_settings()['shift'] in ('9', '10')


def test_auto_fill_is_saved_only_when_sent_and_read_back(env, tmp_path):
    saved = {}
    app_settings.save_settings(update(tmp_path), save=lambda k, v: saved.update({k: v}))
    assert 'ACE_AUTO_FILL' not in saved
    app_settings.save_settings(update(tmp_path, autoFill=True), save=lambda k, v: saved.update({k: v}))
    assert saved['ACE_AUTO_FILL'] == '1'
    app_settings.save_settings(update(tmp_path, autoFill=False), save=lambda k, v: saved.update({k: v}))
    assert saved['ACE_AUTO_FILL'] == '0'
    assert app_settings.read_settings()['autoFill'] is False  # default off
    env['ACE_AUTO_FILL'] = '1'
    assert app_settings.read_settings()['autoFill'] is True
