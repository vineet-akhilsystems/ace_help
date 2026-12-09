"""Desktop entry point: the "ACE Assistant" shortcut runs `pythonw -m backend.launcher` (no console window).

1. If the app is already running, open it in the browser and stop.
2. Show a small "Starting ACE Assistant…" window while start.ps1 -PrepareOnly gets the latest code and, when it
   changed, installs and builds it.
3. Start the server, open the browser, and put an icon by the clock with Open and Quit.
4. While it runs, check for a newer version (10 minutes after start, then every hour). When one is waiting and the
   app is idle, stop and start a fresh launcher with --after-update, which gets and builds it like a normal start.
5. Every few minutes, the daily watcher drafts a day's timesheet near the end of the shift (and catches up on days
   missed) and tells the user by a message; it also keeps the start-at-sign-in entry in step with the setting.
   A start with --background (used at sign-in) stays quiet: no browser opens.
Everything printed goes to runtime/app.log; a failure shows a message that points there.

On macOS and Linux only steps 1, 3 (without the icon) and 5 run: start.ps1, the splash, the tray icon and the
self-update are Windows-only, so the copy is used as it is and messages are desktop notifications.
"""
import json
import os
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from datetime import datetime, time as day_time
from pathlib import Path

from backend import autostart, notify
from backend.app_rules import clock, day_start, lunch_time, record_day_start, today_ist
from backend.config import NO_WINDOW, ROOT, RUNTIME, setting, timesheet_autosave
from backend.daily_watch import (FIRST_TICK, STATE_FILE, TICK, BackendClient, day_end, fill_overdue,
                                 first_reminder_day, load_state, message, reconcile, remind_today, remind_unfilled,
                                 review_day, run_once, save_state)

HOST = '127.0.0.1'
ICON = ROOT / 'assets' / 'ace.ico'
LOG = RUNTIME / 'app.log'
TITLE = 'ACE Assistant'
FIRST_CHECK, CHECK_EVERY, BUSY_RETRY = 600, 3600, 60  # seconds
NOTIFY_SECONDS = 3  # lets the "Updating…" message show before the tray icon goes (the server has stopped by then)
UPDATING_MESSAGE = 'Updating ACE Assistant to the latest version…'
UPDATED_MESSAGE = 'ACE Assistant was updated. Refresh the page if it is open.'
FAILED_MESSAGE = ('ACE Assistant could not install the latest version; it keeps running. '
                  'Details are in runtime\\app.log.')
BUSY_STARTING_MESSAGE = 'ACE Assistant is starting or updating; try again in a minute.'
FAILED_FILE = RUNTIME / 'self_update.json'  # {"failedTarget": <origin/main sha>, "at": ...}
MUTEX_NAME = 'Local\\ACEAssistantLauncher'
WINDOWS = sys.platform == 'win32'
ERROR_ALREADY_EXISTS = 183
RESTART = False  # set by watch_updates: main() starts a fresh launcher once the server has stopped


def note(text: str) -> None:
    print(f'{datetime.now():%Y-%m-%d %H:%M:%S} [self-update] {text}', flush=True)


def git(*args) -> tuple[int, str]:
    # No window can show a sign-in prompt here: git must fail instead of waiting for one.
    env = {**os.environ, 'GIT_TERMINAL_PROMPT': '0', 'GCM_INTERACTIVE': 'never'}
    try:
        done = subprocess.run(['git', *args], cwd=ROOT, capture_output=True, text=True, timeout=120,
                              stdin=subprocess.DEVNULL, env=env, **NO_WINDOW)
        return done.returncode, done.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return 1, ''


