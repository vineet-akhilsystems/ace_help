"""Self-update decisions of the desktop launcher. Git and HTTP are stubbed: nothing touches the real repo or network."""
import json
import sys

import pytest

from backend import launcher

HEAD, REMOTE = 'a' * 40, 'b' * 40


@pytest.fixture(autouse=True)
def no_real_state(monkeypatch, tmp_path):
    """Never read or remove the real runtime/self_update.json."""
    monkeypatch.setattr(launcher, 'FAILED_FILE', tmp_path / 'self_update.json', raising=False)


def fake_git(branch='main', changes='', fetch=0, head=HEAD, remote=REMOTE, ancestor=0):
    calls = []

    def run(*args):
        calls.append(args)
        answers = {
            ('rev-parse', '--abbrev-ref', 'HEAD'): (0, branch),
            ('status', '--porcelain', '--untracked-files=no'): (0, changes),
            ('fetch', '--quiet', 'origin', 'main'): (fetch, ''),
            ('rev-parse', 'HEAD'): (0, head),
            ('rev-parse', 'origin/main'): (0, remote),
            ('merge-base', '--is-ancestor', 'HEAD', 'origin/main'): (ancestor, ''),
        }
        return answers[args]
    run.calls = calls
    return run


def test_update_waiting_when_origin_main_is_ahead():
    assert launcher.update_waiting(run=fake_git()) is True


def test_no_update_off_main():
    run = fake_git(branch='feature/x')
    assert launcher.update_waiting(run=run) is False
    assert ('fetch', '--quiet', 'origin', 'main') not in run.calls


def test_no_update_with_local_changes():
    run = fake_git(changes=' M backend/main.py')
    assert launcher.update_waiting(run=run) is False
    assert ('fetch', '--quiet', 'origin', 'main') not in run.calls


def test_no_update_when_fetch_fails():
    assert launcher.update_waiting(run=fake_git(fetch=1)) is False


def test_no_update_when_up_to_date():
    assert launcher.update_waiting(run=fake_git(remote=HEAD)) is False


def test_no_update_when_this_copy_has_its_own_commits():
    # update.ps1 only fast-forwards; restarting for an update it would refuse would repeat every hour.
    assert launcher.update_waiting(run=fake_git(ancestor=1)) is False


def test_no_update_when_git_is_missing():
    assert launcher.update_waiting(run=lambda *args: (1, '')) is False


def test_next_step():
    assert launcher.next_step(False, False) == 'wait'
    assert launcher.next_step(False, True) == 'wait'
    assert launcher.next_step(False, None) == 'wait'
    assert launcher.next_step(True, True) == 'retry'
    assert launcher.next_step(True, None) == 'retry'
    assert launcher.next_step(True, False) == 'restart'


def test_restart_command_prefers_pythonw(monkeypatch, tmp_path):
    python = tmp_path / 'python.exe'
    python.write_text('')
    (tmp_path / 'pythonw.exe').write_text('')
    monkeypatch.setattr(sys, 'executable', str(python))
    assert launcher.restart_command() == [str(tmp_path / 'pythonw.exe'), '-m', 'backend.launcher', '--after-update']


def test_restart_command_falls_back_to_this_python(monkeypatch, tmp_path):
    python = tmp_path / 'python.exe'
    python.write_text('')
    monkeypatch.setattr(sys, 'executable', str(python))
    assert launcher.restart_command(after_update=True) == [str(python), '-m', 'backend.launcher', '--after-update']
    assert launcher.restart_command(after_update=False) == [str(python), '-m', 'backend.launcher']


def test_app_busy_reads_health(monkeypatch):
    class Response:
        status = 200

        def __init__(self, body):
            self.body = body

        def read(self):
            return self.body

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

    monkeypatch.setattr(launcher.urllib.request, 'urlopen', lambda url, timeout: Response(b'{"busy": true}'))
    assert launcher.app_busy('http://127.0.0.1:1') is True
    monkeypatch.setattr(launcher.urllib.request, 'urlopen', lambda url, timeout: Response(b'{"busy": false}'))
    assert launcher.app_busy('http://127.0.0.1:1') is False
    monkeypatch.setattr(launcher.urllib.request, 'urlopen', lambda url, timeout: Response(b'{"status": "ok"}'))
    assert launcher.app_busy('http://127.0.0.1:1') is None

    def down(url, timeout):
        raise OSError('refused')
    monkeypatch.setattr(launcher.urllib.request, 'urlopen', down)
    assert launcher.app_busy('http://127.0.0.1:1') is None


class FakeServer:
    def __init__(self):
        self.should_exit = False


