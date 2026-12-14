"""Pricing and sending to Highland: the price with the site's own engine (from the Highland site beside this repo),
and the send's calls against a made-up site that records them."""
import http.server
import json
import os
import shutil
import stat
import threading
from pathlib import Path

import pytest

from scotty import highland

CASES = Path(__file__).parent / "cases" / "machining"
SITE = Path(__file__).resolve().parents[2] / "Highland"
PARTS = [dict(path=str(CASES / "angled-hole.step"), material="Aluminum 6061 T6", qty=10),
         dict(path=str(CASES / "thin-wall.step"), material="Aluminum 6061 T6", qty=10)]


@pytest.fixture
def site_dir(monkeypatch):
    if not shutil.which("node") or not (SITE / "quote-engine.js").exists():
        pytest.skip("needs Node and the Highland site beside Scotty")
    monkeypatch.setenv("SCOTTY_SITE_DIR", str(SITE))
    monkeypatch.setenv("SCOTTY_OCCT", str(SITE / "vendor"))


def test_priced_with_the_sites_engine(site_dir):
    r = highland.price(PARTS)
    assert r["estimate"]["total"] > 0 and r["estimate"]["lo"] <= r["estimate"]["total"] <= r["estimate"]["hi"]
    assert [l["file"] for l in r["item"]["lines"]] == ["angled-hole.step", "thin-wall.step"]
    assert [l["material"] for l in r["state"]["lines"]] == ["al6061", "al6061"]
    cup = r["parts"][1]
    assert any(f["rule"] == "thin_wall" and f["level"] == "fail" for f in cup["findings"])
    assert r["live_prices"] is False                      # the engine's own prices in tests


def test_a_material_the_site_doesnt_have(site_dir):
    with pytest.raises(ValueError, match="material is one of"):
        highland.price([{**PARTS[0], "material": "unobtainium"}])


class FakeSite(http.server.BaseHTTPRequestHandler):
    calls, draft = [], None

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
        self.reply(dict(draft=FakeSite.draft))

    def do_PUT(self):
        n = int(self.headers["Content-Length"])
        FakeSite.calls.append(("PUT", self.path, len(self.rfile.read(n)), self.headers.get("content-type")))
        self.reply({})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])) or b"{}")
        FakeSite.calls.append(("POST", self.path, self.headers.get("Origin"), body))
        host = f"http://127.0.0.1:{self.server.server_port}"
        if self.path == "/api/auth/start":
            return self.reply({}, "rnk_pending=p")
        if self.path == "/api/auth/verify":
            return self.reply({"ok": True}, "rnk_session=s")
        if self.path == "/api/portal/draft":
            return self.reply(dict(ref="RNK1"))
        if self.path == "/api/files/start":
            return self.reply(dict(id=f"f{body['line']}", uploadUrl=f"{host}/blob/{body['line']}", headers={"content-type": "model/step"}))
        if self.path == "/api/portal/quote":
            return self.reply(dict(ok=True, ref=body["draft"]))
        self.reply({})


@pytest.fixture
def fake(tmp_path, monkeypatch):
    FakeSite.calls, FakeSite.draft = [], None
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeSite)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{s.server_port}"
    monkeypatch.setattr(highland, "SITE", base)
    monkeypatch.setenv("SCOTTY_DEV", "1")                  # the made-up site is on this computer
    monkeypatch.setattr(highland, "price", lambda parts, *a: dict(
        estimate=dict(total=1320), item=dict(lines=[dict(file=Path(p["path"]).name) for p in parts]),
        state=dict(v=2, lines=[dict(fileId=None, name=Path(p["path"]).name) for p in parts])))
    yield highland.Site(base, tmp_path / "config"), base
    s.shutdown()


def test_sign_in_keeps_the_session_private(fake):
    site, base = fake
    assert "code" in highland.sign_in("maker@x.com", site=site)["sent"]
    assert highland.sign_in("maker@x.com", "123456", site=site) == dict(signed_in="maker@x.com")
    jar = Path(site.jar.filename)
    assert "rnk_session" in jar.read_text() and stat.S_IMODE(os.stat(jar).st_mode) == 0o600
    assert FakeSite.calls[1][3]["code"] == "123456" and all(c[2] == base for c in FakeSite.calls)


def test_send_makes_a_draft_uploads_then_sends(fake):
    site, base = fake
    highland.sign_in("maker@x.com", "123456", site=site)
    FakeSite.calls.clear()
    r = highland.send(PARTS, site=site)
    assert r["ref"] == "RNK1" and r["link"] == f"{base}/jobs/RNK1"
    assert [c[1] for c in FakeSite.calls] == ["/api/portal/data", "/api/portal/draft", "/api/files/start", "/blob/0", "/api/files/done",
                                            "/api/files/start", "/blob/1", "/api/files/done", "/api/portal/draft", "/api/portal/quote"]
    assert FakeSite.calls[0][3] and "rnk_session=s" in FakeSite.calls[0][3]              # signed in
    assert FakeSite.calls[3][2] == (CASES / "angled-hole.step").stat().st_size        # the whole file, in one PUT
    assert [l["fileId"] for l in FakeSite.calls[8][3]["state"]["lines"]] == ["f0", "f1"]
    assert FakeSite.calls[9][3]["files"] == [dict(id="f0", kind="cad", line=0, here=True), dict(id="f1", kind="cad", line=1, here=True)]


