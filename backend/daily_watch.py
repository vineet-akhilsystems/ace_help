"""When the daily watcher drafts a timesheet: which days are due now, and what was already tried.

Pure decisions only (no network, browser or clock); the launcher thread calls these every tick.
"""
import json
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
STATE_FILE = RUNTIME / 'daily_watch.json'


class Item(NamedTuple):
    id: str
    slot: str  # 'evening' or 'catchup'
    day: date


def shift_end(shift: str, override: str = '') -> time:
    if override:
        try:
            return time.fromisoformat(override.strip())
        except ValueError:
            pass
    return time(18) if shift == '9' else time(19)


def catchup_start(shift: str) -> time:
    return time(8, 15) if shift == '9' else time(9, 15)


def item_id(slot: str, today: date, day: date) -> str:
    return f'{slot}:{today.isoformat()}:{day.isoformat()}'


def due_items(now: datetime, today: date, shift: str, state: dict, override: str = '') -> list[Item]:
    """Catch-up days (oldest first), then today's evening draft, minus done and exhausted ones."""
    items: list[Item] = []
    if now.time() >= catchup_start(shift):
        days, day = [], today
        while len(days) < CATCHUP_DAYS:
            day -= timedelta(days=1)
            if app_rules.is_working_day(day):
                days.append(day)
        items += [Item(item_id('catchup', today, d), 'catchup', d) for d in reversed(days)]
    if now.date() == today and app_rules.is_working_day(today) and now.time() >= shift_end(shift, override):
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