class FakeIcon:
    def __init__(self):
        self.messages, self.stopped = [], False

    def notify(self, message, title=None):
        self.messages.append(message)

    def stop(self):
        self.stopped = True


def test_watch_restarts_once_idle(monkeypatch):
    sleeps, busy = [], [True, True, False, False]  # each idle answer is asked again right before restarting
    monkeypatch.setattr(launcher, 'RESTART', False)
    monkeypatch.setattr(launcher, 'update_waiting', lambda: True)
    monkeypatch.setattr(launcher, 'app_busy', lambda url: busy.pop(0))
    server, icon = FakeServer(), FakeIcon()
    launcher.watch_updates(server, 'http://x', {'icon': icon}, pause=lambda srv, seconds: sleeps.append(seconds) or True)
    assert sleeps == [launcher.FIRST_CHECK, launcher.BUSY_RETRY, launcher.BUSY_RETRY] and busy == []
    assert launcher.FIRST_CHECK == 600 and launcher.BUSY_RETRY == 60 and launcher.CHECK_EVERY == 3600
    assert launcher.RESTART is True and server.should_exit is True
    assert icon.messages == [launcher.UPDATING_MESSAGE]
    assert not icon.stopped  # serve() stops the icon once the server has stopped


def test_watch_asks_git_again_only_when_idle(monkeypatch):
    sleeps, busy, fetches, logged = [], [True] * 5 + [False, False], [], []
    monkeypatch.setattr(launcher, 'RESTART', False)
    monkeypatch.setattr(launcher, 'update_waiting', lambda: fetches.append(1) or True)
    monkeypatch.setattr(launcher, 'app_busy', lambda url: busy.pop(0))
    monkeypatch.setattr(launcher, 'note', logged.append)
    launcher.watch_updates(FakeServer(), 'http://x', {}, pause=lambda srv, seconds: sleeps.append(seconds) or True)
    assert sleeps == [launcher.FIRST_CHECK] + [launcher.BUSY_RETRY] * 5 and launcher.RESTART is True
    assert len(fetches) == 2  # the first check, then once the app was idle
    assert sum('busy' in line for line in logged) == 1  # not a line a minute while busy


def test_watch_checks_again_hourly_when_the_update_went_away(monkeypatch):
    sleeps, waiting, busy = [], [True, False, False], [True, False]
    monkeypatch.setattr(launcher, 'RESTART', False)
    monkeypatch.setattr(launcher, 'update_waiting', lambda: waiting.pop(0))
    monkeypatch.setattr(launcher, 'app_busy', lambda url: busy.pop(0))

    def pause(server, seconds):
        sleeps.append(seconds)
        return len(sleeps) < 4
    launcher.watch_updates(FakeServer(), 'http://x', {}, pause=pause)
    # busy at first; once idle git says there is nothing (e.g. the branch changed), so back to hourly
    assert sleeps == [launcher.FIRST_CHECK, launcher.BUSY_RETRY, launcher.CHECK_EVERY, launcher.CHECK_EVERY]
    assert launcher.RESTART is False and waiting == [] and busy == []


def test_watch_waits_when_work_starts_during_the_decision(monkeypatch):
    sleeps, busy = [], [False, True, False, False]
    monkeypatch.setattr(launcher, 'RESTART', False)
    monkeypatch.setattr(launcher, 'update_waiting', lambda: True)
    monkeypatch.setattr(launcher, 'app_busy', lambda url: busy.pop(0))
    server = FakeServer()
    launcher.watch_updates(server, 'http://x', {}, pause=lambda srv, seconds: sleeps.append(seconds) or True)
    assert sleeps == [launcher.FIRST_CHECK, launcher.BUSY_RETRY] and launcher.RESTART is True


def test_watch_does_not_restart_after_quit(monkeypatch):
    server = FakeServer()

    def idle_but_quitting(url):
        server.should_exit = True  # the user pressed Quit while the update was being decided
        return False
    monkeypatch.setattr(launcher, 'RESTART', False)
    monkeypatch.setattr(launcher, 'update_waiting', lambda: True)
    monkeypatch.setattr(launcher, 'app_busy', idle_but_quitting)
    icon = FakeIcon()
    launcher.watch_updates(server, 'http://x', {'icon': icon}, pause=lambda srv, seconds: True)
    assert launcher.RESTART is False and icon.messages == []


def test_quit_after_the_restart_was_decided_cancels_it(monkeypatch):
    monkeypatch.setattr(launcher, 'RESTART', True)  # the watch decided to restart; the user then pressed Quit
    server, icon = FakeServer(), FakeIcon()
    launcher.quit_app(server, icon)
    assert launcher.RESTART is False and server.should_exit is True and icon.stopped


