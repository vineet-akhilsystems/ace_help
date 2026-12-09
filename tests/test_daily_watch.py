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
    # Today is drafted 30 minutes before the day ends (asked 2026-12-09): 08:45 ends 18:00, or 19:00 with lunch.
    assert ids(at(today, 17, 29), False) == [] and ids(at(today, 17, 30), False) == ['evening']
    assert ids(at(today, 18, 29), True) == [] and ids(at(today, 18, 30), True) == ['evening']
    assert daily_watch.catchup_start('08:45') == time(8, 15)
    assert daily_watch.catchup_start('09:45') == time(9, 15)
    assert daily_watch.catchup_start('10:30') == time(10)


def evening(items):
    return [i for i in items if i.slot == 'evening']


def test_evening_due_until_midnight_only():
    today = date(2026, 12, 1)
    state = {'done': [], 'tries': {}}
    assert evening(due_items(at(today, 18, 29), today, '09:45', state)) == []
    expected = [Item('evening:2026-12-01:2026-12-01', 'evening', today)]
    assert evening(due_items(at(today, 18, 30), today, '09:45', state)) == expected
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
    out = run_once(client, at(TODAY, 18, 35), TODAY, '09:45', state, preferred)  # inside the last 30 minutes
    return out, state


def drafted_result(day=TODAY):
    return {'type': 'result', 'plans': [{'date': day.isoformat()}], 'noWork': [], 'failed': [], 'skipped': []}


def calls_named(client, name):
    return [c for c in client.calls if c[0] == name]


def test_missing_day_is_drafted_and_announced():
    c = FakeClient(['missing'], draft=drafted_result())
    out, state = run(c)
    assert out == [Outcome(TODAY, 'today_drafted')]
    assert calls_named(c, 'draft') == [('draft', 'claude', TODAY)]
    assert item_id('evening', TODAY, TODAY) in state['done']
    assert message(out, time(19)) == ("Your day ends at 19:00. Today's ACE timesheet is drafted: review it and press "
                                      "Fill before you leave.")
    assert review_day(out) == TODAY


def test_existing_draft_is_not_redrafted():
    c = FakeClient(['missing'], drafts=[TODAY])
    out, _ = run(c)
    assert Outcome(TODAY, 'today_drafted') in out
    assert calls_named(c, 'draft') == []


def test_evening_redrafts_a_draft_made_before_the_shift_end():
    morning = at(TODAY, 11).astimezone().astimezone(timezone.utc).isoformat()
    c = FakeClient(['missing'], drafts=[(TODAY, morning)], draft=drafted_result())
    out, _ = run(c)
    assert out == [Outcome(TODAY, 'today_drafted')]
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
    assert Outcome(TODAY, 'today_drafted') in run(c, state)[0]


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


# ---- auto-fill: filling overdue days from their draft ----

class FillClient:
    """auto_fill answers one status per call (the last repeats); a None answer is an unreachable backend."""

    def __init__(self, answers):
        self.answers, self.calls = list(answers), []

    def auto_fill(self, day):
        self.calls.append(day)
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        return None if answer is None else {'status': answer, 'message': ''}


AT = time(10, 30)
WED = date(2026, 12, 2)
PAST3 = [date(2026, 11, 28), date(2026, 11, 30), date(2026, 12, 1)]  # Sat, Mon, Tue (Sunday skipped)


def fill(client, state=None, hh=10, mm=30, today=WED):
    state = {'done': [], 'tries': {}} if state is None else state
    return daily_watch.fill_overdue(client, at(today, hh, mm), today, state, AT), state


def test_auto_fill_waits_for_the_fill_time():
    client = FillClient(['saved'])
    out, state = fill(client, hh=10, mm=29)
    assert out == [] and client.calls == [] and state['done'] == []


def test_auto_fill_fills_oldest_first_at_the_fill_time():
    client = FillClient(['saved'])
    out, state = fill(client)
    assert client.calls == PAST3
    assert out == [Outcome(d, 'auto_saved') for d in PAST3]
    assert [i for i in state['done'] if i.startswith('autofill')] == [f'autofill:2026-12-02:{d.isoformat()}' for d in PAST3]
    assert fill(client, state)[0] == [] and len(client.calls) == 3  # done days are not asked again


