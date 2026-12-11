"""Reports from run records: the data a report is made from, the file and index written on this computer (drawn by the
site's report-core.js under Node), and the send to the user's Documents against a made-up site that records it."""
import base64
import http.server
import json
import os
import re
import shutil
import threading
from pathlib import Path

import pytest

from scotty import highland, reports, server

SITE = Path(os.environ.get("SCOTTY_SITE_DIR") or Path(__file__).resolve().parents[2] / "Highland")   # the site's files, to compare with
PNG = b"\x89PNG\r\n\x1a\n" + bytes(64)
node = pytest.mark.skipif(not shutil.which("node"), reason="needs Node")


@pytest.fixture
def rec(tmp_path, monkeypatch):
    """A run record as an airflow run leaves it, with two pictures in its run folder."""
    monkeypatch.delenv("SCOTTY_RECORDS", raising=False)
    monkeypatch.setattr(highland, "CONFIG", tmp_path / "config")
    d = tmp_path / "quad" / "design.json"
    d.parent.mkdir()
    d.write_text(json.dumps(dict(parts=[])))
    run = tmp_path / "run"
    run.mkdir()
    for n in ("pressure.png", "wake.png"):
        (run / n).write_bytes(PNG)

    @server.recorded
    def airflow_status(design_path: str, run_dir: str, speed_ms: float = 25, forward: list | None = None, note: str = ""):
        return dict(drag_N=12.34, cda_m2=0.0322, cells=632118, fuel_g_s=1.5, settled=True, label="x", bad=float("nan"),
                    mesh_check=dict(drag_gci=dict(band_pct=3.2)),
                    parts=[dict(part="fuselage", drag_N=7.1), dict(part="wing", drag_N=3.9)],
                    findings=[dict(level="improve", msg="air gets inside at the tail vent"), "plain <b>one</b>"], notes=["k-omega SST"],
                    run_dir=run_dir)
    return airflow_status(str(d), str(run), forward=[1, 0, 0], note=str(tmp_path / "secret.txt"))["record"]


def test_the_site_renderer_unchanged():
    if not (SITE / "report-core.js").exists():
        pytest.skip("the Highland site (with its reports) is not beside Scotty")
    assert (SITE / "report-core.js").read_bytes() == reports.RUNNER.with_name("report-core.js").read_bytes(), "report-core.js differs from the site's: copy it again"


def test_airflow_shows_the_numbers_the_dashboard_shows():
    if not (SITE / "report-core.js").exists():
        pytest.skip("the Highland site (with its reports) is not beside Scotty")
    js = re.search(r"const PICK = \{(.*?)\n\};", (SITE / "api" / "_lib" / "sim-case.js").read_text(encoding="utf-8"), re.S).group(1)
    assert re.findall(r"\['([^']*)', '([^']*)', '([^']*)'\]", js) == reports.PICK["airflow"], "PICK differs from the site's (api/_lib/sim-case.js)"


def test_keys_become_labels_and_units():
    assert reports.words("drag_N") == ("Drag", "N") and reports.words("fuel_g_s") == ("Fuel", "g/s")
    assert reports.words("flutter_ms") == ("Flutter", "m/s") and reports.words("contact_ms") == ("Contact", "ms")
    assert reports.words("cells") == ("Cells", "") and reports.words("N") == ("N", "")


