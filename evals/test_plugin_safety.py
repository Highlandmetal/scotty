"""Plug-in safety: a run on Highland's computers only with the user's setting or their own yes (never the model's where alone), a
missing sign-in said out loud, the session file private, admin sign-in refused cleanly, and Highland's address fixed.
The site is faked at the HTTP layer: no network."""
import io
import json
import os
import stat
import urllib.error

import anyio
import pytest
from mcp import Client, types

from scotty import assemble, cfd, highland, server

VERSION_UA = highland.AGENT


@pytest.fixture
def site(tmp_path, monkeypatch):
    """A made-up highlandmetal.ca: the account's settings, and every call it was sent."""
    monkeypatch.setattr(highland, "CONFIG", tmp_path / "config")
    st = dict(signed_in=True, place={}, calls=[], puts=[])
    monkeypatch.setattr(highland, "saved_sign_in", lambda: True)    # a sign-in on file; the site decides if it's live

    def call(self, method, path, body=None):
        st["calls"].append(path)
        if not st["signed_in"] and path not in ("/api/auth/start", "/api/auth/verify"):
            raise highland.SiteError("signin", 401)
        if path in ("/api/auth/start", "/api/auth/verify"):
            st.setdefault("auth", []).append(body)
            return {}
        if path == "/api/auth/me":
            return dict(email="maker@x.com", admin=False, verified=True)
        if path == "/api/portal/sims":
            return dict(credit_cents=2340, currency="CAD", settings=dict(max_local_cpu_pct=70, place=st["place"], job_cap_cents=500),
                        kinds=[dict(kind="airflow"), dict(kind="assemble")], rented=["airflow", "assemble"])
        if path == "/api/portal/sim-start":
            st["start"] = body
            return dict(id="j1", cap_cents=body["cap_cents"], upload=dict(url="https://blob.example/case", headers={}), token="t")
        if path == "/api/portal/sim-go":
            return dict(job=dict(machine="64 cores"))
        raise AssertionError(path)
    monkeypatch.setattr(highland.Site, "call", call)
    monkeypatch.setattr(highland.Site, "put", lambda self, url, headers, data: st["puts"].append(url) or 200)
    return st


@pytest.fixture
def design(tmp_path):
    d = tmp_path / "box" / "design.json"
    d.parent.mkdir()
    d.write_text(json.dumps(dict(name="box", parts=[dict(id="a", box=[10, 10, 10])])))
    return str(d)


def rented(st):
    return "/api/portal/sim-start" in st["calls"]


# ------------------------------------------------------------------------------------------- 1. the spending gate
def test_the_models_where_alone_never_rents(site, design):
    r = server.assemble_in_blender(design, where="rented")            # Ask me, and no host to ask the user
    assert "set assemble to Highland's computers on highlandmetal.ca/dashboard#sims, or use a host that can ask you" in r["error"]
    assert not rented(site)


def test_this_computer_never_rents(site, design):
    site["place"] = {"assemble": "local"}
    r = server.assemble_in_blender(design, where="rented")
    assert "This computer" in r["error"] and not rented(site)


def test_rented_setting_rents_at_the_users_cap(site, design):
    site["place"] = {"assemble": "rented"}
    r = server.assemble_in_blender(design)
    assert r["where"] == "rented" and r["job_id"] == "j1" and site["start"]["cap_cents"] == 500


def test_not_signed_in_never_rents(site, design):
    site["signed_in"] = False
    r = server.assemble_in_blender(design, where="rented")
    assert "Not signed in" in r["error"] and not rented(site)


def call_tool(name, args, answer=None, mode="auto"):
    """The tool through a real MCP client in this process; answer(message, schema) plays the user, None: a host that
    can't ask."""
    asked = []

    async def elicit(context, params):
        asked.append(params.message)
        return answer(params.message)

    async def run():
        async with Client(server.mcp, mode=mode, elicitation_callback=elicit if answer else None) as c:
            r = await c.call_tool(name, args)
            return r.structured_content or json.loads(r.content[0].text)
    return anyio.run(run), asked


@pytest.mark.parametrize("mode", ["auto", "legacy"])                 # input_required rounds (2026-07-28), and mid-call
def test_ask_me_rents_only_on_the_users_yes(site, design, mode):
    yes = lambda m: types.ElicitResult(action="accept", content={"rent": True})
    r, asked = call_tool("assemble_in_blender", dict(design_path=design, where="rented"), yes, mode)
    assert r["job_id"] == "j1" and rented(site), r
    assert len(asked) == 1 and "assemble" in asked[0] and "$5.00" in asked[0]
    site["calls"].clear()
    no = lambda m: types.ElicitResult(action="decline")
    r, asked = call_tool("assemble_in_blender", dict(design_path=design, where="rented"), no, mode)
    assert "said no" in r["error"] and not rented(site) and asked


