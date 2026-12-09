import sys
import asyncio
from datetime import timedelta

# Windows: Playwright launches its browser via a subprocess, which requires the
# Proactor event loop. uvicorn may otherwise select the Selector loop, causing
# NotImplementedError on subprocess_exec. Force Proactor before the loop starts.
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

from contextlib import asynccontextmanager
import json
import re
import time
from datetime import date, datetime
from pydantic import BaseModel, Field
from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware
from backend.app_session import Session, PortalError, busy_message, request_stop
from backend.app_timesheet import Timesheets
from backend.app_status import StatusScanner, StoredFileError, month_status, set_leave
from backend.app_tasks import (TaskCreator, TaskDraft, TaskPlanRequest, TicketLinkRequest, TimesheetTicketRequest,
                               check_drafts, load_form, make_task_drafts, match_new_tickets, option_texts,
                               ticket_drafts_for_timesheet)
from backend.app_assign import AssignRequest, AssignService, AutoRequest, RunRequest, SheetRequest
from backend.assign_rules import (SETTINGS_FILE as ASSIGN_SETTINGS_FILE, AssignSettings,
                                  load_settings as load_assign_settings, save_settings as save_assign_settings)
from backend.services.excel_online import ExcelOnline
from backend import app_settings
from backend.daily_watch import overdue_days
from backend.config import NO_WINDOW, ROOT, RUNTIME, save_setting, setting, timesheet_autosave
from backend.app_rules import clock as clock_text, day_start, is_working_day, lunch_time, shift_window, today_ist, working_dates
from backend.app_models import DayPlan, ReviewDay, ts_client, ts_module
from backend.services.ticket_ideas import find_ticket_ideas
from backend.services.providers import ProviderError, transcribe
from backend.services import agent_drafts, agent_runner
from backend.services.agent_context import day_context, skip_reason
from backend.services.agent_drafts import AgentDraft, accept_draft
from backend.services.user_tickets import load_user_tickets
from backend.services.ai_tools import ensure_path as _npm_on_path

_npm_on_path()  # AI helpers installed with npm are found even when this process started before they were

session = Session()
portal = Timesheets(session)
creator = TaskCreator(session)
scanner = StatusScanner(session, portal)
planning_lock = asyncio.Lock()
# Ticket assignment signs in as a separate ACE account so the user's own ACE session is untouched.
# ACE_ASSIGN_ACCOUNT names the .env pair it signs in with (<name>_USERNAME / <name>_PASSWORD). Its saved login is
# per username, so switching accounts never reuses the previous account's login.
ASSIGN_ACCOUNT = setting('ACE_ASSIGN_ACCOUNT', 'ACE_AGENT')
agent_session = Session(ASSIGN_ACCOUNT, 'storage_state_agent_' + re.sub(r'\W+', '_', setting(f'{ASSIGN_ACCOUNT}_USERNAME')) + '.json')
assigner = TaskCreator(agent_session)
assign_service = AssignService(agent_session, assigner, ExcelOnline())


@asynccontextmanager
async def lifespan(app):
    # The 30-minute ticket assignment run only happens while the app is running.
    timer = asyncio.create_task(assign_service.loop())
    yield
    # uvicorn does not wait for background tasks: let a ticket assignment run finish before closing its browser.
    await assign_service.drain()
    timer.cancel()
    await session.close()
    await agent_session.close()
    await assign_service.excel.close()


app = FastAPI(title='ACE Timesheet Assistant', lifespan=lifespan)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=['localhost', '127.0.0.1', 'testserver'])
LOCAL_ORIGIN_PATTERN = re.compile(r'^http://(localhost|127\.0\.0\.1)(:\d+)?$')


QUIET_SECONDS = 900  # the app counts as in use this long after the last request (the launcher waits to update)
# Requests an open page sends on its own every few seconds; they say nothing about the user being at work.
# /fill/auto is the launcher's morning tick: a real fill still counts as busy through session.lock.
BACKGROUND_POLLS = {('GET', '/health'), ('GET', '/assign/auto'), ('GET', '/status'), ('GET', '/agent/drafts'),
                    ('POST', '/status/check-day'), ('POST', '/review'), ('POST', '/review/seen'),
                    ('POST', '/fill/auto')}
clock = time.monotonic
last_activity = None  # clock() when a request other than a background poll last started or finished
PAGE_OPEN_SECONDS = 180  # an app page counts as open this long after its last /health?page=1 poll (Chrome slows hidden tabs to ~1 poll a minute)
last_page_poll = None  # clock() when an open app page last polled /health
last_page_day = None  # ({dates}, clock()) of the days the open app page last said the user is working on (`day`)
AUDIT_FILE = RUNTIME / 'audit.jsonl'
pending_review = None  # ISO day the daily watcher drafted and the open page should show


