"""Highland's models (run_model, sweep_model, compute_frame), which are not in this package: the spec and grid checked here
before anything goes, the user asked with the most it may cost, only the spec sent. Their own tests are with them, in Highland's
private repository. The site is faked: no network, nothing rented, nothing paid."""
import hashlib
import io
import json
import zipfile
from pathlib import Path

import pytest

from scotty import highland, models, remote, server
from test_remote import case_job, names, sent, site  # noqa: F401 (site is a fixture)


@pytest.mark.parametrize("call, says", [
    (lambda out: server.run_model("propeller", dict(thrust_n=500), out), "thrust_n = 500 N is outside the allowed range, 0.2 to 100 N"),
    (lambda out: server.run_model("propeller", dict(pitch=3), out), "no spec field called 'pitch'"),
    (lambda out: server.run_model("../propeller", {}, out), "no model called '../propeller'"),
    (lambda out: server.run_model("propeller", {}, ""), "out_dir is needed"),
    (lambda out: server.sweep_model("propeller", {}, dict(diameter_mm=dict(min=100, max=400, steps=50), thrust_n=[2, 4, 6, 8, 10]),
                                    out, "min power_w"), "50 x 5 = 250 variants is over the limit of 200"),
    (lambda out: server.sweep_model("propeller", {}, dict(diameter_mm=[200, 900]), out, "min power_w"),
     "vary.diameter_mm: diameter_mm = 900 mm is outside the allowed range, 50 to 800 mm"),
    (lambda out: server.sweep_model("propeller", dict(thrust_n=500), dict(blades=[2, 3]), out, "min power_w"),
     "thrust_n = 500 N is outside the allowed range"),
    (lambda out: server.sweep_model("propeller", {}, dict(blades=[2, 3]), out, "min weight"), "propeller's numbers are"),
])
def test_a_bad_spec_or_grid_is_refused_here_and_nothing_goes(site, tmp_path, call, says):
    site["place"] = {"models": "rented"}
    r = call(str(tmp_path / "out"))
    assert says in r.get("error", ""), r
    assert not sent(site) and not (tmp_path / "out").exists()


def test_nothing_goes_without_the_setting_or_a_yes(site, tmp_path):
    out = str(tmp_path / "out")
    calls = (lambda **k: server.run_model("propeller", {}, out, **k), lambda **k: server.compute_frame(dict(id="limb"), out, **k),
             lambda **k: server.sweep_model("propeller", {}, dict(blades=[2, 3]), out, "min power_w", **k))
    for place in ("auto", "local"):
        site["place"] = {"models": place}
        for call in calls:
            for k in ({}, dict(where="rented")):
                assert "error" in call(**k) and not sent(site), (place, k)
    site["place"] = {"models": "rented"}
    assert all("needs Highland's models on this computer" in call(where="local")["error"] for call in calls) and not sent(site)
    site["signed_in"] = False
    assert "Not signed in" in server.run_model("propeller", {}, out)["error"] and not sent(site)


def test_the_user_is_told_the_most_it_may_cost():
    said = highland.rent_message("models", 900)
    assert "by the second, up to $9.00 CAD" in said and "Only the numbers" in said


def test_a_frame_goes_as_its_spec(site, tmp_path):
    site["place"] = {"models": "rented"}
    r = server.compute_frame(dict(id="limb", plane="XZ"), str(tmp_path / "limb"))
    assert r["status"] == "started" and names(site["cases"][0]) == ["run/job.json"], r
    assert case_job(site["cases"][0]) == dict(tool="compute_frame", args=dict(spec=dict(id="limb", plane="XZ"), out_dir="@files/s0"))


def wheel(files):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for n, t in files.items():
            z.writestr(n, t)
    return b.getvalue()


def test_a_signed_in_user_gets_the_models_free_on_their_computer(site, tmp_path, monkeypatch):
    """The site names the package and its SHA-256; Scotty takes only highland_models/ from it, then runs models here."""
    decl = dict(name="demo", makes="a demo", spec=[], checks=[], numbers={})
    w = wheel({"highland_models/__init__.py": "MODULES = ()\n", "highland_models/demo/model.json": json.dumps(decl),
               "highland_models-0.1.0.dist-info/METADATA": "", "../evil.py": "x", "/abs.py": "x"})
    monkeypatch.setattr(highland, "fetch", lambda url, limit=None: w)
    site["package"] = dict(sha256=hashlib.sha256(b"something else").hexdigest(), url="https://blob.example/w.whl")
    assert not models.fetch() and models.ROOT is None, "a file that isn't the one named is never run"
    models._checked = False
    site["package"]["sha256"] = hashlib.sha256(w).hexdigest()
    assert models.fetch() and models.names() == ["demo"]
    d = models.FETCHED / site["package"]["sha256"]
    assert sorted(p.relative_to(d).as_posix() for p in d.rglob("*") if p.is_file()) == ["highland_models/__init__.py", "highland_models/demo/model.json"]
    assert (models.FETCHED / "current").read_text() == site["package"]["sha256"]
    assert remote.goes("run_model", "") is False and remote.goes("run_model", "rented") is True   # free here; paid only when rented


