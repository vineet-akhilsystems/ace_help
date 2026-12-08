from datetime import date
from backend.app_status import classify, dates_to_scan, month_days, saved_minutes

FULL = [{'total': '02:55'}, {'total': '02:55'}, {'total': '02:55'}, {'total': '00:30'}, {'total': '00:15'}]
TODAY = date(2026, 9, 29)


def test_saved_minutes_sums_total_column():
    assert saved_minutes(FULL) == 570
    assert saved_minutes([{'total': ''}, {'total': 'bad'}]) == 0


def test_full_day_is_filled():
    result = classify(date(2026, 9, 22), 570, None, False, TODAY)
    assert result['status'] == 'filled' and result['savedHours'] == '09:30'


def test_zero_hours_is_not_filled():
    assert classify(date(2026, 9, 21), 0, None, False, TODAY)['status'] == 'missing'


def test_under_nine_hours_needs_attention():
    result = classify(date(2026, 9, 21), 350, None, False, TODAY)
    assert result['status'] == 'partial' and '05:50' in result['reason']


def test_unsaved_app_draft_is_still_missing():
    # ACE has 0 hours; an old unsaved draft must not look like an existing entry.
    event = {'event': 'filled_not_saved', 'at': '2026-09-21T12:00:00+00:00'}
    result = classify(date(2026, 9, 21), 0, event, False, TODAY)
    assert result['status'] == 'missing' and 'never saved' in result['reason']


def test_interrupted_fill_is_failed():
    event = {'event': 'interrupted', 'at': '2026-09-21T12:00:00+00:00', 'detail': 'ACE grid structure changed.'}
    result = classify(date(2026, 9, 21), 0, event, False, TODAY)
    assert result['status'] == 'failed' and 'grid structure' in result['reason']


def test_saved_rows_beat_old_audit_problems():
    event = {'event': 'interrupted', 'at': '2026-09-21T12:00:00+00:00', 'detail': 'x'}
    assert classify(date(2026, 9, 21), 570, event, False, TODAY)['status'] == 'filled'


def test_leave_weekend_and_future():
    assert classify(date(2026, 9, 21), 0, None, True, TODAY)['status'] == 'leave'
    assert classify(date(2026, 9, 26), 0, None, False, TODAY)['status'] == 'missing'
    assert classify(date(2026, 9, 27), 0, None, False, TODAY)['status'] == 'weekend'
    assert classify(date(2026, 9, 30), 0, None, False, TODAY)['status'] == 'future'


def test_month_days_stop_at_today():
    days = month_days('2026-09', TODAY)
    assert days[0] == date(2026, 9, 1) and days[-1] == TODAY
    assert date(2026, 9, 26) in days and all(d.weekday() < 6 for d in days)
    assert month_days('2026-10', TODAY) == []


def test_refresh_skips_old_green_days_only():
    days = month_days('2026-09', TODAY)
    cache = {d.isoformat(): {'minutes': 570, 'rows': 5} for d in days}
    cache['2026-09-02'] = {'minutes': 0, 'rows': 0}
    cache['2026-09-04'] = {'error': 'grid missing'}
    del cache['2026-09-07']
    leave = {'2026-09-03'}
    chosen = dates_to_scan(days, cache, leave, full=False)
    assert date(2026, 9, 1) not in chosen and date(2026, 9, 3) not in chosen
    assert {date(2026, 9, 2), date(2026, 9, 4), date(2026, 9, 7)} <= set(chosen)
    assert days[-5:] == chosen[-5:]
    assert dates_to_scan(days, cache, leave, full=True) == [d for d in days if d != date(2026, 9, 3)]


def test_scan_error_is_not_checked():
    result = classify(date(2026, 9, 21), None, None, False, TODAY, error='Unexpected ACE grid columns.')
    assert result['status'] == 'unchecked' and 'Unexpected' in result['reason']
    assert classify(date(2026, 9, 21), None, None, False, TODAY)['status'] == 'unchecked'


def test_read_audit_keeps_latest_fill_event(tmp_path):
    import json
    from backend.app_status import read_audit
    log = tmp_path / 'audit.jsonl'
    lines = [{'at': '2026-09-21T10:00:00+00:00', 'event': 'interrupted', 'plan': {'date': '2026-09-21'}, 'detail': 'x'},
             {'at': '2026-09-21T11:00:00+00:00', 'event': 'row_verified', 'plan': {'date': '2026-09-21'}},
             {'at': '2026-09-21T12:00:00+00:00', 'event': 'filled_not_saved', 'plan': {'date': '2026-09-21'}},
             {'at': '2026-09-21T12:00:00+00:00', 'event': 'task_filled_not_saved', 'task': {}}]
    log.write_text('\n'.join(json.dumps(l) for l in lines) + '\nnot json\n', encoding='utf-8')
    assert read_audit(log) == {'2026-09-21': lines[2]}