def note_activity() -> None:
    global last_activity
    last_activity = clock()


@app.middleware('http')
async def local_requests(request: Request, call_next):
    origin = request.headers.get('origin')
    if origin and not LOCAL_ORIGIN_PATTERN.match(origin):
        return JSONResponse({'detail': 'Only the local application may access this API.'}, status_code=403)
    if (request.method == 'POST' or request.url.path in ('/tickets', '/task-options', '/status', '/settings')
            or request.url.path.startswith(('/agent/', '/assign/'))) and request.headers.get('x-ace-client') != '1':
        return JSONResponse({'detail': 'Missing local application request header.'}, status_code=403)
    if int(request.headers.get('content-length', '0')) > 12 * 1024 * 1024:
        return JSONResponse({'detail': 'Request too large.'}, status_code=413)
    counted = (request.method, request.url.path) not in BACKGROUND_POLLS
    if counted:
        note_activity()
    response = await call_next(request)
    response.headers['Cache-Control'] = 'no-store'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    if counted:
        body = response.body_iterator

        async def stamped():  # streamed answers (fills, agent runs) finish when their last event is sent
            try:
                async for chunk in body:
                    yield chunk
            finally:
                note_activity()
        response.body_iterator = stamped()
    return response


@app.exception_handler(ProviderError)
async def provider_error(request, exc):
    return JSONResponse({'detail': str(exc)}, status_code=502)


@app.exception_handler(PortalError)
async def portal_error(request, exc):
    return JSONResponse({'detail': str(exc)}, status_code=409)


@app.exception_handler(ValueError)
async def value_error(request, exc):
    return JSONResponse({'detail': str(exc)}, status_code=422)


def reject_agent_draft(errors: list[str]) -> None:
    run = agent_drafts.current
    if run:
        run.rejects += 1
        run.last_errors = errors


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError):
    # Invalid shapes never enter agent_submit; they still consume a correction attempt.
    if request.url.path == '/agent/submit':
        reject_agent_draft([f"{'.'.join(map(str, error['loc']))}: {error['msg']}" for error in exc.errors()])
    return await request_validation_exception_handler(request, exc)


def ace_tab_open(ace) -> bool:
    """True while the session's visible ACE browser has a page open (e.g. a filled day waiting to be saved).
    The hidden reader (reader_context) is not counted. When it cannot be told, say True so no restart closes it."""
    try:
        browser, context = ace.browser, ace.context
        if context is None or browser is None or not browser.is_connected():
            return False
        return any(not page.is_closed() for page in context.pages)
    except Exception:
        return True


def app_busy() -> bool:
    """True while the app is working or in use (ACE fill/read, drafting, a ticket assignment run, an ACE tab open,
    a request in the last QUIET_SECONDS): the launcher then waits before restarting for an update."""
    recent = last_activity is not None and clock() - last_activity < QUIET_SECONDS
    return bool(session.lock.locked() or agent_session.lock.locked() or planning_lock.locked()
                or agent_drafts.current is not None or assign_service.running or assign_service.lock.locked()
                or ace_tab_open(session) or ace_tab_open(agent_session) or recent)


@app.get('/health')
async def health(page: int = 0, day: str = ''):
    global last_page_poll, last_page_day
    if page:
        last_page_poll = clock()
        days = {d for d in (part.strip() for part in day.split(',')) if re.fullmatch(r'\d{4}-\d{2}-\d{2}', d)}
        last_page_day = (days, clock()) if days else None
    today = today_ist()
    lo, hi = shift_window(today)
    lunch = lunch_time()
    page_open = last_page_poll is not None and clock() - last_page_poll < PAGE_OPEN_SECONDS
    return {'pageOpen': page_open, 'pendingReview': pending_review, 'status': 'ok', 'today': today_ist().isoformat(), 'saveEnabled': timesheet_autosave(),
            'providers': {name: bool(setting(name + '_API_KEY')) for name in ('SARVAM',)}, 'busy': app_busy(), 'ace': getattr(session, 'activity', None), 'version': app_version(), 'shift': {'start': clock_text(day_start(today)), 'earliest': clock_text(lo), 'latest': clock_text(hi), 'lunch': None if lunch is None else clock_text(lunch)}}


@app.post('/review')
async def review_set(request: ReviewDay):
    global pending_review
    pending_review = request.day.isoformat()
    return {'ok': True}