def update_waiting(run=git) -> bool:
    """True when origin/main has newer code that update.ps1 would fast-forward to (same rules as update.ps1)."""
    code, branch = run('rev-parse', '--abbrev-ref', 'HEAD')
    if code or branch != 'main':
        return False
    code, changes = run('status', '--porcelain', '--untracked-files=no')
    if code or changes:
        return False
    if run('fetch', '--quiet', 'origin', 'main')[0]:
        return False
    (code, head), (remote_code, remote) = run('rev-parse', 'HEAD'), run('rev-parse', 'origin/main')
    if code or remote_code or not head or head == remote:
        return False
    if remote == failed_target():
        return False  # this version could not be applied; wait for a newer one
    FAILED_FILE.unlink(missing_ok=True)  # a newer origin/main is worth another try
    # Only fast-forward: a copy with its own commits is never updated, so restarting for it would repeat hourly.
    return run('merge-base', '--is-ancestor', 'HEAD', 'origin/main')[0] == 0


def failed_target() -> str | None:
    try:
        return json.loads(FAILED_FILE.read_text(encoding='utf-8')).get('failedTarget')
    except (OSError, ValueError, AttributeError):
        return None


def record_failed(target: str) -> None:
    """Remembers an origin/main version the restart could not apply, so the watch does not restart for it again."""
    if target:
        FAILED_FILE.write_text(json.dumps({'failedTarget': target, 'at': datetime.now().isoformat(timespec='seconds')}),
                               encoding='utf-8')
    note('update could not be applied; waiting for a newer version')


def can_keep_running(root: Path = ROOT) -> bool:
    """The installed app is there to serve even when the latest version could not be installed."""
    return (root / '.venv' / 'Scripts' / 'python.exe').exists() and (root / 'frontend' / 'dist' / 'index.html').exists()


def after_update_outcome(prepared: bool, before: str, now: str, keep_running: bool) -> tuple[str, str | None, bool]:
    """After a restart for an update: (what to do, tray message, record origin/main as a version that failed)."""
    if prepared and now and now != before:
        return 'serve', UPDATED_MESSAGE, False
    if prepared:
        return 'serve', None, True  # update.ps1 did not move HEAD
    return ('serve', FAILED_MESSAGE, True) if keep_running else ('error', None, True)


def lock_path(name: str) -> Path:
    return RUNTIME / (''.join(c if c.isalnum() else '-' for c in name).strip('-') + '.lock')


def acquire_lock(path: Path, wait_seconds: float = 0):
    """macOS/Linux: an open file holding an exclusive lock, or None when another launcher holds it. The OS drops the
    lock when the file is closed or the process ends, so a crashed launcher never blocks the next one."""
    import fcntl
    handle = path.open('a')
    deadline = time.monotonic() + wait_seconds
    while True:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return handle
        except OSError:
            if time.monotonic() >= deadline:
                handle.close()
                return None
            time.sleep(1)


def acquire_mutex(name: str = None, wait_seconds: float = 0):
    """A handle to the named Windows mutex (a lock file elsewhere), or None when another launcher holds it (after
    waiting up to wait_seconds). Only one launcher runs at a time; the handle is released by closing it (or by
    exiting)."""
    if not WINDOWS:
        return acquire_lock(lock_path(name or MUTEX_NAME), wait_seconds)
    import ctypes
    from ctypes import wintypes
    kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    deadline = time.monotonic() + wait_seconds
    while True:
        handle = kernel32.CreateMutexW(None, False, name or MUTEX_NAME)
        if handle and ctypes.get_last_error() != ERROR_ALREADY_EXISTS:
            return handle
        if handle:
            kernel32.CloseHandle(handle)
        if time.monotonic() >= deadline:
            return None
        time.sleep(1)


def release_mutex(handle) -> None:
    if handle and not WINDOWS:
        handle.close()
    elif handle:
        import ctypes
        from ctypes import wintypes
        kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle(handle)


def app_busy(url: str) -> bool | None:
    """Whether the running app is working on something; None when /health could not be read."""
    try:
        with urllib.request.urlopen(url + '/health', timeout=10) as response:
            busy = json.loads(response.read()).get('busy')
        return busy if isinstance(busy, bool) else None
    except (OSError, ValueError, AttributeError):
        return None