def test_watch_checks_hourly_without_update(monkeypatch):
    sleeps = []
    monkeypatch.setattr(launcher, 'RESTART', False)
    monkeypatch.setattr(launcher, 'update_waiting', lambda: False)
    monkeypatch.setattr(launcher, 'app_busy', lambda url: (_ for _ in ()).throw(AssertionError('no need to ask')))

    def pause(server, seconds):
        sleeps.append(seconds)
        return len(sleeps) < 3  # the server stops during the third wait
    server = FakeServer()
    launcher.watch_updates(server, 'http://x', {}, pause=pause)
    assert sleeps == [launcher.FIRST_CHECK, launcher.CHECK_EVERY, launcher.CHECK_EVERY]
    assert launcher.RESTART is False and server.should_exit is False


def test_a_version_that_could_not_be_applied_is_not_retried(monkeypatch, tmp_path):
    monkeypatch.setattr(launcher, 'FAILED_FILE', tmp_path / 'self_update.json')
    launcher.record_failed(REMOTE)
    assert json.loads((tmp_path / 'self_update.json').read_text(encoding='utf-8'))['failedTarget'] == REMOTE
    assert launcher.update_waiting(run=fake_git()) is False
    newer = 'c' * 40
    assert launcher.update_waiting(run=fake_git(remote=newer)) is True  # a newer origin/main is tried again
    assert not (tmp_path / 'self_update.json').exists()


def test_update_waiting_ignores_an_unreadable_failed_file(monkeypatch, tmp_path):
    (tmp_path / 'self_update.json').write_text('not json', encoding='utf-8')
    monkeypatch.setattr(launcher, 'FAILED_FILE', tmp_path / 'self_update.json')
    assert launcher.update_waiting(run=fake_git()) is True


def test_after_update_outcomes():
    new, old = 'n' * 40, 'o' * 40
    # (action, tray message, record the target as failed)
    assert launcher.after_update_outcome(True, old, new, True) == ('serve', launcher.UPDATED_MESSAGE, False)
    assert launcher.after_update_outcome(True, old, old, True) == ('serve', None, True)
    assert launcher.after_update_outcome(True, old, '', True) == ('serve', None, True)
    assert launcher.after_update_outcome(False, old, new, True) == ('serve', launcher.FAILED_MESSAGE, True)
    assert launcher.after_update_outcome(False, old, old, True) == ('serve', launcher.FAILED_MESSAGE, True)
    assert launcher.after_update_outcome(False, old, new, False) == ('error', None, True)


def test_can_keep_running(tmp_path):
    assert launcher.can_keep_running(tmp_path) is False
    (tmp_path / '.venv' / 'Scripts').mkdir(parents=True)
    (tmp_path / '.venv' / 'Scripts' / 'python.exe').write_text('')
    assert launcher.can_keep_running(tmp_path) is False
    (tmp_path / 'frontend' / 'dist').mkdir(parents=True)
    (tmp_path / 'frontend' / 'dist' / 'index.html').write_text('')
    assert launcher.can_keep_running(tmp_path) is True


def test_git_never_asks_for_credentials(monkeypatch):
    seen = {}

    def fake_run(command, **kwargs):
        seen.update(command=command, **kwargs)

        class Done:
            returncode, stdout = 0, 'main\n'
        return Done()
    monkeypatch.setattr(launcher.subprocess, 'run', fake_run)
    assert launcher.git('rev-parse', '--abbrev-ref', 'HEAD') == (0, 'main')
    assert seen['command'] == ['git', 'rev-parse', '--abbrev-ref', 'HEAD']
    assert seen['env']['GIT_TERMINAL_PROMPT'] == '0' and seen['env']['GCM_INTERACTIVE'] == 'never'
    assert seen['env'].get('PATH') == launcher.os.environ.get('PATH')
    assert seen.get('creationflags') == launcher.NO_WINDOW.get('creationflags')


def test_only_one_launcher_at_a_time(monkeypatch, tmp_path):
    monkeypatch.setattr(launcher, 'RUNTIME', tmp_path)  # the lock file outside Windows
    name = 'Local\\ACEAssistantLauncherTest-' + str(launcher.os.getpid())
    first = launcher.acquire_mutex(name)
    assert first
    assert launcher.acquire_mutex(name) is None  # a second launcher sees the first
    launcher.release_mutex(first)
    again = launcher.acquire_mutex(name)  # released right before the restart: the new launcher gets it
    assert again
    launcher.release_mutex(again)
    assert launcher.MUTEX_NAME == 'Local\\ACEAssistantLauncher'