def test_a_host_that_cant_ask_is_refused(site, design):
    r, asked = call_tool("assemble_in_blender", dict(design_path=design, where="rented"))
    assert "use a host that can ask you" in r["error"] and not rented(site) and not asked


def test_nothing_is_asked_when_nothing_would_be_rented(site, design, monkeypatch):
    monkeypatch.setattr(assemble, "find", lambda: None)               # no Blender here: a local error, no question
    r, asked = call_tool("assemble_in_blender", dict(design_path=design),
                         lambda m: types.ElicitResult(action="accept", content={"rent": True}))
    assert "Blender was not found" in r["error"] and not asked and not rented(site)


@pytest.mark.parametrize("mode", ["auto", "legacy"])
def test_the_code_goes_to_the_host_not_the_model(site, mode):
    code = lambda m: types.ElicitResult(action="accept", content={"code": "123456"})
    r, asked = call_tool("highland_sign_in", dict(email="maker@x.com"), code, mode)
    assert r == dict(signed_in="maker@x.com") and "maker@x.com" in asked[0]
    assert site["auth"] == [dict(email="maker@x.com"), dict(code="123456")]      # one email, however many rounds
    site["auth"].clear()
    r, asked = call_tool("highland_sign_in", dict(email="maker@x.com"))            # a host that can't ask: two calls
    assert "sent" in r and not asked and site["auth"] == [dict(email="maker@x.com")]


# ---------------------------------------------------------------------------------------- 2. not signed in, said so
def test_not_signed_in_says_so_and_runs_here(site, design, monkeypatch):
    site["signed_in"] = False
    monkeypatch.setattr(assemble, "find", lambda: None)
    r = server.assemble_in_blender(design)
    assert r["signed_in"] is False and r["sign_in_note"] == "sign in to use your dashboard settings"
    with highland.tool_call() as c:
        assert cfd.place({"cores": 2})[0] == "local"
    assert c["signed_in"] is False
    site["signed_in"] = True
    with highland.tool_call() as c:
        cfd.place({"cores": 2})
    assert c["signed_in"] is True and "signed_in" not in highland.noted({}, c)


def test_the_account(site):
    a = server.highland_account()
    assert a["email"] == "maker@x.com" and a["credit_cad"] == 23.4 and a["job_cap_cad"] == 5.0
    assert a["place"] == dict(airflow="auto", assemble="auto")
    site["signed_in"] = False
    assert server.highland_account()["signed_in"] is False


# ------------------------------------------------------------------------- 5. the session file, admin sign-in, agent
class Opener:
    """urllib's opener, answering every request with one HTTP error, and keeping the request."""
    def __init__(self, code, body):
        self.code, self.body, self.req = code, body, None

    def open(self, req, timeout=None):
        self.req = req
        raise urllib.error.HTTPError(req.full_url, self.code, "", {}, io.BytesIO(json.dumps(self.body).encode()))


def test_session_file_private_even_when_it_was_not(tmp_path):
    cfg = tmp_path / "config"
    cfg.mkdir()
    jar = cfg / "highland-cookies.txt"
    jar.write_text("# Netscape HTTP Cookie File\n")
    os.chmod(jar, 0o644)
    highland.Site(config=cfg)
    assert stat.S_IMODE(os.stat(jar).st_mode) == 0o600


def test_admin_sign_in_refused_cleanly(tmp_path, monkeypatch):
    monkeypatch.setattr(highland, "CONFIG", tmp_path / "config")
    s = highland.Site()
    s.http = Opener(403, dict(error="admin", message="Admin accounts can't sign in from Scotty"))
    r = highland.sign_in("owner@highlandmetal.ca", site=s)
    assert r == dict(signed_in=False, error="Admin accounts can't sign in from Scotty")
    assert s.http.req.get_header("User-agent") == VERSION_UA
    assert stat.S_IMODE(os.stat(s.jar.filename).st_mode) == 0o600


def test_user_agent_is_scotty_and_its_version():
    from importlib import metadata
    assert VERSION_UA == f"scotty/{metadata.version('highland-scotty')}"


# ------------------------------------------------------------------------------------- 6. Highland's address only
@pytest.mark.parametrize("url,dev,ok", [
    ("https://highlandmetal.ca", None, True), ("https://www.highlandmetal.ca", None, True),
    ("http://highlandmetal.ca", None, False), ("https://highlandmetal.ca.evil.example", None, False),
    ("https://evil.example", "1", False), ("http://localhost:3000", None, False), ("http://localhost:3000", "1", True),
    ("http://127.0.0.1:8080", "1", True), ("http://localhost.evil.example", "1", False)])
