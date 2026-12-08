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
        if self.path.startswith("/api/site/shops"):
            return self.reply(dict(shops=[dict(name="Valley CNC", website="https://valleycnc.example")], source="Google Maps"))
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


def test_send_does_what_the_dashboard_does(fake):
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


def test_an_unsent_quote_on_the_site_is_left_alone(fake):
    site, _ = fake
    FakeSite.draft = dict(ref="RNKMINE")
    with pytest.raises(highland.SiteError, match="unsent quote"):
        highland.send(PARTS, site=site)
    assert [c[1] for c in FakeSite.calls] == ["/api/portal/data"]


def test_shops_near_a_place(fake):
    site, _ = fake
    r = highland.shops("Kelowna, BC", "5 axis machining", site=site)
    assert r["source"] == "Google Maps" and r["shops"][0]["name"] == "Valley CNC"
    assert FakeSite.calls[-1][1] == "/api/site/shops?near=Kelowna%2C+BC&what=5+axis+machining"
