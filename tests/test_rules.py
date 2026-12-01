from datetime import date
import pytest
from pydantic import ValidationError
from backend import app_rules
from backend.app_rules import (allocate, allocate_natural, lunch_time, shift_window, start_setting, with_lunch,
                               workplace, working_dates, minutes)
from backend.app_models import DayPlan, Task, Ticket
from backend.app_timesheet import parse_grid, prefix_matches
from backend.app_session import PortalError
from backend.services.planner import explicit_ticket


def plan():
    return DayPlan(date=date(2026, 9, 23), workplace='Office', totalHours='09:15',
                   tasks=[Task(description='Updated documentation.', start='09:45', end='19:00')])


@pytest.mark.parametrize('count', [1, 2, 3, 7, 17, 40])
def test_even_allocation(count):
    rows = allocate([None] * count)
    assert rows[0][0] == '09:45' and rows[-1][1] == '19:00'
    assert all(left[1] == right[0] for left, right in zip(rows, rows[1:]))
    lengths = [minutes(end) - minutes(start) for start, end in rows]
    assert max(lengths) - min(lengths) <= 1


def test_explicit_durations_and_padding():
    assert allocate([120, 180]) == [('09:45', '11:45'), ('11:45', '19:00')]
    assert allocate([120, None, 60]) == [('09:45', '11:45'), ('11:45', '18:00'), ('18:00', '19:00')]
    assert allocate([560]) == [('09:45', '19:05')]
    assert allocate([558, None])[-1][1] == '19:04'


@pytest.mark.parametrize('count', [1, 2, 3, 4, 5, 6, 7])
def test_allocate_natural_realistic_blocks(count):
    rows = allocate_natural([None] * count)
    assert rows[0][0] == '09:45' and rows[-1][1] == '19:00'
    assert all(left[1] == right[0] for left, right in zip(rows, rows[1:]))
    lengths = [minutes(end) - minutes(start) for start, end in rows]
    assert sum(lengths) == 555
    assert all(l % 15 == 0 for l in lengths)
    for start, end in rows:
        assert minutes(start) % 15 == 0
        assert minutes(end) % 15 == 0
    if count == 5:
        assert 114 not in lengths
        assert len(set(lengths)) > 1


def test_allocate_natural_with_task_descriptions():
    descriptions = [
        'Investigated and resolved software bugs related to the patient visit summary.',
        'Reviewed the discharge summary API data to identify errors, which were subsequently corrected by Amit.',
        'Mentored and provided technical guidance to intern Harsh Tiagi.',
        'Met with the intern to discuss product features, AI capabilities, and other project details.',
        'Gathered feedback and insights from Satyendra regarding the analytic dashboard and initiated work on the unassigned ticket.'
    ]
    rows = allocate_natural([None] * 5, descriptions)
    assert rows[0][0] == '09:45' and rows[-1][1] == '19:00'
    lengths = [minutes(end) - minutes(start) for start, end in rows]
    assert sum(lengths) == 555
    assert all(l % 15 == 0 for l in lengths)
    assert 114 not in lengths
    assert lengths[0] > lengths[2]


@pytest.mark.parametrize('durations', [[], [0], [-1], [570], [569, None], [1.5], [None]*41, [True]])
def test_reject_impossible_allocation(durations):
    with pytest.raises(ValueError): allocate(durations)


def test_weekday_rules():
    assert workplace(date(2026, 9, 25)) == 'Home'
    assert workplace(date(2026, 9, 26)) == 'Office'
    assert working_dates(date(2026,9,25), date(2026,9,28)) == [date(2026,9,25),date(2026,9,26),date(2026,9,28)]


@pytest.mark.parametrize('changes', [
    {'workplace':'Home'}, {'totalHours':'08:00'},
    {'tasks':[{'description':'x','start':'09:45','end':'18:44'}]},
    {'tasks':[{'description':'x','start':'09:45','end':'19:31'}]},
    {'tasks':[{'description':'x','start':'09:44','end':'19:15'}]},
    {'tasks':[{'description':'x','start':'10:01','end':'19:15'}]},
    {'tasks':[{'description':'x','start':'09:45','end':'19:15','taskName':'Bug'}]},
    {'tasks':[{'description':' '*5,'start':'09:45','end':'19:15'}]},
    {'tasks':[{'description':'x'*501,'start':'09:45','end':'19:15'}]},
    {'tasks':[{'description':'Missing prefix','start':'09:45','end':'19:15','ticket':'ASPL-169999'}]},
    {'tasks':[{'description':'x','start':'09:45','end':'12:00'}, {'description':'y','start':'12:01','end':'19:15'}]},
])
def test_fill_validation(changes):
    payload = plan().model_dump()
    payload.update(changes)
    with pytest.raises(ValidationError): DayPlan.model_validate(payload)


