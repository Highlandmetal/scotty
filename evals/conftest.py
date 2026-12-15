import pytest


@pytest.fixture(autouse=True)
def records_in_tmp(tmp_path_factory, monkeypatch):
    """Run records go to a temp folder, never beside the repo's own cases."""
    monkeypatch.setenv("SCOTTY_RECORDS", str(tmp_path_factory.mktemp("records")))


@pytest.fixture(autouse=True)
def runlog_in_tmp(tmp_path_factory, monkeypatch):
    """No test's run goes in the user's own run log, and none is ever shared."""
    monkeypatch.setenv("SCOTTY_RUNLOG", str(tmp_path_factory.mktemp("runlog") / "runs.db"))
    monkeypatch.setenv("SCOTTY_SHARE_RUNS", "off")


@pytest.fixture(autouse=True)
def no_usage(monkeypatch):
    """No test's tool call is counted to a site (evals/test_usage.py turns the counts on for its own)."""
    monkeypatch.setenv("SCOTTY_USAGE", "off")


@pytest.fixture(autouse=True)
def no_browser(monkeypatch):
    """No test opens the user's browser: a tool that needs the account sees a computer without one (evals/test_login.py
    opens its own)."""
    from scotty import login
    monkeypatch.setattr(login, "has_browser", lambda: False)


@pytest.fixture(autouse=True)
def no_session(tmp_path_factory, monkeypatch):
    """No test reads the user's own Highland sign-in: a setting of Highland's computers there must never send a test's run
    (tests that need one fake the site)."""
    from scotty import highland
    monkeypatch.setattr(highland, "CONFIG", tmp_path_factory.mktemp("config"))