def test_the_data_is_the_records_numbers_and_no_paths(rec, tmp_path):
    p, r = reports.load(rec)
    d = reports.data(p, r, ["pressure.png"])
    assert d["name"] == "quad" and d["kind"] == "airflow" and d["kind_label"] == "Airflow" and d["figures"] == ["pressure.png"]
    assert d["numbers"][:4] == [dict(label="Drag", value=12.34, unit="N"), dict(label="Drag area (CdA)", value=0.0322, unit="m²"),   # as the dashboard names them
                                dict(label="Cells", value=632118, unit=""), dict(label="Drag band from the mesh study, ±", value=3.2, unit="%")]
    assert d["numbers"][4:] == [dict(label="Drag, fuselage", value=7.1, unit="N"), dict(label="Drag, wing", value=3.9, unit="N")]
    r["tool"] = "heat_check"                               # a kind with no list of its own: the result's top-level numbers, no NaN, no True
    assert [(n["label"], n["unit"]) for n in reports.data(p, r, [])["numbers"][:4]] == [("Drag", "N"), ("Cda", "m²"), ("Cells", ""), ("Fuel", "g/s")]
    r["tool"] = "airflow_status"
    assert d["findings"] == ["air gets inside at the tail vent", "plain <b>one</b>"]
    assert d["notes"][0] == "k-omega SST" and d["notes"][1].startswith("Drag: benchmarks put the true value +0.6 % to +111 % from Scotty's (sharp-edged")   # the band the run itself carries
    assert d["setup"]["params"] == dict(speed_ms=25, forward=[1, 0, 0], note=str(tmp_path / "secret.txt"))   # a setting, as typed; the file arguments are left out
    assert d["setup"]["model"] == dict(type="json", sha256=r["inputs_sha256"][str((tmp_path / "quad" / "design.json").resolve())])
    assert d["record"]["record"] == p.name and d["record"]["result_sha256"] == r["result_sha256"] and d["record"]["local"] is True
    assert str(tmp_path / "quad") not in json.dumps(d) and str(tmp_path / "run") not in json.dumps(d)       # no folder of the user's


def test_not_a_record_or_not_a_picture(rec, tmp_path):
    (tmp_path / "x.png").write_text("<svg>")
    assert "no run record" in reports.make(str(tmp_path / "nope.json"))["error"]
    assert "not a PNG" in reports.make(rec, pictures=[str(tmp_path / "x.png")])["error"]
    assert "not a PNG" in reports.send(rec, pictures=[str(tmp_path / "x.png")])["error"]


@node
def test_the_report_is_one_file_that_stands_alone(rec, tmp_path):
    (tmp_path / "config").mkdir()
    (tmp_path / "logo.png").write_bytes(PNG)
    (tmp_path / "config" / "report-brand.json").write_text(json.dumps(dict(company="Acme <Aero>", prefix="AA", accent="#2f6fed", page="dark",
                                                                           logo=str(tmp_path / "logo.png"), approved="R. Roe")))
    r = reports.make(rec, summary="Drag is 12.3 N <i>at</i> 25 m/s.")
    page = Path(r["report"]).read_text(encoding="utf-8")
    assert r["number"] == f"AA-{r['report'].split('/')[-1][:4]}-0001" and r["revision"] == "draft" and r["pictures"] == ["pressure.png", "wake.png"]
    assert "12.34 N" in page and "<svg" in page and "fuselage" in page and "Acme &lt;Aero&gt;" in page and "rp-dark" in page and "R. Roe" in page
    assert "Drag is 12.3 N &lt;i&gt;at&lt;/i&gt; 25 m/s." in page and "plain &lt;b&gt;one&lt;/b&gt;" in page and "<script" not in page
    assert page.count("data:image/png;base64,") == 3 and "http://" not in page and "Highland did not run or check it" in page   # the logo and both pictures, inside
    assert "Draft" in page and "Not issued" in page
    a = reports.make(rec, title="Speed quad at 25 m/s", issue=True)                   # the words given before are kept
    issued = Path(a["issued"]).read_text(encoding="utf-8")
    assert a["revision"] == "A" and a["issued"].endswith("-rev-A.html") and "Rev A" in issued and "Drag is 12.3 N" in issued and "Speed quad at 25 m/s" in issued
    b = reports.make(rec, summary="Changed.", issue=True)
    assert b["revision"] == "B" and Path(a["issued"]).read_text(encoding="utf-8") == issued and "Changed." in Path(b["issued"]).read_text(encoding="utf-8")
    idx = Path(b["index"]).read_text(encoding="utf-8")
    assert "Speed quad at 25 m/s" in idx and "AA-" in idx and "-rev-B.html" in idx and "-rev-A.html" in idx and "Acme &lt;Aero&gt;" in idx
    assert 'type="search"' in idx and "http" not in idx                              # a search box, and still nothing fetched
    assert (Path(rec).parent / "reports" / "reports.json").is_file() and server.report(rec)["revision"] == "B"