def test_zero_hour_ace_auto_rows_are_ignored():
    from backend.app_timesheet import parse_grid
    auto = ['1', 'Augastam (New Product)', 'Bug', 'Augastam ai', 'Office', '"ASPL-169999" In the API', '11:57PM', '11:57PM', '00:00', 'Edit', 'Remove']
    real = ['1', 'Augastam (New Product)', 'New Requirement', 'Augastam ai', 'Office', 'Fixed bugs', '10:00AM', '7:30PM', '09:30', 'Edit', 'Remove']
    assert parse_grid([auto]) == []
    rows = parse_grid([real, auto])
    assert len(rows) == 1 and rows[0]['start'] == '10:00' and rows[0]['end'] == '19:30'


def test_day_the_app_saved_shows_filled_without_a_new_ace_check(tmp_path, monkeypatch):
    import json
    from backend import app_status
    monkeypatch.setattr(app_status, 'RUNTIME', tmp_path)
    monkeypatch.setattr(app_status, 'CACHE', tmp_path / 'status_cache.json')
    monkeypatch.setattr(app_status, 'LEAVE', tmp_path / 'leave_days.json')
    # The last ACE check (morning) saw 0 hours on both days; later the app saved 22 Sep and only filled 23 Sep.
    app_status.write_json(app_status.CACHE, {
        '2026-09-22': {'minutes': 0, 'rows': 0, 'checkedAt': '2026-09-29T04:00:00+00:00'},
        '2026-09-23': {'minutes': 0, 'rows': 0, 'checkedAt': '2026-09-29T04:00:00+00:00'}})
    events = [{'at': '2026-09-29T06:00:00+00:00', 'event': 'saved', 'plan': {'date': '2026-09-22'},
               'observedRows': FULL},
              {'at': '2026-09-29T06:05:00+00:00', 'event': 'filled_not_saved', 'plan': {'date': '2026-09-23'},
               'observedRows': FULL},
              # An app save older than the last ACE check does not override what ACE showed.
              {'at': '2026-09-29T03:00:00+00:00', 'event': 'saved', 'plan': {'date': '2026-09-21'},
               'observedRows': FULL}]
    app_status.write_json(app_status.CACHE, {**json.loads(app_status.CACHE.read_text(encoding='utf-8')),
                                             '2026-09-21': {'minutes': 0, 'rows': 0,
                                                            'checkedAt': '2026-09-29T04:00:00+00:00'}})
    (tmp_path / 'audit.jsonl').write_text('\n'.join(json.dumps(e) for e in events), encoding='utf-8')
    days = {d['date']: d for d in app_status.month_status('2026-09', TODAY)['days']}
    assert days['2026-09-22']['status'] == 'filled' and days['2026-09-22']['savedHours'] == '09:30'
    assert days['2026-09-23']['status'] == 'missing'
    assert days['2026-09-21']['status'] == 'missing'


# Saved leave and filled days must survive a refresh, a restart and a file Windows briefly locks (antivirus) or that
# was damaged: a failed read must never be saved back as an empty start.
import json

import pytest


@pytest.fixture
def stored(tmp_path, monkeypatch):
    from backend import app_status
    monkeypatch.setattr(app_status, 'RUNTIME', tmp_path)
    monkeypatch.setattr(app_status, 'CACHE', tmp_path / 'status_cache.json')
    monkeypatch.setattr(app_status, 'LEAVE', tmp_path / 'leave_days.json')
    monkeypatch.setattr(app_status, 'RETRY_SECONDS', 0)
    return app_status


def test_leave_survives_a_reload(stored):
    stored.set_leave('2026-11-02', True)
    stored.set_leave('2026-11-03', True)
    assert stored.leave_days() == {'2026-11-02', '2026-11-03'}
    assert [d['status'] for d in stored.month_status('2026-11', date(2026, 11, 30))['days']
            if d['date'] in ('2026-11-02', '2026-11-03')] == ['leave', 'leave']


def test_unreadable_leave_file_is_never_overwritten_with_one_day(stored, monkeypatch):
    stored.set_leave('2026-11-02', True)
    stored.set_leave('2026-11-03', True)
    real = type(stored.LEAVE).read_text

    def locked(path, *a, **kw):
        if path.name.startswith('leave_days'):
            raise PermissionError('in use by another process')
        return real(path, *a, **kw)
    monkeypatch.setattr(type(stored.LEAVE), 'read_text', locked)
    with pytest.raises(stored.StoredFileError):
        stored.set_leave('2026-11-04', True)
    monkeypatch.setattr(type(stored.LEAVE), 'read_text', real)
    assert stored.leave_days() == {'2026-11-02', '2026-11-03'}