def test_auto_fill_skips_filled_day():
    client = FillClient(['not_empty'])
    out, state = fill(client)
    assert out == [] and len(state['done']) == 3


def test_auto_fill_no_draft_is_quiet_and_done():
    out, state = fill(FillClient(['no_draft']))
    assert out == [] and len(state['done']) == 3


def test_auto_fill_invalid_draft():
    client = FillClient(['invalid'])
    out, state = fill(client)
    assert out == [Outcome(d, 'auto_invalid') for d in PAST3]
    assert len([i for i in state['done'] if i.startswith('autofill')]) == 3
    assert fill(client, state)[0] == []  # one notice that morning
    out, _ = fill(client, state, today=date(2026, 12, 3))  # an unfilled day is chased again the next morning
    assert out == [Outcome(d, 'auto_invalid') for d in (date(2026, 11, 30), date(2026, 12, 1), date(2026, 12, 2))]


def test_auto_fill_unreachable_counts_tries_and_gives_up_at_four():
    client = FillClient([None])
    state = {'done': [], 'tries': {}}
    for _ in range(3):
        assert fill(client, state)[0] == []
    day_id = 'autofill:2026-12-02:2026-11-28'
    assert state['tries'][day_id] == 3 and day_id not in state['done']
    out, _ = fill(client, state)
    assert out == [Outcome(d, 'auto_failed') for d in PAST3]
    assert day_id in state['done'] and fill(client, state)[0] == []


def test_auto_fill_not_saved_counts_a_try_like_unreachable():
    client = FillClient(['not_saved'])
    state = {'done': [], 'tries': {}}
    for _ in range(3):
        fill(client, state)
    assert fill(client, state)[0] == [Outcome(d, 'auto_failed') for d in PAST3]


def test_auto_fill_busy_stops_without_a_try():
    client = FillClient(['busy'])
    out, state = fill(client)
    assert out == [] and client.calls == PAST3[:1] and state == {'done': [], 'tries': {}}


def test_auto_fill_skips_days_marked_done_and_never_fills_today():
    client = FillClient(['saved'])
    state = {'done': ['autofill:2026-12-02:2026-11-28'], 'tries': {}}
    out, _ = fill(client, state)
    assert client.calls == PAST3[1:] and WED not in client.calls and len(out) == 2


def test_auto_fill_messages_singular_and_plural():
    d1, d2 = date(2026, 12, 1), date(2026, 12, 2)
    assert message([Outcome(d1, 'auto_saved')]) == (
        'Your ACE timesheet for Tue 01 Dec was filled and saved from the draft. You can change it in ACE.')
    assert message([Outcome(d1, 'auto_saved'), Outcome(d2, 'auto_saved')]) == (
        'Your ACE timesheets for Tue 01 Dec and Wed 02 Dec were filled and saved from the draft. '
        'You can change them in ACE.')
    assert message([Outcome(d1, 'auto_invalid')]) == (
        'The draft for Tue 01 Dec breaks the day rules, so it was not filled. Review it and press Fill.')
    assert message([Outcome(d1, 'auto_invalid'), Outcome(d2, 'auto_invalid')]) == (
        'The drafts for Tue 01 Dec and Wed 02 Dec break the day rules, so they were not filled. '
        'Review them and press Fill.')
    assert message([Outcome(d1, 'auto_failed')]) == (
        'ACE Assistant could not save Tue 01 Dec in ACE. Open ACE Assistant and fill it.')
    assert message([Outcome(d1, 'auto_failed'), Outcome(d2, 'auto_failed')]) == (
        'ACE Assistant could not save Tue 01 Dec and Wed 02 Dec in ACE. Open ACE Assistant and fill them.')


def test_review_day_includes_auto_invalid_only_of_the_new_kinds():
    d1, d2 = date(2026, 12, 1), date(2026, 12, 2)
    assert review_day([Outcome(d2, 'auto_invalid'), Outcome(d1, 'auto_invalid')]) == d1
    assert review_day([Outcome(d1, 'auto_saved'), Outcome(d1, 'auto_failed')]) is None