def next_step(update_available: bool, busy: bool | None) -> str:
    if not update_available:
        return 'wait'
    return 'restart' if busy is False else 'retry'


def restart_command(after_update: bool = True) -> list[str]:
    python = Path(sys.executable)
    windowless = python.with_name('pythonw.exe')
    command = [str(windowless if windowless.exists() else python), '-m', 'backend.launcher']
    return command + ['--after-update'] if after_update else command


def wait_while_serving(server, seconds: float) -> bool:
    """Sleeps; False as soon as the server is stopping."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if server.should_exit:
            return False
        time.sleep(1)
    return not server.should_exit


def watch_updates(server, url: str, icon_holder: dict, pause=wait_while_serving) -> None:
    """Background check for a newer version; stops the server for a restart once the app is idle."""
    global RESTART
    delay, update, said = FIRST_CHECK, False, None
    while pause(server, delay):
        if not update:  # the hourly check
            update = update_waiting()
            busy = app_busy(url) if update else None
        else:  # an update is waiting for the app to be idle: ask git again only once it is
            busy = app_busy(url)
            if busy is False:
                update = update_waiting()
        step = next_step(update, busy)
        if step == 'wait':
            note('no update waiting')  # hourly
            said, delay = step, CHECK_EVERY
        elif step == 'retry':
            if said != step:
                note('update waiting, the app is busy; checking every minute until it is idle')
            said, delay = step, BUSY_RETRY
        else:
            # Ask once more right before stopping: work may have started while git was checked.
            if server.should_exit:
                return  # the user pressed Quit meanwhile
            if app_busy(url) is not False:
                step, delay = 'retry', BUSY_RETRY
                if said != step:
                    note('update waiting, the app just became busy; checking every minute until it is idle')
                said = step
                continue
            if server.should_exit:
                return
            note('update waiting and the app is idle; restarting')
            RESTART = True
            server.should_exit = True
            icon = icon_holder.get('icon')
            try:
                if icon:
                    icon.notify(UPDATING_MESSAGE, TITLE)  # serve() stops the icon once the server has stopped
            except Exception as exc:  # the message is only a courtesy
                note(f'could not show the message: {exc!r}')
            return


def daily_wanted() -> bool:
    signed_in = setting('ACE_USERNAME', legacy='USERNAME') and setting('ACE_PASSWORD', legacy='PASSWORD')
    return bool(signed_in) and setting('ACE_REMINDER', '1').strip().lower() not in ('0', 'false', 'no', 'off')


def auto_fill_at() -> day_time:
    try:
        return day_time.fromisoformat(setting('ACE_AUTO_FILL_AT', '10:30').strip())
    except ValueError:
        return day_time(10, 30)


def auto_fill_wanted() -> bool:
    from backend import app_settings  # here, not at the top: the launcher starts before the splash installs packages
    return app_settings.auto_fill_on() and timesheet_autosave()  # a fill nobody saves would only leave rows open in an ACE tab


def log_watch(text: str) -> None:
    print(f'{datetime.now():%Y-%m-%d %H:%M:%S} [daily-watch] {text}', flush=True)


def watch_tick(url: str, icon_holder: dict, now, client, open_url, send) -> None:
    try:
        record_day_start(now())
    except Exception as exc:  # a missing start time only means the usual start is used
        log_watch(f'could not record the day start: {exc!r}')
    wanted = daily_wanted()
    try:
        # An entry from another folder or an older version is rewritten, not just left because it exists.
        if (not autostart.is_current()) if wanted else autostart.is_enabled():
            autostart.sync(wanted)
    except OSError as exc:
        log_watch(f'could not update start at sign-in: {exc!r}')
    if not wanted:
        return
    today = today_ist()
    state = load_state(STATE_FILE)
    outcomes, reminders, reopen = [], [], None
    start, override, lunch = clock(day_start(today)), setting('ACE_DAILY_WATCH_AT'), lunch_time() is not None
    try:
        outcomes = run_once(client, now(), today, start, state, setting('AGENT_DEFAULT', 'antigravity'), override,
                            lunch)
        if auto_fill_wanted():
            try:
                outcomes += fill_overdue(client, now(), today, state, auto_fill_at())
            except Exception as exc:  # the drafted days are still reported
                log_watch(f'auto-fill failed: {exc!r}')
        for remind in (remind_unfilled, remind_today):  # past days, then today before the day ends
            try:
                reminders += remind(client, now(), today, start, state, {o.day for o in outcomes + reminders},
                                    override, lunch)
            except Exception as exc:  # the other outcomes are still reported
                log_watch(f'reminder failed: {exc!r}')
        reopen = first_reminder_day(reminders, state, today)
    finally:  # keep the tries and done days counted before a failure
        save_state(STATE_FILE, state, today)
    outcomes = reconcile(outcomes) + reminders
    if not outcomes:
        return
    log_watch(', '.join(f'{o.day.isoformat()} {o.kind}' for o in outcomes))
    text = message(outcomes, day_end(start, override, lunch))
    if text:
        send(text, TITLE, icon_holder.get('icon'))
    day = review_day(outcomes)
    if day:
        if client.page_open():
            client.review(day)
        else:
            open_url(f'{url}/?review={day.isoformat()}')
    elif reopen and not client.page_open():  # the first reminder of a day brings the app back; an open page stays
        open_url(f'{url}/?review={reopen.isoformat()}')


def watch_daily(server, url: str, icon_holder: dict, pause=wait_while_serving, now=datetime.now, client=None,
                open_url=webbrowser.open, send=notify.send) -> None:
    """Drafts the day's timesheet near the end of the shift and tells the user; one bad tick never stops it."""
    client = client or BackendClient(url)
    delay = FIRST_TICK
    while pause(server, delay):
        delay = TICK
        try:
            watch_tick(url, icon_holder, now, client, open_url, send)
        except Exception as exc:  # the watcher must keep going
            log_watch(f'tick failed: {exc!r}')


