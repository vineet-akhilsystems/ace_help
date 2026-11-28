"""The Settings tab: the ACE login, the user's name, what the app may read, which folders and which AI helper.

Every value lives in the user's own .env (gitignored), so pulling new code never touches it.
Passwords and keys are write-only: the tab learns only whether one is saved.
"""
import string
from pathlib import Path
from typing import Literal

from pydantic import Field

from backend.app_models import StrictModel
from backend.config import RUNTIME, save_setting, setting, timesheet_autosave
from backend.services import agent_runner, work_context
from backend.services.safe_fs import scan_roots

# Plain-English labels for the Settings tab, in the order shown.
SOURCES = {
    'email': ('Email', 'Subjects of mail you sent and received that day, from Outlook on this computer. '
                       'Automated mail is skipped; message text and addresses are not read.'),
    'calendar': ('Meetings', 'Meetings in your Outlook calendar that day: title, time and organiser. Declined and '
                             'cancelled meetings are skipped.'),
    'browser': ('Chrome history', 'Titles of work pages you opened in Chrome. Social, shopping and video sites are '
                                  'skipped; full web addresses are never read.'),
    'edge': ('Edge history', 'Titles of work pages you opened in Microsoft Edge, with the same rules as Chrome.'),
    'recent': ('Recent documents', 'Names of files you opened that day (Word, Excel, PDF and so on).'),
    'claude': ('Claude Code chats', 'What you asked Claude Code that day (for developers).'),
    'codex': ('Codex chats', 'What you asked Codex that day (for developers).'),
    'antigravity': ('Antigravity chats', 'What you asked Antigravity (the app or the agy command) that day '
                                         '(for developers).'),
    'opencode': ('OpenCode chats', 'What you asked OpenCode that day (for developers).'),
    'kiro': ('Kiro chats', 'What you asked Kiro that day (for developers).'),
    'gemini': ('Gemini CLI chats', 'What you asked the Gemini CLI that day (for developers).'),
}


class SettingsUpdate(StrictModel):
    username: str = Field(min_length=1, max_length=100)
    password: str = Field(default='', max_length=200)  # empty keeps the saved one
    name: str = Field(min_length=2, max_length=100)
    gitAuthor: str = Field(default='', max_length=100)
    sources: list[str] = Field(default_factory=list)
    folders: list[str] = Field(min_length=1, max_length=20)
    agent: str = ''
    speechKey: str = Field(default='', max_length=200)  # empty keeps the saved one
    autoSave: bool = False
    shift: Literal['9', '10'] | None = None  # omitted by an old page: the saved shift stays


def drives() -> list[str]:
    return [f'{letter}:\\' for letter in string.ascii_uppercase if Path(f'{letter}:\\').exists()]


def suggested_folders() -> list[str]:
    """The folders already in use, or (on a new PC) Documents and Desktop."""
    if setting('AGENT_SCAN_ROOT'):
        return [str(root) for root in scan_roots() if root.exists()]
    home = Path.home()
    return [str(p) for p in (home / 'Documents', home / 'Desktop') if p.exists()]


def read_settings() -> dict:
    username = setting('ACE_USERNAME', legacy='USERNAME')
    name = setting('ACE_ASSIGNEE')  # no default here: a new user must type their own name
    return {
        'username': username,
        'passwordSaved': bool(setting('ACE_PASSWORD', legacy='PASSWORD')),
        'name': name,
        'gitAuthor': setting('ACE_GIT_AUTHOR'),
        'sources': [{'id': key, 'label': label, 'help': help, 'on': work_context.enabled(key),
                     'available': work_context.available(key)} for key, (label, help) in SOURCES.items()],
        'folders': suggested_folders(),
        'drives': drives(),
        'agent': setting('AGENT_DEFAULT', 'antigravity'),
        'agents': agent_runner.available_agents(),
        'autoSave': timesheet_autosave(),
        'shift': '9' if setting('ACE_SHIFT', '10').strip() == '9' else '10',
        'speechKeySaved': bool(setting('SARVAM_API_KEY')),
        'configured': bool(username and setting('ACE_PASSWORD', legacy='PASSWORD') and name),
    }


def save_settings(update: SettingsUpdate, save=save_setting) -> dict:
    """Checks everything first, then writes. Returns {'restart': True} when the ACE login changed."""
    unknown = [s for s in update.sources if s not in SOURCES]
    if unknown:
        raise ValueError(f'Unknown source: {", ".join(unknown)}.')
    folders = []
    for folder in update.folders:
        path = Path(folder.strip().strip('"'))
        if not path.is_absolute() or not path.is_dir():
            raise ValueError(f'Folder not found: {folder}')
        if str(path) not in folders:
            folders.append(str(path))
    if ';' in ''.join(folders):
        raise ValueError('A folder name cannot contain ";".')
    if update.agent and update.agent not in agent_runner.RECIPES:
        raise ValueError(f'Unknown AI helper: {update.agent}.')
    if not update.password and not setting('ACE_PASSWORD', legacy='PASSWORD'):
        raise ValueError('Enter your ACE password.')

    login_changed = (update.username != setting('ACE_USERNAME', legacy='USERNAME')
                     or (update.password and update.password != setting('ACE_PASSWORD', legacy='PASSWORD')))
    save('ACE_USERNAME', update.username)
    if update.password:
        save('ACE_PASSWORD', update.password)
    save('ACE_ASSIGNEE', update.name)
    if update.gitAuthor:
        save('ACE_GIT_AUTHOR', update.gitAuthor)
    # Saved as a list so a source missing from it stays off; an empty list would mean "all" to older code.
    save('AGENT_CONTEXT_SOURCES', ','.join(update.sources) or 'none')
    save('AGENT_SCAN_ROOT', ';'.join(folders))
    if update.agent:
        save('AGENT_DEFAULT', update.agent)
    if update.shift is not None:
        save('ACE_SHIFT', update.shift)
    save('ACE_TIMESHEET_AUTOSAVE', '1'if update.autoSave else '0')
    if update.speechKey:
        save('SARVAM_API_KEY', update.speechKey)
    if login_changed:
        # The saved ACE login belongs to the old account.
        (RUNTIME / 'storage_state.json').unlink(missing_ok=True)
    return {'restart': bool(login_changed)}


def pick_folder() -> str:
    """Opens the Windows folder picker on this PC; '' when the user cancels."""
    import tkinter
    from tkinter import filedialog
    root = tkinter.Tk()
    root.withdraw()
    root.attributes('-topmost', True)
    try:
        return filedialog.askdirectory(parent=root, title='Choose a folder ACE Assistant may look in') or ''
    finally:
        root.destroy()
