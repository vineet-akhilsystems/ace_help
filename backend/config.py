import os
import re
import subprocess
from pathlib import Path
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
FILE_ENV = dotenv_values(ROOT / '.env', interpolate=False)  # a password may hold ${...}


def setting(name: str, default: str = '', legacy: str = '') -> str:
    # Windows defines USERNAME itself; prefer the explicit legacy .env value.
    return os.environ.get(name) or FILE_ENV.get(name) or (FILE_ENV.get(legacy) if legacy else '') or default


PLAIN_VALUE = re.compile(r'[\w.:\\/;@+,?=&%~-]*')


def env_value(value: str) -> str:
    """value as written in .env so python-dotenv reads it back unchanged (passwords may hold # $ ' " or spaces)."""
    if '\n' in value or '\r' in value:
        raise ValueError('A setting cannot contain a line break.')
    if PLAIN_VALUE.fullmatch(value):
        return value
    if "'" not in value:
        return f"'{value}'"  # single quotes: no escapes, no ${...} expansion
    return '"' + value.replace('\\', '\\\\').replace('"', '\\"') + '"'


def save_setting(name: str, value: str, path=ROOT / '.env') -> None:
    """Sets one NAME=value line in .env (replacing it or adding it) and leaves every other line as it was."""
    text = path.read_bytes().decode('utf-8') if path.exists() else ''
    newline = '\r\n' if '\r\n' in text else '\n'
    lines = text.splitlines()
    line = f'{name}={env_value(value)}'
    found = [i for i, l in enumerate(lines) if l.split('=', 1)[0].strip() == name]
    if found:
        lines[found[0]] = line
    else:
        lines.append(line)
    path.write_bytes((newline.join(lines) + newline).encode('utf-8'))
    if path == ROOT / '.env':
        FILE_ENV[name] = value
        if name in os.environ:
            os.environ[name] = value


def timesheet_autosave() -> bool:
    """True when the Fill button should also click Save in ACE (off unless the user switched it on)."""
    return setting('ACE_TIMESHEET_AUTOSAVE').strip().lower() in ('1', 'true', 'yes', 'on')


# Child programs (git, AI helpers) open no console window when the app runs without one (desktop launcher).
NO_WINDOW = {'creationflags': subprocess.CREATE_NO_WINDOW} if os.name == 'nt' else {}

RUNTIME = ROOT / 'runtime'
RUNTIME.mkdir(exist_ok=True)
