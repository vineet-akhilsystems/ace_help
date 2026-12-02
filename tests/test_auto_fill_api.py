"""POST /fill/auto: fills and saves one past, still-empty day from its stored draft. ACE and the PC are stubbed."""
import json
from datetime import date

import pytest
from fastapi.testclient import TestClient

from backend import main
from backend.app_models import DayPlan, Task
from backend.main import app
from backend.services.agent_drafts import DraftStore

HEADERS = {'X-ACE-Client': '1'}
TODAY = date(2026, 12, 2)  # a Wednesday
DAY = date(2026, 12, 1)  # a Tuesday


def good_plan(day=DAY):
    return DayPlan(date=day, workplace='Office', totalHours='09:15',
                   tasks=[Task(description='Updated documentation.', start='09:45', end='19:00')])


@pytest.fixture
def env(monkeypatch, tmp_path):
    store = DraftStore(tmp_path)
    monkeypatch.setattr(main.agent_drafts, 'store', store)
    monkeypatch.setattr(main, 'today_ist', lambda: TODAY)
    monkeypatch.setattr(main, 'timesheet_autosave', lambda: True)
    monkeypatch.setattr(main.app_settings, 'auto_fill_on', lambda: True)
    monkeypatch.setattr(main, 'last_page_day', None, raising=False)
    monkeypatch.setattr(main, 'AUDIT_FILE', tmp_path / 'audit.jsonl', raising=False)
    monkeypatch.setattr(main.app_settings, 'unknown_ace_field', lambda plans: None)
    fills = []

    scans = []

    async def scan_day(day):
        scans.append(day)
        return {'date': day.isoformat(), 'status': env.status}

    async def fill(plans, save=False, **kw):
        fills.append((plans, save))
        return env.result

    monkeypatch.setattr(main.scanner, 'scan_day', scan_day)
    monkeypatch.setattr(main.portal, 'fill', fill)
    env.status, env.result, env.fills, env.store = 'missing', {'days': [{'status': 'saved'}], 'saved': True}, fills, store
    env.scans = scans
    return env


def post(day=DAY):
    with TestClient(app) as client:
        return client.post('/fill/auto', json={'day': day.isoformat()}, headers=HEADERS)


def test_saved_day(env):
    env.store.save(good_plan())
    body = post().json()
    assert body['status'] == 'saved' and body['message']
    (plans, save), = env.fills
    assert plans[0].date == DAY and save is True


def test_failed_day_is_filled_too(env):
    env.store.save(good_plan())
    env.status = 'failed'
    assert post().json()['status'] == 'saved'


def test_refused_when_auto_fill_or_autosave_is_off(env, monkeypatch):
    env.store.save(good_plan())
    monkeypatch.setattr(main, 'timesheet_autosave', lambda: False)
    assert post().status_code == 422 and env.fills == []
    monkeypatch.setattr(main, 'timesheet_autosave', lambda: True)
    monkeypatch.setattr(main.app_settings, 'auto_fill_on', lambda: False)
    assert post().status_code == 422 and env.fills == []


def test_unconfirmed_save_is_not_saved(env):
    env.store.save(good_plan())
    env.result = {'days': [{'status': 'unconfirmed', 'message': 'Save was not confirmed.'}], 'saved': False}
    body = post().json()
    assert body['status'] == 'not_saved' and 'not confirmed' in body['message']


def test_invalid_draft_is_not_filled(env):
    short = good_plan().model_dump(mode='json')
    short['tasks'][0]['end'] = '15:00'
    short['totalHours'] = '05:15'
    (env.store.folder / f'{DAY.isoformat()}.json').write_text(
        json.dumps({'createdAt': '2026-12-01T19:00:00+00:00', 'plan': short}), encoding='utf-8')
    assert post().json()['status'] == 'invalid' and env.fills == []


def test_no_draft(env):
    assert post().json()['status'] == 'no_draft' and env.fills == []


