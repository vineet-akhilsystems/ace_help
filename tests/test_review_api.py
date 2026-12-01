from fastapi.testclient import TestClient
from backend import main
from backend.main import app

HEADERS = {'X-ACE-Client': '1'}


def fresh(monkeypatch, now=[1000.0]):
    now[0] = 1000.0
    monkeypatch.setattr(main, 'clock', lambda: now[0])
    monkeypatch.setattr(main, 'last_page_poll', None)
    monkeypatch.setattr(main, 'pending_review', None)
    return now


def test_page_open_only_after_a_page_poll(monkeypatch):
    now = fresh(monkeypatch)
    with TestClient(app) as client:
        assert client.get('/health').json()['pageOpen'] is False
        client.get('/health?page=1')
        assert client.get('/health').json()['pageOpen'] is True
        now[0] += main.PAGE_OPEN_SECONDS + 1
        assert client.get('/health').json()['pageOpen'] is False


def test_pending_review_until_seen(monkeypatch):
    fresh(monkeypatch)
    with TestClient(app) as client:
        assert client.get('/health').json()['pendingReview'] is None
        assert client.post('/review', json={'day': '2026-12-01'}, headers=HEADERS).json() == {'ok': True}
        assert client.get('/health').json()['pendingReview'] == '2026-12-01'
        client.post('/review/seen', json={'day': '2026-11-30'}, headers=HEADERS)
        assert client.get('/health').json()['pendingReview'] == '2026-12-01'
        assert client.post('/review/seen', json={'day': '2026-12-01'}, headers=HEADERS).json() == {'ok': True}
        assert client.get('/health').json()['pendingReview'] is None


def test_review_replaces_the_earlier_day(monkeypatch):
    fresh(monkeypatch)
    with TestClient(app) as client:
        client.post('/review', json={'day': '2026-11-30'}, headers=HEADERS)
        client.post('/review', json={'day': '2026-12-01'}, headers=HEADERS)
        assert client.get('/health').json()['pendingReview'] == '2026-12-01'


def test_review_needs_client_header(monkeypatch):
    fresh(monkeypatch)
    with TestClient(app) as client:
        assert client.post('/review', json={'day': '2026-12-01'}).status_code == 403
        assert client.post('/review/seen', json={'day': '2026-12-01'}).status_code == 403