def test_only_highland(url, dev, ok, monkeypatch):
    if dev:
        monkeypatch.setenv("SCOTTY_DEV", dev)
    else:
        monkeypatch.delenv("SCOTTY_DEV", raising=False)
    assert highland.allowed(url) is ok


def test_another_site_is_refused(tmp_path, monkeypatch):
    monkeypatch.delenv("SCOTTY_DEV", raising=False)
    monkeypatch.setattr(highland, "SITE", "https://evil.example")
    with pytest.raises(highland.SiteError, match="not Highland"):
        highland.Site(config=tmp_path)
    assert "not Highland" in server.highland_sign_in("maker@x.com")["error"]


def test_never_signed_in_makes_no_call(tmp_path, monkeypatch):
    """No token and no session saved: sims_settings answers at once, without the network."""
    monkeypatch.setattr(highland, "CONFIG", tmp_path / "config")
    monkeypatch.setattr(highland.Site, "call", lambda *a, **k: pytest.fail("called the site"))
    c = {}
    tok = highland.CALL.set(c)
    try:
        assert highland.sims_settings() is None and c["signed_in"] is False
    finally:
        highland.CALL.reset(tok)
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "highland-cookies.txt").write_text("# Netscape HTTP Cookie File\n")
    assert highland.saved_sign_in() is False                         # what a call before sign-in leaves behind
    (tmp_path / "config" / "highland-cookies.txt").write_text("# Netscape HTTP Cookie File\nhighlandmetal.ca\tFALSE\t/\tTRUE\t0\tsid\tx\n")
    assert highland.saved_sign_in() is True


# ---- the 14 Dec audit: what a tool's arguments could reach on this computer ----

def test_build_cad_takes_no_home_or_settings_folder_as_out_dir(tmp_path):
    """The fence lets a script write anywhere in out_dir: out_dir="~" was a script writing ~/.zshenv."""
    from pathlib import Path
    from scotty import cad
    script = tmp_path / "p.py"
    script.write_text("parts = {}\n")
    for out in ("~", str(Path.home().parent), "~/.ssh", "~/.config/x", "~/Library/LaunchAgents"):
        r = cad.build(str(script), out)
        assert "home folder or a settings folder" in r.get("error", ""), (out, r)
    assert not (Path.home() / ".config" / "x").exists()


def test_a_plot_never_overwrites_a_file_that_is_not_a_plot(tmp_path):
    """plot= on vibration_check and rotor_dynamics named any file and it was overwritten (authorized_keys)."""
    import numpy as np
    import pytest
    from scotty import fea
    keys = tmp_path / "authorized_keys"
    keys.write_text("ssh-ed25519 AAAA me\n")
    note = tmp_path / "notes.svg"
    note.write_text("not a drawing\n")
    for path in (keys, note):
        with pytest.raises(ValueError, match="svg"):
            fea.campbell_svg(path, np.array([0.0, 1000.0]), np.array([[50.0], [50.0]]), {1: "1x"}, {}, 500.0, [])
    assert keys.read_text().startswith("ssh-ed25519") and note.read_text() == "not a drawing\n"


def test_the_sign_in_is_never_sent_on_by_a_redirect():
    """urllib copies Authorization to wherever a redirect points: the opener for Highland's calls refuses one."""
    import threading
    import urllib.error
    import urllib.request
    from http.server import BaseHTTPRequestHandler, HTTPServer
    import pytest
    from scotty import highland
    got = []

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            got.append((self.path, self.headers.get("Authorization")))
            self.send_response(302 if self.path == "/a" else 200)
            self.send_header("Location", f"http://localhost:{self.server.server_port}/elsewhere")
            self.end_headers()

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{srv.server_port}/a", headers={"Authorization": "Bearer secret"})
        with pytest.raises(urllib.error.HTTPError):
            highland.OPEN(req, timeout=5)
    finally:
        srv.shutdown()
    assert got == [("/a", "Bearer secret")]               # the other address was never asked


def test_assemble_clears_only_a_geometry_folder_it_made(tmp_path, monkeypatch):
    from scotty import assemble
    monkeypatch.setattr(assemble, "where", lambda w: ("rented", "asked"))
    design = tmp_path / "d" / "design.json"
    design.parent.mkdir()
    design.write_text('{"parts": []}')
    mine = tmp_path / "out" / "geometry" / "keep.step"
    mine.parent.mkdir(parents=True)
    mine.write_text("the user's own file")
    r = assemble.start(design, tmp_path / "out", where_="rented")
    assert "not from an earlier assembly" in r["error"] and mine.read_text() == "the user's own file"
