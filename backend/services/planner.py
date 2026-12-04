import re
import hashlib
from backend.app_rules import allocate, allocate_natural, clock, day_start, lunch_time, minutes, with_lunch, workplace
from backend.app_models import DayPlan, StrictModel, Task


FILE_EXTENSIONS = ('py|pyc|js|jsx|ts|tsx|json|md|txt|pdf|docx?|xlsx?|pptx?|png|jpe?g|gif|svg|csv|html?|css|scss|'
                   'ya?ml|sql|ipynb|ps1|sh|bat|env|zip|mp4|mp3|wav|webm|log|java|cs|go|rb|php|xml|toml|ini|lock|pen')
WINDOWS_PATH = re.compile(r'[A-Za-z]:\\[^\s,;)]*')
FILE_REFERENCE = re.compile(r'(?:[\w.-]+[/\\])*[\w-]+(?:\.[\w-]+)*\.(?:' + FILE_EXTENSIONS + r')\b', re.I)
UNIX_PATH = re.compile(r'(?<![\w.])(?:[\w.-]+/){2,}[\w.-]*')
COMMIT_HASH = re.compile(r'\b(?:commit\s+)?(?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{7,40}\b', re.I)
TICKET_MENTION = re.compile(r'\s*(?:\b(?:for|on|in|under|of)\s+)?\[?ASPL-\d{5,8}\]?:?', re.I)


class PlannedItem(StrictModel):
    description: str
    ticket: str | None = None
    reason: str | None = None
    evidence: str | None = None
    durationMinutes: int | None = None
    taskName: str | None = None  # missing: the default Task Name
    client: str | None = None  # ACE client and module of the row (services/row_clients.assign_clients)
    module: str | None = None


# Boastful words the agents add even when told not to; the user wants entries to read like a plain "I did ...".
SHOWY_ADVERB = re.compile(r'\b(successfully|seamlessly|proactively|meticulously|tirelessly|diligently|effortlessly|'
                          r'significantly)\s+(\w)', re.I)
SHOWY_PHRASES = [(re.compile(r'\btook (?:full |complete )?ownership of\b', re.I), 'worked on'),
                 (re.compile(r'\bspearheaded\b', re.I), 'led'),
                 (re.compile(r'\bleveraged\b', re.I), 'used'),
                 (re.compile(r'\bleveraging\b', re.I), 'using')]


def soften(text):
    """Drops or plainly rewords boastful words, keeping a capital letter where a sentence started with one."""
    text = SHOWY_ADVERB.sub(lambda m: m[2].upper() if m[1][0].isupper() else m[2], text)
    for pattern, plain in SHOWY_PHRASES:
        text = pattern.sub(lambda m: plain.capitalize() if m[0][0].isupper() else plain, text)
    return text


def humanize(text):
    """Removes file names, paths and commit hashes the model may still echo from system activity, and boastful words."""
    text = soften(text)
    for pattern in (WINDOWS_PATH, FILE_REFERENCE, UNIX_PATH, COMMIT_HASH):
        text = pattern.sub('', text)
    text = re.sub(r'\(\s*[,;]?\s*\)', '', text)            # emptied brackets
    text = re.sub(r'\b(?:in|and|to|from|with)\s+(?=(?:and|in|with|to)\b|[,.;])', '', text)  # dangling joiners
    text = re.sub(r'\s+([,.;:])', r'\1', text)
    text = re.sub(r'([,;])(?=[,.;])', '', text)
    return re.sub(r'\s{2,}', ' ', text).strip()


def explicit_ticket(source: str, tickets) -> str | None:
    digits = {'zero':'0', 'one':'1', 'two':'2', 'three':'3', 'four':'4', 'five':'5',
              'six':'6', 'seven':'7', 'eight':'8', 'nine':'9'}
    normalized = source.lower()
    pattern = r'\b(?:(?:' + '|'.join(digits) + r')\s+){4,7}(?:' + '|'.join(digits) + r')\b'
    normalized = re.sub(pattern, lambda m: ''.join(digits[w] for w in m[0].split()), normalized)
    numbers = re.findall(r'(?<!\d)(\d{5,8})(?!\d)', normalized)
    matches = {t.ticket for t in tickets if t.ticket.split('-')[1] in numbers}
    return next(iter(matches)) if len(matches) == 1 else None