def test_messages():
    assert launcher.FAILED_MESSAGE == ('ACE Assistant could not install the latest version; it keeps running. '
                                       'Details are in runtime\\app.log.')
    assert launcher.BUSY_STARTING_MESSAGE == 'ACE Assistant is starting or updating; try again in a minute.'
    assert launcher.UPDATING_MESSAGE == 'Updating ACE Assistant to the latest version…'
    assert launcher.UPDATED_MESSAGE == 'ACE Assistant was updated. Refresh the page if it is open.'


class FakeClient:
    def __init__(self, page_open):
        self.is_open, self.reviewed = page_open, []

    def page_open(self):
        return self.is_open

    def review(self, day):
        self.reviewed.append(day)
        return True


def run_watch(monkeypatch, tmp_path, client, outcomes, wanted=True, ticks=1, reminders=(), today=()):
    from datetime import datetime
    from backend import daily_watch
    sent, opened, calls, synced = [], [], [], []
    monkeypatch.setattr(launcher, 'daily_wanted', lambda: wanted)
    monkeypatch.setattr(launcher, 'STATE_FILE', tmp_path / 'daily_watch.json')
    monkeypatch.setattr(launcher.autostart, 'sync', lambda on, **kw: synced.append(on))
    monkeypatch.setattr(launcher.autostart, 'is_enabled', lambda **kw: not wanted)
    monkeypatch.setattr(launcher.autostart, 'is_current', lambda **kw: not wanted)
    monkeypatch.setattr(launcher, 'run_once', lambda *a, **kw: calls.append(a) or outcomes)
    monkeypatch.setattr(launcher, 'remind_unfilled', lambda *a, **kw: list(reminders))
    monkeypatch.setattr(launcher, 'remind_today', lambda *a, **kw: list(today))
    monkeypatch.setattr(launcher, 'day_end', lambda *a, **kw: __import__('datetime').time(19))
    rounds = iter([True] * ticks + [False])
    launcher.watch_daily(None, 'http://x', {'icon': 'ICON'}, pause=lambda s, d: next(rounds),
                         now=lambda: datetime(2026, 12, 1, 19, 30), client=client,
                         open_url=opened.append, send=lambda *a: sent.append(a))
    return sent, opened, calls, synced


def test_watch_daily_notifies_and_opens_the_day(monkeypatch, tmp_path):
    from datetime import date
    from backend.daily_watch import Outcome
    sent, opened, calls, synced = run_watch(monkeypatch, tmp_path, FakeClient(False),
                                            [Outcome(date(2026, 12, 1), 'drafted')])
    assert len(sent) == 1 and sent[0][1] == launcher.TITLE and sent[0][2] == 'ICON'
    assert opened == ['http://x/?review=2026-12-01']
    assert (tmp_path / 'daily_watch.json').exists()


def test_watch_daily_uses_the_open_page(monkeypatch, tmp_path):
    from datetime import date
    from backend.daily_watch import Outcome
    client = FakeClient(True)
    sent, opened, calls, synced = run_watch(monkeypatch, tmp_path, client, [Outcome(date(2026, 12, 1), 'drafted')])
    assert client.reviewed == [date(2026, 12, 1)] and opened == []


def test_watch_daily_quiet_when_switched_off(monkeypatch, tmp_path):
    sent, opened, calls, synced = run_watch(monkeypatch, tmp_path, FakeClient(False), [], wanted=False)
    assert calls == [] and sent == [] and synced == [False]


def test_watch_daily_survives_a_bad_tick(monkeypatch, tmp_path):
    from datetime import date
    from backend.daily_watch import Outcome
    boom = iter([RuntimeError('x')])

    def run_once(*a, **kw):
        error = next(boom, None)
        if error:
            raise error
        return [Outcome(date(2026, 12, 1), 'drafted')]
    monkeypatch.setattr(launcher, 'daily_wanted', lambda: True)
    monkeypatch.setattr(launcher, 'STATE_FILE', tmp_path / 'daily_watch.json')
    monkeypatch.setattr(launcher.autostart, 'sync', lambda on, **kw: None)
    monkeypatch.setattr(launcher.autostart, 'is_enabled', lambda **kw: True)
    monkeypatch.setattr(launcher.autostart, 'is_current', lambda **kw: True)
    monkeypatch.setattr(launcher, 'run_once', run_once)
    monkeypatch.setattr(launcher, 'remind_unfilled', lambda *a, **kw: [])
    monkeypatch.setattr(launcher, 'remind_today', lambda *a, **kw: [])
    sent, rounds = [], iter([True, True, False])
    from datetime import datetime
    launcher.watch_daily(None, 'http://x', {}, pause=lambda s, d: next(rounds), now=lambda: datetime(2026, 12, 1, 19, 30),
                         client=FakeClient(True), open_url=lambda u: None, send=lambda *a: sent.append(a))
    assert len(sent) == 1


