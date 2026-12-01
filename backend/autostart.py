"""Start the app at sign-in: Run key on Windows, LaunchAgent on macOS, autostart .desktop file on Linux."""
import plistlib
import subprocess
import sys
from pathlib import Path

from backend.config import ROOT

NAME = 'ACE Assistant'
RUN_KEY = r'Software\Microsoft\Windows\CurrentVersion\Run'
MAC_LABEL = 'com.akhilsystems.ace-assistant'


def _command(platform: str) -> list[str]:
    python = sys.executable
    if platform == 'win32':
        pythonw = ROOT / '.venv' / 'Scripts' / 'pythonw.exe'
        if pythonw.exists():
            python = str(pythonw)
    return [python, '-m', 'backend.launcher', '--background']


def _mac_path(home: Path) -> Path:
    return home / 'Library' / 'LaunchAgents' / f'{MAC_LABEL}.plist'


def _linux_path(home: Path) -> Path:
    return home / '.config' / 'autostart' / 'ace-assistant.desktop'


def _desktop_arg(arg: str) -> str:
    if any(c in arg for c in ' \t"\\'):
        return '"' + arg.replace('\\', '\\\\').replace('"', '\\"') + '"'
    return arg


def _winreg(registry):
    if registry is not None:
        return registry
    import winreg  # only exists on Windows
    return winreg


def sync(on: bool, platform: str = sys.platform, home: Path = Path.home(), registry=None) -> None:
    """Make the sign-in entry match `on`. Idempotent; raises OSError when the entry cannot be written."""
    if platform == 'win32':
        reg = _winreg(registry)
        with reg.CreateKeyEx(reg.HKEY_CURRENT_USER, RUN_KEY, 0, reg.KEY_SET_VALUE) as key:
            if on:
                reg.SetValueEx(key, NAME, 0, reg.REG_SZ, subprocess.list2cmdline(_command(platform)))
            else:
                try:
                    reg.DeleteValue(key, NAME)
                except FileNotFoundError:
                    pass
        return
    path = _mac_path(home) if platform == 'darwin' else _linux_path(home)
    if not on:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    command = _command(platform)
    if platform == 'darwin':
        path.write_bytes(plistlib.dumps({
            'Label': MAC_LABEL,
            'ProgramArguments': command,
            'WorkingDirectory': str(ROOT),
            'RunAtLoad': True,
        }))
    else:
        path.write_text('\n'.join([
            '[Desktop Entry]',
            'Type=Application',
            f'Name={NAME}',
            'Exec=' + ' '.join(_desktop_arg(a) for a in command),
            f'Path={ROOT}',
            'X-GNOME-Autostart-enabled=true',
            '',
        ]), encoding='utf-8')


def is_enabled(platform: str = sys.platform, home: Path = Path.home(), registry=None) -> bool:
    if platform == 'win32':
        reg = _winreg(registry)
        try:
            with reg.OpenKey(reg.HKEY_CURRENT_USER, RUN_KEY, 0, reg.KEY_READ) as key:
                reg.QueryValueEx(key, NAME)
            return True
        except FileNotFoundError:
            return False
    return (_mac_path(home) if platform == 'darwin' else _linux_path(home)).exists()
