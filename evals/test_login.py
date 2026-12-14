"""`scotty login` in the browser (scotty/login.py) against a made-up Highland on this computer: PKCE, the state, the
callback's pages, the token file kept private, refresh and its rotation, a revoked connection, logout, and a tool that
needs the account opening the sign-in itself. The browser is played by a thread that opens the callback."""
import base64
import hashlib
import http.server
import json
import os
import stat
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import pytest

from scotty import highland, login, server


class Highland(http.server.BaseHTTPRequestHandler):
    codes, access, refresh, used, calls = {}, set(), set(), set(), []

    def reply(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass

    def do_GET(self):
        Highland.calls.append(("GET", self.path, self.headers.get("Authorization")))
        if self.headers.get("Authorization", "")[7:] not in Highland.access:
            return self.reply(401, dict(error="signin"))
        if self.path == "/api/auth/me":
            return self.reply(200, dict(email="maker@x.com", admin=False, verified=True))
        if self.path == "/api/portal/sims":
            return self.reply(200, dict(credit_cents=1200, settings=dict(job_cap_cents=500, place={}), kinds=[], rented=[]))
        self.reply(404, {})

    def do_POST(self):
        f = dict(urllib.parse.parse_qsl(self.rfile.read(int(self.headers["Content-Length"])).decode()))
        Highland.calls.append(("POST", self.path, f))
        if self.path == "/api/oauth/revoke":
            Highland.access.clear()
            return self.reply(200, {})
        if f.get("client_id") != "scotty-cli":
            return self.reply(401, dict(error="invalid_client"))
        if f.get("grant_type") == "authorization_code":
            c = Highland.codes.pop(f.get("code"), None)
            v = base64.urlsafe_b64encode(hashlib.sha256(f.get("code_verifier", "").encode()).digest()).rstrip(b"=").decode()
            if not c or c["redirect_uri"] != f.get("redirect_uri") or c["challenge"] != v:
                return self.reply(400, dict(error="invalid_grant"))
        elif f.get("grant_type") == "refresh_token":
            rt = f.get("refresh_token")
            if rt not in Highland.refresh or rt in Highland.used:
                return self.reply(400, dict(error="invalid_grant", error_description="That refresh token was already used"))
            Highland.used.add(rt)
        else:
            return self.reply(400, dict(error="unsupported_grant_type"))
        n = len(Highland.calls)
        Highland.access.add(f"hlat_{n}")
        Highland.refresh.add(f"hlrt_{n}")
        self.reply(200, dict(access_token=f"hlat_{n}", refresh_token=f"hlrt_{n}", token_type="Bearer", expires_in=3600, scope=login.SCOPE))


@pytest.fixture
def site(tmp_path, monkeypatch):
    for k in ("codes", "access", "refresh", "used", "calls"):
        getattr(Highland, k).clear()
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Highland)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{s.server_port}"
    monkeypatch.setattr(highland, "SITE", base)
    monkeypatch.setattr(highland, "CONFIG", tmp_path / "config")
    monkeypatch.setenv("SCOTTY_DEV", "1")
    yield base
    s.shutdown()


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a):
        return None


def get(url):
    """(status, body), or (status, Location) for a redirect, which is not followed."""
    try:
        with urllib.request.build_opener(NoRedirect).open(url, timeout=10) as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Location") or e.read().decode()


THREADS = []


def browser(monkeypatch, approve=True, seen=None):
    """The user's browser: checks the sign-in link, then answers on its callback (a stray request with another state
    first, which must not end the sign-in)."""
    def open_(url):
        u = urllib.parse.urlsplit(url)
        q = dict(urllib.parse.parse_qsl(u.query))
        assert u.path == "/api/oauth/authorize" and q["client_id"] == "scotty-cli" and q["response_type"] == "code"
        assert q["code_challenge_method"] == "S256" and len(q["code_challenge"]) == 43 and len(q["state"]) >= 32
        assert q["redirect_uri"].startswith("http://127.0.0.1:") and q["redirect_uri"].endswith("/callback")

        def answer():
            pages = seen if seen is not None else []
            pages.append(get(q["redirect_uri"].replace("/callback", "/favicon.ico")))
            pages.append(get(q["redirect_uri"] + "?code=stolen&state=" + "x" * 43))
            if approve:
                Highland.codes["c1"] = dict(redirect_uri=q["redirect_uri"], challenge=q["code_challenge"])
                back = dict(code="c1", state=q["state"], iss=highland.SITE)
            else:
                back = dict(error="access_denied", state=q["state"])
            pages.append(get(q["redirect_uri"] + "?" + urllib.parse.urlencode(back)))
        t = threading.Thread(target=answer, daemon=True)
        t.start()
        THREADS.append(t)
        return True
    monkeypatch.setattr(login, "open_browser", open_)


def test_approve_in_the_browser_and_scotty_finishes(site, monkeypatch):
    pages, said = [], []
    browser(monkeypatch, seen=pages)
    r = login.login(say=said.append)
    THREADS.pop().join(10)
    assert r == dict(signed_in="maker@x.com")
    assert any("If your browser didn't open, go to: " + site + "/api/oauth/authorize?" in s for s in said)
    other, stray, done = pages
    assert stray[0] == 400 and "isn't Scotty's sign-in" in stray[1]
    assert done == (303, site + "/dashboard?connected=1")                      # on to the dashboard, which says it's connected
    assert other[0] == 404 and "only finishes Scotty's sign-in" in other[1]
    f = login.path()
    assert stat.S_IMODE(os.stat(f).st_mode) == 0o600 and json.loads(f.read_text())["site"] == site
    tok = [p for p in Highland.calls if p[1] == "/api/oauth/token"][0][2]
    assert tok["grant_type"] == "authorization_code" and tok["code"] == "c1" and len(tok["code_verifier"]) >= 43
    assert highland.account(ask=False)["email"] == "maker@x.com"
    assert Highland.calls[-1][2].startswith("Bearer hlat_")                     # the site's API, with the token


