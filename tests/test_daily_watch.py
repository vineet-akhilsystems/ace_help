"""Timing and state decisions of the daily watcher. Pure: no clock, network or browser."""
from datetime import date, datetime, time, timedelta, timezone

from backend import daily_watch
from backend.daily_watch import Item, due_items


def at(day, hh, mm=0):
    return datetime.combine(day, time(hh, mm))


def test_shift_end_and_catchup_start():
    assert daily_watch.shift_end('08:45') == time(18)
    assert daily_watch.shift_end('09:45') == time(19)
    assert daily_watch.shift_end('10:30') == time(19, 45)
    assert daily_watch.shift_end('09:45', '17:30') == time(17, 30)


def test_shift_end_waits_an_hour_more_with_a_lunch_break():
    assert daily_watch.shift_end('08:45', lunch=True) == time(19)
    assert daily_watch.shift_end('09:45', lunch=True) == time(20)
    assert daily_watch.shift_end('09:45', '17:30', lunch=True) == time(17, 30)


def test_due_items_evening_uses_the_lunch_hour():
    today = date(2026, 12, 1)
    ids = lambda now, lunch: [i.slot for i in due_items(now, today, '08:45', {}, lunch=lunch) if i.slot == 'evening']
    assert ids(at(today, 18, 30), False) == ['evening'] and ids(at(today, 18, 30), True) == []
    assert ids(at(today, 19), True) == ['evening']
    assert daily_watch.catchup_start('08:45') == time(8, 15)
    assert daily_watch.catchup_start('09:45') == time(9, 15)
    assert daily_watch.catchup_start('10:30') == time(10)


def evening(items):
    return [i for i in items if i.slot == 'evening']


def test_evening_due_until_midnight_only():
    today = date(2026, 12, 1)
    state = {'done': [], 'tries': {}}
    assert evening(due_items(at(today, 18, 59), today, '09:45', state)) == []
    expected = [Item('evening:2026-12-01:2026-12-01', 'evening', today)]
    assert evening(due_items(at(today, 19), today, '09:45', state)) == expected
    assert evening(due_items(at(today, 22, 30), today, '09:45', state)) == expected
    tomorrow = today + timedelta(days=1)
    assert evening(due_items(at(tomorrow, 0, 30), today, '09:45', state)) == []
    assert evening(due_items(at(tomorrow, 0, 30), tomorrow, '09:45', state)) == []


def test_no_evening_on_sunday():
    today = date(2026, 12, 6)
    assert evening(due_items(at(today, 20), today, '09:45', {'done': [], 'tries': {}})) == []


def test_catchup_days_skip_sunday():
    today = date(2026, 12, 7)
    state = {'done': [], 'tries': {}}
    items = due_items(at(today, 9, 15), today, '09:45', state)
    assert [i.day for i in items if i.slot == 'catchup'] == [
        date(2026, 12, 3), date(2026, 12, 4), date(2026, 12, 5)]
    assert items[0].id == 'catchup:2026-12-07:2026-12-03'
    assert due_items(at(today, 9, 14), today, '09:45', state) == []


def test_catchup_before_evening_in_order():
    today = date(2026, 12, 2)
    items = due_items(at(today, 20), today, '09:45', {'done': [], 'tries': {}})
    assert [i.slot for i in items] == ['catchup'] * 3 + ['evening']


def test_done_and_exhausted_items_are_not_due():
    today = date(2026, 12, 7)
    state = {'done': ['catchup:2026-12-07:2026-12-03'],
             'tries': {'catchup:2026-12-07:2026-12-04': 4, 'catchup:2026-12-07:2026-12-05': 3}}
    items = due_items(at(today, 10), today, '09:45', state)
    assert [i.day for i in items] == [date(2026, 12, 5)]


