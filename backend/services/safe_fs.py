"""Read-only file and git access for coding agents, limited to the agent scan folders."""
import re
import os
import shutil
import subprocess
import tempfile
from datetime import date, datetime
from pathlib import Path
from backend.config import NO_WINDOW, ROOT, setting

# Never listed or opened through the agent tools.
SKIP_DIRS = {'.git', 'node_modules', '.venv', 'venv', '__pycache__', 'runtime', 'dist', 'build', '.next',
             '.pytest_cache'}
SECRET_FILES = {'storage_state.json'}  # plus every storage_state_*.json (other ACE accounts' logins)
SECRET_SUFFIXES = ('.pem', '.key', '.pfx', '.p12', '.jks', '.env')
# Windows and program folders, never anyone's work: skipped when scanning whole drives and never opened by agents.
# AppData also holds browser profiles (cookies, saved logins). Names here are blocked at any depth.
SYSTEM_DIRS = {'appdata', 'program files', 'program files (x86)', 'programdata', 'windows.old', 'msocache',
               'config.msi', 'perflogs', 'site-packages', 'onedrivetemp'}
# Only at the top of a drive (a project may have its own 'windows' or 'drivers' folder).
DRIVE_TOP_DIRS = {'windows', 'recovery', 'intel', 'amd', 'nvidia', 'drivers', 'boot', 'efi'}
GIT_READ_TIMEOUT_SECONDS = 10


def scan_roots() -> list[Path]:
    """Work folders to scan: AGENT_SCAN_ROOT, several separated by ';' (e.g. 'C:\...\akhil_system;D:\').
    The first one is the main folder (daily notes, agent working folder)."""
    raw = setting('AGENT_SCAN_ROOT') or str(Path.home() / 'Desktop' / 'akhil_system')
    roots = []
    for part in raw.split(';'):
        if part.strip():
            root = Path(part.strip()).resolve()
            if root not in roots and (not roots or root.exists()):
                roots.append(root)
    return roots


def scan_root() -> Path:
    return scan_roots()[0]


def root_for(path: str, roots: list[Path] | None = None) -> Path:
    """The scan folder holding path (relative paths belong to the main folder)."""
    roots = roots or scan_roots()
    candidate = Path(path)
    if candidate.is_absolute():
        try:
            resolved = candidate.resolve()
        except OSError:
            return roots[0]
        # The most specific folder wins when one scan folder sits inside another.
        for root in sorted(roots, key=lambda r: len(r.parts), reverse=True):
            if resolved == root or root in resolved.parents:
                return root
    return roots[0]


def excluded_folders() -> list[Path]:
    """Folders that are never ACE work: this assistant itself, plus any in AGENT_EXCLUDE (separated by ;)."""
    extra = [Path(p.strip()).resolve() for p in setting('AGENT_EXCLUDE').split(';') if p.strip()]
    return [ROOT.resolve(), *extra]


def is_excluded(path: Path) -> bool:
    """True inside this assistant (or any copy of it with the same folder name) or an AGENT_EXCLUDE folder."""
    path = Path(path).resolve()
    chain = [path, *path.parents]
    return any(p.name.casefold() == ROOT.name.casefold() for p in chain) or any(
        folder in chain for folder in excluded_folders())


def is_blocked_name(name: str) -> bool:
    # Dot-names cover .env*, .git, .claude settings, .npmrc and similar files that often hold tokens.
    lower = name.lower()
    # '$RECYCLE.BIN' and 'System Volume Information' sit at the top of every drive.
    return (lower.startswith(('.', '$')) or lower == 'system volume information' or lower in SKIP_DIRS
            or lower in SYSTEM_DIRS or lower in SECRET_FILES or (lower.startswith('storage_state_') and lower.endswith('.json')) or lower.endswith(SECRET_SUFFIXES)
            or lower.startswith('id_rsa') or 'credential' in lower)


COMMIT = re.compile(r'^[0-9a-f]{7,40}$')
EXCLUDE_SECRETS = ['--', '.'] + [f':(exclude,glob,icase){pattern}' for pattern in (
    '**/.*', '**/.*/**', '**/runtime/**', '**/storage_state.json', '**/*.env', '**/*.pem', '**/*.key', '**/*.pfx',
    '**/*.p12', '**/*.jks', '**/id_rsa*', '**/*credential*')]


class AccessError(ValueError):
    pass


def is_drive_root(path: Path) -> bool:
    return Path(path).parent == Path(path)


def skip_folder(parent: Path, name: str) -> bool:
    """True for folders never scanned: private/generated names, system folders, and Windows' own folders at the
    top of a drive."""
    lower = name.lower()
    return is_blocked_name(name) or (lower in DRIVE_TOP_DIRS and is_drive_root(parent))


def walk(root: Path):
    """Fast read-only walk for whole drives: yields (folder, entries) with os.DirEntry items whose stat() Windows
    already returned with the listing. Skips skip_folder() folders and excluded ones (this app, AGENT_EXCLUDE)."""
    # is_excluded() resolves the path and reads the settings each time: too slow for every folder of a drive. A
    # walk never follows links, so plain names and paths are compared here, once per folder.
    if is_excluded(Path(root)):
        return
    app_name = ROOT.name.casefold()
    excluded = {os.path.normcase(str(folder)) for folder in excluded_folders()}
    stack = [Path(root)]
    while stack:
        folder = stack.pop()
        try:
            with os.scandir(folder) as listing:
                entries = list(listing)
        except OSError:
            continue
        kept = []
        for entry in entries:
            try:
                is_dir = entry.is_dir(follow_symlinks=False)
            except OSError:
                continue
            if is_dir:
                if (skip_folder(folder, entry.name) or entry.name.casefold() == app_name
                        or os.path.normcase(entry.path) in excluded):
                    continue
                stack.append(Path(entry.path))
            elif is_blocked_name(entry.name):
                continue
            kept.append(entry)
        yield folder, kept


