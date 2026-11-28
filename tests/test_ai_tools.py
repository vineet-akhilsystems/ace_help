import subprocess
from types import SimpleNamespace

import pytest

from backend.services import ai_tools


def test_classify_says_what_to_do():
    ok = ai_tools.classify('Codex', 0, '', True)
    assert ok['state'] == 'ready'
    assert ai_tools.classify('Codex', 1, 'anything', False)['state'] == 'offline'
    assert ai_tools.classify('Claude Code', 1, 'Invalid API key · Please run /login', True)['state'] == 'signin'
    assert ai_tools.classify('Codex', 1, 'error: 429 Too Many Requests', True)['state'] == 'limit'
    assert ai_tools.classify('Codex', None, '', True)['state'] == 'error'
    assert 'Sign in' in ai_tools.classify('Codex', 2, 'boom', True)['message']


def test_install_needs_internet_and_npm(monkeypatch):
    with pytest.raises(ai_tools.ToolError, match='No internet'):
        ai_tools.install('claude', is_online=lambda: False)
    with pytest.raises(ai_tools.ToolError, match='website'):
        ai_tools.install('antigravity', is_online=lambda: True)
    monkeypatch.setattr(ai_tools.shutil, 'which', lambda name: None)
    with pytest.raises(ai_tools.ToolError, match='Node.js is missing'):
        ai_tools.install('codex', is_online=lambda: True)


def test_install_runs_npm_then_connects(monkeypatch):
    calls = []
    monkeypatch.setattr(ai_tools.shutil, 'which', lambda name: 'C:/node/npm.cmd' if name == 'npm' else None)
    monkeypatch.setattr(ai_tools, 'agent_exe', lambda agent: 'C:/npm/codex.cmd')

    def run(args, **kwargs):
        calls.append(args)
        return SimpleNamespace(returncode=0, stdout='', stderr='')
    assert ai_tools.install('codex', run=run, is_online=lambda: True) == {'id': 'codex', 'installed': True}
    assert calls[0] == ['C:/node/npm.cmd', 'install', '-g', '@openai/codex']
    assert calls[1][-1].endswith('setup_agents.ps1')


def test_failed_install_blames_the_internet_only_when_it_is_down(monkeypatch):
    monkeypatch.setattr(ai_tools.shutil, 'which', lambda name: 'npm')
    failed = lambda args, **kw: SimpleNamespace(returncode=1, stdout='', stderr='')
    states = iter([True, False])
    with pytest.raises(ai_tools.ToolError, match='No internet'):
        ai_tools.install('claude', run=failed, is_online=lambda: next(states))
    with pytest.raises(ai_tools.ToolError, match='could not be installed'):
        ai_tools.install('claude', run=failed, is_online=lambda: True)


def test_test_asks_one_tiny_question(monkeypatch):
    monkeypatch.setattr(ai_tools, 'agent_exe', lambda agent: 'claude')
    seen = {}

    def run(args, **kwargs):
        seen.update(args=args, input=kwargs.get('input'), timeout=kwargs.get('timeout'))
        return SimpleNamespace(returncode=0, stdout='{"structured_output": {"ok": true}}', stderr='')
    result = ai_tools.test('claude', run=run, is_online=lambda: True)
    assert result == {'id': 'claude', 'state': 'ready', 'message': 'Claude Code is working.'}
    assert '--tools' in seen['args'] and seen['input'].startswith('Reply with ok') and seen['timeout'] == ai_tools.TEST_SECONDS

    def slow(args, **kwargs):
        raise subprocess.TimeoutExpired(args, 1)
    assert ai_tools.test('claude', run=slow, is_online=lambda: False)['state'] == 'offline'
    monkeypatch.setattr(ai_tools, 'agent_exe', lambda agent: None)
    assert ai_tools.test('codex')['state'] == 'missing'


def test_sign_in_opens_the_tools_own_window(monkeypatch):
    monkeypatch.setattr(ai_tools, 'agent_exe', lambda agent: 'codex')
    opened = []
    answer = ai_tools.sign_in('codex', popen=lambda args, **kw: opened.append(args))
    assert opened[0][:3] == ['cmd.exe', '/c', 'start'] and opened[0][-2:] == ['codex', 'login']
    assert 'ChatGPT' in answer['message']
    with pytest.raises(ai_tools.ToolError):
        ai_tools.sign_in('nope')