@app.post('/review/seen')
async def review_seen(request: ReviewDay):
    global pending_review
    if pending_review == request.day.isoformat():
        pending_review = None
    return {'ok': True}


@app.get('/settings')
async def settings_read():
    return app_settings.read_settings()


@app.post('/settings')
async def settings_save(update: app_settings.SettingsUpdate):
    if session.lock.locked():
        raise HTTPException(409, busy_message(session).replace('Wait for it to finish', 'Save the settings when it has finished'))
    result = app_settings.save_settings(update)
    return {**result, 'settings': app_settings.read_settings()}


@app.post('/ace/stop')
async def ace_stop():
    """Stop the running ACE job at its next safe point: between days or tickets, never halfway through one."""
    label = request_stop(session)
    return {'stopping': label}


LOGIN_CHECK = 'login_check.json'  # a throwaway login, so the test never reuses saved cookies


@app.post('/settings/test-login')
async def settings_test_login():
    """Signs in to ACE with the saved user name and password in a separate hidden browser. Changes nothing in ACE."""
    check = Session(state=LOGIN_CHECK)
    check.state_file.unlink(missing_ok=True)
    try:
        await check.background('/TimeSheet/TimeSheet.aspx?Mpg=P3')
    except PortalError as exc:
        if 'did not complete' in str(exc) or 'expired' in str(exc) or 'USERNAME' in str(exc):
            raise PortalError('ACE did not accept this user name and password. Check them, save, and test again.') from None
        raise
    except Exception:
        raise PortalError('Could not reach ACE. Check your internet or office network, then test again.') from None
    finally:
        try:
            await check.close()
        except Exception:
            pass
        check.state_file.unlink(missing_ok=True)
    return {'ok': True, 'message': 'Signed in to ACE. Your login works.'}


_version = None


def version_info(log_line: str, count: str) -> dict:
    """{number, date, commit, note} from `git log -1 --format=%h%x09%cs%x09%s` and `git rev-list --count HEAD`.
    number is 1.<commits on main>: it goes up with every push and matches what Setup's last page shows."""
    commit, day, subject = log_line.split('\t', 2)
    subject = re.sub(r'^\w+(\([^)]*\))?!?:\s*', '', subject)
    return {'number': f'1.{int(count)}', 'date': day, 'commit': commit, 'note': subject[:1].upper() + subject[1:]}


def app_version() -> dict | None:
    """The running code's version and a plain one-line note of what it changed (Help, top bar, "Updated" note)."""
    global _version
    if _version is None:
        try:
            import subprocess
            git = lambda *args: subprocess.run(['git', *args], cwd=ROOT, capture_output=True, text=True, timeout=5,
                                               **NO_WINDOW).stdout.strip()
            _version = version_info(git('log', '-1', '--format=%h%x09%cs%x09%s'), git('rev-list', '--count', 'HEAD'))
        except Exception:
            _version = {}
    return _version or None


@app.post('/settings/pick-folder')
async def settings_pick_folder():
    try:
        return {'folder': await asyncio.to_thread(app_settings.pick_folder)}
    except Exception as exc:  # no desktop session (e.g. tests) or tkinter missing
        raise HTTPException(422, 'Could not open the folder picker. Type the folder path instead.') from exc


@app.post('/transcribe')
async def speech(audio: UploadFile = File(...)):
    data = await audio.read(10 * 1024 * 1024 + 1)
    if not data or len(data) > 10 * 1024 * 1024:
        raise HTTPException(413, 'Audio must be nonempty and no larger than 10 MB.')
    if audio.content_type not in ('audio/webm', 'audio/ogg', 'audio/wav', 'audio/mp4', 'audio/mpeg'):
        raise HTTPException(415, 'Unsupported recording format.')
    return {'transcript': await transcribe(data, 'recording.' + {'audio/webm':'webm', 'audio/ogg':'ogg',
        'audio/wav':'wav', 'audio/mp4':'m4a', 'audio/mpeg':'mp3'}[audio.content_type], audio.content_type)}


def optional_tickets():
    tickets = portal.ticket_cache
    if tickets is None:
        portal.load_cached_tickets()
        tickets = portal.ticket_cache
    if not tickets:
        return [], 'Tickets are unavailable, so tasks are untagged. Retry loading tickets in the app to enable matching.'
    return tickets, None


@app.get('/tickets')
async def tickets():
    try:
        return await portal.tickets()
    except PortalError:
        raise
    except Exception:
        import traceback
        traceback.print_exc()
        raise PortalError('Could not load assigned tickets. Check the opened ACE browser or retry, or open the terminal for details.') from None