def test_state_roundtrip_and_pruning(tmp_path):
    path = tmp_path / 'daily_watch.json'
    assert daily_watch.load_state(path) == {'done': [], 'tries': {}}
    path.write_text('{not json', encoding='utf-8')
    assert daily_watch.load_state(path) == {'done': [], 'tries': {}}
    today = date(2026, 12, 20)
    recent, old = 'evening:2026-12-20:2026-12-19', 'catchup:2026-12-05:2026-12-04'
    daily_watch.save_state(path, {'done': [recent, old], 'tries': {recent: 2, old: 1}}, today)
    assert daily_watch.load_state(path) == {'done': [recent], 'tries': {recent: 2}}


# ---- run_once, message, BackendClient ----

import io
import json
import http.client
import urllib.error
import urllib.request

from backend.daily_watch import Outcome, run_once, message, review_day, BackendClient, item_id

TODAY = date(2026, 12, 1)  # a Tuesday
GOOD = [{'id': 'claude', 'label': 'Claude', 'installed': True, 'verified': True}]


class FakeClient:
    def __init__(self, checks=None, drafts=None, agents=GOOD, draft=None):
        self.checks = list(checks or [])
        self.stored = drafts or []
        self.agent_list = agents
        self.draft_result = draft
        self.calls = []

    def check_day(self, day):
        self.calls.append(('check_day', day))
        status = self.checks.pop(0) if len(self.checks) > 1 else self.checks[0]
        return None if status is None else {'date': day.isoformat(), 'status': status}

    def drafts(self):
        # a plain date was drafted this evening; (date, createdAt) gives the stored time
        return [{'date': d.isoformat(), 'createdAt': at(TODAY, 19, 2).astimezone().isoformat()}
                if isinstance(d, date) else {'date': d[0].isoformat(), 'createdAt': d[1]} for d in self.stored]

    def agents(self):
        return self.agent_list

    def draft(self, agent, day):
        self.calls.append(('draft', agent, day))
        return self.draft_result


def new_state():
    """Only today's evening item is due: the catch-up days are marked done."""
    past = [d for d in (TODAY - timedelta(days=n) for n in range(1, 8)) if d.weekday() != 6][:3]
    return {'done': [item_id('catchup', TODAY, d) for d in past], 'tries': {}}


def run(client, state=None, preferred='claude'):
    state = new_state() if state is None else state
    out = run_once(client, at(TODAY, 19, 5), TODAY, '09:45', state, preferred)
    return out, state


def drafted_result(day=TODAY):
    return {'type': 'result', 'plans': [{'date': day.isoformat()}], 'noWork': [], 'failed': [], 'skipped': []}


def calls_named(client, name):
    return [c for c in client.calls if c[0] == name]


def test_missing_day_is_drafted_and_announced():
    c = FakeClient(['missing'], draft=drafted_result())
    out, state = run(c)
    assert out == [Outcome(TODAY, 'drafted')]
    assert calls_named(c, 'draft') == [('draft', 'claude', TODAY)]
    assert item_id('evening', TODAY, TODAY) in state['done']
    assert message(out) == 'Your ACE timesheet for Tue 01 Dec is drafted. Review it and press Fill.'


def test_existing_draft_is_not_redrafted():
    c = FakeClient(['missing'], drafts=[TODAY])
    out, _ = run(c)
    assert Outcome(TODAY, 'drafted') in out
    assert calls_named(c, 'draft') == []


def test_evening_redrafts_a_draft_made_before_the_shift_end():
    morning = at(TODAY, 11).astimezone().astimezone(timezone.utc).isoformat()
    c = FakeClient(['missing'], drafts=[(TODAY, morning)], draft=drafted_result())
    out, _ = run(c)
    assert out == [Outcome(TODAY, 'drafted')]
    assert calls_named(c, 'draft') == [('draft', 'claude', TODAY)]


def test_catchup_uses_any_stored_draft():
    day = date(2026, 11, 30)
    old = at(day, 10).astimezone().astimezone(timezone.utc).isoformat()
    state = {'done': [], 'tries': {}}
    c = FakeClient(['missing'], drafts=[(d, old) for d in (day, date(2026, 11, 28), date(2026, 11, 27))])
    out = run_once(c, at(TODAY, 10), TODAY, '09:45', state, 'claude')
    assert Outcome(day, 'drafted') in out
    assert calls_named(c, 'draft') == []