def shift9_plan(start='08:45', end='18:00'):
    return DayPlan(date=date(2026, 9, 23), workplace='Office', totalHours='09:15',
                   tasks=[Task(description='Updated documentation.', start=start, end=end)])


def test_shift_9_starts_the_day_at_0845(monkeypatch):
    monkeypatch.setenv('ACE_SHIFT', '9')
    assert allocate([120, 180]) == [('08:45', '10:45'), ('10:45', '18:00')]
    assert allocate_natural([None] * 3)[0][0] == '08:45'
    shift9_plan()
    with pytest.raises(ValidationError, match='between 08:45 and 09:00'):
        shift9_plan('09:45', '19:00')


def test_default_and_shift_10_keep_0945(monkeypatch):
    monkeypatch.setenv('ACE_SHIFT', '10')
    assert allocate([120, 180])[0][0] == '09:45'
    with pytest.raises(ValidationError, match='between 09:45 and 10:00'):
        shift9_plan()
    monkeypatch.setenv('ACE_SHIFT', '10')
    assert allocate([120, 180])[0][0] == '09:45'
    monkeypatch.setenv('ACE_SHIFT', 'junk')
    assert allocate([120, 180])[0][0] == '09:45'


def test_placeholder_and_partial_existing_rows():
    assert parse_grid([['1'] + [''] * 8 + ['Edit', 'Remove']]) == []
    assert len(parse_grid([['1','Existing client'] + ['']*7 + ['Edit','Remove']])) == 1
    with pytest.raises(PortalError): parse_grid([['unexpected']])


def test_resume_requires_exact_prefix():
    expected = [{'description':'first','start':'09:45'}, {'description':'second','start':'12:00'}]
    assert prefix_matches([expected[0]], expected)
    assert not prefix_matches([expected[1]], expected)
    assert not prefix_matches(expected + [expected[0]], expected)


def test_ticket_validation_and_spoken_digits():
    tickets = [Ticket(ticket='ASPL-169999', description='fix'), Ticket(ticket='ASPL-169209', description='change')]
    assert explicit_ticket('Fixed 169999', tickets) == 'ASPL-169999'
    assert explicit_ticket('one six nine nine nine nine', tickets) == 'ASPL-169999'
    assert explicit_ticket('ASPL-999999', tickets) is None
    assert explicit_ticket('169999 and 169209', tickets) is None


def test_task_fields_default_to_the_persons_settings(monkeypatch):
    task = Task(description='Updated documentation.', start='09:45', end='19:00')
    assert (task.client, task.module, task.taskName) == ('Augastam (New Product)', 'Augastam ai', 'New Requirement')
    monkeypatch.setenv('ACE_TS_CLIENT', 'Akhil HR')
    monkeypatch.setenv('ACE_TS_MODULE', 'Recruitment')
    monkeypatch.setenv('ACE_TS_TASKNAME', 'Conduct Interview')
    task = Task(description='Interviewed two candidates.', start='09:45', end='19:00')
    assert (task.client, task.module, task.taskName) == ('Akhil HR', 'Recruitment', 'Conduct Interview')


def test_a_bad_saved_task_name_falls_back_to_new_requirement(monkeypatch):
    monkeypatch.setenv('ACE_TS_TASKNAME', 'Cooking')
    assert Task(description='Updated documentation.', start='09:45', end='19:00').taskName == 'New Requirement'


def test_task_name_must_be_an_ace_timesheet_task_name():
    assert Task(description='Interviewed.', start='09:45', end='19:00', taskName='Conduct Interview').taskName \
        == 'Conduct Interview'
    with pytest.raises(ValidationError):
        Task(description='Interviewed.', start='09:45', end='19:00', taskName='Cooking')
    with pytest.raises(ValidationError):
        Task(description='Interviewed.', start='09:45', end='19:00', client='')