class TicketIdeaRequest(BaseModel):
    fromDate: date
    toDate: date


@app.post('/ticket-ideas')
async def ticket_ideas(request: TicketIdeaRequest):
    if request.fromDate > request.toDate or request.toDate > today_ist() or request.toDate - request.fromDate > timedelta(days=30):
        raise HTTPException(422, 'Choose up to 31 past or current days in order.')
    return await asyncio.to_thread(find_ticket_ideas, request.fromDate, request.toDate)


class NotesDay(BaseModel):
    date: date
    notes: str = Field(min_length=1, max_length=20000)


class NotesPlanRequest(BaseModel):
    days: list[NotesDay] = Field(min_length=1, max_length=31)


@app.post('/plan/notes')
async def plan_from_notes(request: NotesPlanRequest):
    """Rows from the person's own notes, one per line, with times set by the usual day rules. No AI helper needed."""
    from backend.services.planner import build_day_plan, notes_to_items
    from backend.services.row_clients import assign_clients
    if not getattr(portal, 'ticket_cache', None):
        portal.load_cached_tickets()  # the Assigned list read earlier; no slow lookup here
    tickets = getattr(portal, 'ticket_cache', None) or []
    plans, skipped = [], []
    for day in request.days:
        if not is_working_day(day.date):
            skipped.append(f'{day.date:%a %d %b} is a Sunday, so it was skipped.')
            continue
        items, warnings = notes_to_items(day.notes, tickets)
        if not items:
            raise HTTPException(422, f'Write at least one line about what you did on {day.date:%d %b}.')
        assign_clients(items, tickets, warnings)
        plans.append(build_day_plan(day.date, items, warnings, 'Made from your notes. Check each row.'))
    return {'plans': plans, 'skipped': skipped}


@app.post('/validate')
async def validate(plans: list[DayPlan]):
    if not plans or len(plans) > 45 or len({p.date for p in plans}) != len(plans):
        raise HTTPException(422, 'Provide 1–45 plans with unique dates.')
    return {'valid': True}


@app.post('/fill')
async def fill(plans: DayPlan | list[DayPlan], save: bool = False):
    """Fills each day in ACE. Clicks Save only when the click asked for it (?save=1) and the setting is on."""
    items = plans if isinstance(plans, list) else [plans]
    await validate(items)
    problem = app_settings.unknown_ace_field(items)
    if problem:
        raise HTTPException(422, problem)
    return await portal.fill(items, save=save and timesheet_autosave())


class AutoFillRequest(BaseModel):
    day: date


def page_shows(day: str) -> bool:
    """True when an open app page said, recently, that the user changed or is acting on this date (edited rows, a
    fill, a recording or a draft run). A plan that is only loaded, such as the morning review, is not reported."""
    return bool(last_page_day and day in last_page_day[0] and clock() - last_page_day[1] < PAGE_OPEN_SECONDS)


def _auto_saved_before(day: date) -> bool:
    """The audit log holds a save of this day made by the auto-fill (one the launcher may not have heard about),
    including one whose re-read failed then and that ACE now shows."""
    try:
        lines = AUDIT_FILE.read_text(encoding='utf-8').splitlines()
    except OSError:
        return False
    needle = day.isoformat()
    for line in lines:
        if '"auto": true' not in line or needle not in line:  # cheap pre-filter before parsing
            continue
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if (record.get('event') in ('saved', 'save_unconfirmed') and record.get('auto') is True
                and (record.get('plan') or {}).get('date') == day.isoformat()):
            return True
    return False


