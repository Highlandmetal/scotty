"""Offline mode, run records, and Blender assembly sent to a rented machine (the site faked)."""
import json
import socket
import urllib.request
from pathlib import Path

import pytest

from scotty import assemble, cfd, offline, record, server
from test_blender import box_stl, needs_blender


@pytest.fixture
def offline_on(monkeypatch):
    saved = socket.getaddrinfo, socket.socket.connect, socket.socket.connect_ex, socket.gethostbyname, socket.gethostbyname_ex, socket.socket.sendto, urllib.request.getproxies
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:3128")
    monkeypatch.setenv("SCOTTY_OFFLINE", "1")
    for k in offline.ENV:
        monkeypatch.delenv(k, raising=False)
    offline.guard()
    yield
    (socket.getaddrinfo, socket.socket.connect, socket.socket.connect_ex, socket.gethostbyname, socket.gethostbyname_ex,
     socket.socket.sendto, urllib.request.getproxies) = saved
    del socket._scotty_offline


def test_offline_refuses_the_network_and_keeps_localhost(offline_on):
    with pytest.raises(OSError, match="offline"):
        urllib.request.urlopen("https://example.com", timeout=5)
    import os
    assert os.environ["UV_OFFLINE"] == "1" and os.environ["JULIA_PKG_OFFLINE"] == "true"
    assert "HTTPS_PROXY" not in os.environ and urllib.request.getproxies() == {}     # no way out through a local proxy
    with pytest.raises(OSError, match="offline"):
        socket.gethostbyname("example.com")
    with pytest.raises(OSError, match="offline"):
        socket.socket(socket.AF_INET, socket.SOCK_DGRAM).sendto(b"x", ("8.8.8.8", 53))
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    c = socket.create_connection(srv.getsockname(), timeout=5)       # this machine's own address still works
    c.close(), srv.close()


def test_offline_says_what_is_missing(offline_on, monkeypatch):
    from scotty import su2
    monkeypatch.setattr(su2, "HOME", su2.HOME.with_name("not-fetched"))
    exe, note = su2.su2_cfd()
    assert exe is None and "scotty prefetch" in note
    assert offline.prefetch([]) == 1                                 # prefetch needs the network


def test_prefetch_lists_its_steps(capsys):
    assert offline.prefetch(["--list"]) == 0
    names = [l.split()[0] for l in capsys.readouterr().out.splitlines()]
    assert {"uv", "calculix", "su2", "blender", "ardupilot"} <= set(names)
    assert offline.prefetch(["nope"]) == 2


def test_run_record(tmp_path, monkeypatch):
    monkeypatch.delenv("SCOTTY_RECORDS", raising=False)
    (tmp_path / "a.stl").write_text("solid a\nendsolid a\n")
    d = tmp_path / "design.json"
    d.write_text(json.dumps(dict(parts=[dict(id="a", mesh="a.stl")])))
    out = server.check_design(str(d))
    rec = json.loads(open(out["record"]).read())
    assert rec["tool"] == "check_design" and rec["args"] == {"design_path": str(d)}
    assert set(rec["inputs_sha256"]) == {str(d.resolve()), str((tmp_path / "a.stl").resolve())}
    assert rec["scotty"]["code_sha256"] == record.code_sha() and "su2.VERSION" in rec["solvers"]
    assert rec["result"]["findings"] == out["findings"] and "engineer" in rec["note"]
    assert (tmp_path / "records").is_dir()
    monkeypatch.setenv("SCOTTY_RECORDS", str(tmp_path / "central"))
    assert server.check_design(str(d))["record"].startswith(str(tmp_path / "central"))


def test_records_are_private_and_chained(tmp_path, monkeypatch):
    monkeypatch.setenv("SCOTTY_RECORDS", str(tmp_path / "r"))
    d = tmp_path / "design.json"
    d.write_text(json.dumps(dict(parts=[])))
    paths = [Path(server.check_design(str(d))["record"]) for _ in range(3)]
    assert all(oct(p.stat().st_mode & 0o777) == "0o600" for p in paths)
    assert json.loads(paths[0].read_text())["previous_sha256"] is None
    assert record.check(tmp_path / "r") == dict(folder=str(tmp_path / "r"), records=3, intact=True, broken=[])
    paths[1].write_text(paths[1].read_text().replace('"check_design"', '"edited"', 1))   # changed afterwards
    r = record.check(tmp_path / "r")
    assert not r["intact"] and paths[2].name in r["broken"][0]


