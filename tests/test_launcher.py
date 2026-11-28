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
    assert seen['creationflags'] == launcher.NO_WINDOW['creationflags']


def test_only_one_launcher_at_a_time():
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


def test_last_working_day_skips_sunday():
    from datetime import date
    from backend.launcher import last_working_day
    assert last_working_day(date(2026, 11, 30)) == date(2026, 11, 28)  # Monday -> Saturday
    assert last_working_day(date(2026, 11, 28)) == date(2026, 11, 27)


def test_reminder_is_due_once_a_day_an_hour_into_the_shift():
    from datetime import datetime
    from backend.launcher import reminder_due
    assert not reminder_due(datetime(2026, 11, 28, 10, 30), '10', None)
    assert reminder_due(datetime(2026, 11, 28, 11, 0), '10', None)
    assert reminder_due(datetime(2026, 11, 28, 10, 0), '9', '2026-11-27')
    assert not reminder_due(datetime(2026, 11, 28, 15, 0), '9', '2026-11-28')


def test_reminder_text_only_for_days_that_need_filling():
    from datetime import date
    from backend.launcher import reminder_text
    day = date(2026, 11, 27)
    assert reminder_text(day, 'missing') == ("Fri 27 Nov isn't filled in ACE yet. "
                                             'Open ACE Assistant and draft it in the Timesheet tab.')
    assert 'partly' in reminder_text(day, 'partial')
    assert all(reminder_text(day, s) is None for s in ('filled', 'leave', 'unchecked', None))


def test_watch_reminders_notifies_once_and_retries_when_ace_is_busy(monkeypatch, tmp_path):
    from datetime import datetime
    import backend.launcher as launcher
    monkeypatch.setattr(launcher, 'REMINDER_FILE', tmp_path / 'reminder.json')
    monkeypatch.setattr(launcher, 'reminder_wanted', lambda: True)
    monkeypatch.setattr(launcher, 'setting', lambda name, default='', legacy='': default)
    answers = [None, {'status': 'missing'}, {'status': 'missing'}]
    checked, shown = [], []
    rounds = iter([True, True, True, False])

    class Icon:
        def notify(self, text, title):
            shown.append(text)

    def check(url, day):
        checked.append(day)
        return answers[len(checked) - 1]
    launcher.watch_reminders(None, 'http://x', {'icon': Icon()}, pause=lambda s, d: next(rounds),
                             now=lambda: datetime(2026, 11, 28, 12, 0), check=check)
    assert len(checked) == 2  # busy once, then checked; not again the same day
    assert shown == ["Fri 27 Nov isn't filled in ACE yet. Open ACE Assistant and draft it in the Timesheet tab."]