@app.post('/fill/auto')
async def fill_auto(request: AutoFillRequest):
    """The launcher's morning fill: one past day that is still empty in ACE is filled from its stored draft and saved.

    The checks happen here, in one place: the settings, the day, ACE (only missing or failed days), the draft, the day
    rules, and whether the user has the day open (decided under the ACE lock, in portal.fill)."""
    day = request.day
    if not (app_settings.auto_fill_on() and timesheet_autosave()):
        raise HTTPException(422, 'Auto-fill is off. Turn on "Fill and save my timesheet myself" and auto-save in Settings.')
    if day not in overdue_days(today_ist()):
        raise HTTPException(422, 'Only the last three working days before today can be filled automatically.')
    if page_shows(day.isoformat()):  # the user is changing this day in the app: no ACE read, no fill
        return {'status': 'in_use', 'message': f'{day:%d %b} is open in ACE Assistant with your changes.'}
    if session.lock.locked():
        raise HTTPException(409, busy_message(session))
    try:
        checked = await scanner.scan_day(day)
    except StoredFileError as exc:
        raise HTTPException(503, str(exc))
    if checked.get('status') not in ('missing', 'failed'):
        if await asyncio.to_thread(_auto_saved_before, day):  # saved earlier by the auto-fill, perhaps unseen by the launcher: say so once
            return {'status': 'saved', 'message': f'{day:%d %b} was filled and saved from the draft.'}
        return {'status': 'not_empty', 'message': f'{day:%d %b} is not empty in ACE, so it was left alone.'}
    plan = agent_drafts.store.load(day)  # loads through DayPlan, which applies the day rules
    if plan is None:
        if agent_drafts.store.has_record(day):
            return {'status': 'invalid', 'message': f'The draft for {day:%d %b} breaks the day rules.'}
        return {'status': 'no_draft', 'message': f'There is no draft for {day:%d %b}.'}
    problem = app_settings.unknown_ace_field([plan])
    if problem:
        return {'status': 'invalid', 'message': problem}
    result = await portal.fill([plan], save=True, auto=True, in_use=page_shows)
    filled = (result.get('days') or [{}])[0]
    state = filled.get('status')
    if result.get('saved'):
        return {'status': 'saved', 'message': f'{day:%d %b} was filled and saved from the draft.'}
    if state == 'in_use':
        return {'status': 'in_use', 'message': filled.get('message') or f'{day:%d %b} is in use.'}
    if state == 'skipped':  # rows were saved in between: not ours to touch
        return {'status': 'not_empty', 'message': filled.get('message') or f'{day:%d %b} already has saved rows.'}
    if state == 'filled':
        return {'status': 'filled', 'message': filled.get('message') or f'{day:%d %b} was filled, not saved.'}
    return {'status': 'not_saved', 'message': filled.get('message') or f'{day:%d %b} could not be saved.'}


def task_options(form):
    return {'options': option_texts(form), 'employees': form.get('employees', []), 'assignee': creator.assignee,
            'loadedAt': form.get('loadedAt'), 'ownWork': {'client': ts_client(), 'module': ts_module()}}


@app.get('/task-options')
async def get_task_options():
    return task_options(load_form())


@app.post('/task-options/refresh')
async def refresh_task_options():
    return task_options(await creator.refresh_options())


@app.post('/tasks/plan')
async def plan_tasks(request: TaskPlanRequest):
    async with planning_lock:
        existing = optional_tickets()[0] if request.checkExisting else ()
        return {'tasks': await make_task_drafts(request.transcript, request.defaults, today_ist(),
                                                agent=request.agent, existing=existing)}


@app.post('/tasks/from-timesheet')
async def tasks_from_timesheet(request: TimesheetTicketRequest):
    known = [t.ticket for t in portal.ticket_cache or []]
    return {'tasks': ticket_drafts_for_timesheet(request.days, load_form(), today_ist()), 'known': known}


@app.post('/tasks/link-tickets')
async def link_tickets(request: TicketLinkRequest):
    assigned = await tickets()
    return {'links': match_new_tickets(request.descriptions, assigned, request.known),
            'tickets': [t.model_dump() for t in assigned]}


@app.post('/tasks/fill')
async def fill_tasks(drafts: list[TaskDraft]):
    if not 1 <= len(drafts) <= 30:
        raise HTTPException(422, 'Provide 1–30 tasks.')
    check_drafts(drafts, load_form())
    return await creator.fill(drafts)


@app.post('/tasks/create')
async def create_tasks(drafts: list[TaskDraft]):
    """Fills, checks and saves each reviewed ticket in ACE. Tickets only: timesheets are saved by /fill, and only
    when the user turned on "Save timesheets in ACE automatically"."""
    if not 1 <= len(drafts) <= 30:
        raise HTTPException(422, 'Provide 1–30 tasks.')
    check_drafts(drafts, load_form())
    mine = optional_tickets()[0]
    known = [t.ticket for t in mine]
    # A draft whose description matches one of the user's tickets is not created again.
    result = await creator.fill(drafts, save=True, known=mine)
    missing = [r for r in result['tasks'] if r['status'] in ('saved', 'unconfirmed') and not r.get('ticket')]
    if missing:
        # ACE did not show the new number, so find each ticket in the Assigned list by its description.
        try:
            assigned = await tickets()
            links = match_new_tickets([drafts[r['index'] - 1].description for r in missing], assigned, known)
            for r, ticket in zip(missing, links):
                if ticket:
                    r.update(ticket=ticket, status='saved', message=f'Saved in ACE as {ticket}.')
                    d = drafts[r['index'] - 1]
                    creator.record_number(d.description, ticket, creator.assignee_for(d))  # named by later duplicates
            result['tickets'] = [t.model_dump() for t in assigned]
        except PortalError:
            pass
    return result