def test_auto_fill_client_posts_the_day_and_reads_busy(monkeypatch):
    seen = {}

    def ok(req, timeout=None):
        seen['url'], seen['body'], seen['header'] = req.full_url, json.loads(req.data), req.get_header('X-ace-client')
        return FakeResponse(json.dumps({'status': 'saved', 'message': 'x'}).encode())
    monkeypatch.setattr(urllib.request, 'urlopen', ok)
    client = BackendClient('http://x')
    assert client.auto_fill(TODAY) == {'status': 'saved', 'message': 'x'}
    assert seen == {'url': 'http://x/fill/auto', 'body': {'day': '2026-12-01'}, 'header': '1'}

    def fail(error):
        def urlopen(req, timeout=None):
            raise error
        monkeypatch.setattr(urllib.request, 'urlopen', urlopen)
    fail(http_error(409, 'ACE is busy. Try again when it finishes.'))
    assert client.auto_fill(TODAY) == {'status': 'busy'}
    fail(http_error(409, 'ACE did not accept the user name or password.'))
    assert client.auto_fill(TODAY) is None
    fail(http_error(422, 'Only past days.'))
    assert client.auto_fill(TODAY) is None
    fail(OSError('down'))
    assert client.auto_fill(TODAY) is None


def test_auto_fill_in_use_skips_without_a_try_and_continues():
    client = FillClient(['in_use', 'saved', 'saved'])
    out, state = fill(client)
    assert client.calls == PAST3 and out == [Outcome(d, 'auto_saved') for d in PAST3[1:]]
    assert state['tries'] == {} and [i for i in state['done'] if i.startswith('autofill')] == [f'autofill:2026-12-02:{d.isoformat()}' for d in PAST3[1:]]
    client = FillClient(['saved'])
    again, _ = fill(client, state)  # the next tick asks for the day that was in use
    assert client.calls == PAST3[:1]


def test_auto_fill_does_not_announce_a_day_again_on_a_later_morning():
    client = FillClient(['saved'])
    state = {'done': ['autofill:2026-12-01:2026-11-30', 'announced:2026-12-01:2026-11-30'], 'tries': {}}
    out, _ = fill(client, state, today=date(2026, 12, 2))
    assert date(2026, 11, 30) not in client.calls


def test_drafted_and_saved_in_one_tick_is_announced_as_saved_only():
    d1, d2 = date(2026, 12, 1), date(2026, 11, 30)
    merged = daily_watch.reconcile([Outcome(d1, 'drafted'), Outcome(d2, 'drafted'), Outcome(d1, 'auto_saved')])
    assert merged == [Outcome(d2, 'drafted'), Outcome(d1, 'auto_saved')]
    assert review_day(merged) == d2
    assert daily_watch.reconcile([Outcome(d1, 'no_work')]) == [Outcome(d1, 'no_work')]


def test_auto_fill_asks_again_a_day_that_had_no_draft_yesterday():
    client = FillClient(['saved'])
    state = {'done': ['autofill:2026-12-01:2026-11-30'], 'tries': {}}  # quiet outcome only
    fill(client, state)
    assert date(2026, 11, 30) in client.calls


def test_failed_days_are_chased_again_on_a_later_morning():
    client = FillClient([None])
    state = {'done': [], 'tries': {}}
    for _ in range(4):
        out, _ = fill(client, state)
    assert out == [Outcome(d, 'auto_failed') for d in PAST3]
    assert not any(i.startswith('announced:') for i in state['done'])
    assert fill(client, state)[0] == []  # no more tries that morning
    client.calls.clear()
    fill(client, state, today=date(2026, 12, 3))
    assert client.calls  # fresh tries on the next morning


