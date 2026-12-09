from unittest.mock import AsyncMock
from fastapi.testclient import TestClient
from backend.main import app
from tests.test_rules import plan

HEADERS = {'X-ACE-Client':'1'}


def test_no_save_or_ticket_update_capability():
    paths = app.openapi()['paths']
    assert '/save' not in paths and '/ticket/update' not in paths


def test_local_only_requests(monkeypatch):
    monkeypatch.setattr('backend.main.timesheet_autosave', lambda: False)
    with TestClient(app) as client:
        assert client.post('/validate', json=[]).status_code == 403
        assert client.post('/validate', json=[], headers={**HEADERS,'Origin':'https://attacker.test'}).status_code == 403
        assert client.post('/validate', json=[], headers={**HEADERS,'Origin':'http://127.0.0.1:8766'}).status_code == 422
        assert client.post('/validate', json=[], headers={**HEADERS,'Origin':'http://localhost:5175'}).status_code == 422
        assert client.get('/health', headers={'Host':'attacker.test'}).status_code == 400
        assert client.get('/health').json()['saveEnabled'] is False


def test_health_reports_the_shift_window(monkeypatch):
    with TestClient(app) as client:
        monkeypatch.setenv('ACE_SHIFT', '10')
        assert client.get('/health').json()['shift'] == {'start': '09:45', 'earliest': '09:45', 'latest': '10:00', 'lunch': None}
        monkeypatch.setenv('ACE_SHIFT', '9')
        monkeypatch.setenv('ACE_LUNCH', '13:15')
        assert client.get('/health').json()['shift']['lunch'] == '13:15'
        monkeypatch.delenv('ACE_LUNCH')
        assert client.get('/health').json()['shift'] == {'start': '08:45', 'earliest': '08:45', 'latest': '09:00', 'lunch': None}


class FakeLock:
    def __init__(self, held=False):
        self.held = held

    def locked(self):
        return self.held

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return False


class FakePage:
    def __init__(self, closed=False):
        self.closed = closed

    def is_closed(self):
        return self.closed


class FakeBrowser:
    def __init__(self, connected=True):
        self.connected = connected

    def is_connected(self):
        return self.connected


class FakeContext:
    def __init__(self, pages):
        self.pages = pages


class FakeSession:
    """The parts of app_session.Session that /health looks at."""
    def __init__(self, pages=(), connected=True, reader_pages=()):
        self.lock = FakeLock()
        self.browser, self.context = (FakeBrowser(connected), FakeContext(list(pages))) if pages else (None, None)
        self.reader, self.reader_context = FakeBrowser(), FakeContext(list(reader_pages))

    async def close(self):
        pass


def quiet_app(monkeypatch):
    """Nothing going on: no locks, runs, drafts, ACE tabs or recent requests."""
    from backend import main
    from backend.services import agent_drafts
    monkeypatch.setattr(agent_drafts, 'current', None)
    monkeypatch.setattr(main, 'planning_lock', FakeLock())
    monkeypatch.setattr(main, 'session', FakeSession())
    monkeypatch.setattr(main, 'agent_session', FakeSession())
    monkeypatch.setattr(main.assign_service, 'lock', FakeLock())
    monkeypatch.setattr(main.assign_service, 'running', None)
    monkeypatch.setattr(main, 'last_activity', None)
    return main


def test_health_reports_busy(monkeypatch):
    main = quiet_app(monkeypatch)
    with TestClient(app) as client:
        assert client.get('/health').json()['busy'] is False
        monkeypatch.setattr(main, 'planning_lock', FakeLock(True))
        assert client.get('/health').json()['busy'] is True
        monkeypatch.setattr(main, 'planning_lock', FakeLock())
        from backend.services import agent_drafts
        monkeypatch.setattr(agent_drafts, 'current', object())
        assert client.get('/health').json()['busy'] is True
        monkeypatch.setattr(agent_drafts, 'current', None)
        monkeypatch.setattr(main.assign_service, 'running', {'reason': 'manual'})
        assert client.get('/health').json()['busy'] is True
        monkeypatch.setattr(main.assign_service, 'running', None)
        monkeypatch.setattr(main.assign_service, 'lock', FakeLock(True))
        assert client.get('/health').json()['busy'] is True
        monkeypatch.setattr(main.assign_service, 'lock', FakeLock())
        main.agent_session.lock.held = True
        assert client.get('/health').json()['busy'] is True
        main.agent_session.lock.held = False
        health = client.get('/health').json()
        assert health['busy'] is False and health['status'] == 'ok' and 'saveEnabled' in health