def plan_rows(*rows):
    tasks = [Task(description='Did work.', start=s, end=e) for s, e in rows]
    worked = sum(minutes(e) - minutes(s) for s, e in rows)
    return DayPlan(date=date(2026, 9, 23), workplace='Office', totalHours=f'{worked // 60:02d}:{worked % 60:02d}',
                   tasks=tasks)


def test_start_setting_defaults_from_shift(monkeypatch):
    monkeypatch.delenv('ACE_START', raising=False)
    monkeypatch.setenv('ACE_SHIFT', '9')
    assert start_setting() == 525
    monkeypatch.setenv('ACE_SHIFT', '10')
    assert start_setting() == 585
    monkeypatch.setenv('ACE_START', '08:30')
    assert start_setting() == 510
    for bad in ('junk', '06:00', '12:30'):
        monkeypatch.setenv('ACE_START', bad)
        assert start_setting() == 585


def test_window_with_pc_start(monkeypatch):
    monkeypatch.setenv('ACE_START_FROM_PC', '1')
    assert shift_window() == (420, 735)
    monkeypatch.setenv('ACE_START_FROM_PC', '0')
    assert shift_window() == (585, 600)


def test_day_start_uses_the_recorded_time(monkeypatch):
    tmp_path = app_rules.DAY_START_FILE.parent
    monkeypatch.setenv('ACE_START_FROM_PC', '1')
    assert app_rules.day_start(date(2026, 9, 23)) == 585
    (tmp_path / 'day_start.json').write_text('{"2026-09-23": "08:05"}')
    assert app_rules.day_start(date(2026, 9, 23)) == 485
    for bad in ('06:30', '12:30', 'junk'):
        (tmp_path / 'day_start.json').write_text('{"2026-09-23": "%s"}' % bad)
        assert app_rules.day_start(date(2026, 9, 23)) == 585
    (tmp_path / 'day_start.json').write_text('{"2026-09-23": "08:05"}')
    monkeypatch.setenv('ACE_START_FROM_PC', '0')
    assert app_rules.day_start(date(2026, 9, 23)) == 585


def test_lunch_time_setting(monkeypatch):
    for value, expected in (('13:00', 780), ('off', None), ('11:45', None), ('13:10', None), ('junk', None)):
        monkeypatch.setenv('ACE_LUNCH', value)
        assert lunch_time() == expected
    monkeypatch.delenv('ACE_LUNCH')
    assert lunch_time() is None


def test_lunch_off_keeps_rows_contiguous():
    rows = [('09:45', '12:00'), ('12:00', '19:00')]
    assert with_lunch(rows, None) == [(0, '09:45', '12:00'), (1, '12:00', '19:00')]


def test_lunch_goes_at_the_nearest_boundary():
    rows = [('09:45', '11:45'), ('11:45', '13:15'), ('13:15', '15:30'), ('15:30', '19:00')]
    assert with_lunch(rows, 780) == [(0, '09:45', '11:45'), (1, '11:45', '13:15'),
                                     (2, '14:15', '16:30'), (3, '16:30', '20:00')]


def test_lunch_splits_a_task_without_a_boundary():
    assert with_lunch([('09:45', '19:00')], 780) == [(0, '09:45', '13:00'), (0, '14:00', '20:00')]
    rows = [('09:45', '10:45'), ('10:45', '19:00')]
    assert with_lunch(rows, 780) == [(0, '09:45', '10:45'), (1, '10:45', '13:00'), (1, '14:00', '20:00')]


def test_validate_day_gap_rules():
    plan_rows(('09:45', '19:00'))
    plan_rows(('09:45', '13:00'), ('13:45', '19:30'))
    plan_rows(('09:45', '13:00'), ('14:00', '20:00'))
    with pytest.raises(ValidationError, match='gap'):
        plan_rows(('09:45', '10:00'), ('11:00', '20:00'))
    with pytest.raises(ValidationError, match='one gap'):
        plan_rows(('09:45', '12:00'), ('12:30', '14:00'), ('14:30', '19:00'))
    with pytest.raises(ValidationError, match='gap'):
        plan_rows(('09:45', '12:00'), ('13:30', '19:30'))
    with pytest.raises(ValidationError, match='Total hours'):
        plan_rows(('09:45', '13:00'), ('14:00', '17:00'))