def test_watch_daily_reminds_and_opens_the_app_only_when_no_page_is_open(monkeypatch, tmp_path):
    from datetime import date
    from backend.daily_watch import Outcome
    reminder = [Outcome(date(2026, 11, 30), 'remind_draft')]
    sent, opened, calls, synced = run_watch(monkeypatch, tmp_path, FakeClient(False), [], reminders=reminder)
    assert len(sent) == 1 and 'You have not filled ACE for Mon 30 Nov' in sent[0][0]
    assert opened == ['http://x/?review=2026-11-30']
    client = FakeClient(True)
    sent, opened, calls, synced = run_watch(monkeypatch, tmp_path, client, [], reminders=reminder)
    assert len(sent) == 1 and opened == [] and client.reviewed == []  # an open page is never switched
    sent, opened, calls, synced = run_watch(monkeypatch, tmp_path, FakeClient(False), [], reminders=reminder)
    assert len(sent) == 1 and opened == []  # the day was opened once already today: only the notification


def test_watch_daily_reminds_to_fill_today_before_the_day_ends(monkeypatch, tmp_path):
    from datetime import date
    from backend.daily_watch import Outcome
    sent, opened, calls, synced = run_watch(monkeypatch, tmp_path, FakeClient(False), [],
                                            today=[Outcome(date(2026, 12, 1), 'today_empty')])
    assert len(sent) == 1 and sent[0][0] == ('You have not filled ACE for today yet; please fill it before you leave '
                                             '(your day ends at 19:00). Open ACE Assistant and type or speak your day.')
    assert opened == ['http://x/?review=2026-12-01']  # no page open: the first reminder opens today once


def test_a_failing_reminder_still_reports_the_drafts(monkeypatch, tmp_path):
    from datetime import date
    from backend.daily_watch import Outcome

    def boom(*a, **kw):
        raise RuntimeError('x')
    monkeypatch.setattr(launcher, 'daily_wanted', lambda: True)
    monkeypatch.setattr(launcher, 'STATE_FILE', tmp_path / 'daily_watch.json')
    monkeypatch.setattr(launcher.autostart, 'is_current', lambda **kw: True)
    monkeypatch.setattr(launcher, 'run_once', lambda *a, **kw: [Outcome(date(2026, 12, 1), 'drafted')])
    monkeypatch.setattr(launcher, 'remind_unfilled', boom)
    monkeypatch.setattr(launcher, 'remind_today', boom)
    sent = []
    launcher.watch_tick('http://x', {}, lambda: __import__('datetime').datetime(2026, 12, 2, 9, 30), FakeClient(True),
                        lambda u: None, lambda *a: sent.append(a))
    assert len(sent) == 1


def test_login_path_and_merge():
    class Done:
        returncode, stdout = 0, f'Welcome banner {launcher.PATH_MARK}x\n{launcher.PATH_MARK}/opt/homebrew/bin:/usr/bin'
    seen = {}
    assert launcher.login_path(run=lambda cmd, **kw: seen.update(cmd=cmd) or Done()) == '/opt/homebrew/bin:/usr/bin'
    assert seen['cmd'][1] == '-ilc' and launcher.PATH_MARK in seen['cmd'][2]
    Done.stdout = 'no marker: the profile failed'
    assert launcher.login_path(run=lambda cmd, **kw: Done()) is None
    Done.stdout = launcher.PATH_MARK + '/usr/bin'
    Done.returncode = 1
    assert launcher.login_path(run=lambda cmd, **kw: Done()) is None

    def broken(cmd, **kw):
        raise OSError('no shell')
    assert launcher.login_path(run=broken) is None
    sep = launcher.os.pathsep
    assert launcher.merged_path(sep.join(['/usr/bin', '/bin']), sep.join(['/opt/homebrew/bin', '/usr/bin'])) == (
        sep.join(['/usr/bin', '/bin', '/opt/homebrew/bin']))
    assert launcher.merged_path('/usr/bin', None) == '/usr/bin'