@pytest.mark.parametrize('status', ['filled', 'partial', 'leave', 'weekend', 'future'])
def test_a_day_that_is_not_empty_is_left_alone(env, status):
    env.store.save(good_plan())
    env.status = status
    assert post().json()['status'] == 'not_empty' and env.fills == []


def test_today_and_future_are_refused(env):
    env.store.save(good_plan(TODAY))
    assert post(TODAY).status_code == 422
    assert post(date(2026, 12, 3)).status_code == 422
    assert env.fills == []


def test_sunday_is_refused(env):
    assert post(date(2026, 11, 29)).status_code == 422


def test_busy_ace_answers_409(env, monkeypatch):
    env.store.save(good_plan())
    monkeypatch.setattr(main.session, 'lock', type('Held', (), {'locked': lambda self: True})())
    response = post()
    assert response.status_code == 409 and response.json()['detail'].startswith('ACE is busy')
    assert env.fills == []


def test_needs_the_client_header(env):
    with TestClient(app) as client:
        assert client.post('/fill/auto', json={'day': DAY.isoformat()}).status_code == 403


def test_a_skipped_fill_means_the_day_is_not_empty(env):
    env.store.save(good_plan())
    env.result = {'days': [{'status': 'skipped', 'message': 'Rows already saved.'}], 'saved': False}
    assert post().json()['status'] == 'not_empty'


def test_in_use_day_is_not_filled_and_says_so(env):
    env.store.save(good_plan())
    env.result = {'days': [{'status': 'in_use', 'message': 'open in ACE'}], 'saved': False}
    assert post().json()['status'] == 'in_use'


def test_the_page_check_sees_a_day_on_screen(env, monkeypatch):
    env.store.save(good_plan())
    seen = {}

    async def fill(plans, save=False, in_use=None, **kw):
        seen['now'] = in_use(DAY.isoformat()), in_use('2026-11-30')
        return env.result
    monkeypatch.setattr(main.portal, 'fill', fill)
    monkeypatch.setattr(main, 'clock', lambda: 1000.0)
    with TestClient(app) as client:
        client.get(f'/health?page=1&day={DAY.isoformat()}')
        assert client.post('/fill/auto', json={'day': DAY.isoformat()}, headers=HEADERS).json()['status'] == 'in_use'
        assert env.scans == [] and 'now' not in seen  # decided before any ACE read
        client.get('/health?page=1&day=2026-11-30')
        client.post('/fill/auto', json={'day': DAY.isoformat()}, headers=HEADERS)
        assert seen['now'] == (False, True)  # the lock-time check still sees the page
        monkeypatch.setattr(main, 'clock', lambda: 1000.0 + main.PAGE_OPEN_SECONDS + 1)
        client.post('/fill/auto', json={'day': DAY.isoformat()}, headers=HEADERS)
        assert seen['now'] == (False, False)  # the page has not reported the date for too long
        monkeypatch.setattr(main, 'clock', lambda: 1000.0)
        client.get('/health?page=1')  # a poll with no day clears it
        client.post('/fill/auto', json={'day': DAY.isoformat()}, headers=HEADERS)
        assert seen['now'] == (False, False)


def test_a_day_the_page_has_in_use_costs_no_ace_read(env, monkeypatch):
    env.store.save(good_plan())
    monkeypatch.setattr(main, 'clock', lambda: 1000.0)
    with TestClient(app) as client:
        client.get(f'/health?page=1&day={DAY.isoformat()}')
        body = client.post('/fill/auto', json={'day': DAY.isoformat()}, headers=HEADERS).json()
    assert body['status'] == 'in_use' and env.scans == [] and env.fills == []


def audit_line(day, event, auto):
    return json.dumps({'at': '2026-12-02T04:00:00+00:00', 'event': event, 'plan': {'date': day.isoformat()},
                       'auto': auto}) + '\n'