def test_an_in_use_auto_fill_answer_leaves_the_app_idle(monkeypatch):
    """The launcher's /fill/auto ticks are background polls: they never hold off a self-update."""
    from datetime import date
    main = quiet_app(monkeypatch)
    monkeypatch.setattr(main, 'today_ist', lambda: date(2026, 12, 2))
    monkeypatch.setattr(main, 'timesheet_autosave', lambda: True)
    monkeypatch.setattr(main.app_settings, 'auto_fill_on', lambda: True)
    monkeypatch.setattr(main, 'last_page_day', None)
    with TestClient(app) as client:
        client.get('/health?page=1&day=2026-12-01')
        answer = client.post('/fill/auto', json={'day': '2026-12-01'}, headers=HEADERS).json()
        assert answer['status'] == 'in_use'
        assert client.get('/health').json()['busy'] is False


def test_health_is_busy_while_an_ace_tab_is_open(monkeypatch):
    main = quiet_app(monkeypatch)
    with TestClient(app) as client:
        monkeypatch.setattr(main, 'session', FakeSession(pages=[FakePage()]))
        assert client.get('/health').json()['busy'] is True  # a filled day waiting for the user to save it
        monkeypatch.setattr(main, 'session', FakeSession(pages=[FakePage(closed=True)]))
        assert client.get('/health').json()['busy'] is False
        monkeypatch.setattr(main, 'session', FakeSession(pages=[FakePage()], connected=False))
        assert client.get('/health').json()['busy'] is False  # the user closed the ACE window
        monkeypatch.setattr(main, 'session', FakeSession(reader_pages=[FakePage()]))
        assert client.get('/health').json()['busy'] is False  # the hidden reader is not the user's
        monkeypatch.setattr(main, 'agent_session', FakeSession(pages=[FakePage()]))
        assert client.get('/health').json()['busy'] is True

        class Broken:
            lock = FakeLock()

            async def close(self):
                pass

            @property
            def context(self):
                raise RuntimeError('browser gone')
        monkeypatch.setattr(main, 'agent_session', Broken())
        assert client.get('/health').json()['busy'] is True  # unknown: do not restart


def test_health_is_busy_for_15_minutes_after_a_request(monkeypatch):
    main = quiet_app(monkeypatch)
    now = [1000.0]
    monkeypatch.setattr(main, 'clock', lambda: now[0])
    assert main.QUIET_SECONDS == 900
    with TestClient(app) as client:
        client.get('/health')
        client.get('/assign/auto', headers=HEADERS)  # background polls of an open page do not count
        assert client.get('/health').json()['busy'] is False
        client.post('/validate', json=[], headers=HEADERS)
        now[0] += 899
        assert client.get('/health').json()['busy'] is True
        now[0] += 2
        assert client.get('/health').json()['busy'] is False


def test_dynamic_port_selection():
    import socket
    from backend.run import find_available_port, is_port_available
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(('127.0.0.1', 0))
        busy_port = s.getsockname()[1]
        assert not is_port_available('127.0.0.1', busy_port)
        next_port = find_available_port('127.0.0.1', busy_port)
        assert next_port != busy_port
        assert next_port > busy_port


def test_all_plans_validated_before_browser(monkeypatch):
    from backend.main import portal
    fill = AsyncMock()
    monkeypatch.setattr(portal, 'fill', fill)
    invalid = plan().model_dump(mode='json')
    invalid['tasks'][0]['end'] = '20:00'
    with TestClient(app) as client:
        assert client.post('/fill', json=[plan().model_dump(mode='json'),invalid], headers=HEADERS).status_code == 422
        assert client.post('/fill', json=[], headers=HEADERS).status_code == 422
        assert client.post('/fill', json=[plan().model_dump(mode='json')]*2, headers=HEADERS).status_code == 422
    fill.assert_not_awaited()


def test_fill_saves_only_when_asked_and_switched_on(monkeypatch):
    from backend.main import portal
    fill = AsyncMock(return_value={'days': [], 'notStarted': [], 'saved': False})
    monkeypatch.setattr(portal, 'fill', fill)
    body = [plan().model_dump(mode='json')]
    cases = [(True, '/fill', False), (True, '/fill?save=0', False), (False, '/fill?save=1', False),
             (True, '/fill?save=1', True)]
    with TestClient(app) as client:
        for enabled, path, saves in cases:
            monkeypatch.setattr('backend.main.timesheet_autosave', lambda enabled=enabled: enabled)
            fill.reset_mock()
            assert client.post(path, json=body, headers=HEADERS).status_code == 200, path
            assert fill.await_args.kwargs['save'] is saves, (enabled, path)


def test_audio_validation():
    with TestClient(app) as client:
        response = client.post('/transcribe', files={'audio':('recording.txt',b'test','text/plain')}, headers=HEADERS)
        assert response.status_code == 415


