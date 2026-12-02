import json
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from backend.config import RUNTIME, setting

DAY_START_FILE = RUNTIME / 'day_start.json'
LUNCH_GAP = 60


def today_ist() -> date:
    return datetime.now(ZoneInfo('Asia/Kolkata')).date()


def is_working_day(day: date) -> bool:
    # Monday to Saturday are working days; only Sunday is off.
    return day.weekday() != 6


def workplace(day: date) -> str:
    return 'Home' if day.weekday() == 4 else 'Office'


def minutes(value: str) -> int:
    hour, minute = map(int, value.split(':'))
    return hour * 60 + minute


def clock(value: int) -> str:
    return f'{value // 60:02d}:{value % 60:02d}'


def working_dates(start: date, end: date) -> list[date]:
    return [start + timedelta(days=i) for i in range((end - start).days + 1)
            if is_working_day(start + timedelta(days=i))]


def _clock_setting(value: str) -> int | None:
    found = re.fullmatch(r'(\d{1,2}):([0-5]\d)', (value or '').strip())
    return int(found[1]) * 60 + int(found[2]) if found else None


def start_setting() -> int:
    """The person's usual first-task start in minutes: ACE_START (07:00-12:00), else from ACE_SHIFT."""
    value = _clock_setting(setting('ACE_START', ''))
    if value is not None and 420 <= value <= 720:
        return value
    return 525 if setting('ACE_SHIFT', '10').strip() == '9' else 585


def start_from_pc() -> bool:
    return setting('ACE_START_FROM_PC', '').strip() == '1'


def day_start(day: date) -> int:
    """Start for one day: the recorded PC time when that setting is on and a time was recorded, else the setting."""
    if start_from_pc():
        try:
            recorded = _clock_setting(json.loads(DAY_START_FILE.read_text(encoding='utf-8')).get(day.isoformat(), ''))
        except (OSError, ValueError, AttributeError):
            recorded = None
        if recorded is not None and 420 <= recorded <= 720:
            return recorded
    return start_setting()


