"""The AI helpers people use with their own subscription: find, install, sign in, connect and test them.

No API keys: each tool signs in with the person's own account in its own window. Installing uses npm (Node.js comes
with ACE Assistant Setup); Antigravity is a desktop app, so it is only linked.
"""
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

import httpx

from backend.config import NO_WINDOW, ROOT
from backend.services.providers import agent_command, agent_exe

TEST_SECONDS = 150
INSTALL_SECONDS = 900


@dataclass(frozen=True)
class Tool:
    id: str
    label: str
    npm: str | None  # npm package, or None when it cannot be installed from here
    sign_in: tuple[str, ...]  # command that starts the tool's own sign-in in a console window
    website: str
    plan: str  # whose subscription it uses


TOOLS = {
    'claude': Tool('claude', 'Claude Code', '@anthropic-ai/claude-code', ('claude',),
                   'https://claude.com/product/claude-code', 'a Claude Pro or Max plan'),
    'codex': Tool('codex', 'Codex', '@openai/codex', ('codex', 'login'),
                  'https://developers.openai.com/codex/cli', 'a ChatGPT Plus or Pro plan'),
    'antigravity': Tool('antigravity', 'Antigravity', None, ('agy',),
                        'https://antigravity.google/download', 'a Google account'),
}


class ToolError(RuntimeError):
    pass


def ensure_path() -> None:
    """Puts npm's global folder on PATH, so a tool installed while the app runs is found without a restart."""
    folder = Path(os.environ.get('APPDATA', '')) / 'npm'
    path = os.environ.get('PATH', '')
    if folder.is_dir() and str(folder).lower() not in path.lower():
        os.environ['PATH'] = path + os.pathsep + str(folder)


def online(timeout: float = 5) -> bool:
    try:
        httpx.head('https://github.com', timeout=timeout, follow_redirects=True)
        return True
    except httpx.HTTPError:
        return False


OFFLINE = 'No internet connection. Connect to the internet (or the office network), then try again.'


def tool(tool_id: str) -> Tool:
    if tool_id not in TOOLS:
        raise ToolError(f'Unknown AI helper: {tool_id}.')
    return TOOLS[tool_id]


def status() -> list[dict]:
    ensure_path()
    return [{'id': t.id, 'label': t.label, 'installed': bool(agent_exe(t.id)), 'installable': bool(t.npm),
             'website': t.website, 'plan': t.plan} for t in TOOLS.values()]


def connect(run=subprocess.run) -> bool:
    """Registers the ace-timesheet tools with every installed AI helper (setup_agents.ps1). Safe to repeat."""
    try:
        done = run(['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', str(ROOT / 'setup_agents.ps1')],
                   cwd=ROOT, capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL, **NO_WINDOW)
        return done.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def install(tool_id: str, run=subprocess.run, is_online=online) -> dict:
    t = tool(tool_id)
    if not t.npm:
        raise ToolError(f'{t.label} is installed from its website: {t.website}')
    if not is_online():
        raise ToolError(OFFLINE)
    npm = shutil.which('npm')
    if not npm:
        raise ToolError('Node.js is missing on this computer. Run ACE Assistant Setup again, then try again.')
    try:
        done = run([npm, 'install', '-g', t.npm], capture_output=True, text=True, encoding='utf-8', errors='replace',
                   timeout=INSTALL_SECONDS, stdin=subprocess.DEVNULL, **NO_WINDOW)
    except subprocess.TimeoutExpired:
        raise ToolError(f'Installing {t.label} took too long. Check the internet connection and try again.') from None
    if done.returncode != 0:
        raise ToolError(OFFLINE if not is_online() else
                        f'{t.label} could not be installed. Try again; if it keeps failing, ask IT to install it '
                        f'({t.website}).')
    ensure_path()
    connect(run)
    return {'id': t.id, 'installed': bool(agent_exe(t.id))}


def sign_in(tool_id: str, popen=subprocess.Popen) -> dict:
    """Opens the tool in its own console window, where the person signs in with their account."""
    t = tool(tool_id)
    ensure_path()
    if not agent_exe(t.id):
        raise ToolError(f'{t.label} is not installed yet.')
    popen(['cmd.exe', '/c', 'start', f'Sign in to {t.label}', 'cmd.exe', '/k', *t.sign_in], cwd=str(Path.home()),
          **NO_WINDOW)
    return {'message': f'A window opened for {t.label}. Sign in there with {t.plan}, close the window, then press Test.'}


SIGN_IN_WORDS = ('login', 'log in', 'sign in', 'signin', 'not logged', 'logged out', 'authenticat', 'unauthorized',
                 'api key', 'credential', '401', 'oauth', 'expired')
LIMIT_WORDS = ('quota', 'rate limit', 'usage limit', 'limit reached', 'too many requests', '429', 'exceeded')


def classify(label: str, returncode: int | None, output: str, is_online: bool) -> dict:
    """What a test run means, in plain words. returncode None: no answer in time."""
    text = output.lower()
    if returncode == 0:
        return {'state': 'ready', 'message': f'{label} is working.'}
    if not is_online:
        return {'state': 'offline', 'message': OFFLINE}
    if returncode is None:
        return {'state': 'error', 'message': f'{label} did not answer within {TEST_SECONDS // 60} minutes. '
                                             'Try again in a moment.'}
    if any(word in text for word in LIMIT_WORDS):
        return {'state': 'limit', 'message': f"{label} says your plan's limit is used up for now. It works again "
                                             'later; meanwhile another AI helper drafts for you.'}
    if any(word in text for word in SIGN_IN_WORDS):
        return {'state': 'signin', 'message': f'{label} is not signed in. Press Sign in, finish signing in, then Test.'}
    return {'state': 'error', 'message': f'{label} did not answer. Press Sign in to check your account, then Test.'}


def test(tool_id: str, run=subprocess.run, is_online=online) -> dict:
    """Asks the AI helper one tiny question (no tools, no files) and says whether it answered."""
    t = tool(tool_id)
    ensure_path()
    cmd = agent_exe(t.id)
    if not cmd:
        return {'id': t.id, 'state': 'missing', 'message': f'{t.label} is not installed.'}
    folder = tempfile.mkdtemp(prefix='ace-ai-test-')
    try:
        schema = {'type': 'object', 'properties': {'ok': {'type': 'boolean'}}, 'required': ['ok']}
        args, stdin = agent_command(t.id, cmd, 'Reply with ok set to true. Do nothing else.', schema, folder)
        try:
            done = run(args, input=stdin, capture_output=True, text=True, encoding='utf-8', errors='replace',
                       timeout=TEST_SECONDS, cwd=folder, **NO_WINDOW)
            code, output = done.returncode, (done.stdout or '') + (done.stderr or '')
        except subprocess.TimeoutExpired:
            code, output = None, ''
        except OSError:
            code, output = 1, ''
        result = classify(t.label, code, output, True if code == 0 else is_online())
        return {'id': t.id, **result}
    finally:
        shutil.rmtree(folder, ignore_errors=True)