def test_a_day_still_in_use_an_hour_after_the_fill_time_is_announced_once_per_morning():
    client = FillClient(['in_use'])
    out, state = fill(client, hh=11, mm=29)
    assert out == [] and state['tries'] == {}  # within the hour: no notice yet
    out, state = fill(client, state, hh=11, mm=30)
    assert out == [Outcome(d, 'auto_in_use') for d in PAST3]
    assert state['tries'] == {} and not any(i.startswith('autofill') for i in state['done'])  # still asked again
    calls = len(client.calls)
    assert fill(client, state, hh=12, mm=0)[0] == [] and len(client.calls) == calls + 3  # asked, not announced again
    client = FillClient(['in_use'])
    out, _ = fill(client, state, hh=11, mm=30, today=date(2026, 12, 3))  # the next morning: told again
    assert Outcome(date(2026, 12, 2), 'auto_in_use') in out


def test_in_use_messages_singular_and_plural():
    d1, d2 = date(2026, 12, 1), date(2026, 12, 2)
    assert message([Outcome(d1, 'auto_in_use')]) == (
        "Tue 01 Dec is open in ACE Assistant with your changes, so it was not filled automatically. "
        "Press Fill when you're done.")
    assert message([Outcome(d1, 'auto_in_use'), Outcome(d2, 'auto_in_use')]) == (
        "Tue 01 Dec and Wed 02 Dec are open in ACE Assistant with your changes, so they were not filled "
        "automatically. Press Fill when you're done.")
    assert review_day([Outcome(d1, 'auto_in_use')]) is None  # the day is already open on screen


class RemindClient:
    """ACE status per day ('missing' unless set) and the stored drafts; records each ACE check."""

    def __init__(self, statuses=None, drafted=(), default='missing'):
        self.statuses, self.drafted, self.default, self.checks = dict(statuses or {}), list(drafted), default, []

    def check_day(self, day):
        self.checks.append(day)
        status = self.statuses.get(day, self.default)
        return None if status is None else {'status': status}

    def drafts(self):
        return [{'date': d.isoformat()} for d in self.drafted]


TUE = date(2026, 12, 8)  # the last 3 working days before it: Fri 04, Sat 05, Mon 07 (Sunday is off)
PAST = [date(2026, 12, 4), date(2026, 12, 5), date(2026, 12, 7)]


def remind(client, state, hh, mm=0, told=()):
    return daily_watch.remind_unfilled(client, at(TUE, hh, mm), TUE, '09:45', state, told)


def test_remind_slots_every_half_hour_until_11_then_hourly():
    slot = lambda hh, mm: daily_watch.remind_slot(at(TUE, hh, mm), '09:45')
    assert slot(9, 14) is None
    assert [slot(9, 15), slot(9, 29), slot(9, 30), slot(10, 59)] == ['09:00', '09:00', '09:30', '10:30']
    assert [slot(11, 0), slot(11, 59), slot(12, 5)] == ['11:00', '11:00', '12:00']


def test_unfilled_days_are_reminded_once_a_slot_until_filled():
    client = RemindClient({PAST[0]: 'filled', PAST[1]: 'leave'}, drafted=[PAST[2]])
    state = {'done': [], 'tries': {}}
    assert remind(client, state, 9, 40) == [Outcome(PAST[2], 'remind_draft')]
    assert remind(client, state, 9, 45) == []  # same slot: told already, ACE not read again
    assert len(client.checks) == 3
    assert remind(client, state, 10, 0) == [Outcome(PAST[2], 'remind_draft')]
    assert client.checks[3:] == [PAST[2]]  # a filled or leave day is not checked again today
    client.statuses[PAST[2]] = 'filled'
    assert remind(client, state, 10, 30) == []


def test_reminders_after_11_say_the_day_is_overdue_and_stop_at_the_end_of_the_shift():
    client = RemindClient({PAST[0]: 'filled', PAST[1]: 'filled'})
    state = {'done': [], 'tries': {}}
    assert remind(client, state, 11, 5) == [Outcome(PAST[2], 'overdue_empty')]
    assert remind(client, state, 11, 50) == []
    assert remind(client, state, 12, 0) == [Outcome(PAST[2], 'overdue_empty')]
    assert remind(client, {'done': [], 'tries': {}}, 19, 0) == []  # shift over (09:45 + 9:15)


