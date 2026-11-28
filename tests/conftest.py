import pytest


@pytest.fixture(autouse=True)
def default_shift(monkeypatch):
    # setting() reads the environment before .env, so this keeps the 09:45 tests independent of the machine's .env.
    monkeypatch.setenv('ACE_SHIFT', '10')
