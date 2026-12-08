"""Checks on a real Windows PC (run by .github/workflows/windows.yml): the parts the unit tests stub.

1. Only one launcher at a time (the named Windows mutex).
2. The start-at-sign-in Run key is written, recognised as current and removed (the original value is put back).
3. A tray notification can be shown (the way reminders reach the user on Windows).
4. The app starts and answers /health (no browser, no update check, no ACE).
5. The watcher tick sends a reminder through the tray icon and opens the review page when no page is open.
Exits non-zero on the first failure. Never signs in to ACE.
"""
import json
import subprocess
import sys
import time
import urllib.request
import winreg
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend import autostart, launcher  # noqa: E402
from backend.daily_watch import Outcome  # noqa: E402


def check(name, ok, detail=''):
    print(f"{'PASS' if ok else 'FAIL'} {name}{': ' + detail if detail else ''}", flush=True)
    if not ok:
        raise SystemExit(1)


def mutex():
    name = 'Local\\ACEAssistantLauncherSmoke'
    first = launcher.acquire_mutex(name)
    second = launcher.acquire_mutex(name)
    launcher.release_mutex(first)
    again = launcher.acquire_mutex(name)
    launcher.release_mutex(again)
    check('one launcher at a time (Windows mutex)', bool(first) and second is None and bool(again))


def run_key():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, autostart.RUN_KEY) as key:
            before = winreg.QueryValueEx(key, autostart.NAME)[0]
    except FileNotFoundError:
        before = None
    try:
        autostart.sync(True)
        current = autostart.is_current()
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, autostart.RUN_KEY) as key:
            value = winreg.QueryValueEx(key, autostart.NAME)[0]
        autostart.sync(False)
        check('sign-in Run key written and current',
              current and 'ace_assistant.pyw' in value and value.endswith('--background'), value)
        check('sign-in Run key removed', not autostart.is_enabled())
    finally:
        if before is not None:
            with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, autostart.RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
                winreg.SetValueEx(key, autostart.NAME, 0, winreg.REG_SZ, before)


def tray_icon():
    import pystray
    from PIL import Image
    icon = pystray.Icon('ace-assistant-smoke', Image.open(launcher.ICON), 'ACE Assistant smoke')
    icon.run_detached()
    try:
        time.sleep(2)
        icon.notify('You have not filled ACE for Mon 07 Dec. The draft is ready: review it and press Fill '
                    'before 11:00.', launcher.TITLE)
        time.sleep(1)
        check('tray notification shown', True)
        return icon
    except Exception as exc:
        icon.stop()
        check('tray notification shown', False, repr(exc))


def app_starts():
    code = 'from backend.launcher import serve; serve(open_browser=False, watch=False)'
    root = Path(__file__).resolve().parents[1]
    proc = subprocess.Popen([sys.executable, '-c', code], cwd=root)
    try:
        for _ in range(90):
            time.sleep(1)
            try:
                port = json.loads((root / 'runtime' / 'port.json').read_text(encoding='utf-8'))['port']
                with urllib.request.urlopen(f'http://127.0.0.1:{port}/health', timeout=5) as resp:
                    body = json.loads(resp.read())
                check('app starts and answers /health', body.get('status') == 'ok', f'port {port}')
                return
            except (OSError, ValueError, KeyError):
                if proc.poll() is not None:
                    check('app starts and answers /health', False, f'exited with {proc.returncode}')
        check('app starts and answers /health', False, 'no answer in 90 s')
    finally:
        proc.terminate()
        proc.wait(timeout=30)


def watcher_reminds(icon):
    class Client:
        def page_open(self):
            return False

        def review(self, day):
            raise AssertionError('an open page is never switched')

    sent, opened = [], []
    launcher.daily_wanted = lambda: True
    launcher.STATE_FILE = Path(__file__).resolve().parents[1] / 'runtime' / 'smoke_daily_watch.json'
    launcher.autostart.is_current = lambda **kw: True
    launcher.run_once = lambda *a, **kw: []
    launcher.remind_unfilled = lambda *a, **kw: [Outcome(date(2026, 12, 7), 'remind_draft')]

    def send(text, title, tray):
        sent.append(text)
        tray.notify(text, title)  # the real Windows path: notify.send(..., icon=tray)

    launcher.watch_tick('http://127.0.0.1:8765', {'icon': icon}, lambda: datetime(2026, 12, 8, 9, 30), Client(),
                        opened.append, send)
    launcher.STATE_FILE.unlink(missing_ok=True)
    check('watcher reminder sent through the tray', len(sent) == 1 and 'not filled ACE for Mon 07 Dec' in sent[0])
    check('watcher opens the review page', opened == ['http://127.0.0.1:8765/?review=2026-12-07'], str(opened))


if __name__ == '__main__':
    check('running on Windows', sys.platform == 'win32' and launcher.WINDOWS, sys.platform)
    mutex()
    run_key()
    tray = tray_icon()
    try:
        watcher_reminds(tray)
    finally:
        tray.stop()
    app_starts()
    print('All Windows checks passed.')
