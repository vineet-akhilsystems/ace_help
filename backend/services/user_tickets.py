"""The user's own ACE tickets (assigned to or completed by them) from the ace_mcp reporting database."""
import sys
import time
from datetime import date, datetime
from pathlib import Path
from pydantic import Field
from backend.app_models import StrictModel
from backend.config import ROOT, setting

DONE_STATES = {'completed', 'delivered', 'verified', 'closed', 'qa approved'}
FALLBACK_WARNING = 'ACE ticket database unavailable; using your scraped Assigned list.'


class UserTicket(StrictModel):
    ticket: str = Field(pattern=r'^ASPL-\d{5,8}$')
    description: str
    client: str = ''
    module: str = ''
    taskType: str = ''
    status: str = ''
    assignedOn: date | None = None
    completedOn: date | None = None
    completedByMe: bool = False


def _norm(name) -> str:
    return ' '.join(str(name or '').split()).casefold()


def _day(value) -> date | None:
    text = str(value or '').strip().split(' ')[0]
    try:
        return datetime.strptime(text, '%d/%m/%Y').date()
    except ValueError:
        return None


def rows_to_user_tickets(rows: list[dict], assignee: str) -> list[UserTicket]:
    me = _norm(assignee)
    tickets = []
    for row in rows:
        mine, completed = _norm(row.get('Employee Name')) == me, _norm(row.get('CompletedBy')) == me
        if not (mine or completed):
            continue
        try:
            tickets.append(UserTicket(
                ticket=str(row.get('ASPL#') or '').strip().upper(), description=str(row.get('Description') or ''),
                client=str(row.get('Client Name') or row.get('ClientName') or ''),
                module=str(row.get('Module Name') or ''), taskType=str(row.get('Task Name') or ''),
                status=str(row.get('ASPL Status') or ''),
                assignedOn=_day(row.get('Assigned On')) or _day(row.get('Date')),
                completedOn=_day(row.get('CompletedOn')), completedByMe=completed))
        except ValueError:
            continue
    return tickets


CACHE_SECONDS = 300
_cache: dict = {}


def _scraped(fallback) -> list[UserTicket]:
    return [UserTicket(ticket=t.ticket, description=t.description, client=t.client, module=t.module,
                       taskType=t.taskType, status=t.status) for t in fallback]


def _with_new_scraped(tickets: list[UserTicket], fallback) -> list[UserTicket]:
    """The reporting database lags behind ACE, so tickets saved since its last sync are only in the scraped Assigned
    list (`fallback`): add those. A ticket the database has keeps the database row (it has dates)."""
    known = {t.ticket for t in tickets}
    return list(tickets) + [t for t in _scraped(fallback) if t.ticket not in known]


def load_user_tickets(fallback) -> tuple[list[UserTicket], str | None]:
    # One read of the reporting database takes ~30 s; a draft run asks for it for the context and every ticket check.
    cached = _cache.get('tickets')
    if cached and time.monotonic() - cached[0] < CACHE_SECONDS:
        return _with_new_scraped(cached[1], fallback), None
    path = Path(setting('ACE_MCP_PATH') or ROOT.parent / 'ace_mcp')
    try:
        if not (path / 'ace' / 'tools.py').exists():
            raise ImportError(path)
        if str(path) not in sys.path:
            sys.path.insert(0, str(path))
        from ace import tools
        rows = tools.search_tickets(limit=5000)['rows']
        tickets = rows_to_user_tickets(rows, setting('ACE_ASSIGNEE', 'Vineet Kukreti'))
        _cache['tickets'] = (time.monotonic(), tickets)
        return _with_new_scraped(tickets, fallback), None
    except Exception:
        return _scraped(fallback), FALLBACK_WARNING


def rank_for_day(tickets: list[UserTicket], day: date, limit: int = 60) -> list[UserTicket]:
    def key(t):
        when = t.completedOn or t.assignedOn
        return (t.status.casefold() in DONE_STATES, abs((when - day).days) if when else 10_000)
    return sorted(tickets, key=key)[:limit]
