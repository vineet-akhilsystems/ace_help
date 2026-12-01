import os
import plistlib
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

from backend import autostart, notify
from backend.config import ROOT


class FakeRun:
    def __init__(self):
        self.calls = []

    def __call__(self, cmd, **kwargs):
        self.calls.append((cmd, kwargs))


def test_mac_notification_quotes_text():
    run = FakeRun()
    assert notify.send('Say "hi"', platform='darwin', run=run) is True
    assert run.calls[0][0] == ['osascript', '-e', 'display notification "Say \\"hi\\"" with title "ACE Assistant"']
    assert run.calls[0][1]['timeout'] == 10


def test_mac_notification_escapes_backslash():
    run = FakeRun()
    notify.send('a\\b', platform='darwin', run=run)
    assert 'display notification "a\\\\b"' in run.calls[0][0][2]


def test_windows_notification_uses_tray_icon():
    sent = []
    icon = SimpleNamespace(notify=lambda text, title: sent.append((text, title)))
    assert notify.send('Done', icon=icon, platform='win32') is True
    assert sent == [('Done', 'ACE Assistant')]


def test_windows_without_icon_is_quiet():
    assert notify.send('Done', platform='win32') is False


def test_linux_runs_notify_send(monkeypatch):
    monkeypatch.setattr(notify.shutil, 'which', lambda name: '/usr/bin/notify-send')
    run = FakeRun()
    assert notify.send('Hello', platform='linux', run=run) is True
    assert run.calls[0][0] == ['notify-send', 'ACE Assistant', 'Hello']


def test_linux_without_notify_send_is_quiet(monkeypatch):
    monkeypatch.setattr(notify.shutil, 'which', lambda name: None)
    run = FakeRun()
    assert notify.send('Hello', platform='linux', run=run) is False
    assert run.calls == []


def test_send_never_raises(capsys):
    def boom(*a, **k):
        raise subprocess.TimeoutExpired('osascript', 10)

    assert notify.send('x', platform='darwin', run=boom) is False
    assert 'notification failed' in capsys.readouterr().out


class FakeRegistry:
    """Stands in for winreg: same call shapes, values kept in a dict, keys are context managers."""
    HKEY_CURRENT_USER = 'HKCU'
    KEY_SET_VALUE = 2
    KEY_READ = 1
    REG_SZ = 1

    def __init__(self):
        self.values = {}
        self.sets = []
        self.deletes = []

    def CreateKeyEx(self, hive, path, reserved, access):
        assert (hive, path) == ('HKCU', r'Software\Microsoft\Windows\CurrentVersion\Run')
        return _Key()

    OpenKey = CreateKeyEx

    def SetValueEx(self, key, name, reserved, kind, value):
        self.sets.append((name, kind, value))
        self.values[name] = value

    def QueryValueEx(self, key, name):
        if name not in self.values:
            raise FileNotFoundError(name)
        return self.values[name], self.REG_SZ

    def DeleteValue(self, key, name):
        self.deletes.append(name)
        if name not in self.values:
            raise FileNotFoundError(name)
        del self.values[name]


class _Key:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_autostart_windows_registry(tmp_path):
    reg = FakeRegistry()
    autostart.sync(False, platform='win32', home=tmp_path, registry=reg)  # missing value is fine
    assert not autostart.is_enabled(platform='win32', home=tmp_path, registry=reg)
    autostart.sync(True, platform='win32', home=tmp_path, registry=reg)
    name, kind, value = reg.sets[0]
    assert name == 'ACE Assistant' and kind == reg.REG_SZ
    assert value == subprocess.list2cmdline([sys.executable, str(ROOT / 'ace_assistant.pyw'), '--background'])
    assert autostart.is_enabled(platform='win32', home=tmp_path, registry=reg)
    autostart.sync(False, platform='win32', home=tmp_path, registry=reg)
    assert reg.values == {}