def tick_autostart(monkeypatch, wanted, enabled, current):
    synced = []
    monkeypatch.setattr(launcher, 'daily_wanted', lambda: wanted)
    monkeypatch.setattr(launcher.autostart, 'sync', lambda on, **kw: synced.append(on))
    monkeypatch.setattr(launcher.autostart, 'is_enabled', lambda **kw: enabled)
    monkeypatch.setattr(launcher.autostart, 'is_current', lambda **kw: current)
    monkeypatch.setattr(launcher, 'run_once', lambda *a, **kw: [])
    monkeypatch.setattr(launcher, 'load_state', lambda path: {'done': [], 'tries': {}})
    monkeypatch.setattr(launcher, 'save_state', lambda *a: None)
    launcher.watch_tick('http://x', {}, lambda: None, FakeClient(False), lambda u: None, lambda *a: None)
    return synced


def test_stale_sign_in_entry_is_rewritten(monkeypatch):
    assert tick_autostart(monkeypatch, wanted=True, enabled=True, current=False) == [True]


def test_current_sign_in_entry_is_left_alone(monkeypatch):
    assert tick_autostart(monkeypatch, wanted=True, enabled=True, current=True) == []


def test_sign_in_entry_removed_only_when_present(monkeypatch):
    assert tick_autostart(monkeypatch, wanted=False, enabled=True, current=False) == [False]
    assert tick_autostart(monkeypatch, wanted=False, enabled=False, current=False) == []


def test_watch_state_is_saved_when_a_run_fails(monkeypatch, tmp_path):
    from datetime import date
    from backend import daily_watch
    state_file = tmp_path / 'daily_watch.json'

    def run_once(client, now, today, shift, state, *a):
        state['tries']['catchup:2026-12-01:2026-11-30'] = 1
        raise RuntimeError('agent crashed')
    monkeypatch.setattr(launcher, 'daily_wanted', lambda: True)
    monkeypatch.setattr(launcher, 'STATE_FILE', state_file)
    monkeypatch.setattr(launcher.autostart, 'is_current', lambda **kw: True)
    monkeypatch.setattr(launcher, 'today_ist', lambda: date(2026, 12, 1))
    monkeypatch.setattr(launcher, 'run_once', run_once)
    with pytest.raises(RuntimeError):
        launcher.watch_tick('http://x', {}, lambda: None, FakeClient(False), lambda u: None, lambda *a: None)
    assert daily_watch.load_state(state_file)['tries'] == {'catchup:2026-12-01:2026-11-30': 1}


def test_daily_wanted_needs_a_login_and_the_setting(monkeypatch):
    values = {'ACE_USERNAME': 'u', 'ACE_PASSWORD': 'p'}
    monkeypatch.setattr(launcher, 'setting', lambda name, default='', legacy='': values.get(name, default))
    assert launcher.daily_wanted()
    values['ACE_REMINDER'] = 'off'
    assert not launcher.daily_wanted()
    values.update(ACE_REMINDER='1', ACE_PASSWORD='')
    assert not launcher.daily_wanted()


def run_main(monkeypatch, tmp_path, argv, mutex, url):
    served, opened = [], []
    monkeypatch.setattr(launcher, 'RUNTIME', tmp_path)
    monkeypatch.setattr(launcher, 'LOG', tmp_path / 'app.log')
    monkeypatch.setattr(launcher.os, 'chdir', lambda p: None)
    monkeypatch.setattr(sys, 'argv', ['launcher', *argv])
    monkeypatch.setattr(sys, 'stdout', sys.stdout)
    monkeypatch.setattr(sys, 'stderr', sys.stderr)
    monkeypatch.setattr(launcher, 'acquire_mutex', lambda *a, **kw: mutex, raising=False)
    monkeypatch.setattr(launcher, 'running_url', lambda: url)
    monkeypatch.setattr(launcher, 'with_splash', lambda work: 0)
    monkeypatch.setattr(launcher, 'serve', lambda **kw: served.append(kw))
    monkeypatch.setattr(launcher, 'show_info', lambda text: opened.append(('info', text)))
    monkeypatch.setattr(launcher.webbrowser, 'open', lambda u: opened.append(('open', u)))
    launcher.main()
    return served, opened


def test_background_start_does_not_open_the_browser(monkeypatch, tmp_path):
    served, opened = run_main(monkeypatch, tmp_path, ['--background'], object(), None)
    assert served and served[0]['open_browser'] is False


def test_background_start_with_another_launcher_does_nothing(monkeypatch, tmp_path):
    served, opened = run_main(monkeypatch, tmp_path, ['--background'], None, 'http://x')
    assert served == [] and opened == []
    served, opened = run_main(monkeypatch, tmp_path, ['--background'], object(), 'http://x')
    assert served == [] and opened == []