def build_day_plan(day, items, warnings, activity_summary=None):
    """Turns ordered task items into a validated DayPlan with natural contiguous times."""
    # Stable per day so regenerating the same plan does not shift its time window.
    seed = hashlib.sha256(day.isoformat().encode()).digest()
    target_minutes = 540 + int.from_bytes(seed[:2], 'big') % 30
    times = allocate_natural([i.durationMinutes for i in items],
                             [i.description for i in items], target_minutes, start=day_start(day))
    rows = with_lunch(times, lunch_time())
    summed = {}
    for index, start, end in rows:
        summed[index] = summed.get(index, 0) + minutes(end) - minutes(start)
    if any(i.durationMinutes is not None and summed[n] != i.durationMinutes for n, i in enumerate(items)):
        warnings.append('The final task was extended to meet the daily time window. Review the allocation.')
    tasks = []
    for index, start, end in rows:
        item = items[index]
        clean_desc = humanize(TICKET_MENTION.sub('', item.description))
        full_desc = (f'[{item.ticket}] ' + clean_desc if item.ticket else clean_desc)[:500]
        tasks.append(Task(description=full_desc, start=start, end=end,
                          ticket=item.ticket, matchReason=item.reason, evidence=item.evidence,
                          **{key: value for key, value in (('taskName', item.taskName), ('client', item.client),
                                                           ('module', item.module)) if value}))
    worked = sum(minutes(end) - minutes(start) for _, start, end in rows)
    return DayPlan(date=day, workplace=workplace(day),
                   totalHours=clock(worked),
                   tasks=tasks, warnings=warnings, activitySummary=activity_summary)


# "Make rows from my notes": turns what the person typed or said into rows without an AI helper.
BULLET = re.compile(r'^\s*(?:[-*•–]|\d{1,2}[.)])\s*')
DURATION = re.compile(r'[\s,(-]*\b(\d+(?:\.\d+)?)\s*(h|hrs?|hours?|m|mins?|minutes?)\b\)?\s*$', re.I)
KIND_WORDS = [(re.compile(r'\binterview', re.I), 'Conduct Interview'), (re.compile(r'\btraining\b', re.I), 'Training'),
              (re.compile(r'\b(meeting|call|catch-?up|stand-?up)\b', re.I), 'Meeting'),
              (re.compile(r'\b(document|documented|documentation)\b', re.I), 'Documentation'),
              (re.compile(r'\b(test|tested|testing)\b', re.I), 'Testing')]
NOTE_MAX = 480


def notes_to_items(notes: str, tickets=(), max_items=12) -> tuple[list[PlannedItem], list[str]]:
    """One row per line (or per ';' part of a single line), in the order written. A trailing "2h" or "30 min" sets
    that row's length; a ticket number the person said tags the row; meetings, interviews and so on get that
    Task Name."""
    lines = [l for l in notes.splitlines() if l.strip()]
    if len(lines) == 1 and ';' in lines[0]:
        lines = lines[0].split(';')
    items, warnings = [], []
    for line in lines:
        text = BULLET.sub('', line).strip()
        duration = None
        found = DURATION.search(text)
        if found and found.start() > 0:
            amount = float(found[1])
            duration = round(amount * 60) if found[2].lower().startswith('h') else round(amount)
            duration = duration if 1 <= duration <= 585 else None
            text = text[:found.start()].strip()
        text = humanize(TICKET_MENTION.sub('', text)).strip(' ,;:-')
        if not text:
            continue
        text = text[0].upper() + text[1:]
        if len(text) > NOTE_MAX:
            text = text[:NOTE_MAX].rsplit(' ', 1)[0]
        if text[-1] not in '.!?':
            text += '.'
        kind = next((name for pattern, name in KIND_WORDS if pattern.search(text)), None)
        ticket = explicit_ticket(line, tickets)
        items.append(PlannedItem(description=text, ticket=ticket, durationMinutes=duration, taskName=kind,
                                 evidence='From your notes', reason='You named this ticket.' if ticket else None))
    if len(items) > max_items:
        warnings.append(f'Only the first {max_items} lines became rows; put the rest together in fewer lines.')
        items = items[:max_items]
    return items, warnings
