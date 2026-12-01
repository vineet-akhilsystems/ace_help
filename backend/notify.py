"""Desktop notification on Windows, macOS and Linux. Never raises."""
import shutil
import subprocess
import sys

from backend.config import NO_WINDOW


def _applescript_quote(text: str) -> str:
    return '"' + text.replace('\\', '\\\\').replace('"', '\\"') + '"'


def send(text: str, title: str = 'ACE Assistant', icon=None, platform: str = sys.platform,
         run=subprocess.run) -> bool:
    """Show a notification. True when it was handed to the OS, False otherwise (failures are logged)."""
    try:
        if platform == 'win32':
            if icon is None:
                return False
            icon.notify(text, title)
        elif platform == 'darwin':
            script = f'display notification {_applescript_quote(text)} with title {_applescript_quote(title)}'
            run(['osascript', '-e', script], **NO_WINDOW, timeout=10)
        else:
            if not shutil.which('notify-send'):
                return False
            run(['notify-send', title, text], **NO_WINDOW, timeout=10)
        return True
    except Exception as e:
        print(f'[notify] notification failed: {e}')
        return False