def test_status_endpoints(monkeypatch, tmp_path):
    import backend.app_status as status
    monkeypatch.setattr(status, 'CACHE', tmp_path / 'cache.json')
    monkeypatch.setattr(status, 'LEAVE', tmp_path / 'leave.json')
    monkeypatch.setattr(status, 'read_audit', lambda: {})
    with TestClient(app) as client:
        assert client.get('/status?month=2026-09').status_code == 403
        assert client.get('/status?month=2026-9', headers=HEADERS).status_code == 422
        assert client.get('/status?month=2999-01', headers=HEADERS).status_code == 422
        body = client.get('/status?month=2026-09', headers=HEADERS).json()
        assert len(body['days']) == 30 and body['counts']['unchecked'] == body['workingDays']
        marked = client.post('/status/leave', json={'day': '2026-09-01', 'leave': True}, headers=HEADERS).json()
        assert marked['days'][0]['status'] == 'leave' and marked['counts']['leave'] == 1
        assert client.post('/status/leave', json={'day': '2026-09-06', 'leave': True}, headers=HEADERS).status_code == 422
        # A leave file that cannot be read: a clear message, and the saved leave days stay as they were.
        monkeypatch.setattr(status, 'RETRY_SECONDS', 0)
        monkeypatch.setattr(status, '_load', lambda path: (_ for _ in ()).throw(PermissionError('in use')))
        failed = client.post('/status/leave', json={'day': '2026-09-02', 'leave': True}, headers=HEADERS)
        assert failed.status_code == 503 and 'nothing was changed' in failed.json()['detail']
        monkeypatch.undo()
        assert (tmp_path / 'leave.json').read_text(encoding='utf-8').count('2026-09') == 1


def test_fill_refuses_a_client_or_module_ace_does_not_have(monkeypatch):
    from backend import app_settings
    from backend.main import portal
    fill = AsyncMock(return_value={'days': [], 'notStarted': [], 'saved': False})
    monkeypatch.setattr(portal, 'fill', fill)
    monkeypatch.setattr(app_settings, 'ace_lists', lambda: {'client': ['Augastam (New Product) ', 'Cloud LIS '],
                                                            'module': ['Augastam ai']})
    good = plan().model_dump(mode='json')
    with TestClient(app) as client:
        for field, value, kind in (('client', 'Nobody Ltd', 'client'), ('module', 'Payroll', 'module')):
            bad = plan().model_dump(mode='json')
            bad['tasks'][0][field] = value
            response = client.post('/fill', json=[bad], headers=HEADERS)
            assert response.status_code == 422
            assert response.json()['detail'] == (f"{bad['date'][8:]} Sep, row 1: '{value}' is not an ACE {kind}. "
                                                  f"Pick one from the list in that row.")
        fill.assert_not_awaited()
        padded = plan().model_dump(mode='json')
        padded['tasks'][0]['client'] = 'Cloud  LIS'
        assert client.post('/fill', json=[good, {**padded, 'date': '2026-09-24'}], headers=HEADERS).status_code == 200
        monkeypatch.setattr(app_settings, 'ace_lists', lambda: {})
        bad['tasks'][0]['module'] = 'Payroll'
        assert client.post('/fill', json=[bad], headers=HEADERS).status_code == 200


def test_health_names_the_ace_job_and_stop_asks_it_to_stop(monkeypatch):
    main = quiet_app(monkeypatch)
    with TestClient(app) as client:
        assert client.get('/health').json()['ace'] is None
        assert client.post('/ace/stop', headers={'X-ACE-Client': '1'}).json() == {'stopping': None}
        main.session.activity = {'label': 'Reading your assigned tickets from ACE', 'since': '17:40',
                                'stoppable': True}
        main.session.lock.held = True
        assert client.get('/health').json()['ace']['label'] == 'Reading your assigned tickets from ACE'
        answer = client.post('/ace/stop', headers={'X-ACE-Client': '1'}).json()
        assert answer == {'stopping': 'Reading your assigned tickets from ACE'} and main.session.stop_requested


def test_plan_from_notes_makes_a_full_day_without_an_ai_helper(monkeypatch):
    main = quiet_app(monkeypatch)
    monkeypatch.setattr(main.portal, 'ticket_cache', [], raising=False)
    monkeypatch.setattr(main.portal, 'load_cached_tickets', lambda: None)
    with TestClient(app) as client:
        body = client.post('/plan/notes', headers={'X-ACE-Client': '1'}, json={'days': [
            {'date': '2026-11-27', 'notes': 'Interviewed two candidates\nPrepared payslips'},
            {'date': '2026-11-29', 'notes': 'Sunday work'}]}).json()
        assert len(body['plans']) == 1 and 'Sunday' in body['skipped'][0]
        plan = body['plans'][0]
        assert [t['description'] for t in plan['tasks']] == ['Interviewed two candidates.', 'Prepared payslips.']
        assert plan['tasks'][0]['start'] in ('09:45', '09:50', '09:55', '10:00') and plan['totalHours'] >= '09:00'
        empty = client.post('/plan/notes', headers={'X-ACE-Client': '1'}, json={'days': [{'date': '2026-11-27', 'notes': ' \n '}]})
        assert empty.status_code == 422