def assign_account():
    return {'account': setting(f'{ASSIGN_ACCOUNT}_USERNAME'), 'ready': bool(setting(f'{ASSIGN_ACCOUNT}_PASSWORD')),
            'sheetUrl': setting('ACE_ASSIGN_SHEET_URL'), 'path': str(assign_service.test_sheet)}


def require_assign_account():
    if not setting(f'{ASSIGN_ACCOUNT}_USERNAME') or not setting(f'{ASSIGN_ACCOUNT}_PASSWORD'):
        raise HTTPException(422, f'Set {ASSIGN_ACCOUNT}_USERNAME and {ASSIGN_ACCOUNT}_PASSWORD in .env and restart the app.')


@app.get('/assign/settings')
async def get_assign_settings():
    return {'settings': load_assign_settings().model_dump(), 'saved': ASSIGN_SETTINGS_FILE.exists(), **assign_account()}


@app.post('/assign/settings')
async def post_assign_settings(settings: AssignSettings):
    save_assign_settings(settings)
    return {'settings': settings.model_dump(), 'saved': True}


@app.post('/assign/sheet')
async def assign_sheet(request: SheetRequest | None = None):
    """The bug sheet (the live OneDrive sheet, or the local test copy) as columns and rows."""
    settings = load_assign_settings()
    if request and request.source:
        settings.source = request.source
    if request and request.sheetTab:
        settings.sheetTab = request.sheetTab
    columns, rows = await assign_service.read(settings)
    return {'columns': [h for _, h in columns], 'rows': rows, 'source': settings.source, **assign_account()}


class SheetUrlRequest(BaseModel):
    url: str = Field(max_length=2000, pattern=r'^https://(onedrive\.live\.com|1drv\.ms|[\w-]+\.sharepoint\.com)/\S*$')


@app.post('/assign/sheet-url')
async def assign_sheet_url(request: SheetUrlRequest):
    """Saves the sheet link as ACE_ASSIGN_SHEET_URL in .env; no other .env line changes."""
    save_setting('ACE_ASSIGN_SHEET_URL', request.url)
    return {'sheetUrl': setting('ACE_ASSIGN_SHEET_URL')}


@app.post('/assign/create')
async def assign_create(request: AssignRequest):
    """Fills (and with save=True saves) one ticket per sheet row as ASSIGN_ACCOUNT, then writes each new number to its row."""
    require_assign_account()
    return await assign_service.create(request)


@app.get('/assign/auto')
async def get_assign_auto():
    return assign_service.auto_summary()


@app.post('/assign/auto')
async def post_assign_auto(request: AutoRequest):
    """Switches the 30-minute run on (rows waiting right now are left for the user) or off."""
    if request.on:
        require_assign_account()
    return await assign_service.set_auto(request.on)


@app.post('/assign/run-now')
async def assign_run_now(request: RunRequest):
    """Starts a run in the background with the saved settings: the first `count` Open rows without a number right now
    (all when empty), including rows set aside when the timer was switched on. Poll GET /assign/auto for progress;
    POST /assign/stop ends it."""
    require_assign_account()
    if assign_service.running:
        raise HTTPException(409, 'A run is already going. Stop it or wait for it to finish.')
    return {'auto': assign_service.start_run(request.count)}


@app.post('/assign/stop')
async def assign_stop():
    """Stops the run going now after the ticket in progress; numbers of saved tickets are still written to the sheet."""
    return {'auto': assign_service.stop()}


MONTH_PATTERN = re.compile(r'^\d{4}-(0[1-9]|1[0-2])$')


def check_month(month):
    if not MONTH_PATTERN.match(month or ''):
        raise HTTPException(422, 'Month must look like YYYY-MM.')
    if month > today_ist().strftime('%Y-%m'):
        raise HTTPException(422, 'That month has not started yet.')


class StatusRefresh(BaseModel):
    month: str
    full: bool = False


class LeaveMark(BaseModel):
    day: date
    leave: bool


class DayCheck(BaseModel):
    day: date


@app.get('/status')
async def status(month: str):
    check_month(month)
    return month_status(month, today_ist())


@app.post('/status/check-day')
async def status_check_day(request: DayCheck):
    day = request.day
    if not is_working_day(day) or day > today_ist():
        raise HTTPException(422, 'Only past or current working days can be checked.')
    try:
        return await scanner.scan_day(day)
    except StoredFileError as exc:
        raise HTTPException(503, str(exc))