def test_watch_tick_records_the_day_start_and_passes_it(monkeypatch, tmp_path):
    from datetime import date, datetime
    from backend import app_rules
    seen = {}

    def run_once(client, now, today, start, state, *a):
        seen['start'] = start
        return []
    moment = datetime(2026, 12, 1, 8, 12)
    monkeypatch.setenv('ACE_START_FROM_PC', '1')
    monkeypatch.setattr(launcher, 'daily_wanted', lambda: True)
    monkeypatch.setattr(launcher, 'STATE_FILE', tmp_path / 'daily_watch.json')
    monkeypatch.setattr(launcher.autostart, 'is_current', lambda **kw: True)
    monkeypatch.setattr(launcher, 'today_ist', lambda: date(2026, 12, 1))
    monkeypatch.setattr(launcher, 'run_once', run_once)
    launcher.watch_tick('http://x', {}, lambda: moment, FakeClient(False), lambda u: None, lambda *a: None)
    assert app_rules.DAY_START_FILE.read_text() and seen['start'] == '08:15'


def test_watch_tick_passes_the_lunch_break_to_the_watcher(monkeypatch, tmp_path):
    from datetime import date, datetime
    for value, expected in (('13:00', True), ('off', False)):
        seen = {}

        def run_once(client, now, today, start, state, agent, override='', lunch=False):
            seen['lunch'] = lunch
            return []
        monkeypatch.setenv('ACE_LUNCH', value)
        monkeypatch.setattr(launcher, 'daily_wanted', lambda: True)
        monkeypatch.setattr(launcher, 'STATE_FILE', tmp_path / 'daily_watch.json')
        monkeypatch.setattr(launcher.autostart, 'is_current', lambda **kw: True)
        monkeypatch.setattr(launcher, 'today_ist', lambda: date(2026, 12, 1))
        monkeypatch.setattr(launcher, 'run_once', run_once)
        launcher.watch_tick('http://x', {}, lambda: datetime(2026, 12, 1, 9), FakeClient(False),
                            lambda u: None, lambda *a: None)
        assert seen['lunch'] is expected


def test_watch_tick_survives_a_failed_start_record(monkeypatch, tmp_path):
    from datetime import date
    logged, seen = [], {}

    def boom(now):
        raise OSError('disk full')

    def run_once(client, now, today, start, state, *a):
        seen['start'] = start
        return []
    monkeypatch.setattr(launcher, 'record_day_start', boom)
    monkeypatch.setattr(launcher, 'log_watch', logged.append)
    monkeypatch.setattr(launcher, 'daily_wanted', lambda: True)
    monkeypatch.setattr(launcher, 'STATE_FILE', tmp_path / 'daily_watch.json')
    monkeypatch.setattr(launcher.autostart, 'is_current', lambda **kw: True)
    monkeypatch.setattr(launcher, 'today_ist', lambda: date(2026, 12, 1))
    monkeypatch.setattr(launcher, 'run_once', run_once)
    launcher.watch_tick('http://x', {}, lambda: None, FakeClient(False), lambda u: None, lambda *a: None)
    assert seen['start'] == '09:45' and any('disk full' in line for line in logged)


def test_watch_tick_records_the_day_start_even_when_the_draft_is_off(monkeypatch):
    calls = []
    monkeypatch.setattr(launcher, 'record_day_start', lambda now: calls.append(now))
    monkeypatch.setattr(launcher, 'daily_wanted', lambda: False)
    monkeypatch.setattr(launcher.autostart, 'is_enabled', lambda: False)
    monkeypatch.setattr(launcher, 'run_once', lambda *a: calls.append('run_once'))
    launcher.watch_tick('http://x', {}, lambda: 'moment', FakeClient(False), lambda u: None, lambda *a: None)
    assert calls == ['moment']


class FillWatchClient(FakeClient):
    def __init__(self):
        super().__init__(False)
        self.filled = []


