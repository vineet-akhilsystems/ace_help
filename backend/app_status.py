import json
import os
import shutil
import tempfile
import time
from datetime import date, datetime, timedelta, timezone
from backend.app_rules import clock, is_working_day
import asyncio
from backend.app_session import STOPPED, PortalError, busy_message, should_stop, work
from backend.app_timesheet import PATH, set_report_date
from backend.config import RUNTIME

FULL_DAY = 9 * 60
RECENT_DAYS = 5
FILL_EVENTS = ('filled_not_saved', 'interrupted', 'saved')
CACHE = RUNTIME / 'status_cache.json'
LEAVE = RUNTIME / 'leave_days.json'
# A month check started while ACE is reading tickets or form lists waits this long for it instead of failing.
WAIT_SECONDS = 120
# A saved file another program holds for a moment (antivirus, backup, sync on Windows) is tried this often.
RETRIES, RETRY_SECONDS = 5, 0.2


class StoredFileError(OSError):
    """A saved file exists but could not be read, so nothing was changed (saving now would lose what it holds)."""


def saved_minutes(rows):
    total = 0
    for row in rows:
        try:
            hours, mins = map(int, row.get('total', '').split(':'))
            total += hours * 60 + mins
        except ValueError:
            pass
    return total


def month_days(month, today):
    first = datetime.strptime(month, '%Y-%m').date()
    last = min((first.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1), today)
    return [first + timedelta(days=i) for i in range((last - first).days + 1)
            if is_working_day(first + timedelta(days=i))]


def calendar_days(month):
    first = datetime.strptime(month, '%Y-%m').date()
    last = (first.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    return [first + timedelta(days=i) for i in range((last - first).days + 1)]


def local_date(stamp):
    return datetime.fromisoformat(stamp).astimezone(timezone(timedelta(hours=5, minutes=30))).strftime('%d %b')


def classify(day, saved, event, leave, today, error=None, checked_at=None):
    base = {'date': day.isoformat(), 'savedHours': clock(saved) if saved else None, 'checkedAt': checked_at}
    if not is_working_day(day):
        return {**base, 'status': 'weekend', 'reason': 'Sunday off'}
    if day > today:
        return {**base, 'status': 'future', 'reason': 'Not due yet'}
    if leave:
        return {**base, 'status': 'leave', 'reason': 'Marked as leave in this app'}
    if saved is None:
        return {**base, 'status': 'unchecked',
                'reason': f'Could not check ACE: {error}' if error else 'Not checked in ACE yet'}
    if saved >= FULL_DAY:
        return {**base, 'status': 'filled', 'reason': f'Saved {clock(saved)} in ACE'}
    if saved:
        return {**base, 'status': 'partial', 'reason': f'Only {clock(saved)} of 09:00 saved in ACE'}
    if event and event['event'] == 'interrupted':
        return {**base, 'status': 'failed',
                'reason': f"App could not fill it on {local_date(event['at'])}: {event.get('detail') or 'fill was interrupted'}"}
    if event and event['event'] == 'filled_not_saved':
        # An unsaved draft is not an entry: ACE has 0 hours, so the day still needs filling.
        return {**base, 'status': 'missing',
                'reason': f"Nothing saved in ACE (0 hours). The app's draft from {local_date(event['at'])} was never saved"}
    return {**base, 'status': 'missing', 'reason': 'Nothing saved in ACE (0 hours)'}


def dates_to_scan(days, cache, leave, full):
    recent = set(days[-RECENT_DAYS:])
    chosen = []
    for day in days:
        key = day.isoformat()
        if key in leave:
            continue
        entry = cache.get(key)
        if full or day in recent or not entry or 'error' in entry or entry.get('minutes', 0) < FULL_DAY:
            chosen.append(day)
    return chosen


def backup(path):
    return path.with_suffix(path.suffix + '.bak')


def _load(path):
    return json.loads(path.read_text(encoding='utf-8'))


def read_json(path, default, strict=False):
    """The saved value, or `default` when nothing was saved yet. A file another program holds for a moment is tried
    again; a damaged or missing one gives way to its last good copy (.bak, so a deleted file comes back from it). If
    both fail: `default`, or with strict StoredFileError, so a read-modify-write never saves an empty start over the
    data."""
    if not path.exists() and not backup(path).exists():
        return default
    for attempt in range(RETRIES):
        try:
            return _load(path)
        except (FileNotFoundError, ValueError):  # gone or damaged: waiting will not help
            break
        except OSError:  # held by another program (antivirus, backup, sync): try again shortly
            if attempt < RETRIES - 1:
                time.sleep(RETRY_SECONDS)
    try:
        value = _load(backup(path))
        print(f'[status] {path.name} could not be read; using its last good copy', flush=True)
        return value
    except (OSError, ValueError):
        pass
    print(f'[status] {path.name} and its copy could not be read', flush=True)
    if strict:
        raise StoredFileError(f'Could not read {path}, so nothing was changed. Close any program using it and '
                              'try again.')
    return default


def _temp_beside(path):
    """A fresh temp file next to `path` (same folder, so the final replace is atomic; unique, so two writers never
    share one)."""
    handle, name = tempfile.mkstemp(prefix=path.name + '.', suffix='.tmp', dir=path.parent)
    os.close(handle)
    return type(path)(name)


def write_json(path, value):
    """Saves atomically (a crash leaves the old file or the new one, never half of one), keeps the previous good
    version as .bak, and retries while Windows reports the file in use."""
    path.parent.mkdir(exist_ok=True)
    temp = copy = None
    try:
        temp = _temp_beside(path)
        temp.write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding='utf-8')
        try:
            _load(path)
            copy = _temp_beside(path)
            shutil.copyfile(path, copy)
            copy.replace(backup(path))  # whole or not at all, like the file itself
        except (OSError, ValueError):  # no file yet, or a damaged one that must not replace the last good copy
            pass
        for attempt in range(RETRIES):
            try:
                temp.replace(path)
                return
            except PermissionError:
                if attempt == RETRIES - 1:
                    raise
                time.sleep(RETRY_SECONDS)
    finally:  # a temp file left by a failure must not pile up in runtime/
        for leftover in (temp, copy):
            if leftover is not None:
                leftover.unlink(missing_ok=True)