def running_url() -> str | None:
    """The address of an ACE Assistant already running on this PC, if any."""
    try:
        port = json.loads((RUNTIME / 'port.json').read_text(encoding='utf-8'))['port']
        url = f'http://{HOST}:{port}'
        with urllib.request.urlopen(url + '/health', timeout=3) as response:
            return url if response.status == 200 else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


PATH_MARK = '@@ACE-PATH@@'


def login_path(run=subprocess.run) -> str | None:
    """macOS: the PATH of the user's interactive login shell. Apps started at sign-in get only
    /usr/bin:/bin:/usr/sbin:/sbin, which misses the coding agents (~/.local/bin, often added in ~/.zshrc, hence -i)
    and Homebrew's git and node. Whatever the profile prints before the marker is ignored."""
    try:
        done = run([os.environ.get('SHELL') or '/bin/zsh', '-ilc', f'printf "\\n{PATH_MARK}%s" "$PATH"'],
                   capture_output=True, text=True, timeout=20, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode != 0 or PATH_MARK not in done.stdout:
        return None
    return done.stdout.rsplit(PATH_MARK, 1)[1].strip() or None


def merged_path(current: str, extra: str | None) -> str:
    """current first, then the folders of extra it lacks, in order."""
    folders = [f for f in current.split(os.pathsep) if f]
    return os.pathsep.join(folders + [f for f in (extra or '').split(os.pathsep) if f and f not in folders])


def prepare() -> int:
    """Gets the latest code and builds it when needed (start.ps1 -PrepareOnly), logging to runtime/app.log.
    Windows only: elsewhere the copy is used as it is (no PowerShell; on a developer's Mac it is their checkout)."""
    if not WINDOWS:
        print('[launcher] no update or build outside Windows; using this copy as it is', flush=True)
        return 0
    with LOG.open('a', encoding='utf-8') as log:
        return subprocess.run(['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File',
                               str(ROOT / 'start.ps1'), '-PrepareOnly'], cwd=ROOT, stdout=log,
                              stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, **NO_WINDOW).returncode


def with_splash(work):
    """Runs work() in the background behind a small window; returns its result (or raises its error).
    Outside Windows it just runs work() (tkinter is often missing there, and prepare() does nothing)."""
    if not WINDOWS:
        return work()
    import tkinter
    from tkinter import ttk
    result = {}
    window = tkinter.Tk()
    window.title(TITLE)
    window.resizable(False, False)
    window.attributes('-topmost', True)
    try:
        window.iconbitmap(str(ICON))
    except tkinter.TclError:
        pass
    frame = ttk.Frame(window, padding=24)
    frame.pack()
    ttk.Label(frame, text='Starting ACE Assistant…', font=('Segoe UI', 12, 'bold')).pack(anchor='w')
    ttk.Label(frame, text='Getting the latest version. This takes a few minutes after an update.',
              font=('Segoe UI', 9)).pack(anchor='w', pady=(4, 12))
    bar = ttk.Progressbar(frame, mode='indeterminate', length=340)
    bar.pack()
    bar.start(12)
    window.update_idletasks()
    x = (window.winfo_screenwidth() - window.winfo_width()) // 2
    y = (window.winfo_screenheight() - window.winfo_height()) // 3
    window.geometry(f'+{x}+{y}')

    def run():
        try:
            result['value'] = work()
        except Exception as exc:  # shown to the user below
            result['error'] = exc
        window.after(0, window.destroy)

    threading.Thread(target=run, daemon=True).start()
    window.protocol('WM_DELETE_WINDOW', lambda: None)  # closing mid-update would leave a half-built app
    window.mainloop()
    if 'error' in result:
        raise result['error']
    return result.get('value')


def show_error(text: str) -> None:
    if not WINDOWS:
        notify.send(f'{text} Details are in {LOG}.', TITLE)
        return
    import ctypes
    ctypes.windll.user32.MessageBoxW(None, f'{text}\n\nDetails are in:\n{LOG}', TITLE, 0x40010)  # error icon, on top


def quit_app(server, icon) -> None:
    """Tray Quit: stops the app for good, also when a restart for an update was already decided."""
    global RESTART
    RESTART = False
    icon.stop()
    server.should_exit = True


def show_info(text: str) -> None:
    if not WINDOWS:
        notify.send(text, TITLE)
        return
    import ctypes
    ctypes.windll.user32.MessageBoxW(None, text, TITLE, 0x40040)  # information icon, on top


def serve(open_browser: bool = True, notice: str | None = None, watch: bool = False) -> None:
    """Runs the app until Quit. notice: a tray message shown once the icon is up. watch: check for updates."""
    import uvicorn
    import backend.main  # noqa: F401  (sets the Windows event loop policy before uvicorn makes its loop)
    from backend.run import find_available_port, is_port_available

    port = 8765 if is_port_available(HOST, 8765) else find_available_port(HOST, 8766)
    port_file = RUNTIME / 'port.json'
    port_file.write_text(json.dumps({'port': port, 'host': HOST}), encoding='utf-8')
    url = f'http://{HOST}:{port}'
    server = uvicorn.Server(uvicorn.Config('backend.main:app', host=HOST, port=port, log_level='info'))

    icon_holder = {}

    def open_app(*_):
        webbrowser.open(url)

    def when_ready():
        for _ in range(120):
            if server.started:
                if open_browser:
                    open_app()
                return
            if server.should_exit:
                return
            time.sleep(0.5)

    def tray():
        import pystray
        from PIL import Image

        def on_quit(icon, _item):
            quit_app(server, icon)

        def setup(icon):
            icon.visible = True
            if notice:
                try:
                    icon.notify(notice, TITLE)
                except Exception as exc:  # the message is only a courtesy
                    note(f'could not show the message: {exc!r}')

        menu = pystray.Menu(pystray.MenuItem('Open ACE Assistant', open_app, default=True),
                            pystray.MenuItem('Quit', on_quit))
        icon_holder['icon'] = pystray.Icon('ace-assistant', Image.open(ICON), f'{TITLE} is running', menu)
        icon_holder['icon'].run(setup=setup)

    threading.Thread(target=when_ready, daemon=True).start()
    if WINDOWS:  # pystray needs the main thread on macOS; there the notifications go through osascript instead
        threading.Thread(target=tray, daemon=True).start()
    if watch:
        if WINDOWS:  # the self-update rebuilds with start.ps1 and restarts with Windows process flags
            threading.Thread(target=watch_updates, args=(server, url, icon_holder), daemon=True).start()
        threading.Thread(target=watch_daily, args=(server, url, icon_holder), daemon=True).start()
    try:
        server.run()
    finally:
        try:
            if json.loads(port_file.read_text(encoding='utf-8')) == {'port': port, 'host': HOST}:
                port_file.unlink()
        except (OSError, ValueError):
            pass
        icon = icon_holder.get('icon')
        if icon:
            if RESTART:
                time.sleep(NOTIFY_SECONDS)  # the server is down; let the "Updating…" message be read
            try:
                icon.stop()
            except Exception:
                pass
    if not server.started:
        raise RuntimeError('The app could not start.')


def main() -> None:
    RUNTIME.mkdir(exist_ok=True)
    os.chdir(ROOT)
    # pythonw has no console: keep everything printed (uvicorn, errors) in a log file.
    sys.stdout = sys.stderr = LOG.open('a', encoding='utf-8', buffering=1)
    after_update = '--after-update' in sys.argv[1:]
    background = '--background' in sys.argv[1:]
    if sys.platform == 'darwin':
        os.environ['PATH'] = merged_path(os.environ.get('PATH', ''), login_path())
    # One launcher at a time. After an update the old one may still be exiting, so wait for it a little.
    mutex = acquire_mutex(wait_seconds=30 if after_update else 0)
    if not mutex:
        url = running_url()
        if url:
            if not (after_update or background):
                webbrowser.open(url)
        elif not (after_update or background):
            show_info(BUSY_STARTING_MESSAGE)
        else:
            note('another launcher is still running; this one stops')
        return
    url = running_url()
    if url:
        if not (after_update or background):
            webbrowser.open(url)
        return
    before = git('rev-parse', 'HEAD')[1] if after_update else ''
    try:
        code = with_splash(prepare)
    except Exception as exc:
        if not after_update:
            show_error(f'ACE Assistant could not get ready ({exc}).')
            return
        print(f'[launcher] {exc!r}')
        code = 1
    notice = None
    if after_update:
        now = git('rev-parse', 'HEAD')[1]
        note(f'started after an update: {before[:7]} -> {now[:7]}' + ('' if code == 0 else f' (prepare failed: {code})'))
        action, notice, failed = after_update_outcome(code == 0, before, now, can_keep_running())
        if failed:
            record_failed(git('rev-parse', 'origin/main')[1])
        if action == 'error':
            show_error('ACE Assistant could not install its latest version.')
            return
    elif code != 0:
        show_error('ACE Assistant could not install its latest version.')
        return
    try:
        serve(open_browser=not (after_update or background), notice=notice, watch=True)
    except Exception as exc:
        print(f'[launcher] {exc!r}')
        show_error(f'ACE Assistant stopped unexpectedly ({exc}).')
        return
    if RESTART:
        note('starting the new version')
        release_mutex(mutex)  # the new launcher takes it over
        try:
            subprocess.Popen(restart_command(), cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, close_fds=True,
                             creationflags=NO_WINDOW.get('creationflags', 0) | subprocess.DETACHED_PROCESS
                             | subprocess.CREATE_NEW_PROCESS_GROUP)
        except Exception as exc:
            print(f'[launcher] {exc!r}')
            show_error(f'ACE Assistant could not restart after the update ({exc}). Start it again from its shortcut.')


if __name__ == '__main__':
    main()