def test_leave_and_filled_are_quiet():
    c = FakeClient(['leave'])
    out, state = run(c)
    assert out == []
    assert len(calls_named(c, 'check_day')) == 1  # only the evening item is due
    assert item_id('evening', TODAY, TODAY) in state['done']


def test_partial_day_is_not_drafted():
    c = FakeClient(['partial'])
    out, _ = run(c)
    assert Outcome(TODAY, 'partial') in out
    assert calls_named(c, 'draft') == []


def test_busy_ace_is_retried():
    c = FakeClient([None] * 3 + ['missing'], draft=drafted_result())
    state = new_state()
    eid = item_id('evening', TODAY, TODAY)
    for n in range(1, 4):
        c.checks = [None]
        assert run(c, state)[0] == []
        assert state['tries'][eid] == n
    c.checks = ['missing']
    assert Outcome(TODAY, 'drafted') in run(c, state)[0]


def test_unreadable_after_four_tries():
    c = FakeClient([None])
    state = new_state()
    eid = item_id('evening', TODAY, TODAY)
    for _ in range(3):
        run(c, state)
    out, _ = run(c, state)
    assert Outcome(TODAY, 'unreadable') in out
    assert eid in state['done']


def test_unreadable_ace_is_asked_once_per_run():
    """A wrong password or no network: one sign-in try per tick, and every waiting day counts a try."""
    c = FakeClient([None])
    state = {'done': [], 'tries': {}}
    items = due_items(at(TODAY, 10), TODAY, '09:45', state)
    assert len(items) == 3  # the catch-up days only
    for n in range(1, 4):
        assert run_once(c, at(TODAY, 10), TODAY, '09:45', state, 'claude') == []
        assert len(calls_named(c, 'check_day')) == n
        assert state['tries'] == {i.id: n for i in items}
    out = run_once(c, at(TODAY, 10), TODAY, '09:45', state, 'claude')
    assert len(calls_named(c, 'check_day')) == 4
    assert sorted(out) == sorted(Outcome(i.day, 'unreadable') for i in items)
    assert all(i.id in state['done'] for i in items)


def test_busy_ace_stops_the_run_without_a_try():
    c = FakeClient(['busy'])
    state = {'done': [], 'tries': {}}
    assert run_once(c, at(TODAY, 10), TODAY, '09:45', state, 'claude') == []
    assert len(calls_named(c, 'check_day')) == 1
    assert state == {'done': [], 'tries': {}}


def test_unchecked_counts_as_a_try():
    c = FakeClient(['unchecked'])
    out, state = run(c)
    assert out == []
    assert state['tries'][item_id('evening', TODAY, TODAY)] == 1


def test_stream_error_is_a_retry():
    c = FakeClient(['missing'], draft=None)
    out, state = run(c)
    eid = item_id('evening', TODAY, TODAY)
    assert out == []
    assert eid not in state['done']
    assert state['tries'][eid] == 1


def test_no_agent_installed():
    c = FakeClient(['missing'], agents=[])
    out, _ = run(c)
    assert Outcome(TODAY, 'no_agent') in out
    assert calls_named(c, 'draft') == []


def test_preferred_agent_falls_back():
    agents = [
        {'id': 'antigravity', 'installed': False, 'verified': False},
        {'id': 'codex', 'installed': True, 'verified': False},
        {'id': 'claude', 'installed': True, 'verified': True},
    ]
    c = FakeClient(['missing'], agents=agents, draft=drafted_result())
    run(c, preferred='antigravity')
    assert calls_named(c, 'draft')[0][1] == 'claude'


