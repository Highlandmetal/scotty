import pytest


@pytest.fixture(autouse=True)
def records_in_tmp(tmp_path_factory, monkeypatch):
    """Run records go to a temp folder, never beside the repo's own cases."""
    monkeypatch.setenv("SCOTTY_RECORDS", str(tmp_path_factory.mktemp("records")))


@pytest.fixture(autouse=True)
def sweeps_in_tmp(tmp_path_factory, monkeypatch):
    """No test learns from, or adds to, the user's own earlier sweeps."""
    monkeypatch.setenv("SCOTTY_SWEEPS", str(tmp_path_factory.mktemp("sweeps")))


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
def no_auto_knowledge(monkeypatch):
    """Model tests do not ask the learning store: evals/test_knowledge_auto.py turns asking back on."""
    monkeypatch.setenv("SCOTTY_KNOWLEDGE", "off")


@pytest.fixture(autouse=True)
def no_session(tmp_path_factory, monkeypatch):
    """No test reads the user's own Highland sign-in: a setting of Highland's computers there must never send a test's run
    (tests that need one fake the site)."""
    from scotty import highland
    monkeypatch.setattr(highland, "CONFIG", tmp_path_factory.mktemp("config"))
