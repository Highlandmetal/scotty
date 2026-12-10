import pytest


@pytest.fixture(autouse=True)
def records_in_tmp(tmp_path_factory, monkeypatch):
    """Run records go to a temp folder, never beside the repo's own cases."""
    monkeypatch.setenv("SCOTTY_RECORDS", str(tmp_path_factory.mktemp("records")))
