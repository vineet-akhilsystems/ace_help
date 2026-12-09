"""When the daily watcher drafts a timesheet: which days are due now, and what was already tried.

Pure decisions only (no network, browser or clock); the launcher thread calls these every tick.
"""
import http.client
import json
import urllib.error
import urllib.request
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import NamedTuple

from . import app_rules
from .config import RUNTIME

MAX_TRIES = 4
TICK = 300
FIRST_TICK = 60
CATCHUP_DAYS = 3
KEEP_DAYS = 14
FILL_BY = time(11, 0)  # a past day should be in ACE by this time the next working morning (asked 2026-12-08)
TODAY_LEAD = 30  # today is drafted this long before the day ends, to be filled before leaving (asked 2026-12-09)
TODAY_REMIND_EVERY = 15  # then a reminder every 15 minutes until the day ends while today is still empty in ACE
IN_USE_NOTICE_MINUTES = 60  # a day the user still has open this long after the fill time gets one notice a morning
STATE_FILE = RUNTIME / 'daily_watch.json'
BUSY = 'ACE is busy'  # how app_session.busy_message starts: ACE is doing another job, not a failure


class Item(NamedTuple):
    id: str
    slot: str  # 'evening' or 'catchup'
    day: date


def _clock(start: str) -> int:
    return app_rules.minutes(start)