def test_an_unseen_auto_save_is_announced_once_more(env):
    env.store.save(good_plan())
    env.status = 'filled'
    main.AUDIT_FILE.write_text(audit_line(DAY, 'saved', True), encoding='utf-8')
    assert post().json()['status'] == 'saved' and env.fills == []


def test_an_unconfirmed_auto_save_that_ace_now_shows_is_announced(env):
    env.status = 'filled'
    main.AUDIT_FILE.write_text(audit_line(DAY, 'save_unconfirmed', True), encoding='utf-8')
    assert post().json()['status'] == 'saved' and env.fills == []


def test_a_save_the_user_made_is_not_announced(env):
    env.status = 'filled'
    main.AUDIT_FILE.write_text(audit_line(DAY, 'saved', False) + audit_line(DAY, 'save_unconfirmed', False) + audit_line(DAY, 'skipped_existing', True),
                               encoding='utf-8')
    assert post().json()['status'] == 'not_empty'


def test_only_the_last_three_working_days_are_filled(env):
    assert post(date(2026, 11, 27)).status_code == 422  # Fri: the 3 are Sat 28, Mon 30, Tue 1
    assert post(date(2026, 11, 28)).status_code != 422


# ---- the lock section in Timesheets.fill ----

def run_async(coro):
    import asyncio
    return asyncio.run(coro)


def test_timesheets_fill_skips_an_in_use_day_in_the_lock_and_labels_it_auto():
    from types import SimpleNamespace
    from backend.app_session import Session
    from backend.app_timesheet import Timesheets

    async def go():
        session = Session()
        portal = Timesheets(session)
        seen = []

        async def fill_one(plan, save=False):
            seen.append((plan.date, session.activity['label'], portal.auto_run))
            return {'date': plan.date.isoformat(), 'status': 'saved'}
        portal.fill_one = fill_one
        plans = [SimpleNamespace(date=date(2026, 11, 30)), SimpleNamespace(date=DAY)]
        result = await portal.fill(plans, save=True, auto=True, in_use=lambda d: d == '2026-11-30')
        return seen, result, portal.auto_run
    seen, result, after = run_async(go())
    assert [d['status'] for d in result['days']] == ['in_use', 'saved']
    assert seen == [(DAY, 'Auto-filling and saving the timesheet in ACE (2 day(s))', True)] and after is False


def test_timesheets_fill_skips_a_day_with_an_open_tab():
    from types import SimpleNamespace
    from backend.app_session import Session
    from backend.app_timesheet import Timesheets
    page = SimpleNamespace(is_closed=lambda: False)
    closed = SimpleNamespace(is_closed=lambda: True)

    async def go():
        portal = Timesheets(Session())
        portal.drafts = {'2026-12-01': {'page': page, 'fingerprint': 'x'}}
        portal.shown = {'2026-11-30': page, '2026-11-28': closed}
        called = []

        async def fill_one(plan, save=False):
            called.append(plan.date)
            return {'date': plan.date.isoformat(), 'status': 'saved'}
        portal.fill_one = fill_one
        plans = [SimpleNamespace(date=date(2026, 11, 28)), SimpleNamespace(date=date(2026, 11, 30)),
                 SimpleNamespace(date=DAY)]
        return await portal.fill(plans, save=True, auto=True), called
    result, called = run_async(go())
    assert [d['status'] for d in result['days']] == ['saved', 'in_use', 'in_use'] and called == [date(2026, 11, 28)]


def test_a_normal_fill_never_skips_for_in_use():
    from types import SimpleNamespace
    from backend.app_session import Session
    from backend.app_timesheet import Timesheets

    async def go():
        portal = Timesheets(Session())
        portal.drafts = {'2026-12-01': {'page': SimpleNamespace(is_closed=lambda: False), 'fingerprint': 'x'}}

        async def fill_one(plan, save=False):
            return {'date': plan.date.isoformat(), 'status': 'filled'}
        portal.fill_one = fill_one
        return await portal.fill([SimpleNamespace(date=DAY)])
    assert run_async(go())['days'][0]['status'] == 'filled'