def test_no_work_failed_and_skipped_results():
    base = {'type': 'result', 'plans': [], 'noWork': [], 'failed': [], 'skipped': []}
    c = FakeClient(['missing'], draft={**base, 'noWork': [TODAY.isoformat()]})
    assert Outcome(TODAY, 'no_work') in run(c)[0]
    c = FakeClient(['missing'], draft={**base, 'failed': [{'date': TODAY.isoformat(), 'message': 'x'}]})
    assert Outcome(TODAY, 'no_agent') in run(c)[0]
    c = FakeClient(['missing'], draft={**base, 'skipped': ['x']})
    out, state = run(c)
    assert out == [] and item_id('evening', TODAY, TODAY) in state['done']


def test_a_day_is_handled_once_per_run():
    # a Monday morning-after: catch-up (Mon 30 Nov looked at from Tue) and no evening duplicate
    c = FakeClient(['filled'])
    state = {'done': [], 'tries': {}}
    items = due_items(at(TODAY, 19, 5), TODAY, '09:45', state)
    run_once(c, at(TODAY, 19, 5), TODAY, '09:45', state, 'claude')
    days = [call[1] for call in calls_named(c, 'check_day')]
    assert len(days) == len(set(days))
    assert all(i.id in state['done'] for i in items)


def test_two_items_for_one_day_are_checked_once(monkeypatch):
    day = date(2026, 11, 30)
    items = [Item('a', 'catchup', day), Item('b', 'evening', day)]
    monkeypatch.setattr(daily_watch, 'due_items', lambda *a, **k: items)
    c = FakeClient(['missing'], draft=drafted_result(day))
    state = {'done': [], 'tries': {}}
    out = run_once(c, at(TODAY, 19, 5), TODAY, '09:45', state, 'claude')
    assert out == [Outcome(day, 'drafted')]
    assert len(calls_named(c, 'check_day')) == 1
    assert state['done'] == ['a', 'b']


def test_one_notification_for_several_days():
    out = [
        Outcome(date(2026, 12, 5), 'drafted'),
        Outcome(date(2026, 12, 4), 'no_work'),
        Outcome(date(2026, 12, 7), 'drafted'),
    ]
    assert message(out) == (
        'Your ACE timesheets for Sat 05 Dec and Mon 07 Dec are drafted. Review them and press Fill. '
        "No work was found for Fri 04 Dec. If you were on leave, mark it on the Dashboard; "
        'otherwise type or speak your day.'
    )
    assert review_day(out) == date(2026, 12, 4)


def test_message_joins_three_dates_and_covers_every_kind():
    days = [date(2026, 12, 1), date(2026, 12, 2), date(2026, 12, 3)]
    assert message([Outcome(d, 'no_agent') for d in days]) == (
        "Tue 01 Dec, Wed 02 Dec and Thu 03 Dec aren't filled in ACE. "
        'Open ACE Assistant and type or speak your days.'
    )
    assert message([Outcome(d, 'partial') for d in days[:2]]) == (
        'Tue 01 Dec and Wed 02 Dec are only partly filled in ACE. Finish them in ACE.')
    assert message([Outcome(d, 'unreadable') for d in days[:2]]) == (
        'ACE Assistant could not check Tue 01 Dec and Wed 02 Dec in ACE (sign-in or network). '
        'Open ACE Assistant to check them.')
    assert message([Outcome(days[0], 'partial')]) == 'Tue 01 Dec is only partly filled in ACE. Finish it in ACE.'
    assert message([Outcome(days[0], 'unreadable')]) == (
        'ACE Assistant could not check Tue 01 Dec in ACE (sign-in or network). Open ACE Assistant to check it.'
    )
    assert message([]) is None


def test_review_day_ignores_partial_and_unreadable():
    assert review_day([Outcome(TODAY, 'partial'), Outcome(TODAY, 'unreadable')]) is None


class FakeResponse(io.BytesIO):
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def stream_of(*events):
    return FakeResponse(b''.join(b'data: ' + json.dumps(e).encode() + b'\n\n' for e in events))


