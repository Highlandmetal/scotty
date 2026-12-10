import pytest


@pytest.fixture(autouse=True)
def records_in_tmp(tmp_path_factory, monkeypatch):
    """Run records go to a temp folder, never beside the repo's own cases."""
    monkeypatch.setenv("SCOTTY_RECORDS", str(tmp_path_factory.mktemp("records")))


@pytest.fixture(autouse=True)
def no_browser(monkeypatch):
    """No test opens the user's browser: a tool that needs the account sees a computer without one (evals/test_login.py
    opens its own)."""
    from scotty import login
    monkeypatch.setattr(login, "has_browser", lambda: False)
