"""Desktop entry point: the "ACE Assistant" shortcut runs `pythonw -m backend.launcher` (no console window).

1. If the app is already running, open it in the browser and stop.
2. Show a small "Starting ACE Assistant…" window while start.ps1 -PrepareOnly gets the latest code and, when it
   changed, installs and builds it.
3. Start the server, open the browser, and put an icon by the clock with Open and Quit.
Everything printed goes to runtime/app.log; a failure shows a message that points there.
"""
import json
import subprocess
import sys
import threading
import urllib.request
import webbrowser

from backend.config import NO_WINDOW, ROOT, RUNTIME

HOST = '127.0.0.1'
ICON = ROOT / 'assets' / 'ace.ico'
LOG = RUNTIME / 'app.log'
TITLE = 'ACE Assistant'


def running_url() -> str | None:
    """The address of an ACE Assistant already running on this PC, if any."""
    try:
        port = json.loads((RUNTIME / 'port.json').read_text(encoding='utf-8'))['port']
        url = f'http://{HOST}:{port}'
        with urllib.request.urlopen(url + '/health', timeout=3) as response:
            return url if response.status == 200 else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def prepare() -> int:
    """Gets the latest code and builds it when needed (start.ps1 -PrepareOnly), logging to runtime/app.log."""
    with LOG.open('a', encoding='utf-8') as log:
        return subprocess.run(['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File',
                               str(ROOT / 'start.ps1'), '-PrepareOnly'], cwd=ROOT, stdout=log,
                              stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, **NO_WINDOW).returncode


def with_splash(work):
    """Runs work() in the background behind a small window; returns its result (or raises its error)."""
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
    import ctypes
    ctypes.windll.user32.MessageBoxW(None, f'{text}\n\nDetails are in:\n{LOG}', TITLE, 0x40010)  # error icon, on top


def serve() -> None:
    import uvicorn
    import backend.main  # noqa: F401  (sets the Windows event loop policy before uvicorn makes its loop)
    from backend.run import find_available_port, is_port_available

    port = 8765 if is_port_available(HOST, 8765) else find_available_port(HOST, 8766)
    port_file = RUNTIME / 'port.json'
    port_file.write_text(json.dumps({'port': port, 'host': HOST}), encoding='utf-8')
    url = f'http://{HOST}:{port}'
    server = uvicorn.Server(uvicorn.Config('backend.main:app', host=HOST, port=port, log_level='info'))

    def open_app(*_):
        webbrowser.open(url)

    def when_ready():
        import time
        for _ in range(120):
            if server.started:
                open_app()
                return
            if server.should_exit:
                return
            time.sleep(0.5)

    def tray():
        import pystray
        from PIL import Image

        def quit_app(icon, _item):
            icon.stop()
            server.should_exit = True

        menu = pystray.Menu(pystray.MenuItem('Open ACE Assistant', open_app, default=True),
                            pystray.MenuItem('Quit', quit_app))
        pystray.Icon('ace-assistant', Image.open(ICON), f'{TITLE} is running', menu).run()

    threading.Thread(target=when_ready, daemon=True).start()
    threading.Thread(target=tray, daemon=True).start()
    try:
        server.run()
    finally:
        try:
            if json.loads(port_file.read_text(encoding='utf-8')) == {'port': port, 'host': HOST}:
                port_file.unlink()
        except (OSError, ValueError):
            pass
    if not server.started:
        raise RuntimeError('The app could not start.')


def main() -> None:
    RUNTIME.mkdir(exist_ok=True)
    # pythonw has no console: keep everything printed (uvicorn, errors) in a log file.
    sys.stdout = sys.stderr = LOG.open('a', encoding='utf-8', buffering=1)
    url = running_url()
    if url:
        webbrowser.open(url)
        return
    try:
        code = with_splash(prepare)
    except Exception as exc:
        show_error(f'ACE Assistant could not get ready ({exc}).')
        return
    if code != 0:
        show_error('ACE Assistant could not install its latest version.')
        return
    try:
        serve()
    except Exception as exc:
        print(f'[launcher] {exc!r}')
        show_error(f'ACE Assistant stopped unexpectedly ({exc}).')


if __name__ == '__main__':
    main()