@app.post('/status/leave')
async def status_leave(mark: LeaveMark):
    if not is_working_day(mark.day) or mark.day > today_ist():
        raise HTTPException(422, 'Only past or current working days can be marked as leave.')
    try:
        set_leave(mark.day.isoformat(), mark.leave)
    except StoredFileError as exc:
        raise HTTPException(503, str(exc))
    return month_status(mark.day.strftime('%Y-%m'), today_ist())


@app.post('/status/refresh-stream')
async def status_refresh(request: StatusRefresh):
    check_month(request.month)

    async def event_generator():
        queue = asyncio.Queue()

        def on_progress(step, detail=None, icon=None):
            queue.put_nowait({'type': 'step', 'step': step, 'detail': detail, 'icon': icon or 'info',
                              'time': datetime.now().strftime('%H:%M:%S')})

        async def worker():
            try:
                checked = await scanner.scan(request.month, today_ist(), request.full, on_progress)
                queue.put_nowait({'type': 'result', 'checked': checked,
                                  'status': month_status(request.month, today_ist())})
            except Exception as e:
                queue.put_nowait({'type': 'error', 'message': str(e) or 'ACE check failed. See the terminal for details.'})
            finally:
                queue.put_nowait(None)

        task = asyncio.create_task(worker())
        try:
            while True:
                item = await queue.get()
                if item is None:
                    break
                yield f"data: {json.dumps(item)}\n\n"
        finally:
            await task

    return StreamingResponse(event_generator(), media_type="text/event-stream")


def agent_day_context(day: date) -> dict:
    run = agent_drafts.current
    if run and run.day == day:
        # Context and draft validation share one scan, even for concurrent tool calls.
        with run.context_lock:
            if run.context is None:
                run.context = day_context(day, run.notes, optional_tickets()[0])
            return run.context
    return day_context(day, None, optional_tickets()[0])


def agent_step(message: str) -> None:
    run = agent_drafts.current
    if run:
        run.events.append({'type': 'step', 'step': message[:200], 'detail': None, 'icon': 'ai',
                               'time': datetime.now().strftime('%H:%M:%S')})


@app.get('/agent/context')
async def agent_context(date: date):
    context = await asyncio.to_thread(agent_day_context, date)
    run = agent_drafts.current
    if run and run.day == date:
        run.context_seen = True
        run.context = context
    return context


@app.get('/agent/tickets/{aspl}')
async def agent_ticket(aspl: str):
    tickets, _ = await asyncio.to_thread(load_user_tickets, optional_tickets()[0])
    match = next((t for t in tickets if t.ticket == aspl.strip().upper()), None)
    if not match:
        raise HTTPException(404, 'Not one of your tickets.')
    return match


@app.post('/agent/submit')
async def agent_submit(draft: AgentDraft):
    active = agent_drafts.current
    if active and active.day != draft.date:
        error = f'This run is drafting {active.day}; do not submit another date.'
        reject_agent_draft([error])
        raise HTTPException(422, error)
    context = await asyncio.to_thread(agent_day_context, draft.date)
    # Recheck mutable ACE/leave state without repeating the filesystem scan.
    active = agent_drafts.current
    reason = skip_reason(draft.date) if active and active.day == draft.date and active.context is not None else None
    if reason:
        reject_agent_draft([reason])
        raise HTTPException(422, reason)
    tickets, _ = await asyncio.to_thread(load_user_tickets, optional_tickets()[0])
    plan, errors = accept_draft(draft, tickets, context)
    run = agent_drafts.current
    if errors:
        reject_agent_draft(errors)
        agent_step(f'Draft for {draft.date} needs changes: {errors[0]}')
        return JSONResponse({'detail': errors}, status_code=422)
    agent_drafts.store.save(plan)
    if run and run.day == draft.date:
        run.plan = plan
    agent_step(f'Draft for {draft.date} received ({len(plan.tasks)} tasks)')
    return {'plan': plan.model_dump(mode='json')}


class AgentEvent(BaseModel):
    message: str


@app.post('/agent/event')
async def agent_event(event: AgentEvent):
    agent_step(event.message)
    return {'ok': True}


@app.get('/agent/agents')
async def agent_agents():
    return agent_runner.available_agents()


# The AI helpers people use with their own subscription (welcome step 3 and Settings): find, install, sign in, test.
@app.get('/agent/tools')
async def agent_tools():
    from backend.services import ai_tools
    return {'tools': await asyncio.to_thread(ai_tools.status), 'default': setting('AGENT_DEFAULT', 'antigravity')}


