"""Signing in to Highland and the account's calls, against a made-up site that records them."""
import http.server
import json
import os
import stat
import threading
from pathlib import Path

import pytest

from scotty import highland


class FakeSite(http.server.BaseHTTPRequestHandler):
    calls = []

    def reply(self, body, cookie=None):
        data = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        if cookie:
            self.send_header("Set-Cookie", cookie + "; Path=/; HttpOnly; Max-Age=3600")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass

    def do_GET(self):
        FakeSite.calls.append(("GET", self.path, self.headers.get("Origin"), self.headers.get("Cookie")))
        self.reply({})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])) or b"{}")
        FakeSite.calls.append(("POST", self.path, self.headers.get("Origin"), body))
        if self.path == "/api/auth/start":
            return self.reply({}, "rnk_pending=p")
        if self.path == "/api/auth/verify":
            return self.reply({"ok": True}, "rnk_session=s")
        self.reply({})


@pytest.fixture
def fake(tmp_path, monkeypatch):
    FakeSite.calls = []
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeSite)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{s.server_port}"
    monkeypatch.setattr(highland, "SITE", base)
    monkeypatch.setenv("SCOTTY_DEV", "1")                  # the made-up site is on this computer
    yield highland.Site(base, tmp_path / "config"), base
    s.shutdown()


def test_sign_in_keeps_the_session_private(fake):
    site, base = fake
    assert "code" in highland.sign_in("maker@x.com", site=site)["sent"]
    assert highland.sign_in("maker@x.com", "123456", site=site) == dict(signed_in="maker@x.com")
    jar = Path(site.jar.filename)
    assert "rnk_session" in jar.read_text() and stat.S_IMODE(os.stat(jar).st_mode) == 0o600
    assert FakeSite.calls[1][3]["code"] == "123456" and all(c[2] == base for c in FakeSite.calls)


def test_shops_near_a_place_are_the_agents_own_web_search(fake):
    r = highland.shops("Kelowna, BC", "5 axis machining")
    assert r["search"] == "5 axis machining near Kelowna, BC" and "web search" in r["how"]
    assert highland.shops("Kelowna")["search"] == "CNC machine shop near Kelowna" and "error" in highland.shops(" ")
    assert FakeSite.calls == []                           # nobody is asked


def test_a_missing_permission_is_not_signed_out(tmp_path, monkeypatch):
    """A 403 means signed in without the permission: say so, rather than open the Approve tab for a signed-in user."""
    monkeypatch.setattr(highland, "CONFIG", tmp_path)
    monkeypatch.setattr(highland, "saved_sign_in", lambda: True)

    def refuse(self, *a):
        raise highland.SiteError("insufficient_scope", 403)
    monkeypatch.setattr(highland.Site, "call", refuse)
    monkeypatch.setattr(highland, "signed_in_now", lambda: pytest.fail("the Approve tab opened for a signed-in user"))
    with highland.tool_call() as c:
        why, cap = highland.may_rent("airflow")
    assert cap is None and "missing a permission" in why and "scotty login" in why and c["signed_in"] is None


def test_windows_keeps_the_config_in_appdata_and_moves_the_old_one(tmp_path, monkeypatch):
    import sys
    monkeypatch.delenv("SCOTTY_CONFIG", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))                     # Path.home() on Windows
    monkeypatch.setenv("APPDATA", str(tmp_path / "AppData" / "Roaming"))
    old = tmp_path / "home" / ".config" / "scotty"
    old.mkdir(parents=True)
    (old / "highland-token.json").write_text("{}")
    monkeypatch.setattr(sys, "platform", "linux")
    assert highland.config_folder() == old                                         # other systems: as before
    monkeypatch.setattr(sys, "platform", "win32")
    new = highland.config_folder()
    assert new == tmp_path / "AppData" / "Roaming" / "scotty" and (new / "highland-token.json").exists() and not old.exists()
    old.mkdir()                                                                    # both there: the new one is kept
    assert highland.config_folder() == new and old.exists()