def test_not_signed_in_nothing_is_fetched(site):
    site["signed_in"] = False
    assert not models.fetch() and "/api/portal/models-package" not in site["calls"]


def test_no_model_code_is_in_this_package():
    """It is Highland's and private: a merge that brings it back must not be released."""
    here = Path(models.__file__).parent
    assert sorted(p.name for p in here.iterdir() if p.name != "__pycache__") == ["__init__.py", "catalog.json", "sweep.py"]
    assert not [n for n in ("fields", "frame", "frame_build", "shapes", "voxels", "bones") if (here.parent / f"{n}.py").exists()]


def test_only_the_name_and_the_spec_go(site, tmp_path):
    """out_dir is written, never read: an earlier build in it stays here, and none of this computer's paths go."""
    out = tmp_path / "prop"
    (out / "stl").mkdir(parents=True)
    (out / "stl" / "old.stl").write_bytes(b"solid x\nendsolid x\n")
    (out / "design.json").write_text(json.dumps(dict(name="old", parts=[dict(id="old", mesh="stl/old.stl")])))
    site["place"] = {"models": "rented"}
    r = server.run_model("propeller", dict(thrust_n=8, blades=3), str(out))
    assert r["status"] == "started" and r["where"] == "rented" and r["files_sent"] == 0, r
    assert site["start"]["kind"] == "models" and site["go"]["cores"] is None      # the size is Highland's to pick
    case = site["cases"][0]
    assert names(case) == ["run/job.json"]
    job = case_job(case)
    assert job == dict(tool="run_model", args=dict(model="propeller", spec=dict(thrust_n=8, blades=3), out_dir="@files/s0"))
    assert str(tmp_path) not in json.dumps(job)
    assert Path(r["run_dir"]).parent == out / "highland-runs"
    s = server.sweep_model("propeller", dict(thrust_n=8), dict(blades=[2, 3]), str(tmp_path / "new"), "min power_w", build=2)
    job = case_job(site["cases"][1])
    assert names(site["cases"][1]) == ["run/job.json"] and job["tool"] == "sweep_model", s
    assert job["args"] == dict(model="propeller", spec=dict(thrust_n=8), vary=dict(blades=[2, 3]), out_dir="@files/s0",
                               objective="min power_w", build=2, top=10, time_limit_s=900)


def test_what_does_not_fit_stays_and_is_named_the_table_first(tmp_path, monkeypatch):
    """A sweep's meshes can pass what a result may hold: the small files (the table) come back, the rest are named."""
    def fake(model, spec, vary, out_dir, where=""):
        out = Path(out_dir)
        (out / "propeller-001" / "stl").mkdir(parents=True)
        (out / "propeller-001" / "stl" / "propeller.stl").write_bytes(b"x" * 80)
        (out / "sweep.csv").write_bytes(b"n,result\n1,pass\n")
        return dict(csv=str(out / "sweep.csv"), out_dir=str(out))
    monkeypatch.setattr(server, "sweep_model", fake)
    monkeypatch.setattr(remote, "OUT_MAX", 50)
    monkeypatch.chdir(tmp_path)
    run = tmp_path / "run"
    run.mkdir()
    (run / "job.json").write_text(json.dumps(dict(tool="sweep_model", args=dict(model="propeller", spec={}, vary={}, out_dir="@files/s0"))))
    remote.work(run)
    res = json.loads((run / "result.json").read_bytes())
    assert res["csv"] == "@files/s0/sweep.csv" and (run / "out" / "files" / "s0" / "sweep.csv").is_file(), res
    assert res["left_on_machine"]["files"] == ["s0/propeller-001/stl/propeller.stl"] and res["left_on_machine"]["count"] == 1
    assert not (run / "out" / "files" / "s0" / "propeller-001").exists()


def test_the_print_file_comes_back_whatever_its_size_and_a_big_stl_stays(tmp_path):
    """A field part's 3MF is what the run was for; 40 MB a file holds for the rest. (Sparse files: no bytes written.)"""
    src, dst = tmp_path / "src", tmp_path / "dst"
    src.mkdir()
    for name in ("p.3mf", "p.stl"):
        with open(src / name, "wb") as f:
            f.truncate(41 * 10**6)
    left, stayed = remote.collect(src, dst)
    assert stayed == ["p.stl"] and (dst / "p.3mf").is_file() and left == remote.OUT_MAX - 41 * 10**6


def test_a_windows_path_comes_back_as_files_with_forward_slashes(monkeypatch):
    # the machine half runs here in these tests, so on Windows its paths have backslashes; @files must not
    monkeypatch.setattr(remote.os, "sep", "\\")
    got = remote.swap({"csv": r"C:\r\files\s0\sweep.csv", "dir": r"C:\r\files", "other": r"C:\r\filesX\a"}, r"C:\r\files", "@files")
    assert got == {"csv": "@files/s0/sweep.csv", "dir": "@files", "other": r"C:\r\filesX\a"}
    assert remote.swap({"a": "@files/s0/x.json"}, "@files", "/m/files") == {"a": "/m/files/s0/x.json"}