def test_autostart_mac_plist(tmp_path):
    autostart.sync(True, platform='darwin', home=tmp_path)
    path = tmp_path / 'Library' / 'LaunchAgents' / 'com.akhilsystems.ace-assistant.plist'
    data = plistlib.loads(path.read_bytes())
    assert data['Label'] == 'com.akhilsystems.ace-assistant'
    assert data['RunAtLoad'] is True
    assert data['ProgramArguments'] == [sys.executable, str(ROOT / 'ace_assistant.pyw'), '--background']
    assert data['WorkingDirectory'] == str(ROOT)
    assert autostart.is_enabled(platform='darwin', home=tmp_path)
    autostart.sync(False, platform='darwin', home=tmp_path)
    assert not path.exists()
    autostart.sync(False, platform='darwin', home=tmp_path)  # already gone: no error


def test_autostart_linux_desktop(tmp_path, monkeypatch):
    monkeypatch.setattr(autostart.sys, 'executable', '/opt/my python/bin/python')
    autostart.sync(True, platform='linux', home=tmp_path)
    path = tmp_path / '.config' / 'autostart' / 'ace-assistant.desktop'
    lines = path.read_text(encoding='utf-8').splitlines()
    assert lines[0] == '[Desktop Entry]'
    assert 'Type=Application' in lines and 'Name=ACE Assistant' in lines
    script = autostart._desktop_arg(str(ROOT / 'ace_assistant.pyw'))
    assert f'Exec="/opt/my python/bin/python" {script} --background' in lines
    assert f'Path={ROOT}' in lines
    assert 'X-GNOME-Autostart-enabled=true' in lines
    assert autostart.is_enabled(platform='linux', home=tmp_path)
    autostart.sync(False, platform='linux', home=tmp_path)
    assert not path.exists()
    autostart.sync(False, platform='linux', home=tmp_path)


def test_sync_is_idempotent(tmp_path):
    for plat in ('darwin', 'linux'):
        autostart.sync(True, platform=plat, home=tmp_path)
        autostart.sync(True, platform=plat, home=tmp_path)
        assert autostart.is_enabled(platform=plat, home=tmp_path)
    reg = FakeRegistry()
    autostart.sync(True, platform='win32', home=tmp_path, registry=reg)
    autostart.sync(True, platform='win32', home=tmp_path, registry=reg)
    assert len(reg.values) == 1


def test_command_runs_a_script_not_a_module():
    for plat in ('win32', 'darwin', 'linux'):
        command = autostart._command(plat)
        assert '-m' not in command
        script = Path(command[1])
        assert script.is_file() and script.parent == ROOT
        assert command[2:] == ['--background']


def test_script_starts_from_any_folder(tmp_path):
    """The Run key starts in System32: the script must find `backend` without the project as the current folder."""
    done = subprocess.run([sys.executable, str(ROOT / 'ace_assistant.pyw')], cwd=tmp_path, capture_output=True,
                          env={**os.environ, 'ACE_ASSISTANT_IMPORT_ONLY': '1'}, timeout=60)
    assert done.returncode == 0, done.stderr.decode('utf-8', 'replace')


def test_is_current_spots_a_stale_entry(tmp_path):
    reg = FakeRegistry()
    assert not autostart.is_current(platform='win32', home=tmp_path, registry=reg)
    reg.values['ACE Assistant'] = 'C:\\old\\pythonw.exe -m backend.launcher --background'
    assert not autostart.is_current(platform='win32', home=tmp_path, registry=reg)
    autostart.sync(True, platform='win32', home=tmp_path, registry=reg)
    assert autostart.is_current(platform='win32', home=tmp_path, registry=reg)
    for plat in ('darwin', 'linux'):
        assert not autostart.is_current(platform=plat, home=tmp_path)
        autostart.sync(True, platform=plat, home=tmp_path)
        assert autostart.is_current(platform=plat, home=tmp_path)
    plist = tmp_path / 'Library' / 'LaunchAgents' / 'com.akhilsystems.ace-assistant.plist'
    plist.write_bytes(plistlib.dumps({'Label': 'x', 'ProgramArguments': ['python', '-m', 'backend.launcher']}))
    assert not autostart.is_current(platform='darwin', home=tmp_path)
    plist.write_bytes(b'not a plist')
    assert not autostart.is_current(platform='darwin', home=tmp_path)
    desktop = tmp_path / '.config' / 'autostart' / 'ace-assistant.desktop'
    desktop.write_text('[Desktop Entry]\nExec=python -m backend.launcher\n', encoding='utf-8')
    assert autostart.is_enabled(platform='linux', home=tmp_path)
    assert not autostart.is_current(platform='linux', home=tmp_path)
