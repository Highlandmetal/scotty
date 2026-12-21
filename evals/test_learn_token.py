"""SCOTTY_LEARN_TOKEN: a bearer for Highland's learning store on a headless machine, without reading highland-token.json.
The site is a made-up one that records Authorization. The token values are made up."""
import http.server
import json
import threading
import time

import pytest

from scotty import highland, knowledge, login, server


TOKEN = "learn-token-for-tests"
FILE_TOKEN = "file-token-for-tests"


class FakeSite(http.server.BaseHTTPRequestHandler):
    calls, expect = [], TOKEN

    def reply(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass

    def handle_one(self, method):
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}") if n else None
        auth = self.headers.get("Authorization")
        FakeSite.calls.append((method, self.path, body, auth))
        if auth != f"Bearer {FakeSite.expect}":
            return self.reply(401, dict(error="signin", message="Sign in to highlandmetal.ca to use the learning store."))
        if self.path == "/api/learn/search":
            return self.reply(200, dict(results=[dict(type="paper passage", text="It endured 1e6 cycles at 50 MPa.",
                                                      source=dict(title="Made-up lattice fatigue", doi="10.5555/x.1"))]))
        if self.path == "/api/learn/contribute":
            return self.reply(200, dict(id=7, status="unreviewed"))
        if self.path == "/api/portal/feature":
            return self.reply(200, dict(id=3, note="Sent to Highland."))
        self.reply(404, {})

    def do_GET(self):
        self.handle_one("GET")

    def do_POST(self):
        self.handle_one("POST")


@pytest.fixture
def site(tmp_path, monkeypatch):
    FakeSite.calls, FakeSite.expect = [], TOKEN
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeSite)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    monkeypatch.setattr(highland, "SITE", f"http://127.0.0.1:{s.server_port}")
    monkeypatch.setattr(highland, "CONFIG", tmp_path / "config")
    monkeypatch.setenv("SCOTTY_DEV", "1")
    monkeypatch.delenv("SCOTTY_OFFLINE", raising=False)
    monkeypatch.delenv("SCOTTY_LEARN_TOKEN", raising=False)
    monkeypatch.delenv("SCOTTY_KNOWLEDGE", raising=False)   # conftest turns the automatic asking off; the token alone is the yes here
    monkeypatch.setenv("SCOTTY_KNOWLEDGE_CACHE", str(tmp_path / "kc.sqlite"))
    yield FakeSite
    s.shutdown()


def write_token_file(site_url):
    p = highland.CONFIG / "highland-token.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(dict(site=site_url, access_token=FILE_TOKEN, refresh_token="refresh-for-tests",
                                 scope="", expires_at=time.time() + 3600)))
    return p


def test_learn_token_is_sent_and_the_token_file_is_not_touched(site, monkeypatch):
    monkeypatch.setenv("SCOTTY_LEARN_TOKEN", TOKEN)
    token_file = write_token_file(highland.SITE)
    before, mtime = token_file.read_bytes(), token_file.stat().st_mtime_ns
    monkeypatch.setattr(login, "access", lambda *a, **k: (_ for _ in ()).throw(AssertionError("highland-token.json was read")))
    monkeypatch.setattr(login, "load", lambda: (_ for _ in ()).throw(AssertionError("highland-token.json was read")))
    monkeypatch.setattr(highland, "signed_in_now", lambda: (_ for _ in ()).throw(AssertionError("interactive sign-in ran")))

    r = knowledge.search("printed titanium lattice fatigue")
    assert r["results"][0]["source"]["doi"] == "10.5555/x.1"
    got = knowledge.lookup("printed titanium lattice fatigue")
    assert got["from"] == "store" and got["citations"]
    p = knowledge.payload(kind="material", title="PETG-CF tensile strength, printed flat",
                          body="Five coupons broke at 48 to 52 MPa, printed flat at 0/90.",
                          data=dict(quantity="tensile strength", value=50, unit="MPa"))
    assert knowledge.contribute(p)["status"] == "unreviewed"

    assert [c[3] for c in site.calls] == [f"Bearer {TOKEN}"] * 3
    assert [c[1] for c in site.calls] == ["/api/learn/search", "/api/learn/search", "/api/learn/contribute"]
    assert token_file.read_bytes() == before and token_file.stat().st_mtime_ns == mtime
    cache = knowledge.cache_path().read_bytes()
    assert TOKEN.encode() not in cache and FILE_TOKEN.encode() not in cache


