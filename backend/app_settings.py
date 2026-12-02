"""The Settings tab: the ACE login, the user's name, what the app may read, which folders and which AI helper.

Every value lives in the user's own .env (gitignored), so pulling new code never touches it.
Passwords and keys are write-only: the tab learns only whether one is saved.
"""
import re
import string
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator

from backend import autostart
from backend.app_rules import clock, lunch_time, start_from_pc, start_setting
from backend.app_models import TASK_NAMES, StrictModel, ts_client, ts_module, ts_task_name
from backend.config import RUNTIME, save_setting, setting, timesheet_autosave
from backend.services import agent_runner, work_context
from backend.services.safe_fs import scan_roots

# Plain-English labels for the Settings tab, in the order shown.
SOURCES = {
    'email': ('Email', 'Subjects of mail you sent and received that day, from Outlook on this computer. '
                       'Automated mail is skipped; message text and addresses are not read.'),
    'calendar': ('Meetings, including Teams', 'Meetings in your Outlook calendar that day, Teams meetings included: '
                                              'title, time and organiser. Declined and cancelled meetings are skipped. '
                                              'Teams calls that were never in your calendar cannot be seen.'),
    'browser': ('Chrome history', 'Titles of work pages you opened in Chrome. Social, shopping and video sites are '
                                  'skipped; full web addresses are never read.'),
    'edge': ('Edge history', 'Titles of work pages you opened in Microsoft Edge, with the same rules as Chrome.'),
    'recent': ('Recent documents', 'Names of documents you opened that day: Word, Excel, PowerPoint, PDF and others, '
                                   'wherever they are. Only names are read, not what is inside.'),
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
    # First-task start (07:00-12:00), start from the PC switch-on time, lunch gap ('off' or 12:00-14:00 in 15 minutes).
    start: str | None = Field(default=None, pattern=r'^([01]\d|2[0-3]):[0-5]\d$')
    startFromPc: bool | None = None
    lunch: str | None = None
    # Each person's own ACE timesheet fields; omitted: the saved ones stay.
    tsClient: str | None = Field(default=None, min_length=1, max_length=200)
    tsModule: str | None = Field(default=None, min_length=1, max_length=200)
    tsTaskName: str | None = None
    # Tabs a person does not use (HR rarely needs ticket tools); omitted: the saved choice stays.
    hiddenTabs: list[Literal['ideas', 'tasks', 'assign']] | None = None
    reminder: bool | None = None  # daily draft: draft unfilled days near the shift end, start at sign-in
    autoFill: bool | None = None  # fill and save past empty days from their draft by 10:30; omitted: unchanged

    @field_validator('start')
    @classmethod
    def _start_in_range(cls, value):
        if value is not None and not '07:00' <= value <= '12:00':
            raise ValueError('The start time must be between 07:00 and 12:00.')
        return value

    @field_validator('lunch')
    @classmethod
    def _lunch_in_range(cls, value):
        if value is None or value == 'off':
            return value
        found = re.fullmatch(r'(\d\d):(\d\d)', value)
        minutes = int(found[1]) * 60 + int(found[2]) if found else -1
        if not 720 <= minutes <= 840 or minutes % 15:
            raise ValueError('Lunch must be off, or between 12:00 and 14:00 in 15-minute steps.')
        return value


def ace_lists() -> dict:
    """ACE's client and module names from the cached task form ({} until it has been read from ACE)."""
    from backend.app_tasks import load_form, option_texts
    try:
        texts = option_texts(load_form())
    except Exception:  # not loaded yet, or an old cache: any name is accepted then
        return {}
    return {'client': texts['client'], 'module': texts['module']}


def ace_option(value: str, choices: list[str]) -> str | None:
    """ACE's own spelling of value (case and spacing ignored), or None when it is not in the list.

    Kept as ACE writes it (only the ends trimmed), because the fill picks the option by its exact text."""
    key = lambda text: ' '.join(text.split()).casefold()
    return next((c.strip() for c in choices if key(c) == key(value)), None)


def unknown_ace_field(plans) -> str | None:
    """Before a fill: a row whose client or module is not in ACE's cached lists (None when all are, or no lists)."""
    lists = ace_lists()
    for plan in plans:
        for task in plan.tasks:
            for kind in ('client', 'module'):
                value = getattr(task, kind)
                if lists.get(kind) and not ace_option(value, lists[kind]):
                    return f"'{value}' is not an ACE {kind}. Choose it again in Settings."
    return None


HIDEABLE_TABS = ('ideas', 'tasks', 'assign')


def hidden_tabs() -> list[str]:
    return [t for t in setting('ACE_HIDDEN_TABS').split(',') if t.strip() in HIDEABLE_TABS]


def reminder_on() -> bool:
    """The daily draft: near the end of the shift the app drafts an unfilled day and says so; on unless switched off."""
    return setting('ACE_REMINDER', '1').strip().lower() not in ('0', 'false', 'no', 'off')


def auto_fill_on() -> bool:
    """Fills and saves past empty days from their draft (needs auto-save); off unless the user switched it on."""
    return setting('ACE_AUTO_FILL').strip().lower() in ('1', 'true', 'yes', 'on')


def drives() -> list[str]:
    return [f'{letter}:\\' for letter in string.ascii_uppercase if Path(f'{letter}:\\').exists()]


def fixed_drives() -> list[str]:
    """This PC's own disks (C:, D:, ...), without CD/DVD, USB sticks or network drives."""
    try:
        import ctypes
        kind = ctypes.windll.kernel32.GetDriveTypeW
        return [d for d in drives() if kind(d) == 3]  # DRIVE_FIXED
    except (AttributeError, OSError):
        return drives()


# Windows' own ids for the folders people use every day; OneDrive may have moved Desktop and Documents.
DAILY_FOLDERS = {'Documents': '{FDD39AD0-238F-46AF-ADB4-6C85480369C7}', 'Desktop': '{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}',
                 'Downloads': '{374DE290-123F-4565-9164-39C4925E467B}'}


def known_folder(name: str) -> Path:
    """Where Windows keeps Documents, Desktop or Downloads for this user (home\\<name> if it cannot say)."""
    try:
        import ctypes
        from ctypes import wintypes
        from uuid import UUID
        guid = (ctypes.c_byte * 16).from_buffer_copy(UUID(DAILY_FOLDERS[name]).bytes_le)
        found = ctypes.c_wchar_p()
        if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(found)) == 0:
            path = Path(found.value)
            ctypes.windll.ole32.CoTaskMemFree(found)
            return path
    except (AttributeError, OSError, ValueError):
        pass
    return Path.home() / name