def test_partly_filled_days_get_the_partial_reminder_once_a_day():
    client = RemindClient({PAST[0]: 'partial', PAST[1]: 'filled', PAST[2]: 'filled'})
    state = {'done': [], 'tries': {}}
    assert remind(client, state, 9, 30) == [Outcome(PAST[0], 'partial')]
    assert remind(client, state, 10, 0) == [] and len(client.checks) == 3


def test_days_already_reported_this_tick_count_as_reminded():
    client = RemindClient(drafted=PAST)
    state = {'done': [], 'tries': {}}
    assert remind(client, state, 9, 20, told={PAST[2]}) == [Outcome(PAST[0], 'remind_draft'),
                                                           Outcome(PAST[1], 'remind_draft')]
    assert PAST[2] not in client.checks


def test_busy_ace_counts_nothing_and_unreadable_ace_waits_for_the_next_slot():
    client = RemindClient(default='busy')
    state = {'done': [], 'tries': {}}
    assert remind(client, state, 9, 30) == [] and state['done'] == []
    client = RemindClient(default=None)
    assert remind(client, state, 9, 30) == [] and len(client.checks) == 1  # one sign-in attempt, then stop
    assert remind(client, state, 9, 35) == [] and len(client.checks) == 1  # the rest of the slot is spent
    assert remind(client, state, 10, 0) == [] and len(client.checks) == 2  # one attempt in the next slot


def test_the_app_is_opened_for_the_first_reminder_of_each_day_only():
    state = {'done': [], 'tries': {}}
    first = [Outcome(PAST[2], 'remind_draft'), Outcome(PAST[1], 'remind_empty'), Outcome(PAST[0], 'partial')]
    assert daily_watch.first_reminder_day(first, state, TUE) == PAST[1]
    assert daily_watch.first_reminder_day(first, state, TUE) == PAST[2]
    assert daily_watch.first_reminder_day(first, state, TUE) is None  # partial days are finished in ACE itself
    assert daily_watch.first_reminder_day(first, state, TUE + timedelta(days=1)) == PAST[1]  # a new day


def test_reminder_messages():
    d1, d2 = date(2026, 12, 7), date(2026, 12, 5)
    assert message([Outcome(d1, 'remind_draft')]) == (
        'You have not filled ACE for Mon 07 Dec. The draft is ready: review it and press Fill before 11:00.')
    assert message([Outcome(d1, 'remind_empty'), Outcome(d2, 'remind_empty')]) == (
        'You have not filled ACE for Sat 05 Dec and Mon 07 Dec. Open ACE Assistant and type or speak your days '
        'before 11:00.')
    assert message([Outcome(d1, 'overdue_draft')]) == (
        'ACE is still not filled for Mon 07 Dec, which was due by 11:00. The draft is ready: review it and press Fill.')
    assert message([Outcome(d1, 'overdue_empty'), Outcome(d2, 'overdue_empty')]) == (
        'ACE is still not filled for Sat 05 Dec and Mon 07 Dec, which were due by 11:00. Open ACE Assistant and type '
        'or speak your days.')


def test_today_is_drafted_30_minutes_before_the_day_ends():
    assert daily_watch.evening_at('09:45') == time(18, 30) and daily_watch.day_end('09:45') == time(19)
    assert daily_watch.evening_at('08:45') == time(17, 30) and daily_watch.day_end('08:45') == time(18)
    assert daily_watch.evening_at('09:45', lunch=True) == time(19, 30) and daily_watch.day_end('09:45', lunch=True) == time(20)
    # ACE_DAILY_WATCH_AT is the draft time itself; the day then ends 30 minutes later.
    assert daily_watch.evening_at('09:45', '17:30') == time(17, 30) and daily_watch.day_end('09:45', '17:30') == time(18)
    assert daily_watch.day_end('09:45', '23:45') == time(23, 59)


