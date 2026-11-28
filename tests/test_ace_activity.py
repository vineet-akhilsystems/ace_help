import asyncio
from datetime import date
import pytest
from backend.app_session import PortalError, Session, busy_message, request_stop, should_stop, work
from backend.app_status import StatusScanner


def run(coro):
    return asyncio.run(coro)


def test_work_names_the_job_while_it_runs():
    async def go():
        session = Session()
        assert session.activity is None and busy_message(session) == 'ACE is busy. Try again when it finishes.'
        async with work(session, 'Reading your assigned tickets from ACE'):
            assert session.lock.locked()
            assert session.activity['label'] == 'Reading your assigned tickets from ACE'
            message = busy_message(session)
            assert message.startswith('ACE is busy: Reading your assigned tickets from ACE (since ')
        assert session.activity is None and not session.lock.locked()
    run(go())


def test_stop_is_only_for_the_running_job():
    async def go():
        session = Session()
        assert request_stop(session) is None  # nothing running: nothing to stop
        async with work(session, "Reading the New Task form's lists from ACE"):
            assert request_stop(session) is None and not should_stop(session)  # one step: it cannot be stopped
        async with work(session, 'Filling the timesheet in ACE', stoppable=True):
            assert not should_stop(session)
            assert request_stop(session) == 'Filling the timesheet in ACE'
            assert should_stop(session)
        assert not should_stop(session)  # the next job starts fresh
        async with work(session, 'Checking days in ACE', stoppable=True):
            assert not should_stop(session)
    run(go())


def test_work_also_marks_plain_fake_sessions():
    async def go():
        fake = type('S', (), {'lock': asyncio.Lock()})()
        async with work(fake, 'Creating tickets in ACE'):
            assert fake.activity['label'] == 'Creating tickets in ACE'
        assert fake.activity is None
    run(go())


class FakePortal:
    async def check_date(self, page, day):
        pass

    async def grid(self, page):
        return [{'total': '09:15'}]


class FakeReaderSession(Session):
    async def background(self, path):
        return object()


def test_month_check_waits_for_a_short_ace_job_instead_of_failing(monkeypatch, tmp_path):
    import backend.app_status as status
    monkeypatch.setattr(status, 'CACHE', tmp_path / 'cache.json')
    monkeypatch.setattr(status, 'LEAVE', tmp_path / 'leave.json')
    monkeypatch.setattr(status, 'set_report_date', lambda page, day: asyncio.sleep(0))
    steps = []

    async def go():
        session = FakeReaderSession()
        scanner = StatusScanner(session, FakePortal())

        async def tickets():
            async with work(session, 'Reading your assigned tickets from ACE'):
                await asyncio.sleep(0.2)
        job = asyncio.create_task(tickets())
        await asyncio.sleep(0.05)
        checked = await scanner.scan('2026-11', date(2026, 11, 3), True, lambda *a: steps.append(a))
        await job
        return checked
    assert run(go()) == 2  # 2 and 3 Nov; 1 Nov 2026 is a Sunday
    assert any('Waiting for ACE' in s[0] and 'assigned tickets' in (s[1] or '') for s in steps)


def test_month_check_stops_between_days(monkeypatch, tmp_path):
    import backend.app_status as status
    monkeypatch.setattr(status, 'CACHE', tmp_path / 'cache.json')
    monkeypatch.setattr(status, 'LEAVE', tmp_path / 'leave.json')
    monkeypatch.setattr(status, 'set_report_date', lambda page, day: asyncio.sleep(0))

    async def go():
        session = FakeReaderSession()
        scanner = StatusScanner(session, FakePortal())

        def progress(step, detail=None, icon=None):
            if step.startswith('Checking'):
                request_stop(session)  # the user pressed Stop during the first day
        with pytest.raises(PortalError, match='Stopped'):
            await scanner.scan('2026-11', date(2026, 11, 7), True, progress)
    run(go())
    import json
    assert len(json.loads((tmp_path / 'cache.json').read_text())) == 1  # only the day in progress was finished


def test_busy_message_after_waiting_too_long(monkeypatch, tmp_path):
    import backend.app_status as status
    monkeypatch.setattr(status, 'CACHE', tmp_path / 'cache.json')
    monkeypatch.setattr(status, 'LEAVE', tmp_path / 'leave.json')
    monkeypatch.setattr(status, 'WAIT_SECONDS', 0.1)

    async def go():
        session = FakeReaderSession()
        scanner = StatusScanner(session, FakePortal())
        async with work(session, 'Filling the timesheet in ACE'):
            with pytest.raises(PortalError, match='ACE is busy: Filling the timesheet in ACE'):
                await scanner.scan('2026-11', date(2026, 11, 3), True, lambda *a: None)
            with pytest.raises(PortalError, match='ACE is busy: Filling the timesheet in ACE'):
                await scanner.scan_day(date(2026, 11, 3))
    run(go())


def test_timesheet_fill_stops_between_days_never_inside_one():
    from types import SimpleNamespace
    from backend.app_timesheet import Timesheets

    async def go():
        session = Session()
        portal = Timesheets(session)
        done = []

        async def fill_one(plan, save=False):
            done.append(plan.date)
            request_stop(session)  # the user pressed Stop while the first day was filling
            return {'date': plan.date, 'status': 'filled'}
        portal.fill_one = fill_one
        plans = [SimpleNamespace(date=d) for d in ('2026-11-26', '2026-11-27', '2026-11-28')]
        return done, await portal.fill(plans)
    done, result = run(go())
    assert done == ['2026-11-26']  # the day in progress was finished
    assert result['notStarted'] == ['2026-11-27', '2026-11-28'] and result['stopped'] is True


def test_ticket_creation_stops_between_tickets():
    from backend.app_tasks import TaskCreator

    async def go():
        session = Session()
        creator = TaskCreator(session)

        async def fill_one(i, draft, save, known, match_assignee):
            request_stop(session)
            return {'status': 'saved', 'index': i}
        creator.fill_one = fill_one
        creator.draft_key = lambda draft: id(draft)
        return await creator.fill([object(), object(), object()], save=True)
    result = run(go())
    assert [t['index'] for t in result['tasks']] == [1] and result['notStarted'] == [2, 3] and result['stopped']