def test_a_damaged_file_falls_back_to_the_last_good_copy(stored):
    stored.set_leave('2026-11-02', True)
    stored.set_leave('2026-11-03', True)  # the copy before this write holds 2026-11-02
    stored.LEAVE.write_text('{"half', encoding='utf-8')
    assert stored.leave_days() == {'2026-11-02'}
    stored.set_leave('2026-11-04', True)
    assert stored.leave_days() == {'2026-11-02', '2026-11-04'}


def test_a_locked_file_is_replaced_after_a_retry(stored, monkeypatch):
    stored.set_leave('2026-11-02', True)
    real, calls = type(stored.LEAVE).replace, []

    def busy_once(path, target):
        calls.append(path)
        if len(calls) == 1:
            raise PermissionError('in use by another process')
        return real(path, target)
    monkeypatch.setattr(type(stored.LEAVE), 'replace', busy_once)
    stored.set_leave('2026-11-03', True)
    assert len(calls) == 2 and stored.leave_days() == {'2026-11-02', '2026-11-03'}


def test_a_failed_ace_read_keeps_a_filled_day_filled(stored):
    good = {'minutes': 570, 'rows': 5, 'checkedAt': '2026-11-03T12:00:00+00:00'}
    entry = stored.failed_check(good, 'Session expired', '2026-11-04T09:00:00+00:00')
    assert entry['minutes'] == 570 and entry['checkedAt'] == good['checkedAt'] and entry['error'] == 'Session expired'
    stored.write_json(stored.CACHE, {'2026-11-03': entry})
    day = next(d for d in stored.month_status('2026-11', date(2026, 11, 30))['days'] if d['date'] == '2026-11-03')
    assert day['status'] == 'filled'
    assert stored.dates_to_scan([date(2026, 11, 3)], {'2026-11-03': entry}, set(), False) == [date(2026, 11, 3)]
    assert stored.failed_check(None, 'Session expired', 'T') == {'error': 'Session expired', 'checkedAt': 'T'}


def test_scan_keeps_the_last_good_reading_when_ace_fails(stored, monkeypatch):
    import asyncio
    from contextlib import asynccontextmanager
    from backend.app_session import PortalError
    stored.write_json(stored.CACHE, {'2026-11-03': {'minutes': 570, 'rows': 5, 'checkedAt': 'earlier'}})

    class Lock:
        def locked(self):
            return False

    class Session:
        lock = Lock()

        async def background(self, path):
            return object()

    class Portal:
        async def check_date(self, page, day):
            raise PortalError('Session expired')

    @asynccontextmanager
    async def no_work(*a, **kw):
        yield

    scanner = stored.StatusScanner(Session(), Portal())
    monkeypatch.setattr(stored, 'work', no_work)
    monkeypatch.setattr(stored, 'set_report_date', lambda page, day: asyncio.sleep(0))
    asyncio.run(scanner.scan('2026-11', date(2026, 11, 3), True, lambda *a: None))
    cache = json.loads(stored.CACHE.read_text(encoding='utf-8'))
    assert cache['2026-11-03']['minutes'] == 570 and cache['2026-11-03']['error'] == 'Session expired'


def test_writes_leave_no_temp_files_and_a_damaged_file_is_not_retried(stored, monkeypatch):
    for day in ('2026-11-02', '2026-11-03', '2026-11-04'):
        stored.set_leave(day, True)
    assert sorted(p.name for p in stored.LEAVE.parent.iterdir()) == ['leave_days.json', 'leave_days.json.bak']
    stored.LEAVE.write_text('{"half', encoding='utf-8')
    monkeypatch.setattr(stored, 'RETRY_SECONDS', 60)  # a retry would hang the test: damage must not be retried
    assert stored.leave_days() == {'2026-11-02', '2026-11-03'}


def test_a_failed_replace_leaves_no_temp_file(stored, monkeypatch):
    stored.set_leave('2026-11-02', True)
    monkeypatch.setattr(type(stored.LEAVE), 'replace', lambda path, target: (_ for _ in ()).throw(PermissionError('x')))
    with pytest.raises(PermissionError):
        stored.set_leave('2026-11-03', True)
    assert not [p for p in stored.LEAVE.parent.iterdir() if p.suffix == '.tmp']
