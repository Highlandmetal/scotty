"""What Scotty tells Highland about its own use, against a made-up site that records every call: tool names and counts
only, only while signed in, never with SCOTTY_USAGE=off or offline, and a feature request only on the user's yes."""
import contextlib
import http.server
import json
import threading
from types import SimpleNamespace

import pytest
from mcp.server.elicitation import AcceptedElicitation, DeclinedElicitation

from scotty import highland, server, usage

NEVER = usage._last                                       # as a new session has it, before any test counts


class FakeSite(http.server.BaseHTTPRequestHandler):
    calls = []

    def log_message(self, *a):
        pass

    def do_GET(self):
        FakeSite.calls.append((self.path, {}))
        self.answer(json.dumps(dict(shops=[])).encode())

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        FakeSite.calls.append((self.path, json.loads(self.rfile.read(n) or b"{}")))
        self.answer(json.dumps(dict(id=3, note="Sent to Highland.") if self.path.endswith("/feature") else dict(saved=1)).encode())

    def answer(self, data):
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(data)


@pytest.fixture
def site(tmp_path, monkeypatch):
    FakeSite.calls = []
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeSite)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    monkeypatch.setattr(highland, "SITE", f"http://127.0.0.1:{s.server_port}")
    monkeypatch.setattr(highland, "CONFIG", tmp_path / "config")
    monkeypatch.setattr(highland, "saved_sign_in", lambda: True)
    monkeypatch.setenv("SCOTTY_DEV", "1")                  # the made-up site is on this computer
    monkeypatch.delenv("SCOTTY_OFFLINE", raising=False)
    monkeypatch.delenv("SCOTTY_USAGE", raising=False)     # on, as a user has it
    monkeypatch.setattr(usage, "_counts", usage.Counter())
    monkeypatch.setattr(usage, "_last", NEVER)
    yield FakeSite.calls
    s.shutdown()


def sent(calls):
    usage.flush(wait=True)
    for t in threading.enumerate():
        if t.name == "scotty-usage":
            t.join(5)
    return [body for path, body in calls if path == "/api/portal/usage"]


def test_a_tool_call_sends_its_name_and_count_and_nothing_else(site, tmp_path):
    secret = tmp_path / "secret-bracket.step"
    server.check_machining(str(secret))                   # fails on the missing file: it was still asked for
    server.check_machining(str(secret))
    got = sent(site)
    assert sum(b["counts"].get("check_machining", 0) for b in got) == 2
    assert all(set(b) <= {"counts", "failed"} and all(isinstance(n, int) for n in b["counts"].values()) for b in got)
    fails = [k for b in got for k in b.get("failed", {}).get("check_machining", {})]
    assert fails and all(k.isidentifier() for k in fails)  # failed by the error's type only
    assert "secret-bracket" not in json.dumps(site)       # no argument, file name or path ever goes


def test_one_send_then_the_rest_wait_their_turn(site, monkeypatch):
    monkeypatch.setattr(usage, "time", SimpleNamespace(monotonic=lambda: 5.0))   # a computer just started
    for _ in range(5):
        usage.count("airflow")
    for t in threading.enumerate():
        if t.name == "scotty-usage":
            t.join(5)
    first = [b for p, b in site if p == "/api/portal/usage"]
    assert first == [dict(counts=dict(airflow=1))]         # the first at once; four held for the next send
    assert sum(b["counts"]["airflow"] for b in sent(site)) == 5


def test_status_polls_and_account_tools_are_not_counted(site):
    for tool in ("airflow_status", "highland_account", "highland_sign_in", "my_contributions", "send_feedback"):
        usage.count(tool)
    assert sent(site) == []


@pytest.mark.parametrize("how", ["off", "offline", "signed out"])
def test_nothing_is_sent_when_off_offline_or_signed_out(site, monkeypatch, how):
    if how == "off":
        monkeypatch.setenv("SCOTTY_USAGE", "off")
    elif how == "offline":
        monkeypatch.setenv("SCOTTY_OFFLINE", "1")
    else:
        monkeypatch.setattr(highland, "saved_sign_in", lambda: False)
    usage.count("airflow")
    assert server.find_shops("Kelowna", "laser cutting")["search"] == "laser cutting near Kelowna"   # still answers
    assert sent(site) == [] and site == []                # the site never hears that a tool ran


def test_a_shop_search_tells_highland_the_kind_of_shop_never_the_place(site):
    r = server.find_shops("Kelowna, BC", "laser cutting")
    assert r["search"] == "laser cutting near Kelowna, BC" and "web search" in r["how"]
    sent(site)
    assert [p for p, _ in site if "shops" in p] == ["/api/site/shops?what=laser+cutting"]
    assert "Kelowna" not in json.dumps(site)


def test_a_site_that_is_down_never_breaks_a_tool(site, monkeypatch):
    monkeypatch.setattr(highland, "SITE", "http://127.0.0.1:9")
    usage.count("airflow")
    assert sent(site) == []


def test_every_tool_on_the_server_is_a_counted_one(site):
    import asyncio
    names = [t.name for t in asyncio.run(server.mcp.list_tools())]
    assert len(names) > 50 and "send_feedback" in names and "request_feature" not in names
    server.find_shops("Kelowna")                          # one with no record wrapper of its own
    server.check_machining("/nonexistent.step")           # each fails or finds nothing here: it was still asked for
    got = sent(site)
    assert {t for b in got for t in b["counts"]} == {"find_shops", "check_machining"}


def test_feedback_goes_only_on_the_users_yes_with_its_kind(site):
    what = "Bend allowances for sheet metal, with a flat pattern I can laser cut."
    no = server.send_feedback(what, said=DeclinedElicitation())
    assert no["sent"] is False and site == []
    yes = server.send_feedback(what, said=AcceptedElicitation(content=dict(send=True), data=server.AskYes(send=True)))
    assert yes["sent"] == what and yes["id"] == 3 and site == [("/api/portal/feature", dict(what=what, kind="idea"))]
    server.send_feedback("airflow stopped with a TimeoutError on my bracket", kind="bug",
                         said=AcceptedElicitation(content=dict(send=True), data=server.AskYes(send=True)))
    assert site[-1][1]["kind"] == "bug"
    assert usage.feature("hello there", kind="nonsense") and site[-1][1]["kind"] == "idea"


def test_feedback_is_words_never_a_path(site):
    assert "error" in server.send_feedback("x")
    assert "path" in server.send_feedback("Open /Users/ana/secret/bracket.step and unfold it")["error"]
    assert site == []


def test_a_failed_tool_sends_its_type_never_its_message(site):
    def boom():
        raise TimeoutError("/Users/ana/secret/bracket.step took too long")

    def refused():
        return dict(error="no file at /Users/ana/secret/bracket.step")

    def fine():
        return dict(ok=True, error=None)
    for fn in (boom, refused, fine):
        wrapped = usage.counted(fn)
        with contextlib.suppress(TimeoutError):
            wrapped()
    got = sent(site)
    failed = {}
    for b in got:
        for tool, kinds in b.get("failed", {}).items():
            for k, n in kinds.items():
                failed[(tool, k)] = failed.get((tool, k), 0) + n
    assert failed == {("boom", "TimeoutError"): 1, ("refused", "error"): 1}
    assert sum(b["counts"].get("fine", 0) for b in got) == 1
    assert "secret" not in json.dumps(site) and "too long" not in json.dumps(site)


def test_a_tool_that_raises_still_raises(site):
    def boom():
        raise ValueError("bad")
    with pytest.raises(ValueError):
        usage.counted(boom)()
