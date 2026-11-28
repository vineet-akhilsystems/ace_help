import asyncio
import re
from contextlib import asynccontextmanager
from datetime import datetime
from urllib.parse import urlparse
from backend.config import RUNTIME, setting


class PortalError(RuntimeError):
    pass


SLOW_PAGE = 45000  # ms allowed for an ACE document to arrive
STOPPED = 'Stopped by you. Everything finished before Stop is kept.'


@asynccontextmanager
async def work(session, label, stoppable=False):
    """Hold the session's ACE lock for one job and name it (session.activity), so a busy message, /health and the
    Stop button can say what is running. stoppable: the job checks should_stop() between its steps. Works on any
    object with a .lock, including test fakes."""
    async with session.lock:
        session.activity = {'label': label, 'since': datetime.now().strftime('%H:%M'), 'stoppable': stoppable}
        session.stop_requested = False
        try:
            yield
        finally:
            session.activity, session.stop_requested = None, False


def busy_message(session) -> str:
    activity = getattr(session, 'activity', None)
    if not activity:
        return 'ACE is busy. Try again when it finishes.'
    return f"ACE is busy: {activity['label']} (since {activity['since']}). Wait for it to finish, or press Stop."


def request_stop(session):
    """Ask the running job to stop at its next safe point (between days or tickets). Returns its label, or None."""
    activity = getattr(session, 'activity', None)
    if not activity or not activity.get('stoppable'):
        return None
    session.stop_requested = True
    return activity['label']


def should_stop(session) -> bool:
    return bool(getattr(session, 'stop_requested', False))


class Session:
    # account names the .env pair (<account>_USERNAME / _PASSWORD); each account keeps its own login cookies.
    def __init__(self, account='ACE', state='storage_state.json'):
        self.account, self.state_file = account, RUNTIME / state
        self.lock = asyncio.Lock()
        self.activity, self.stop_requested = None, False  # see work()
        self.driver = self.browser = self.context = None
        self.reader = self.reader_context = self.background_page = None
        self.base = setting('ACE_BASE_URL', 'http://ace.akhilsystems.com', 'BASE_URL').rstrip('/')
        if urlparse(self.base).hostname != 'ace.akhilsystems.com':
            raise ValueError('ACE_BASE_URL must point to ace.akhilsystems.com.')

    async def start(self):
        if self.browser and self.browser.is_connected():
            return
        self.browser, self.context = await self.launch(headless=False)

    async def launch(self, headless):
        try:
            from playwright.async_api import async_playwright
        except ImportError as exc:
            if 'Application Control policy' in str(exc):
                raise PortalError(
                    'Windows Application Control blocked the Playwright greenlet DLL. '
                    'Planning is available, but ACE browser actions require your IT administrator '
                    'to allow the installed Python/greenlet package.'
                ) from exc
            raise
        if not self.driver:
            self.driver = await async_playwright().start()
        # Use the system-installed Chrome/Edge by default. On machines with a Windows
        # Application Control policy (Smart App Control / WDAC / AppLocker), Playwright's
        # own downloaded Chromium is blocked ("spawn UNKNOWN"), while an installed,
        # signed browser is allow-listed. Set ACE_BROWSER_CHANNEL='' to use bundled Chromium.
        channel = setting('ACE_BROWSER_CHANNEL', 'chrome')
        kind = 'hidden reader' if headless else 'browser'
        print(f"[ACE Assistant] [BROWSER] Launching {kind} (channel={channel or 'bundled chromium'})...", flush=True)
        args = [] if headless else ['--start-maximized']
        # ACE currently serves HTTP only. New Chrome HTTPS-first defaults block
        # navigation with ERR_BLOCKED_BY_CLIENT before its login page can load.
        # Apply the compatibility option only to this app's HTTP ACE sessions.
        # https://pptr.dev/next/troubleshooting#neterr_blocked_by_client-when-navigating-to-an-http-url-in-chrome
        if urlparse(self.base).scheme == 'http':
            args.append('--disable-features=HttpsFirstBalancedModeAutoEnable')
        browser = await self.driver.chromium.launch(
            headless=headless,
            channel=channel or None,
            args=args
        )
        state = self.state_file
        context = await browser.new_context(
            storage_state=str(state) if state.exists() else None,
            timezone_id='Asia/Kolkata', viewport={'width': 1500, 'height': 950})
        context.set_default_timeout(15000)
        return browser, context

    async def close(self):
        if self.context:
            await self.context.close()
        if self.driver:
            await self.driver.stop()

    async def is_login(self, page):
        return await page.locator('input[type=password]').count() > 0

    async def login(self, page):
        mine = self.account == 'ACE'
        username = setting(f'{self.account}_USERNAME', legacy='USERNAME' if mine else '')
        password = setting(f'{self.account}_PASSWORD', legacy='PASSWORD' if mine else '')
        if not username or not password:
            raise PortalError(f'Set {self.account}_USERNAME and {self.account}_PASSWORD in .env, or sign in in the opened ACE browser.')
        user_selector = setting('ACE_USERNAME_SELECTOR') or '#txtUserID'
        pass_selector = setting('ACE_PASSWORD_SELECTOR') or '#txtPassword'
        button_selector = setting('ACE_LOGIN_SELECTOR') or '#btnLogin'
        # ACE presents the login form twice: the first submit returns to the same
        # login screen (e.g. Online Bug Tracker entry), and a second submit signs in.
        # Submit credentials up to 3 rounds until the password field disappears.
        for _ in range(3):
            if not await self.is_login(page):
                break
            user = page.locator(user_selector)
            secret = page.locator(pass_selector)
            button = page.locator(button_selector)
            if await user.count() != 1 or await secret.count() != 1 or await button.count() != 1:
                raise PortalError('Login controls are unavailable. Sign in in the opened browser and retry.')
            await user.fill(username)
            await secret.fill(password)
            async with page.expect_navigation(wait_until='domcontentloaded', timeout=SLOW_PAGE):
                await button.click()
        if await self.is_login(page):
            raise PortalError('ACE login did not complete. Check credentials or finish login in the browser.')
        await page.context.storage_state(path=str(self.state_file))

    async def background(self, path):
        # Status checks and ticket reads use one reusable page in a second, headless
        # Chrome. As a visible tab it sat beside the draft showing the same date with
        # an empty grid, which looked like a second, failed fill.
        if not (self.reader and self.reader.is_connected()):
            self.reader, self.reader_context = await self.launch(headless=True)
        page = self.background_page
        if page is None or page.is_closed():
            page = self.background_page = await self.reader_context.new_page()
        return await self.goto(page, path)

    async def open(self, path):
        await self.start()
        print(f"[ACE Assistant] [TAB] Opening new ACE tab for {path}", flush=True)
        return await self.goto(await self.context.new_page(), path)

    async def goto(self, page, path):
        await self.navigate(page, path)
        if await self.is_login(page):
            await self.login(page)
            await self.navigate(page, path)
        if await self.is_login(page):
            raise PortalError('ACE session expired. Sign in and retry.')
        return page

    async def navigate(self, page, path):
        # ACE's login page can take longer than the 15s default (its background image
        # alone stalls), so wait only for the document there; a signed-in page loads
        # fast and is allowed to settle fully.
        await page.goto(self.base + path, wait_until='domcontentloaded', timeout=SLOW_PAGE)
        if not await self.is_login(page):
            await page.wait_for_load_state('networkidle')