class FakeSite(http.server.BaseHTTPRequestHandler):
    calls = []

    def log_message(self, *a):
        pass

    look = dict(company="Acme Aero Ltd.", prefix="AA", accent="#2f6fed", logo="data:image/png;base64," + base64.b64encode(PNG).decode())

    def do_GET(self):
        FakeSite.calls.append((self.path, None))
        self.answer(dict(brand=FakeSite.look))

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])) or b"{}")
        FakeSite.calls.append((self.path, body))
        self.answer(dict(id="1b4e28ba-2fa1-41d2-883f-0016d3cca427", existing=len(FakeSite.calls) > 1))

    def answer(self, body):
        data = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(data)


@pytest.fixture
def fake(tmp_path, monkeypatch):
    FakeSite.calls = []
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeSite)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    monkeypatch.setenv("SCOTTY_DEV", "1")                  # the made-up site is on this computer
    yield highland.Site(f"http://127.0.0.1:{s.server_port}", tmp_path / "config")
    s.shutdown()


def test_send_takes_the_numbers_and_pictures_and_nothing_else(rec, fake, tmp_path, monkeypatch):
    r = reports.send(rec, site=fake)
    assert r["sent"] and r["link"] == f"{fake.base}/dashboard#docs/1b4e28ba-2fa1-41d2-883f-0016d3cca427" and r["left_out"] == [] and not r["already_there"]
    (path, body), = FakeSite.calls
    assert path == "/api/portal/doc-local" and sorted(body) == ["data", "figures"]
    assert [(f["name"], base64.b64decode(f["png"])) for f in body["figures"]] == [("pressure.png", PNG), ("wake.png", PNG)]
    assert body["data"]["numbers"][0] == dict(label="Drag", value=12.34, unit="N") and body["data"]["figures"] == ["pressure.png", "wake.png"]
    sent = json.dumps(body)
    assert str(tmp_path / "quad") not in sent and str(tmp_path / "run") not in sent and '"result"' not in sent     # no folder, not the record itself
    monkeypatch.setattr(reports, "SEND_MAX", len(PNG))     # only the first picture fits
    r = reports.send(rec, site=fake)
    assert r["pictures"] == ["pressure.png"] and r["left_out"] == ["wake.png"] and r["already_there"]
    assert FakeSite.calls[1][1]["data"]["figures"] == ["pressure.png"]


def test_the_dashboards_look_is_saved_here_and_not_over_the_users_own(rec, fake, tmp_path, monkeypatch):
    f = tmp_path / "config" / "report-brand.json"
    r = reports.look_from_highland(site=fake)
    assert r["saved"] == str(f) and r["logo"] and json.loads(f.read_text()) == FakeSite.look and FakeSite.calls == [("/api/portal/doc-look", None)]
    assert reports.brand()["logo"].startswith("data:image/png;base64,") and reports.brand()["company"] == "Acme Aero Ltd."
    f.write_text(json.dumps(dict(company="Mine")))
    assert "already here" in reports.look_from_highland(site=fake)["error"] and json.loads(f.read_text()) == dict(company="Mine")
    assert reports.look_from_highland(replace=True, site=fake)["company"] == "Acme Aero Ltd."
    monkeypatch.setattr(FakeSite, "look", {})
    assert "No look is set" in reports.look_from_highland(replace=True, site=fake)["error"] and json.loads(f.read_text())["company"] == "Acme Aero Ltd."
    monkeypatch.setenv("SCOTTY_OFFLINE", "1")
    assert "offline" in reports.look_from_highland(replace=True, site=fake)["error"]


def test_offline_or_a_no_sends_nothing(rec, fake, monkeypatch):
    class Said:
        action, data = "decline", None
    assert server.save_report_to_highland(rec, said=Said()) == dict(sent=False, note="The user said no: nothing was sent.")
    monkeypatch.setenv("SCOTTY_OFFLINE", "1")
    assert "offline" in reports.send(rec, site=fake)["error"] and FakeSite.calls == []
