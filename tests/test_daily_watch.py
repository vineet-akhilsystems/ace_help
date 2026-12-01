"""Timing and state decisions of the daily watcher. Pure: no clock, network or browser."""
from datetime import date, datetime, time, timedelta

from backend import daily_watch
from backend.daily_watch import Item, due_items


def at(day, hh, mm=0):
    return datetime.combine(day, time(hh, mm))


def test_shift_end_and_catchup_start():
    assert daily_watch.shift_end('9') == time(18)
    assert daily_watch.shift_end('10') == time(19)
    assert daily_watch.shift_end('10', '17:30') == time(17, 30)
    assert daily_watch.catchup_start('9') == time(8, 15)
    assert daily_watch.catchup_start('10') == time(9, 15)


def evening(items):
    return [i for i in items if i.slot == 'evening']


def test_evening_due_until_midnight_only():
    today = date(2026, 12, 1)
    state = {'done': [], 'tries': {}}
    assert evening(due_items(at(today, 18, 59), today, '10', state)) == []
    expected = [Item('evening:2026-12-01:2026-12-01', 'evening', today)]
    assert evening(due_items(at(today, 19), today, '10', state)) == expected
    assert evening(due_items(at(today, 22, 30), today, '10', state)) == expected
    tomorrow = today + timedelta(days=1)
    assert evening(due_items(at(tomorrow, 0, 30), today, '10', state)) == []
    assert evening(due_items(at(tomorrow, 0, 30), tomorrow, '10', state)) == []


def test_no_evening_on_sunday():
    today = date(2026, 12, 6)
    assert evening(due_items(at(today, 20), today, '10', {'done': [], 'tries': {}})) == []


def test_catchup_days_skip_sunday():
    today = date(2026, 12, 7)
    state = {'done': [], 'tries': {}}
    items = due_items(at(today, 9, 15), today, '10', state)
    assert [i.day for i in items if i.slot == 'catchup'] == [
        date(2026, 12, 3), date(2026, 12, 4), date(2026, 12, 5)]
    assert items[0].id == 'catchup:2026-12-07:2026-12-03'
    assert due_items(at(today, 9, 14), today, '10', state) == []


def test_catchup_before_evening_in_order():
    today = date(2026, 12, 2)
    items = due_items(at(today, 20), today, '10', {'done': [], 'tries': {}})
    assert [i.slot for i in items] == ['catchup'] * 3 + ['evening']


def test_done_and_exhausted_items_are_not_due():
    today = date(2026, 12, 7)
    state = {'done': ['catchup:2026-12-07:2026-12-03'],
             'tries': {'catchup:2026-12-07:2026-12-04': 4, 'catchup:2026-12-07:2026-12-05': 3}}
    items = due_items(at(today, 10), today, '10', state)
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