def test_backend_client_reads_the_stream(monkeypatch):
    seen = []

    def fake(events):
        def urlopen(req, timeout=None):
            seen.append((req, timeout))
            return stream_of(*events)
        return urlopen

    monkeypatch.setattr(urllib.request, 'urlopen', fake([{'type': 'step'}, {'type': 'result', 'plans': []}]))
    client = BackendClient('http://127.0.0.1:8765')
    assert client.draft('claude', TODAY) == {'type': 'result', 'plans': []}
    monkeypatch.setattr(urllib.request, 'urlopen', fake([{'type': 'step'}, {'type': 'error', 'message': 'x'}]))
    assert client.draft('claude', TODAY) is None
    monkeypatch.setattr(urllib.request, 'urlopen', fake([{'type': 'step'}]))
    assert client.draft('claude', TODAY) is None


def test_backend_client_sends_headers_and_body(monkeypatch):
    seen = []

    def urlopen(req, timeout=None):
        seen.append((req, timeout))
        return FakeResponse(json.dumps({'status': 'missing', 'pageOpen': True}).encode())

    monkeypatch.setattr(urllib.request, 'urlopen', urlopen)
    client = BackendClient('http://127.0.0.1:8765/')
    assert client.check_day(TODAY)['status'] == 'missing'
    req, timeout = seen[-1]
    assert req.full_url == 'http://127.0.0.1:8765/status/check-day'
    assert req.get_header('X-ace-client') == '1'
    assert req.get_header('Content-type') == 'application/json'
    assert json.loads(req.data) == {'day': '2026-12-01'}
    assert timeout == 180
    assert client.page_open() is True


def test_backend_client_failures_return_none(monkeypatch):
    def boom(req, timeout=None):
        raise OSError('down')

    monkeypatch.setattr(urllib.request, 'urlopen', boom)
    client = BackendClient('http://x')
    assert client.check_day(TODAY) is None
    assert client.drafts() is None
    assert client.agents() is None
    assert client.draft('claude', TODAY) is None
    assert client.page_open() is False
    assert client.review(TODAY) is False

    monkeypatch.setattr(urllib.request, 'urlopen', lambda req, timeout=None: FakeResponse(b'not json'))
    assert client.check_day(TODAY) is None


def http_error(code, detail):
    return urllib.error.HTTPError('http://x', code, 'Conflict', {}, io.BytesIO(json.dumps({'detail': detail}).encode()))


def test_check_day_answers_busy_when_ace_is_busy(monkeypatch):
    client = BackendClient('http://x')

    def answer(error):
        def urlopen(req, timeout=None):
            raise error
        monkeypatch.setattr(urllib.request, 'urlopen', urlopen)

    answer(http_error(409, 'ACE is busy: Filling 01 Dec (since 19:01). Wait for it to finish, or press Stop.'))
    assert client.check_day(TODAY) == {'status': 'busy'}
    answer(http_error(409, 'ACE is busy. Try again when it finishes.'))
    assert client.check_day(TODAY) == {'status': 'busy'}
    answer(http_error(409, 'ACE did not accept the user name or password.'))
    assert client.check_day(TODAY) is None
    answer(http_error(500, 'ACE is busy'))
    assert client.check_day(TODAY) is None


class DroppedStream(FakeResponse):
    def __iter__(self):
        yield b'data: {"type": "step"}\n'
        raise http.client.IncompleteRead(b'')


def test_dropped_stream_is_none(monkeypatch):
    monkeypatch.setattr(urllib.request, 'urlopen', lambda req, timeout=None: DroppedStream(b''))
    assert BackendClient('http://x').draft('claude', TODAY) is None


def test_odd_stream_lines_are_skipped(monkeypatch):
    body = b'data:\n\ndata: 5\n\ndata: not json\n\n' + stream_of({'type': 'result', 'plans': [1]}).read()
    monkeypatch.setattr(urllib.request, 'urlopen', lambda req, timeout=None: FakeResponse(body))
    assert BackendClient('http://x').draft('claude', TODAY) == {'type': 'result', 'plans': [1]}
    monkeypatch.setattr(urllib.request, 'urlopen', lambda req, timeout=None: FakeResponse(b'data: []\n\n'))
    assert BackendClient('http://x').draft('claude', TODAY) is None