def test_cancel_says_so_plainly(site, monkeypatch):
    pages = []
    browser(monkeypatch, approve=False, seen=pages)
    r = login.login(say=lambda s: None)
    THREADS.pop().join(10)
    assert r["signed_in"] is False and "cancelled" in r["error"]
    assert pages[2][0] == 400 and "You cancelled, so Scotty isn't connected" in pages[2][1] and "<script" not in pages[2][1]
    assert not login.path().exists() and not [c for c in Highland.calls if c[1] == "/api/oauth/token"]


def stored(base, access="hlat_old", refresh="hlrt_old", expires_in=-5):
    Highland.access.add(access)
    Highland.refresh.add(refresh)
    login.save(dict(site=base, access_token=access, refresh_token=refresh, scope=login.SCOPE, expires_at=time.time() + expires_in))


def test_refreshed_when_it_runs_out_and_rotated(site):
    stored(site)
    assert highland.Site().call("GET", "/api/auth/me")["email"] == "maker@x.com"
    t = login.load()
    assert t["access_token"] != "hlat_old" and t["refresh_token"] != "hlrt_old" and t["expires_at"] > time.time() + 3000
    assert [c[2]["grant_type"] for c in Highland.calls if c[1] == "/api/oauth/token"] == ["refresh_token"]
    assert login.access() == t["access_token"]                                  # live: no second refresh
    assert len([c for c in Highland.calls if c[1] == "/api/oauth/token"]) == 1


def test_another_scotty_already_refreshed(site, monkeypatch):
    stored(site)
    old = login.load()                                                            # what this one read: run out
    stored(site, "hlat_new", "hlrt_new", 3600)                                    # meanwhile another Scotty rotated it
    real, first = login.load, [old]
    monkeypatch.setattr(login, "load", lambda: first.pop() if first else real())
    assert login.access() == "hlat_new" and not Highland.used                    # read again under the lock: nothing reused


def test_a_revoked_connection_signs_out(site):
    stored(site)
    Highland.used.add("hlrt_old")                                                 # revoked, or reused elsewhere
    assert login.access() is None and not login.path().exists()
    with pytest.raises(highland.SiteError) as e:
        highland.Site().call("GET", "/api/auth/me")
    assert e.value.status == 401


def test_the_token_goes_only_to_its_own_site(site, tmp_path):
    stored(site, expires_in=3600)
    assert login.access("https://highlandmetal.ca") is None


def test_logout_revokes_and_forgets(site):
    stored(site, expires_in=3600)
    assert "note" not in highland.sign_out()
    assert not login.path().exists()
    assert ("POST", "/api/oauth/revoke") == Highland.calls[0][:2] and Highland.calls[0][2]["token"] == "hlrt_old"


def test_logout_offline_says_the_site_still_has_it(site, monkeypatch):
    stored(site, expires_in=3600)
    monkeypatch.setattr(highland, "SITE", "http://127.0.0.1:9")                  # nothing listens there
    login.save({**login.load(), "site": highland.SITE})
    r = highland.sign_out()
    assert not login.path().exists() and "Couldn't reach Highland" in r["note"] and "Settings" in r["note"]


def test_a_slow_refresh_keeps_its_lock(site):
    f = login.path().with_suffix(".lock")
    f.parent.mkdir(parents=True, exist_ok=True)
    f.touch()
    os.utime(f, (time.time() - 45, time.time() - 45))                           # past the refresh's 30 s timeout, still held
    t = threading.Thread(target=lambda: login.locked().__enter__())
    t.start()
    t.join(0.5)
    assert t.is_alive() and f.exists()                                           # waits, rather than taking the lock away
    f.unlink()
    t.join(5)


def test_a_tool_that_needs_the_account_opens_the_sign_in(site, monkeypatch):
    monkeypatch.setattr(login, "has_browser", lambda: True)
    monkeypatch.setattr(login, "PENDING", None)
    browser(monkeypatch)
    a = server.highland_account()
    assert a["signed_in"] is True and a["email"] == "maker@x.com" and a["signed_in_with"] == "browser"


def test_no_browser_falls_back_to_the_emailed_code(site):
    a = server.highland_account()
    assert a["signed_in"] is False and "highland_sign_in" in a["note"]


def test_not_approved_yet_says_where(site, monkeypatch):
    monkeypatch.setattr(login, "has_browser", lambda: True)
    monkeypatch.setattr(login, "PENDING", None)
    monkeypatch.setattr(login, "open_browser", lambda url: True)                # the user hasn't clicked yet
    ok, note = login.from_tool(wait=0.2)
    assert not ok and "Approve Scotty in your browser" in note and site + "/api/oauth/authorize?" in note
    first = login.PENDING
    ok, again = login.from_tool(wait=0.1)
    assert not ok and login.PENDING is first                                      # one sign-in at a time
    assert "tab Highland opened earlier" in again and "a tab opened" not in again and first.url in again
    first.finish(dict(signed_in=False, error="x"))
    first.wait(0)