def read_audit(path=None):
    latest = {}
    try:
        lines = (path or RUNTIME / 'audit.jsonl').read_text(encoding='utf-8').splitlines()
    except OSError:
        return latest
    for line in lines:
        try:
            record = json.loads(line)
        except ValueError:
            continue
        day = (record.get('plan') or {}).get('date')
        if day and record.get('event') in FILL_EVENTS:
            if day not in latest or record['at'] >= latest[day]['at']:
                latest[day] = record
    return latest


def failed_check(previous, error, stamp):
    """The cache entry after a failed ACE read: the last good reading stays (a filled day stays filled) with the
    error noted, so the next check tries the day again."""
    if previous and 'minutes' in previous:
        kept = {k: previous[k] for k in ('minutes', 'rows', 'checkedAt') if k in previous}
        return {**kept, 'error': error, 'errorAt': stamp}
    return {'error': error, 'checkedAt': stamp}


def leave_days(strict=False):
    return set(read_json(LEAVE, [], strict))


def set_leave(day, on):
    days = leave_days(strict=True)
    days.add(day) if on else days.discard(day)
    write_json(LEAVE, sorted(days))


def month_status(month, today):
    cache, audit, leave = read_json(CACHE, {}), read_audit(), leave_days()
    days = []
    for day in calendar_days(month):
        key = day.isoformat()
        entry, event = cache.get(key, {}), audit.get(key)
        if event and event['event'] == 'saved' and event['at'] > (entry.get('checkedAt') or ''):
            # The app saved this day after the last ACE check and confirmed the rows: no new check is needed.
            entry = {'minutes': saved_minutes(event.get('observedRows') or []), 'checkedAt': event['at']}
        days.append(classify(day, entry.get('minutes'), event, key in leave, today,
                             entry.get('error'), entry.get('checkedAt')))
    counted = [d for d in days if d['status'] not in ('weekend', 'future')]
    counts = {s: sum(d['status'] == s for d in counted)
              for s in ('filled', 'partial', 'missing', 'failed', 'unchecked', 'leave')}
    checked = [d['checkedAt'] for d in days if d['checkedAt']]
    return {'month': month, 'today': today.isoformat(), 'days': days, 'counts': counts,
            'workingDays': len(counted), 'lastChecked': max(checked) if checked else None}


class StatusScanner:
    def __init__(self, session, portal):
        self.session = session
        self.portal = portal

    async def scan_day(self, day):
        if self.session.lock.locked():
            raise PortalError(busy_message(self.session))
        async with work(self.session, f'Checking {day.strftime("%d %b")} in ACE'):
            page = await self.session.background(PATH)
            await set_report_date(page, day.isoformat())
            await self.portal.check_date(page, day.isoformat())
            rows = await self.portal.grid(page)
            entry = {'minutes': saved_minutes(rows), 'rows': len(rows),
                     'checkedAt': datetime.now(timezone.utc).isoformat()}
            cache = read_json(CACHE, {}, strict=True)
            cache[day.isoformat()] = entry
            write_json(CACHE, cache)
            return classify(day, entry['minutes'], read_audit().get(day.isoformat()),
                            day.isoformat() in leave_days(), day, checked_at=entry['checkedAt'])

    async def scan(self, month, today, full, on_progress):
        days = dates_to_scan(month_days(month, today), read_json(CACHE, {}), leave_days(), full)
        if not days:
            return 0
        await self.wait_for_ace(on_progress)
        async with work(self.session, f'Checking {len(days)} day(s) of the month in ACE', stoppable=True):
            page = await self.session.background(PATH)
            for i, day in enumerate(days, start=1):
                if should_stop(self.session):
                    raise PortalError(STOPPED)
                on_progress(f'Checking {day.strftime("%a %d %b")}', f'{i} of {len(days)}', 'search')
                stamp = datetime.now(timezone.utc).isoformat()
                try:
                    await set_report_date(page, day.isoformat())
                    await self.portal.check_date(page, day.isoformat())
                    rows = await self.portal.grid(page)
                    entry = {'minutes': saved_minutes(rows), 'rows': len(rows), 'checkedAt': stamp}
                except PortalError as exc:
                    entry = None
                    error = str(exc)
                cache = read_json(CACHE, {}, strict=True)
                if entry is None:
                    entry = failed_check(cache.get(day.isoformat()), error, stamp)
                cache[day.isoformat()] = entry
                write_json(CACHE, cache)
                if 'error' in entry:
                    on_progress(f'Could not read {day.strftime("%d %b")}', entry['error'], 'warn')
        return len(days)

    async def wait_for_ace(self, on_progress):
        """Wait up to WAIT_SECONDS for the job holding ACE (often the ticket list loading at start-up)."""
        if not self.session.lock.locked():
            return
        on_progress('Waiting for ACE to finish another job', busy_message(self.session), 'clock')
        waited = 0.0
        while self.session.lock.locked():
            if waited >= WAIT_SECONDS:
                raise PortalError(busy_message(self.session))
            await asyncio.sleep(0.05)
            waited += 0.05