def test_audit_marks_auto_runs(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from backend import app_timesheet
    from backend.app_session import Session
    monkeypatch.setattr(app_timesheet, 'RUNTIME', tmp_path)
    portal = app_timesheet.Timesheets(Session())
    plan = good_plan()
    portal.audit(plan, 'saved', [])
    portal.auto_run = True
    portal.audit(plan, 'saved', [])
    records = [json.loads(line) for line in (tmp_path / 'audit.jsonl').read_text().splitlines()]
    assert [r['auto'] for r in records] == [False, True]


def test_our_own_unfinished_tab_does_not_make_the_day_in_use():
    from types import SimpleNamespace
    from backend.app_session import Session
    from backend.app_timesheet import Timesheets
    open_tab = SimpleNamespace(is_closed=lambda: False)

    async def go():
        portal = Timesheets(Session())
        calls = []

        async def fill_one(plan, save=False):
            calls.append(plan.date)
            day = plan.date.isoformat()
            portal.drafts[day] = {'page': open_tab, 'fingerprint': 'x', 'auto': portal.auto_run}  # as fill_one does
            return {'date': day, 'status': 'interrupted'}
        portal.fill_one = fill_one
        plan = SimpleNamespace(date=DAY)
        first = await portal.fill([plan], save=True, auto=True)
        second = await portal.fill([plan], save=True, auto=True)  # the next tick: a try, not in_use
        portal.drafts[DAY.isoformat()]['auto'] = False  # the user did a manual Fill on it: theirs from now on
        third = await portal.fill([plan], save=True, auto=True)
        return first, second, third, calls
    first, second, third, calls = run_async(go())
    assert first['days'][0]['status'] == 'interrupted' and second['days'][0]['status'] == 'interrupted'
    assert third['days'][0]['status'] == 'in_use' and len(calls) == 2


def test_a_tab_shown_by_an_auto_skip_is_not_in_use_but_a_users_is():
    from types import SimpleNamespace
    from backend.app_session import Session
    from backend.app_timesheet import Timesheets
    portal = Timesheets(Session())
    portal.shown['2026-12-01'] = SimpleNamespace(is_closed=lambda: False)
    portal.auto_tabs.add('2026-12-01')
    portal.shown['2026-11-30'] = SimpleNamespace(is_closed=lambda: False)
    assert portal.tab_open('2026-12-01') is False and portal.tab_open('2026-11-30') is True


def test_four_unfinished_auto_tries_are_four_not_saved_answers(env, monkeypatch):
    """The endpoint keeps answering not_saved (so the watcher counts tries) while our own tab stays open."""
    from types import SimpleNamespace
    from backend.app_session import Session
    from backend.app_timesheet import Timesheets
    env.store.save(good_plan())
    portal = Timesheets(Session())

    async def fill_one(plan, save=False):
        portal.drafts[plan.date.isoformat()] = {'page': SimpleNamespace(is_closed=lambda: False),
                                                'fingerprint': 'x', 'auto': portal.auto_run}
        return {'date': plan.date.isoformat(), 'status': 'interrupted', 'message': 'stopped'}
    portal.fill_one = fill_one
    monkeypatch.setattr(main, 'portal', portal)
    assert [post().json()['status'] for _ in range(4)] == ['not_saved'] * 4


def test_a_page_reporting_two_days_protects_both(env, monkeypatch):
    env.store.save(good_plan())
    env.store.save(good_plan(date(2026, 11, 28)))
    monkeypatch.setattr(main, 'clock', lambda: 1000.0)
    with TestClient(app) as client:
        client.get(f'/health?page=1&day={DAY.isoformat()},bad,2026-11-30')
        answers = [client.post('/fill/auto', json={'day': d}, headers=HEADERS).json()['status']
                   for d in (DAY.isoformat(), '2026-11-30', '2026-11-28')]
    assert answers == ['in_use', 'in_use', 'saved'] and env.scans == [date(2026, 11, 28)]