@app.post('/agent/tools/{tool_id}/{action}')
async def agent_tool_action(tool_id: str, action: str):
    from backend.services import ai_tools
    steps = {'install': ai_tools.install, 'sign-in': ai_tools.sign_in, 'test': ai_tools.test}
    if action not in steps:
        raise HTTPException(404, 'Unknown action.')
    try:
        return await asyncio.to_thread(steps[action], tool_id)
    except ai_tools.ToolError as exc:
        raise HTTPException(422, str(exc)) from None


class AgentDraftRequest(BaseModel):
    fromDate: date
    toDate: date | None = None
    agent: str
    notes: str = Field(default='', max_length=20000)
    perDay: dict[date, str] = Field(default_factory=dict)


@app.post('/agent/draft-stream')
async def agent_draft_stream(request: AgentDraftRequest, raw: Request):
    if not any(a['id'] == request.agent and a['installed'] and a['verified'] for a in agent_runner.available_agents()):
        raise HTTPException(422, 'Choose an available agent.')
    end = request.toDate or request.fromDate
    if not 0 <= (end - request.fromDate).days <= 62:
        raise HTTPException(422, 'Date range must be ordered and at most 63 calendar days.')
    dates = working_dates(request.fromDate, end)
    if not dates:
        raise HTTPException(422, 'This range contains no working dates.')
    base_url = f'http://127.0.0.1:{raw.url.port}'

    async def event_generator():
        queue = asyncio.Queue()

        def on_progress(step: str, detail: str | None = None, icon: str | None = None):
            queue.put_nowait({'type': 'step', 'step': step, 'detail': detail, 'icon': icon or 'info',
                              'time': datetime.now().strftime('%H:%M:%S')})

        async def worker():
            try:
                async with planning_lock:
                    plans, no_work, skipped, failed = [], [], [], []
                    shared = len(dates) > 1 and request.notes.strip()
                    demoted = set()
                    for day in dates:
                        reason = await asyncio.to_thread(skip_reason, day)
                        if reason:
                            skipped.append(reason)
                            on_progress(reason, None, 'check')
                            continue
                        notes = request.perDay.get(day, request.notes).strip()
                        if shared and day not in request.perDay:
                            notes = (f'(These notes cover {dates[0]} to {dates[-1]}; use only items that clearly '
                                     f'belong to {day}.)\n{notes}')
                        try:
                            plan = await agent_runner.draft_with_fallback(
                                request.agent, day, notes, on_progress, base_url=base_url, demoted=demoted,
                                shared_notes=bool(shared and day not in request.perDay))
                        except ProviderError as error:
                            failed.append({'date': day.isoformat(), 'message': str(error)})
                            on_progress(f'Could not draft {day.isoformat()}: {error}', None, 'info')
                            continue
                        if plan and shared and day not in request.perDay:
                            plan.warnings.append('Shared notes repeated for this date. Confirm that every task applies to this day.')
                        if plan:
                            plans.append(plan.model_dump(mode='json'))
                        else:
                            no_work.append(day.isoformat())
                            on_progress(f'No work found for {day.isoformat()}; dictate the day instead.', None, 'info')
                    queue.put_nowait({'type': 'result', 'plans': plans, 'noWork': no_work, 'skipped': skipped,
                                     'failed': failed})
            except Exception as e:
                queue.put_nowait({'type': 'error', 'message': str(e)})
            finally:
                queue.put_nowait(None)

        task = asyncio.create_task(worker())
        try:
            while True:
                item = await queue.get()
                if item is None:
                    break
                yield f"data: {json.dumps(item)}\n\n"
        finally:
            if not task.done():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    return StreamingResponse(event_generator(), media_type="text/event-stream")


@app.get('/agent/drafts')
async def agent_drafts_list():
    return agent_drafts.store.list()


@app.get('/agent/drafts/{day}')
async def agent_draft(day: date):
    plan = agent_drafts.store.load(day)
    if not plan:
        raise HTTPException(404, 'No agent draft for that date.')
    return plan


@app.get('/screenshots/{name}')
async def screenshot(name: str):
    if not re.fullmatch(r'(\d{4}-\d{2}-\d{2}|task)-[a-f0-9]{12}\.png', name) or not (RUNTIME / name).is_file():
        raise HTTPException(404)
    return FileResponse(RUNTIME / name)


# Deliberately no /save endpoint, no ticket mutation and no task Save click.
DIST = ROOT / 'frontend' / 'dist'
if DIST.exists():
    app.mount('/', StaticFiles(directory=DIST, html=True), name='frontend')
