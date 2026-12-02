import pytest


@pytest.fixture(autouse=True)
def default_shift(monkeypatch, tmp_path):
    # setting() reads the environment before .env, so this keeps the 09:45 tests independent of the machine's .env.
    monkeypatch.setenv('ACE_SHIFT', '10')
    # Start time, lunch, PC-start, daily-draft, auto-save and auto-fill settings, and the recorded start file, must not
    # come from the developer's PC.
    from backend import app_rules, config
    for name in ('ACE_START', 'ACE_LUNCH', 'ACE_START_FROM_PC', 'ACE_REMINDER', 'ACE_TIMESHEET_AUTOSAVE',
                 'ACE_AUTO_FILL', 'ACE_AUTO_FILL_AT', 'ACE_DAILY_WATCH_AT'):
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delitem(config.FILE_ENV, name, raising=False)
    monkeypatch.setattr(app_rules, 'DAY_START_FILE', tmp_path / 'day_start.json')
    # The same for each person's own ACE timesheet fields: tests expect the developer defaults.
    monkeypatch.setenv('ACE_TS_CLIENT', 'Augastam (New Product)')
    monkeypatch.setenv('ACE_TS_MODULE', 'Augastam ai')
    monkeypatch.setenv('ACE_TS_TASKNAME', 'New Requirement')


@pytest.fixture(autouse=True)
def no_cached_ace_lists(monkeypatch):
    # The ACE client/module lists cached in runtime/ belong to the real PC; tests that need lists set their own.
    from backend import app_settings
    monkeypatch.setattr(app_settings, 'ace_lists', lambda: {})