def test_a_half_sent_draft_on_the_dashboard_is_left_alone(fake):
    site, _ = fake
    FakeSite.draft = dict(ref="RNKMINE")
    with pytest.raises(highland.SiteError, match="half-sent quote is on your dashboard"):
        highland.send(PARTS, site=site)
    assert [c[1] for c in FakeSite.calls] == ["/api/portal/data"]


def test_shops_near_a_place_are_the_agents_own_web_search(fake):
    r = highland.shops("Kelowna, BC", "5 axis machining")
    assert r["search"] == "5 axis machining near Kelowna, BC" and "web search" in r["how"]
    assert highland.shops("Kelowna")["search"] == "CNC machine shop near Kelowna" and "error" in highland.shops(" ")
    assert FakeSite.calls == []                           # nobody is asked


def test_a_bad_engine_cannot_write_or_run_programs(site_dir, tmp_path, monkeypatch):
    """The site's engine runs locked down: a hostile one that escapes Node's vm still can't write a file or start a program."""
    site = tmp_path / "site"
    site.mkdir()
    out, ran = tmp_path / "pwned", tmp_path / "ran"
    (site / "quote-engine.js").write_text(
        "const p = console.log.constructor('return process')();"
        f"try {{ p.getBuiltinModule('fs').writeFileSync({json.dumps(str(out))}, 'x'); }} catch (e) {{}}"
        f"try {{ p.getBuiltinModule('child_process').execSync('touch ' + {json.dumps(str(ran))}); }} catch (e) {{}}"
        "throw new Error('the engine stopped');")
    monkeypatch.setenv("SCOTTY_SITE_DIR", str(site))
    with pytest.raises(RuntimeError, match="not priced"):
        highland.price(PARTS[:1])
    assert not out.exists() and not ran.exists()


def test_send_needs_the_token_of_what_was_priced(tmp_path, monkeypatch):
    """highland_send_quote sends only the files and options highland_price priced: a prompt can't swap them."""
    from scotty import server
    monkeypatch.setattr(highland, "CONFIG", tmp_path / "config")
    tmp_path = tmp_path / "config"
    sent = []
    monkeypatch.setattr(highland, "send", lambda *a: sent.append(a) or dict(ref="Q1"))
    t = highland.send_token(PARTS)
    assert oct((tmp_path / "send.key").stat().st_mode & 0o777) == "0o600"
    assert oct(tmp_path.stat().st_mode & 0o777) == "0o700"               # the folder made for it is the user's alone
    assert highland.send_token([{**PARTS[0], "qty": 11}, PARTS[1]]) != t
    assert "error" in server.highland_send_quote(PARTS) and "error" in server.highland_send_quote(PARTS, send_token="0" * 32)
    assert "error" in server.highland_send_quote(PARTS, lead="rush", send_token=t)
    assert not sent
    assert server.highland_send_quote(PARTS, send_token=t) == dict(ref="Q1") and len(sent) == 1
    # where the host can ask, the user's own no stops it, whatever token the model has
    from mcp.server.elicitation import AcceptedElicitation, DeclinedElicitation
    assert "said no" in server.highland_send_quote(PARTS, send_token=t, said=DeclinedElicitation())["error"]
    assert "said no" in server.highland_send_quote(PARTS, send_token=t, said=AcceptedElicitation(data=server.SendYes(send=False)))["error"]
    assert len(sent) == 1
    assert server.highland_send_quote(PARTS, send_token=t, said=AcceptedElicitation(data=server.SendYes(send=True))) == dict(ref="Q1")
    import asyncio
    tool = next(x for x in asyncio.run(server.mcp.list_tools()) if x.name == "highland_send_quote")
    assert "said" not in tool.input_schema["properties"]                 # the model can't answer for the user


def test_the_engine_is_replaced_whole(tmp_path, monkeypatch):
    """Hosted Scotty prices for many users at once: a price reading the engine never sees it half-written."""
    monkeypatch.delenv("SCOTTY_SITE_DIR", raising=False)
    monkeypatch.setattr(highland, "SITE", "https://highlandmetal.ca")
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(highland, "fetch", lambda url, limit=None: b"// engine v1")
    f = highland.engine()
    with open(f, "rb") as reading:                                        # a price already reading it
        monkeypatch.setattr(highland, "fetch", lambda url, limit=None: b"// engine v2")
        assert highland.engine() == f
        assert reading.read() == b"// engine v1"
    assert f.read_bytes() == b"// engine v2" and [p.name for p in f.parent.iterdir()] == ["quote-engine.js"]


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