def shift_end(start: str, override: str = '', lunch: bool = False) -> time:
    if override:
        try:
            return time.fromisoformat(override.strip())
        except ValueError:
            pass
    end = _clock(start) + 9 * 60 + 15 + (app_rules.LUNCH_GAP if lunch else 0)
    return time(end // 60, end % 60)


def _time(minutes: int) -> time:
    minutes = max(0, min(minutes, 23 * 60 + 59))
    return time(minutes // 60, minutes % 60)


def _of(moment: time) -> int:
    return moment.hour * 60 + moment.minute


def evening_at(start: str, override: str = '', lunch: bool = False) -> time:
    """When today is drafted: ACE_DAILY_WATCH_AT when set (for tests), else TODAY_LEAD minutes before the shift ends."""
    if override:
        try:
            return time.fromisoformat(override.strip())
        except ValueError:
            pass
    return _time(_of(shift_end(start, '', lunch)) - TODAY_LEAD)


def day_end(start: str, override: str = '', lunch: bool = False) -> time:
    """The end of today that the messages name: TODAY_LEAD minutes after the draft (the shift end, unless overridden)."""
    return _time(_of(evening_at(start, override, lunch)) + TODAY_LEAD)


def catchup_start(start: str) -> time:
    begin = _clock(start) - 30
    return time(begin // 60, begin % 60)


def item_id(slot: str, today: date, day: date) -> str:
    return f'{slot}:{today.isoformat()}:{day.isoformat()}'


def due_items(now: datetime, today: date, start: str, state: dict, override: str = '',
              lunch: bool = False) -> list[Item]:
    """Catch-up days (oldest first), then today's evening draft, minus done and exhausted ones."""
    items: list[Item] = []
    if now.time() >= catchup_start(start):
        days, day = [], today
        while len(days) < CATCHUP_DAYS:
            day -= timedelta(days=1)
            if app_rules.is_working_day(day):
                days.append(day)
        items += [Item(item_id('catchup', today, d), 'catchup', d) for d in reversed(days)]
    if now.date() == today and app_rules.is_working_day(today) and now.time() >= evening_at(start, override, lunch):
        items.append(Item(item_id('evening', today, today), 'evening', today))
    done, tries = set(state.get('done', [])), state.get('tries', {})
    return [i for i in items if i.id not in done and tries.get(i.id, 0) < MAX_TRIES]


def load_state(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        return {'done': list(data.get('done', [])), 'tries': dict(data.get('tries', {}))}
    except (OSError, ValueError, AttributeError, TypeError):
        return {'done': [], 'tries': {}}


def _recent(id_: str, today: date) -> bool:
    try:
        return date.fromisoformat(id_.split(':')[1]) >= today - timedelta(days=KEEP_DAYS)
    except (IndexError, ValueError):
        return False


def save_state(path: Path, state: dict, today: date) -> None:
    kept = {
        'done': [i for i in state.get('done', []) if _recent(i, today)],
        'tries': {i: n for i, n in state.get('tries', {}).items() if _recent(i, today)},
    }
    path.write_text(json.dumps(kept, indent=2), encoding='utf-8')


class BackendClient:
    """The few backend calls the watcher needs. Every failure answers None/False, never raises."""

    def __init__(self, url: str):
        self.url = url.rstrip('/')

    def _request(self, path: str, body: dict | None):
        data = None if body is None else json.dumps(body).encode('utf-8')
        headers = {'X-ACE-Client': '1'}
        if data is not None:
            headers['Content-Type'] = 'application/json'
        return urllib.request.Request(self.url + path, data=data, headers=headers)

    def _json(self, path: str, body: dict | None, timeout: float):
        try:
            with urllib.request.urlopen(self._request(path, body), timeout=timeout) as resp:
                if not 200 <= getattr(resp, 'status', 200) < 300:
                    return None
                return json.loads(resp.read().decode('utf-8'))
        except (OSError, ValueError):
            return None

    def _json_or_busy(self, path: str, body: dict, timeout: float):
        """The JSON answer, {'status': 'busy'} when ACE is doing another job (409 'ACE is busy…'), else None."""
        try:
            with urllib.request.urlopen(self._request(path, body), timeout=timeout) as resp:
                return json.loads(resp.read().decode('utf-8'))
        except urllib.error.HTTPError as exc:
            if exc.code != 409:
                return None
            try:
                detail = json.loads(exc.read().decode('utf-8')).get('detail', '')
            except (OSError, ValueError, AttributeError):
                return None
            return {'status': 'busy'} if str(detail).startswith(BUSY) else None
        except (OSError, ValueError):
            return None

    def check_day(self, day: date) -> dict | None:
        """The day's status, {'status': 'busy'} while ACE does another job, or None when it could not be read."""
        return self._json_or_busy('/status/check-day', {'day': day.isoformat()}, 180)

    def auto_fill(self, day: date) -> dict | None:
        """Asks the backend to fill and save a past empty day from its draft; busy and None as for check_day."""
        return self._json_or_busy('/fill/auto', {'day': day.isoformat()}, 900)

    def drafts(self) -> list[dict] | None:
        return self._json('/agent/drafts', None, 30)

    def agents(self) -> list[dict] | None:
        return self._json('/agent/agents', None, 30)

    def draft(self, agent: str, day: date) -> dict | None:
        req = self._request('/agent/draft-stream', {'fromDate': day.isoformat(), 'agent': agent})
        try:
            with urllib.request.urlopen(req, timeout=1200) as resp:
                for raw in resp:
                    line = raw.decode('utf-8', 'replace').strip()
                    if not line.startswith('data:'):
                        continue
                    try:
                        event = json.loads(line[5:])
                    except ValueError:
                        continue
                    if not isinstance(event, dict):
                        continue
                    if event.get('type') == 'result':
                        return event
                    if event.get('type') == 'error':
                        return None
        except (OSError, ValueError, http.client.HTTPException):  # HTTPException: the stream dropped mid-way
            return None
        return None

    def page_open(self) -> bool:
        body = self._json('/health', None, 10)
        return bool(isinstance(body, dict) and body.get('pageOpen'))

    def review(self, day: date) -> bool:
        return self._json('/review', {'day': day.isoformat()}, 30) is not None


class Outcome(NamedTuple):
    day: date
    kind: str  # 'drafted', 'no_agent', 'no_work', 'partial', 'unreadable', 'auto_saved', 'auto_invalid', 'auto_failed',
    # 'auto_in_use', 'remind_draft', 'remind_empty', 'overdue_draft', 'overdue_empty'


QUIET = ('filled', 'leave', 'weekend', 'future')


def _pick_agent(client, preferred: str) -> str | None:
    usable = [a for a in (client.agents() or []) if a.get('installed') and a.get('verified')]
    for a in usable:
        if a.get('id') == preferred:
            return preferred
    return usable[0]['id'] if usable else None


def _made_after(draft: dict, since: datetime | None) -> bool:
    if since is None:
        return True
    try:
        return datetime.fromisoformat(draft['createdAt']).astimezone() >= since
    except (KeyError, TypeError, ValueError):
        return False


def _handle_day(client, day: date, preferred: str, since: datetime | None = None) -> tuple[bool, str | None, str]:
    """(finished, outcome kind, kind to report if the retries run out). Unfinished means try again later.

    A stored draft counts only when made at or after `since` (the evening draft must be from this evening).
    'busy' as the third value: ACE is doing another job, so stop this run and count nothing.
    """
    checked = client.check_day(day)
    status = (checked or {}).get('status', 'unchecked')
    if status == 'busy':
        return False, None, 'busy'
    if status == 'unchecked':
        return False, None, 'unreadable'
    if status in QUIET:
        return True, None, ''
    if status == 'partial':
        return True, 'partial', ''
    iso = day.isoformat()  # missing or failed
    if any(d.get('date') == iso and _made_after(d, since) for d in client.drafts() or []):
        return True, 'drafted', ''
    agent = _pick_agent(client, preferred)
    if agent is None:
        return True, 'no_agent', ''
    result = client.draft(agent, day)
    if result is None:
        return False, None, 'no_agent'
    if result.get('plans'):
        return True, 'drafted', ''
    if iso in result.get('noWork', []):
        return True, 'no_work', ''
    if result.get('failed'):
        return True, 'no_agent', ''
    return True, None, ''


def run_once(client, now: datetime, today: date, start: str, state: dict, preferred_agent: str,
             override: str = '', lunch: bool = False) -> list[Outcome]:
    """Check each due day in ACE and draft the empty ones. Updates `state` (the caller saves it)."""
    outcomes: list[Outcome] = []
    handled: dict[date, tuple[bool, str | None]] = {}
    tries = state.setdefault('tries', {})
    unreadable = False  # ACE could not be read: no more sign-in attempts this run

    def count_try(item: Item, exhausted: str) -> tuple[bool, str | None]:
        tries[item.id] = tries.get(item.id, 0) + 1
        return (True, exhausted) if tries[item.id] >= MAX_TRIES else (False, None)

    evening_since = datetime.combine(today, evening_at(start, override, lunch)).astimezone()
    for item in due_items(now, today, start, state, override, lunch):
        if unreadable:
            finished, kind = count_try(item, 'unreadable')
            if kind:
                outcomes.append(Outcome(item.day, kind))
        elif item.day in handled:  # already dealt with in this run
            finished, _ = handled[item.day]
        else:
            since = evening_since if item.slot == 'evening' else None
            finished, kind, exhausted = _handle_day(client, item.day, preferred_agent, since)
            if exhausted == 'busy':
                break
            if kind == 'drafted' and item.slot == 'evening' and now.time() < day_end(start, override, lunch):
                kind = 'today_drafted'  # its message names the end of the day; after it the plain wording is used
                state.setdefault('done', []).append(item_id('opened', today, today))  # its review opens today once
            if not finished:
                unreadable = exhausted == 'unreadable'
                finished, kind = count_try(item, exhausted)
            if kind:
                outcomes.append(Outcome(item.day, kind))
            handled[item.day] = (finished, kind)
        if finished:
            state.setdefault('done', []).append(item.id)
    return outcomes


def overdue_days(today: date) -> list[date]:
    """The last CATCHUP_DAYS working days before today, oldest first (the days auto-fill may touch)."""
    days, day = [], today
    while len(days) < CATCHUP_DAYS:
        day -= timedelta(days=1)
        if app_rules.is_working_day(day):
            days.append(day)
    return list(reversed(days))


def reconcile(outcomes: list[Outcome]) -> list[Outcome]:
    """A day drafted and then filled and saved in one tick is announced as saved only (no 'review it' for it)."""
    saved = {o.day for o in outcomes if o.kind == 'auto_saved'}
    return [o for o in outcomes if not (o.kind == 'drafted' and o.day in saved)]


def fill_overdue(client, now: datetime, today: date, state: dict, at: time) -> list[Outcome]:
    """From `at` on, fill and save the last working days before today that are still empty in ACE, from their draft.

    The backend does the check, the validation and the fill; this only decides which days to ask for and counts
    tries (4, then 'auto_failed'). Updates `state` (the caller saves it). Busy ACE: stop, count nothing.
    """
    if now.time() < at:
        return []
    done, tries = state.setdefault('done', []), state.setdefault('tries', {})
    seen = {i.rsplit(':', 1)[-1] for i in done if i.startswith('announced:')}  # told about on an earlier morning
    late = datetime.combine(now.date(), at, tzinfo=now.tzinfo) + timedelta(minutes=IN_USE_NOTICE_MINUTES)
    outcomes: list[Outcome] = []
    for day in overdue_days(today):
        id_ = item_id('autofill', today, day)
        if id_ in done or day.isoformat() in seen or tries.get(id_, 0) >= MAX_TRIES:
            continue
        status = (client.auto_fill(day) or {}).get('status')
        if status == 'busy':
            break
        if status == 'in_use':  # the user is changing this day in the app: no try, ask again next tick
            notice = item_id('inuse', today, day)
            if now >= late and notice not in done:  # still in use an hour after the fill time: say so once a morning
                done.append(notice)
                outcomes.append(Outcome(day, 'auto_in_use'))
            continue
        if status in ('not_empty', 'no_draft'):
            done.append(id_)
        elif status == 'saved':
            done += [id_, item_id('announced', today, day)]  # told once, never again
            outcomes.append(Outcome(day, 'auto_saved'))
        elif status == 'invalid':  # an unfilled day keeps being chased: it may be announced again next morning
            done.append(id_)
            outcomes.append(Outcome(day, 'auto_invalid'))
        else:  # unreachable, not saved, or an answer this version does not know: try again later
            tries[id_] = tries.get(id_, 0) + 1
            if tries[id_] >= MAX_TRIES:
                done.append(id_)
                outcomes.append(Outcome(day, 'auto_failed'))
    return outcomes


def remind_slot(now: datetime, start: str) -> str | None:
    """The reminder slot `now` is in: every 30 minutes from the catch-up start until FILL_BY, then every hour."""
    if now.time() < catchup_start(start):
        return None
    return f'{now.hour:02d}:{now.minute // 30 * 30:02d}' if now.time() < FILL_BY else f'{now.hour:02d}:00'


def remind_unfilled(client, now: datetime, today: date, start: str, state: dict, told=(), override: str = '',
                    lunch: bool = False) -> list[Outcome]:
    """Past working days still empty in ACE get a reminder once a slot (see remind_slot) until the shift ends.

    `told`: days this tick already reported, which count as reminded. A filled day is not checked again today;
    an unreadable ACE ends the run and the slot (one sign-in per slot at most); a busy ACE ends it with nothing
    counted. Updates `state` (the caller saves it).
    """
    slot = remind_slot(now, start)
    if slot is None or now.time() >= shift_end(start, override, lunch):
        return []
    done = state.setdefault('done', [])
    late = now.time() >= FILL_BY
    drafted, outcomes = None, []
    for day in overdue_days(today):
        quiet, id_ = item_id('quiet', today, day), item_id('remind', today, day) + '@' + slot
        if quiet in done or id_ in done:
            continue
        if day in told:
            done.append(id_)
            continue
        status = (client.check_day(day) or {}).get('status', 'unchecked')
        if status == 'busy':
            break
        if status in QUIET:
            done.append(quiet)
            continue
        if status == 'unchecked':  # spend the whole slot: at most one sign-in attempt per slot
            done += [item_id('remind', today, d) + '@' + slot for d in overdue_days(today)]
            break
        done.append(id_)
        if status == 'partial':  # told once a day: finishing it may need someone else (a missing ticket, approval)
            done.append(quiet)
            outcomes.append(Outcome(day, 'partial'))
            continue
        if drafted is None:
            drafted = {d.get('date') for d in client.drafts() or []}
        kind = ('remind_draft' if day.isoformat() in drafted else 'remind_empty')
        outcomes.append(Outcome(day, kind.replace('remind', 'overdue') if late else kind))
    return outcomes


def remind_today(client, now: datetime, today: date, start: str, state: dict, told=(), override: str = '',
                 lunch: bool = False) -> list[Outcome]:
    """Today, still empty in ACE, gets a reminder every TODAY_REMIND_EVERY minutes after its draft until the day
    ends (asked 2026-12-09: fill ACE in the last 30 minutes of the day). One ACE read per slot; a filled or leave day
    is not read again today; a busy ACE is tried again next tick. Updates `state` (the caller saves it).
    """
    if now.date() != today or not app_rules.is_working_day(today):
        return []
    first, last, minute = (_of(evening_at(start, override, lunch)) + TODAY_REMIND_EVERY,
                           _of(day_end(start, override, lunch)), _of(now.time()))
    slots = [s for s in range(first, last + 1, TODAY_REMIND_EVERY) if s <= minute < s + TODAY_REMIND_EVERY]
    if not slots:
        return []
    done = state.setdefault('done', [])
    quiet, id_ = item_id('quiet', today, today), item_id('remind', today, today) + '@' + _time(slots[0]).strftime('%H:%M')
    if quiet in done or id_ in done:
        return []
    if today in told:
        done.append(id_)
        return []
    status = (client.check_day(today) or {}).get('status', 'unchecked')
    if status == 'busy':  # read again next tick
        return []
    done.append(id_)  # only after a read: a failed one is tried again next tick
    if status in QUIET:
        done.append(quiet)
        return []
    if status == 'unchecked':  # the slot is spent: one sign-in attempt per slot
        return []
    if status == 'partial':
        done.append(quiet)
        return [Outcome(today, 'partial')]
    drafted = today.isoformat() in {d.get('date') for d in client.drafts() or []}
    return [Outcome(today, 'today_draft' if drafted else 'today_empty')]


def first_reminder_day(reminders: list[Outcome], state: dict, today: date) -> date | None:
    """The oldest reminded day not yet opened today, marked as opened (one browser tab per day, not per slot)."""
    done = state.setdefault('done', [])
    days = sorted({o.day for o in reminders if o.kind != 'partial' and item_id('opened', today, o.day) not in done})
    if not days:
        return None
    done.append(item_id('opened', today, days[0]))
    return days[0]


SENTENCES = (
    ('today_drafted', "Your day ends {end_at}. Today's ACE timesheet is drafted: review it and press Fill before you "
                      "leave."),
    ('today_draft', 'You have not filled ACE for today yet; please fill it before you leave (your day ends {end_at}). '
                    'The draft is ready: review it and press Fill.'),
    ('today_empty', 'You have not filled ACE for today yet; please fill it before you leave (your day ends {end_at}). '
                    'Open ACE Assistant and type or speak your day.'),
    ('drafted', 'Your ACE timesheet{s} for {dates} {is} drafted. Review {it} and press Fill.'),
    ('no_agent', "{dates} {is}n't filled in ACE. Open ACE Assistant and type or speak your day{s}."),
    ('no_work', 'No work was found for {dates}. If you were on leave, mark {it} on the Dashboard; '
                'otherwise type or speak your day{s}.'),
    ('partial', '{dates} {is} only partly filled in ACE. Finish {it} in ACE.'),
    ('unreadable', 'ACE Assistant could not check {dates} in ACE (sign-in or network). '
                   'Open ACE Assistant to check {it}.'),
    ('auto_saved', 'Your ACE timesheet{s} for {dates} {was} filled and saved from the draft. '
                   'You can change {it} in ACE.'),
    ('auto_invalid', 'The draft{s} for {dates} {breaks} the day rules, so {they} {was} not filled. '
                     'Review {it} and press Fill.'),
    ('auto_failed', 'ACE Assistant could not save {dates} in ACE. Open ACE Assistant and fill {it}.'),
    ('auto_in_use', "{dates} {is} open in ACE Assistant with your changes, so {they} {was} not filled automatically. "
                    "Press Fill when you're done."),
    ('remind_draft', 'You have not filled ACE for {dates}. The draft{s} {is} ready: review {it} and press Fill '
                     'before 11:00.'),
    ('remind_empty', 'You have not filled ACE for {dates}. Open ACE Assistant and type or speak your day{s} '
                     'before 11:00.'),
    ('overdue_draft', 'ACE is still not filled for {dates}, which {was} due by 11:00. The draft{s} {is} ready: '
                      'review {it} and press Fill.'),
    ('overdue_empty', 'ACE is still not filled for {dates}, which {was} due by 11:00. Open ACE Assistant and type '
                      'or speak your day{s}.'),
)
SINGULAR = {'s': '', 'is': 'is', 'it': 'it', 'was': 'was', 'they': 'it', 'breaks': 'breaks'}
PLURAL = {'s': 's', 'is': 'are', 'it': 'them', 'was': 'were', 'they': 'they', 'breaks': 'break'}


def _join(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ', '.join(names[:-1]) + ' and ' + names[-1]


def message(outcomes: list[Outcome], end: time | None = None) -> str | None:
    """One notification for the tick; `end` is the end of today (day_end) that today's sentences name."""
    end_at = f'at {end:%H:%M}' if end else 'soon'
    parts = []
    for kind, template in SENTENCES:
        days = sorted({o.day for o in outcomes if o.kind == kind})
        if days:
            words = SINGULAR if len(days) == 1 else PLURAL
            parts.append(template.format(dates=_join([d.strftime('%a %d %b') for d in days]), end_at=end_at, **words))
    return ' '.join(parts) or None


def review_day(outcomes: list[Outcome]) -> date | None:
    days = [o.day for o in outcomes if o.kind in ('drafted', 'today_drafted', 'no_agent', 'no_work', 'auto_invalid')]
    return min(days) if days else None