def fill_tick(monkeypatch, tmp_path, env, run_outcomes=(), fill_outcomes=(), hour=11):
    """One watch_tick with the drafting and the auto-fill stubbed; returns (calls, sent, order)."""
    from datetime import date, datetime
    order, sent, calls = [], [], []
    for key in ('ACE_AUTO_FILL', 'ACE_AUTO_FILL_AT', 'ACE_TIMESHEET_AUTOSAVE'):
        monkeypatch.delenv(key, raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(launcher, 'daily_wanted', lambda: True)
    monkeypatch.setattr(launcher, 'STATE_FILE', tmp_path / 'daily_watch.json')
    monkeypatch.setattr(launcher.autostart, 'is_current', lambda **kw: True)
    monkeypatch.setattr(launcher, 'today_ist', lambda: date(2026, 12, 2))
    monkeypatch.setattr(launcher, 'run_once', lambda *a, **kw: order.append('draft') or list(run_outcomes))

    def fill_overdue(client, now, today, state, at):
        order.append('fill')
        calls.append(at)
        state['done'].append('autofill:2026-12-02:2026-12-01')
        return list(fill_outcomes)
    monkeypatch.setattr(launcher, 'fill_overdue', fill_overdue)
    launcher.watch_tick('http://x', {}, lambda: datetime(2026, 12, 2, hour), FillWatchClient(),
                        lambda u: None, lambda *a: sent.append(a))
    return calls, sent, order


ON = {'ACE_AUTO_FILL': '1', 'ACE_TIMESHEET_AUTOSAVE': '1'}


def test_auto_fill_needs_autosave(monkeypatch, tmp_path):
    calls, sent, order = fill_tick(monkeypatch, tmp_path, {'ACE_AUTO_FILL': '1'})
    assert calls == [] and order == ['draft']


def test_auto_fill_setting_off_makes_no_call(monkeypatch, tmp_path):
    calls, _, order = fill_tick(monkeypatch, tmp_path, {'ACE_TIMESHEET_AUTOSAVE': '1'})
    assert calls == [] and order == ['draft']
    calls, _, _ = fill_tick(monkeypatch, tmp_path, {'ACE_AUTO_FILL': '0', 'ACE_TIMESHEET_AUTOSAVE': '1'})
    assert calls == []


def test_auto_fill_runs_after_drafting_in_the_same_tick_with_one_notification(monkeypatch, tmp_path):
    from datetime import date
    from backend.daily_watch import Outcome
    calls, sent, order = fill_tick(monkeypatch, tmp_path, ON,
                                   run_outcomes=[Outcome(date(2026, 12, 1), 'drafted')],
                                   fill_outcomes=[Outcome(date(2026, 11, 30), 'auto_saved')])
    assert order == ['draft', 'fill'] and len(sent) == 1
    assert 'drafted' in sent[0][0] and 'filled and saved' in sent[0][0]
    assert calls == [launcher.day_time(10, 30)]


def test_bad_fill_time_falls_back_to_10_30(monkeypatch, tmp_path):
    calls, _, _ = fill_tick(monkeypatch, tmp_path, ON | {'ACE_AUTO_FILL_AT': 'soon'})
    assert calls == [launcher.day_time(10, 30)]
    calls, _, _ = fill_tick(monkeypatch, tmp_path, ON | {'ACE_AUTO_FILL_AT': '10:45'})
    assert calls == [launcher.day_time(10, 45)]


def test_state_is_saved_once_after_both_and_when_the_fill_fails(monkeypatch, tmp_path):
    from backend import daily_watch
    saves = []
    real = daily_watch.save_state
    monkeypatch.setattr(launcher, 'save_state', lambda *a: saves.append(1) or real(*a))
    fill_tick(monkeypatch, tmp_path, ON)
    assert saves == [1]
    assert daily_watch.load_state(tmp_path / 'daily_watch.json')['done'] == ['autofill:2026-12-02:2026-12-01']

    def boom(*a, **kw):
        raise RuntimeError('fill crashed')
    monkeypatch.setattr(launcher, 'fill_overdue', boom)
    from datetime import datetime
    launcher.watch_tick('http://x', {}, lambda: datetime(2026, 12, 2, 11), FillWatchClient(),
                        lambda u: None, lambda *a: None)  # a failed fill must not stop the tick
    assert saves == [1, 1]


def test_a_day_drafted_and_saved_in_one_tick_is_not_opened_for_review(monkeypatch, tmp_path):
    from datetime import date
    from backend.daily_watch import Outcome
    day = date(2026, 12, 1)
    _, sent, order = fill_tick(monkeypatch, tmp_path, ON, run_outcomes=[Outcome(day, 'drafted')],
                               fill_outcomes=[Outcome(day, 'auto_saved')])
    assert len(sent) == 1 and 'drafted' not in sent[0][0] and 'filled and saved' in sent[0][0]


def test_auto_fill_uses_the_settings_switch(monkeypatch, tmp_path):
    """One reading of ACE_AUTO_FILL: the launcher asks app_settings, as the backend and the Settings tab do."""
    from backend import app_settings
    monkeypatch.setattr(app_settings, 'auto_fill_on', lambda: True)
    calls, _, _ = fill_tick(monkeypatch, tmp_path, {'ACE_TIMESHEET_AUTOSAVE': '1'})
    assert calls == [launcher.day_time(10, 30)]