def suggested_folders() -> list[str]:
    """The folders already in use, or (on a new PC) the ones people use every day: Documents (the main folder),
    Desktop and Downloads. Whole drives are one tick away in Settings."""
    if setting('AGENT_SCAN_ROOT'):
        return [str(root) for root in scan_roots() if root.exists()]
    folders = [known_folder(name) for name in DAILY_FOLDERS]
    return [str(p) for p in dict.fromkeys(folders) if p.is_dir()] or [str(Path.home())]


def read_settings() -> dict:
    username = setting('ACE_USERNAME', legacy='USERNAME')
    name = setting('ACE_ASSIGNEE')  # no default here: a new user must type their own name
    lists = ace_lists()
    return {
        'username': username,
        'passwordSaved': bool(setting('ACE_PASSWORD', legacy='PASSWORD')),
        'name': name,
        'gitAuthor': setting('ACE_GIT_AUTHOR'),
        'sources': [{'id': key, 'label': label, 'help': help, 'on': work_context.enabled(key),
                     'available': work_context.available(key)} for key, (label, help) in SOURCES.items()],
        'folders': suggested_folders(),
        'drives': fixed_drives(),
        'agent': setting('AGENT_DEFAULT', 'antigravity'),
        'agents': agent_runner.available_agents(),
        'autoSave': timesheet_autosave(),
        'shift': '9' if setting('ACE_SHIFT', '10').strip() == '9' else '10',
        'start': clock(start_setting()),
        'startFromPc': start_from_pc(),
        'lunch': clock(lunch_time()) if lunch_time() is not None else 'off',
        'tsClient': ts_client(),
        'tsModule': ts_module(),
        'tsTaskName': ts_task_name(),
        'taskNames': list(TASK_NAMES),
        'clients': lists.get('client', []),
        'modules': lists.get('module', []),
        'speechKeySaved': bool(setting('SARVAM_API_KEY')),
        'hiddenTabs': hidden_tabs(),
        'reminder': reminder_on(),
        'autoFill': auto_fill_on(),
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
    if update.tsTaskName is not None and update.tsTaskName not in TASK_NAMES:
        raise ValueError(f'Unknown task name: {update.tsTaskName}.')
    ace_fields = {}
    lists = ace_lists() if update.tsClient or update.tsModule else {}
    for env_name, value in (('ACE_START', update.start), ('ACE_LUNCH', update.lunch)):
        if value is not None:
            ace_fields[env_name] = value
    if update.startFromPc is not None:
        ace_fields['ACE_START_FROM_PC'] = '1' if update.startFromPc else '0'
    for env_name, value, kind in (('ACE_TS_CLIENT', update.tsClient, 'client'),
                                  ('ACE_TS_MODULE', update.tsModule, 'module')):
        if value is None:
            continue
        ace_fields[env_name] = ace_option(value, lists[kind]) if lists.get(kind) else value
        if not ace_fields[env_name]:
            raise ValueError(f'"{value}" is not an ACE {kind}. Pick one from the list.')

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
    for env_name, value in ace_fields.items():
        save(env_name, value)
    if update.tsTaskName is not None:
        save('ACE_TS_TASKNAME', update.tsTaskName)
    save('ACE_TIMESHEET_AUTOSAVE', '1'if update.autoSave else '0')
    if update.hiddenTabs is not None:
        save('ACE_HIDDEN_TABS', ','.join(dict.fromkeys(update.hiddenTabs)))
    if update.reminder is not None:
        save('ACE_REMINDER', '1' if update.reminder else '0')
    if update.autoFill is not None:
        save('ACE_AUTO_FILL', '1' if update.autoFill else '0')
    if update.reminder is False:  # no daily draft: stop starting at sign-in now, not at the watcher's next tick
        try:
            autostart.sync(False)
        except OSError as exc:
            print(f'[settings] could not remove start at sign-in: {exc!r}', flush=True)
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