def test_today_is_reminded_every_15_minutes_until_the_day_ends():
    remind = daily_watch.remind_today
    c, state = FakeClient(['missing']), {}
    assert remind(c, at(TODAY, 18, 40), TODAY, '09:45', state) == []  # 18:30 is the draft's own notice
    assert remind(c, at(TODAY, 18, 45), TODAY, '09:45', state) == [Outcome(TODAY, 'today_empty')]
    assert remind(c, at(TODAY, 18, 50), TODAY, '09:45', state) == []  # once a slot
    c.stored = [TODAY]
    assert remind(c, at(TODAY, 19, 3), TODAY, '09:45', state) == [Outcome(TODAY, 'today_draft')]
    assert remind(c, at(TODAY, 19, 15), TODAY, '09:45', state) == []  # the day has ended
    assert len(calls_named(c, 'check_day')) == 2
    assert message([Outcome(TODAY, 'today_draft')], time(19)) == (
        'You have not filled ACE for today yet; please fill it before you leave (your day ends at 19:00). '
        'The draft is ready: review it and press Fill.')


def test_today_reminders_stop_once_filled_and_wait_while_ace_is_busy():
    remind = daily_watch.remind_today
    c, state = FakeClient(['busy']), {}
    assert remind(c, at(TODAY, 18, 45), TODAY, '09:45', state) == []
    c.checks = ['filled']
    assert remind(c, at(TODAY, 18, 50), TODAY, '09:45', state) == []  # busy spent no slot: read again
    assert remind(c, at(TODAY, 19), TODAY, '09:45', state) == []  # filled: not read again today
    assert len(calls_named(c, 'check_day')) == 2
    # Not on a Sunday, and not for a day this tick already reported.
    assert remind(FakeClient(['missing']), at(date(2026, 12, 6), 18, 45), date(2026, 12, 6), '09:45', {}) == []
    assert remind(FakeClient(['missing']), at(TODAY, 18, 45), TODAY, '09:45', {}, told={TODAY}) == []


def test_a_late_evening_draft_does_not_say_the_day_is_still_on():
    c = FakeClient(['missing'], draft=drafted_result())
    state = new_state()
    out = run_once(c, at(TODAY, 22), TODAY, '09:45', state, 'claude')  # the PC woke at 22:00
    assert out == [Outcome(TODAY, 'drafted')] and item_id('opened', TODAY, TODAY) not in state['done']
    state = new_state()
    out = run_once(FakeClient(['missing'], draft=drafted_result()), at(TODAY, 18, 35), TODAY, '09:45', state, 'claude')
    assert out == [Outcome(TODAY, 'today_drafted')] and item_id('opened', TODAY, TODAY) in state['done']


def test_a_failed_today_read_keeps_the_slot():
    import pytest

    class Broken(FakeClient):
        def check_day(self, day):
            raise RuntimeError('dropped')
    state = {}
    with pytest.raises(RuntimeError):
        daily_watch.remind_today(Broken(['missing']), at(TODAY, 18, 45), TODAY, '09:45', state)
    assert daily_watch.remind_today(FakeClient(['missing']), at(TODAY, 18, 50), TODAY, '09:45', state) == [
        Outcome(TODAY, 'today_empty')]
    # Unreadable ACE spends the slot (one sign-in per slot); a partly filled day is told once.
    state = {}
    assert daily_watch.remind_today(FakeClient([None]), at(TODAY, 18, 45), TODAY, '09:45', state) == []
    assert daily_watch.remind_today(FakeClient(['missing']), at(TODAY, 18, 50), TODAY, '09:45', state) == []
    state = {}
    assert daily_watch.remind_today(FakeClient(['partial']), at(TODAY, 18, 45), TODAY, '09:45', state) == [
        Outcome(TODAY, 'partial')]
    assert daily_watch.remind_today(FakeClient(['partial']), at(TODAY, 19), TODAY, '09:45', state) == []


def test_today_reminders_follow_lunch_and_the_test_override():
    remind = daily_watch.remind_today
    assert remind(FakeClient(['missing']), at(TODAY, 18, 45), TODAY, '09:45', {}, lunch=True) == []  # ends 20:00
    assert remind(FakeClient(['missing']), at(TODAY, 19, 45), TODAY, '09:45', {}, lunch=True) == [
        Outcome(TODAY, 'today_empty')]
    assert remind(FakeClient(['missing']), at(TODAY, 17, 45), TODAY, '09:45', {}, override='17:30') == [
        Outcome(TODAY, 'today_empty')]