def record_day_start(now: datetime, path=None) -> None:
    """Notes when the PC was first seen switched on today (the first call at or after 05:00): rounded up to 5 minutes,
    clamped to 07:00-12:00, kept 30 days. An unreadable file is replaced; a write error reaches the caller."""
    path = DAY_START_FILE if path is None else path
    if now.hour < 5:
        return
    key = now.date().isoformat()
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(data, dict):
            data = {}
    except (OSError, ValueError):
        data = {}
    if key in data:
        return
    rounded = -(-(now.hour * 60 + now.minute) // 5) * 5
    data[key] = clock(min(max(rounded, 420), 720))
    cutoff = (now.date() - timedelta(days=30)).isoformat()
    data = {day: value for day, value in data.items() if day >= cutoff}
    path.write_text(json.dumps(data, indent=2, sort_keys=True), encoding='utf-8')


def shift_window(day: date | None = None) -> tuple[int, int]:
    # (earliest, latest) first-row start in minutes: start..start+15, or 07:00-12:15 when the PC time is used.
    if start_from_pc():
        return (420, 735)  # fixed 07:00-12:15 whatever the day, so `day` is unused
    start = start_setting()
    return (start, start + 15)


def lunch_time() -> int | None:
    value = _clock_setting(setting('ACE_LUNCH', 'off'))
    return value if value is not None and 720 <= value <= 840 and value % 15 == 0 else None


def with_lunch(rows: list[tuple[str, str]], lunch: int | None) -> list[tuple[int, str, str]]:
    """Adds a 60-minute gap to contiguous per-item rows: at the task boundary closest to the lunch time (12:00-14:00,
    ties earlier), else by splitting the task that spans the lunch time. Output is (item index, start, end)."""
    if lunch is None:
        return [(i, start, end) for i, (start, end) in enumerate(rows)]
    spans = [(minutes(start), minutes(end)) for start, end in rows]
    boundaries = [(abs(end - lunch), end, i) for i, (_, end) in enumerate(spans[:-1]) if 720 <= end <= 840]
    if boundaries:
        boundary = min(boundaries)[1]
        after = boundary  # rows starting at or after this minute move down by the gap
    else:
        split = next((i for i, (start, end) in enumerate(spans) if start < lunch < end), None)
        if split is None:
            return [(i, start, end) for i, (start, end) in enumerate(rows)]
        after = spans[split][1]
    out = []
    for i, (start, end) in enumerate(spans):
        if not boundaries and start < lunch < end:
            out += [(i, clock(start), clock(lunch)), (i, clock(lunch + LUNCH_GAP), clock(end + LUNCH_GAP))]
        else:
            shift = LUNCH_GAP if start >= after else 0
            out.append((i, clock(start + shift), clock(end + shift)))
    return out


def allocate(durations: list[int | None], target_minutes: int = 555, start: int | None = None) -> list[tuple[str, str]]:
    if not 1 <= len(durations) <= 40:
        raise ValueError('Provide between 1 and 40 tasks.')
    if any(d is not None and (type(d) is not int or d <= 0) for d in durations):
        raise ValueError('Durations must be positive whole minutes.')
    known = sum(d or 0 for d in durations)
    missing = durations.count(None)
    if not 540 <= target_minutes < 570 or known + missing >= 570:
        raise ValueError('Daily time must be at least 09:00 and below 09:30.')
    target = max(target_minutes, known + missing)
    allocated = list(durations)
    if missing:
        share, extra = divmod(target - known, missing)
        for i, duration in enumerate(allocated):
            if duration is None:
                allocated[i] = share + (1 if extra else 0)
                extra = max(0, extra - 1)
    else:
        allocated[-1] += target - known
    cursor = start_setting() if start is None else start
    rows = []
    for duration in allocated:
        rows.append((clock(cursor), clock(cursor + duration)))
        cursor += duration
    return rows


def allocate_natural(durations: list[int | None], descriptions: list[str] | None = None,
                     target_minutes: int = 555, start: int | None = None) -> list[tuple[str, str]]:
    if not 1 <= len(durations) <= 40:
        raise ValueError('Provide between 1 and 40 tasks.')
    if any(d is not None and (type(d) is not int or d <= 0) for d in durations):
        raise ValueError('Durations must be positive whole minutes.')
    missing_indices = [i for i, d in enumerate(durations) if d is None]
    if not missing_indices:
        return allocate(durations, target_minutes, start)
    known = sum(d or 0 for d in durations)
    if not 540 <= target_minutes < 570 or known + len(missing_indices) >= 570:
        raise ValueError('Daily time must be at least 09:00 and below 09:30.')
    if known + len(missing_indices) * 15 >= 570:
        return allocate(durations, target_minutes, start)
    target = max(target_minutes, known + len(missing_indices) * 15)
    remaining = target - known
    remaining_blocks = remaining // 15
    rem_minutes = remaining % 15
    if remaining_blocks < len(missing_indices):
        return allocate(durations, target_minutes, start)

    heavy_kw = ('develop', 'coding', 'implement', 'fix', 'bug', 'resolv', 'investigat',
                'schema', 'architect', 'build', 'creat', 'migrat', 'optim')
    light_kw = ('meet', 'call', 'sync', 'demo', 'standup', 'guidance', 'mentor',
                'discuss', 'review', 'feedback', 'document')
    weights = []
    for i in missing_indices:
        desc = (descriptions[i] if descriptions and i < len(descriptions) else '').lower()
        if any(k in desc for k in heavy_kw):
            weights.append(1.35)
        elif any(k in desc for k in light_kw):
            weights.append(0.75)
        else:
            weights.append(1.0)
    if len(set(weights)) == 1 and len(weights) > 1:
        variation_profiles = {
            2: [1.15, 0.85],
            3: [1.2, 1.0, 0.8],
            4: [1.15, 1.05, 0.95, 0.85],
            5: [1.2, 1.05, 0.85, 0.9, 1.0],
            6: [1.15, 1.05, 0.95, 0.9, 0.95, 1.0],
            7: [1.15, 1.05, 1.0, 0.9, 0.95, 0.95, 1.0],
        }
        var = variation_profiles.get(len(weights))
        if var:
            weights = [w * v for w, v in zip(weights, var)]
    tot_w = sum(weights)
    min_b = 2 if remaining_blocks >= len(missing_indices) * 2 else 1
    blocks = [max(min_b, round((w / tot_w) * remaining_blocks)) for w in weights]
    diff = remaining_blocks - sum(blocks)
    while diff != 0:
        if diff > 0:
            idx = max(range(len(blocks)), key=lambda i: (weights[i], -blocks[i]))
            blocks[idx] += 1
            diff -= 1
        else:
            candidates = [i for i in range(len(blocks)) if blocks[i] > min_b]
            if not candidates:
                candidates = list(range(len(blocks)))
            idx = max(candidates, key=lambda i: blocks[i])
            blocks[idx] -= 1
            diff += 1
    allocated = list(durations)
    for idx, b in zip(missing_indices, blocks):
        allocated[idx] = b * 15
    if rem_minutes:
        allocated[missing_indices[-1]] += rem_minutes
    cursor = start_setting() if start is None else start
    rows = []
    for d in allocated:
        rows.append((clock(cursor), clock(cursor + d)))
        cursor += d
    return rows


def validate_day(plan) -> None:
    if plan.workplace != workplace(plan.date):
        raise ValueError('Workplace must be Home on Friday and Office otherwise.')
    first = minutes(plan.tasks[0].start)
    earliest, latest = shift_window(plan.date)
    if not earliest <= first <= latest:
        raise ValueError(f'The first task must start between {clock(earliest)} and {clock(latest)}.')
    cursor, worked, gaps = first, 0, []
    for task in plan.tasks:
        start, end = minutes(task.start), minutes(task.end)
        if end <= start or start < cursor:
            raise ValueError('Tasks must have positive duration, in order and without overlaps.')
        if start > cursor:
            gaps.append((cursor, start))
        worked += end - start
        cursor = end
    if len(gaps) > 1:
        raise ValueError('Only one gap (lunch) is allowed between tasks.')
    if gaps and not (30 <= gaps[0][1] - gaps[0][0] <= LUNCH_GAP and gaps[0][0] >= 720 and gaps[0][1] <= 900):
        raise ValueError('A gap must last 30 to 60 minutes, start at 12:00 or later and end by 15:00.')
    if not 540 <= worked < 570 or plan.totalHours != clock(worked):
        raise ValueError('Total hours must match the rows and be at least 09:00 but below 09:30.')
