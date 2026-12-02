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
    monkeypatch.setattr(main.app_settings, 'unknown_ace_field', lambda plans: None)
    fills = []

    async def scan_day(day):
        return {'date': day.isoformat(), 'status': env.status}

    async def fill(plans, save=False):
        fills.append((plans, save))
        return env.result

    monkeypatch.setattr(main.scanner, 'scan_day', scan_day)
    monkeypatch.setattr(main.portal, 'fill', fill)
    env.status, env.result, env.fills, env.store = 'missing', {'days': [{'status': 'saved'}], 'saved': True}, fills, store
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


def test_filled_but_not_saved_when_autosave_is_off(env, monkeypatch):
    monkeypatch.setattr(main, 'timesheet_autosave', lambda: False)
    env.store.save(good_plan())
    env.result = {'days': [{'status': 'filled'}], 'saved': False}
    assert post().json()['status'] == 'filled' and env.fills[0][1] is False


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