def scan_tops(roots: list[Path]) -> list[Path]:
    """The roots to walk: one inside another (a folder on a chosen drive) is covered by the outer one."""
    tops = []
    for root in roots:
        if not any(top == root or top in root.parents for top in tops):
            tops = [top for top in tops if root not in top.parents] + [root]
    return tops


def allowed_path(path: str, root: Path) -> Path:
    candidate = Path(path)
    if not candidate.is_absolute():
        candidate = root / candidate
    try:
        resolved = candidate.resolve(strict=True)
        relative = resolved.relative_to(root)
    except (OSError, ValueError):
        raise AccessError(f'{path} is outside the allowed folder ({root}) or does not exist.') from None
    if any(is_blocked_name(part) for part in relative.parts) or (
            relative.parts and relative.parts[0].lower() in DRIVE_TOP_DIRS and is_drive_root(root)):
        raise AccessError(f'{path} is private or generated content and cannot be opened.')
    if is_excluded(resolved):
        raise AccessError(f'{path} is in a folder excluded from timesheet work (the ACE assistant itself).')
    return resolved


def list_dir(path: str, root: Path) -> list[dict]:
    folder = allowed_path(path, root)
    if not folder.is_dir():
        raise AccessError(f'{path} is not a folder.')
    entries = []
    for item in sorted(folder.iterdir()):
        if item.name.startswith('.') or is_blocked_name(item.name) or is_excluded(item) or (
                item.is_dir() and skip_folder(folder, item.name)):
            continue
        try:
            stat = item.stat()
        except OSError:
            continue
        entries.append({'name': item.name, 'kind': 'folder' if item.is_dir() else 'file', 'size': stat.st_size,
                        'modified': datetime.fromtimestamp(stat.st_mtime).strftime('%Y-%m-%d %H:%M')})
    return entries[:500]


def read_file(path: str, root: Path, offset: int = 0, max_chars: int = 60_000) -> dict:
    target = allowed_path(path, root)
    if not target.is_file():
        raise AccessError(f'{path} is not a file.')
    with target.open('rb') as handle:
        if b'\x00' in handle.read(8192):
            raise AccessError('Binary file; describe it from its name and folder instead.')
    text = target.read_text(encoding='utf-8', errors='replace')
    chunk = text[max(offset, 0):max(offset, 0) + max_chars]
    return {'path': str(target), 'text': chunk, 'truncated': max(offset, 0) + max_chars < len(text)}


def _repo(repo: str, root: Path) -> Path:
    folder = allowed_path(repo, root)
    if not (folder / '.git').exists():
        raise AccessError(f'{repo} is not the top folder of a git repository.')
    return folder


def _git(folder: Path, args: list[str]) -> str:
    executable = Path(shutil.which('git') or 'git')
    # Git for Windows' cmd launcher spawns another git.exe. Use the real binary
    # when available, so a timeout cannot leave that child holding output pipes.
    native = executable.parent.parent / 'mingw64' / 'bin' / 'git.exe'
    if os.name == 'nt' and native.is_file():
        executable = native
    env = {key: value for key, value in os.environ.items() if not key.startswith('GIT_')}
    env.update(GIT_TERMINAL_PROMPT='0', GIT_PAGER='cat', GIT_OPTIONAL_LOCKS='0')
    # Files avoid subprocess.run's unbounded post-timeout communicate() wait
    # when a Windows descendant inherits stdout/stderr and remains alive.
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        proc = subprocess.Popen([str(executable), '-C', str(folder), '-c', 'core.pager=cat', *args],
                                stdin=subprocess.DEVNULL, stdout=out, stderr=err, env=env, **NO_WINDOW)
        try:
            proc.wait(timeout=GIT_READ_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            if os.name == 'nt':
                try:
                    subprocess.run(['taskkill', '/F', '/T', '/PID', str(proc.pid)],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3, **NO_WINDOW)
                except (OSError, subprocess.TimeoutExpired):
                    pass
            if proc.poll() is None:
                proc.kill()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                pass
            raise AccessError(f'Git read exceeded {GIT_READ_TIMEOUT_SECONDS:g} seconds. Use the commit summary or other sources; '
                              'do not repeat this read.') from None
        out.seek(0)
        err.seek(0)
        if proc.returncode != 0:
            raise AccessError('git could not read that: ' + err.read(800).decode('utf-8', errors='replace').strip()[:200])
        return out.read().decode('utf-8', errors='replace')


def git_log(repo: str, day: date, root: Path) -> list[dict]:
    out = _git(_repo(repo, root), ['log', f'--since={day} 00:00:00', f'--until={day} 23:59:59', '--name-only',
                                   '--pretty=format:%x1e%h|%an|%cI|%s'])
    commits = []
    for block in filter(str.strip, out.split('\x1e')):
        head, *files = block.strip().splitlines()
        chash, author, stamp, subject = (head.split('|', 3) + ['', '', ''])[:4]
        commits.append({'hash': chash, 'author': author, 'time': stamp[11:16], 'subject': subject,
                        'files': [f for f in files if f.strip() and not any(is_blocked_name(p) for p in f.split('/'))]})
    return commits


def git_show(repo: str, commit: str, root: Path, max_chars: int = 60_000) -> dict:
    if not COMMIT.match(commit or ''):
        raise AccessError('Give a commit hash of 7-40 hex characters.')
    text = _git(_repo(repo, root), ['show', '--stat', '--patch', '--no-ext-diff', '--no-color', commit,
                                    *EXCLUDE_SECRETS])
    return {'text': text[:max_chars], 'truncated': len(text) > max_chars}
