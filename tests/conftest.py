import pytest


@pytest.fixture(autouse=True)
def default_shift(monkeypatch):
    # setting() reads the environment before .env, so this keeps the 09:45 tests independent of the machine's .env.
    monkeypatch.setenv('ACE_SHIFT', '10')
    # The same for each person's own ACE timesheet fields: tests expect the developer defaults.
    monkeypatch.setenv('ACE_TS_CLIENT', 'Augastam (New Product)')
    monkeypatch.setenv('ACE_TS_MODULE', 'Augastam ai')
    monkeypatch.setenv('ACE_TS_TASKNAME', 'New Requirement')


@pytest.fixture(autouse=True)
def no_cached_ace_lists(monkeypatch):
    # The ACE client/module lists cached in runtime/ belong to the real PC; tests that need lists set their own.
    from backend import app_settings
    monkeypatch.setattr(app_settings, 'ace_lists', lambda: {})