def test_validate_day_gap_edges():
    plan_rows(('09:45', '13:00'), ('13:30', '19:15'))            # 30-minute gap
    with pytest.raises(ValidationError, match='gap'):
        plan_rows(('09:45', '13:00'), ('13:29', '19:14'))        # 29 minutes
    with pytest.raises(ValidationError, match='gap'):
        plan_rows(('09:45', '14:01'), ('15:01', '19:00'))        # ends 15:01
    with pytest.raises(ValidationError, match='gap'):
        plan_rows(('09:45', '11:59'), ('12:44', '19:00'))        # starts 11:59
    with pytest.raises(ValidationError, match='overlap'):
        plan_rows(('09:45', '13:00'), ('12:45', '19:00'))


def test_lunch_split_fixed_durations_do_not_warn(monkeypatch):
    from backend.services import planner
    monkeypatch.setenv('ACE_LUNCH', '13:00')
    import hashlib
    day = date(2026, 9, 23)
    target = 540 + int.from_bytes(hashlib.sha256(day.isoformat().encode()).digest()[:2], 'big') % 30
    items = [planner.PlannedItem(description='Fixed one.', durationMinutes=300),
             planner.PlannedItem(description='Fixed two.', durationMinutes=target - 300)]
    warnings = []
    plan = planner.build_day_plan(day, items, warnings)
    assert len(plan.tasks) == 3 and not warnings


def test_build_day_plan_with_lunch(monkeypatch):
    from backend.services import planner
    monkeypatch.setenv('ACE_LUNCH', '13:00')
    items = [planner.PlannedItem(description='I fixed the vitals template for doctors.', ticket='ASPL-172905')]
    plan = planner.build_day_plan(date(2026, 9, 23), items, [])
    assert len(plan.tasks) == 2 and all(t.description.startswith('[ASPL-172905] ') for t in plan.tasks)
    assert plan.totalHours.startswith('09:')
    assert plan.tasks[0].end == '13:00' and plan.tasks[1].start == '14:00'


def test_record_day_start_rounds_up_and_clamps():
    from datetime import datetime
    import json
    for hh, mm, expected in ((11, 58, '12:00'), (6, 10, '07:00'), (9, 21, '09:25'), (14, 3, '12:00')):
        app_rules.DAY_START_FILE.unlink(missing_ok=True)
        app_rules.record_day_start(datetime(2026, 12, 1, hh, mm))
        assert json.loads(app_rules.DAY_START_FILE.read_text()) == {'2026-12-01': expected}
    app_rules.DAY_START_FILE.unlink(missing_ok=True)
    app_rules.record_day_start(datetime(2026, 12, 1, 4, 30))
    assert not app_rules.DAY_START_FILE.exists()


def test_record_day_start_keeps_the_first_time():
    from datetime import datetime
    import json
    app_rules.record_day_start(datetime(2026, 12, 1, 8, 2))
    app_rules.record_day_start(datetime(2026, 12, 1, 9, 40))
    assert json.loads(app_rules.DAY_START_FILE.read_text()) == {'2026-12-01': '08:05'}
    app_rules.DAY_START_FILE.write_text('not json')
    app_rules.record_day_start(datetime(2026, 12, 1, 8, 2))
    assert json.loads(app_rules.DAY_START_FILE.read_text()) == {'2026-12-01': '08:05'}


def test_record_day_start_drops_old_days():
    from datetime import datetime
    import json
    app_rules.DAY_START_FILE.write_text(json.dumps({'2026-10-01': '09:00', '2026-11-05': '09:10'}))
    app_rules.record_day_start(datetime(2026, 12, 1, 9, 0))
    assert json.loads(app_rules.DAY_START_FILE.read_text()) == {'2026-11-05': '09:10', '2026-12-01': '09:00'}


def test_record_day_start_replaces_a_file_that_is_not_a_dict():
    from datetime import datetime
    import json
    app_rules.DAY_START_FILE.write_text('[]')
    app_rules.record_day_start(datetime(2026, 12, 1, 9, 0))
    assert json.loads(app_rules.DAY_START_FILE.read_text()) == {'2026-12-01': '09:00'}


def test_record_day_start_lets_a_write_error_through(tmp_path):
    from datetime import datetime
    with pytest.raises(OSError):
        app_rules.record_day_start(datetime(2026, 12, 1, 9, 0), tmp_path / 'missing' / 'day_start.json')