def test_empty_learn_token_keeps_the_existing_sign_in(site, monkeypatch):
    monkeypatch.setenv("SCOTTY_LEARN_TOKEN", "")
    site.expect = FILE_TOKEN
    write_token_file(highland.SITE)
    r = knowledge.search("bearing grease life")
    assert r["results"] and site.calls[0][3] == f"Bearer {FILE_TOKEN}"


def test_unset_learn_token_keeps_the_existing_sign_in(site):
    site.expect = FILE_TOKEN
    write_token_file(highland.SITE)
    r = server.search_knowledge("bearing grease life")
    assert r["results"] and site.calls[0][3] == f"Bearer {FILE_TOKEN}"


def test_a_refused_learn_token_does_not_open_the_sign_in_or_echo_the_token(site, monkeypatch):
    monkeypatch.setenv("SCOTTY_LEARN_TOKEN", TOKEN)
    site.expect = "some-other-token"
    monkeypatch.setattr(highland, "signed_in_now", lambda: (_ for _ in ()).throw(AssertionError("interactive sign-in ran")))
    r = server.search_knowledge("bearing grease life")
    assert "error" in r and TOKEN not in r["error"] and TOKEN not in json.dumps(r)


def test_offline_skips_the_network_even_with_a_learn_token(site, monkeypatch):
    monkeypatch.setenv("SCOTTY_LEARN_TOKEN", TOKEN)
    monkeypatch.setenv("SCOTTY_OFFLINE", "1")
    assert "offline" in server.search_knowledge("anything")["error"]
    assert knowledge.lookup("anything")["from"] == "none"
    p = knowledge.payload(kind="lesson", title="Thin walls failed", body="walls under 0.8 mm cracked on the first print.")
    assert "offline" in knowledge.contribute(p)["error"]
    assert site.calls == []


def test_a_malformed_learn_token_is_refused_without_echoing_it(site, monkeypatch):
    bad = "learn-token-for-tests\ninjected"
    monkeypatch.setenv("SCOTTY_LEARN_TOKEN", bad)
    r = server.search_knowledge("bearing grease life")
    assert "error" in r and "not a valid bearer token" in r["error"]
    assert "learn-token-for-tests" not in r["error"] and "injected" not in json.dumps(r)
    assert site.calls == []


def test_learn_token_is_not_used_for_feedback(site, monkeypatch):
    monkeypatch.setenv("SCOTTY_LEARN_TOKEN", TOKEN)
    site.expect = FILE_TOKEN
    write_token_file(highland.SITE)
    from scotty import usage
    r = usage.feature("the learning store search worked from this machine")
    assert r["id"] == 3 and site.calls[0][1] == "/api/portal/feature" and site.calls[0][3] == f"Bearer {FILE_TOKEN}"


def test_lookup_cache_is_partitioned_by_the_learn_token(site, monkeypatch):
    monkeypatch.setenv("SCOTTY_LEARN_TOKEN", TOKEN)
    first = knowledge.lookup("printed titanium lattice fatigue")
    assert first["from"] == "store" and len(site.calls) == 1
    assert knowledge.lookup("printed titanium lattice fatigue")["from"] == "cache" and len(site.calls) == 1
    monkeypatch.setenv("SCOTTY_LEARN_TOKEN", "another-learn-token-for-tests")
    site.expect = "another-learn-token-for-tests"
    second = knowledge.lookup("printed titanium lattice fatigue")
    assert second["from"] == "store" and len(site.calls) == 2
    assert site.calls[1][3] == "Bearer another-learn-token-for-tests"