def test_still_running_is_not_recorded():
    f = record.recorded(lambda run_dir: dict(stage="meshing"))
    assert "record" not in f("x")


def test_assembly_sent_to_a_rented_machine(tmp_path, monkeypatch):
    (tmp_path / "parts").mkdir()
    box_stl(tmp_path / "parts" / "a.stl", (0, 0, 0), (10, 10, 10))
    d = tmp_path / "design.json"
    d.write_text(json.dumps(dict(parts=[dict(id="a", mesh="parts/a.stl", mass_g=5)])))
    sent = {}
    monkeypatch.setattr(assemble, "where", lambda pref: ("rented", "settings"))
    monkeypatch.setattr(cfd, "send_out", lambda run, job, **k: sent.update(run=run, job=job, **k) or dict(job_id="j1", cap_cents=500))
    r = server.assemble_in_blender(str(d))
    run = tmp_path / "assembly"
    assert r["where"] == "rented" and r["run_dir"] == str(run) and sent["kind"] == "assemble" and sent["cores"] == 4
    assert (run / "geometry" / "parts" / "a.stl").read_bytes() == (tmp_path / "parts" / "a.stl").read_bytes()
    assert json.loads((run / "geometry" / "design.json").read_text())["parts"][0]["mesh"] == "parts/a.stl"
    assert json.loads(open(r["record"]).read())["args"]["where"] == ""   # what was asked is on record

    done = dict(findings=[], steps=[], cg=dict(at=[5, 5, 5]), parts={"a": {}}, images=["outside.png"], run_dir=str(run))
    (run / "rented.json").write_text("{}")
    monkeypatch.setattr(cfd, "rented_status", lambda run_: dict(done))
    res = server.assemble_status(str(run))
    assert res["images"] == [str(run / "outside.png")] and json.loads((run / "assembly.json").read_text())["cg"]["at"] == [5, 5, 5]
    assert not (run / "rented.json").exists() and server.assemble_status(str(run))["cg"] == done["cg"]


def test_mesh_outside_the_design_is_not_sent(tmp_path, monkeypatch):
    (tmp_path / "d").mkdir()
    box_stl(tmp_path / "a.stl", (0, 0, 0), (1, 1, 1))
    (tmp_path / "d" / "design.json").write_text(json.dumps(dict(parts=[dict(id="a", mesh="../a.stl")])))
    monkeypatch.setattr(assemble, "where", lambda pref: ("rented", "settings"))
    assert "outside" in server.assemble_in_blender(str(tmp_path / "d" / "design.json"))["error"]
    (tmp_path / "d" / "link.stl").symlink_to(tmp_path / "a.stl")        # a link planted in the folder isn't followed out
    (tmp_path / "d" / "design.json").write_text(json.dumps(dict(parts=[dict(id="a", mesh="link.stl")])))
    assert "a link" in server.assemble_in_blender(str(tmp_path / "d" / "design.json"))["error"]


@needs_blender
def test_the_rented_worker_runs_here(tmp_path):
    """What the rented machine runs, on this computer's Blender: python -m scotty.assemble run."""
    (tmp_path / "geometry").mkdir()
    box_stl(tmp_path / "geometry" / "a.stl", (0, 0, 0), (10, 10, 10))
    (tmp_path / "geometry" / "design.json").write_text(json.dumps(dict(parts=[dict(id="a", mesh="a.stl", mass_g=5)])))
    (tmp_path / "job.json").write_text(json.dumps(dict(render=False)))
    assert assemble.work(tmp_path) == 0
    res = json.loads((tmp_path / "result.json").read_text())
    assert res["cg"]["at"] == pytest.approx([5, 5, 5], abs=0.1)
    assert json.loads((tmp_path / "status.json").read_text())["stage"] == "done"
