"""run_model and sweep_model on Highland's computers (scotty/remote.py): the spec and grid checked here before anything
goes, only the model's name and spec sent, the machine's side run in a temp folder as the machine runs it, and the part,
the table and the built variants unpacked back here. The site is faked: no network, nothing rented, nothing paid."""
import csv
import json
import os
from pathlib import Path

import pytest

from scotty import models, record, remote, server
from scotty.models import memory
from test_remote import case_job, machine, names, needs_uv, sent, site  # noqa: F401 (site is a fixture)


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
    for place in ("auto", "local"):
        site["place"] = {"models": place}
        r = server.run_model("propeller", {}, out, where="rented")
        assert "error" in r and not sent(site), (place, r)
        r = server.sweep_model("propeller", {}, dict(blades=[2, 3]), out, "min power_w", where="rented")
        assert "error" in r and not sent(site), (place, r)
    site["signed_in"] = False
    assert "Not signed in" in server.run_model("propeller", {}, out, where="rented")["error"] and not sent(site)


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
                               objective="min power_w", build=2, top=10, time_limit_s=900)      # no tries: an older Scotty there lacks it
    big = dict(diameter_mm=dict(min=100, max=400, steps=50), thrust_n=[2, 4, 6, 8, 10])
    server.sweep_model("propeller", {}, big, str(tmp_path / "big"), "min power_w", tries=40)
    assert case_job(site["cases"][2])["args"]["tries"] == 40
    assert "1 to 5000" in server.sweep_model("propeller", {}, big, str(tmp_path / "far"), "min power_w", tries=9000)["error"]


@needs_uv
def test_a_model_runs_there_as_here(site, tmp_path):
    spec = dict(thrust_n=6, diameter_mm=230)
    here = server.run_model("propeller", spec, str(tmp_path / "here"))
    assert "error" not in here and not sent(site), here                  # Ask me (the default) runs here
    site["place"] = {"models": "rented"}
    r = server.run_model("propeller", spec, str(tmp_path / "there"))
    assert "stage" in server.highland_run_status(r["run_dir"])         # still running
    site["result"] = machine(site["cases"][0], tmp_path)
    there = server.highland_run_status(r["run_dir"])
    assert there["ran_on"] == "Highland's computers" and there["untrusted"] and there["rented"]["cost_cad"] == 0.12, there
    assert there["passed"] == here["passed"] and there["spec"] == here["spec"]
    assert there["mass_g"] == pytest.approx(here["mass_g"], rel=1e-6) and there["checks"] == here["checks"], there
    files = Path(r["run_dir"]) / "files" / "s0"                         # what the machine built, in the run folder
    assert Path(there["design"]) == files / "design.json" and Path(there["out_dir"]) == files
    part = json.loads((files / "design.json").read_bytes())["parts"][0]
    assert (files / part["cad"]).stat().st_size > 10_000 and (files / part["mesh"]).stat().st_size > 10_000
    assert not (tmp_path / "there" / "design.json").exists()            # nothing beside the run folder is written
    rec = json.loads(Path(there["record"]).read_bytes())
    assert rec["tool"] == "highland_run_status" and rec["result"]["mass_g"] == there["mass_g"]


@needs_uv
def test_a_sweep_runs_there_and_its_table_and_built_variant_come_back(site, tmp_path, monkeypatch):
    site["place"] = {"models": "rented"}
    r = server.sweep_model("propeller", {}, dict(diameter_mm=[230, 280], blades=[2, 3]), str(tmp_path / "sweep"),
                           "min power_w", build=1)
    assert r["status"] == "started" and r["tool"] == "sweep_model", r
    monkeypatch.setenv("SCOTTY_CORES", "2")                              # as the machine's script sets it (nproc)
    here = os.environ["SCOTTY_SWEEPS"]
    monkeypatch.setenv("SCOTTY_SWEEPS", "off")                           # the machine's own memory is not this computer's
    site["result"] = machine(site["cases"][0], tmp_path)
    monkeypatch.setenv("SCOTTY_SWEEPS", here)
    there = server.highland_run_status(r["run_dir"])
    server.highland_run_status(r["run_dir"])                             # asked twice, kept once
    assert there["variants"] == 4 and there["errors"] == 0 and there["cores"] == "SCOTTY_CORES: 2 worker processes", there
    files = Path(r["run_dir"]) / "files" / "s0"
    assert Path(there["csv"]) == files / "sweep.csv" and record.sha(files / "sweep.csv") == there["csv_sha256"]
    with open(files / "sweep.csv", newline="") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 4 and [x["n"] for x in rows[:1]] == [str(there["best"]["n"])]
    built = [x["built"] for x in rows if x["built"]]
    assert built == [there["best"]["built"]] and there["best"]["mass_g"] > 0, there
    design = json.loads((files / built[0] / "design.json").read_bytes())
    assert (files / built[0] / design["parts"][0]["cad"]).stat().st_size > 10_000
    assert not (tmp_path / "sweep" / "sweep.csv").exists()
    decl = models.declaration("propeller")                               # and the next search here starts from its four
    axes = dict(diameter_mm=[230, 280], blades=[2, 3])
    assert len(memory.recall("propeller", decl, {}, axes, "power_w", 1)[1]) == 4


@pytest.mark.parametrize("change, kept", [(dict(), 2), (dict(model_code="an older one"), 0), (dict(model_code=None), 0)])
def test_a_rented_table_is_kept_only_from_the_same_model_code_and_as_numbers(tmp_path, change, kept):
    vary = dict(diameter_mm=[230, 280], blades=[2, 3])
    (tmp_path / "case.json").write_text(json.dumps(dict(tool="sweep_model", args=dict(model="propeller", spec={}, vary=vary))))
    head = "n,diameter_mm,blades,power_w,mass_g,result,worst,built"
    (tmp_path / "sweep.csv").write_text("\n".join([head, "1,230,2,31.5,,pass,,", "2,280,2,nan,,fail,weak,", "3,99999,2,1,,pass,,", "4,__import__,2,1,,pass,,"]))
    memory.keep_rented(tmp_path, {"csv": str(tmp_path / "sweep.csv"), "model_code": memory.code("propeller"), **change})
    past = memory.recall("propeller", models.declaration("propeller"), {}, vary, "power_w", 1)[1]
    assert len(past) == kept and [p["y"] for p in past] == [31.5, None][:kept], past


def test_a_rented_pass_on_sizes_alone_is_not_kept_for_a_model_that_checks_its_built_shape(tmp_path):
    vary = dict(core_max_mm=[60, 80, 100])
    (tmp_path / "case.json").write_text(json.dumps(dict(tool="sweep_model", args=dict(model="heat_exchanger", spec={}, vary=vary))))
    (tmp_path / "sweep.csv").write_text("n,core_max_mm,result,worst,built\n1,60,pass,,\n2,80,pass,,heat_exchanger-002\n3,100,fail,leaks,\n")
    memory.keep_rented(tmp_path, {"csv": str(tmp_path / "sweep.csv"), "model_code": memory.code("heat_exchanger")})
    assert {k["spec"]["core_max_mm"]: k["ok"] for k in memory.last(memory.file("heat_exchanger"))} == {80: True, 100: False}


def test_the_machine_takes_only_a_model_by_name(tmp_path, monkeypatch):
    """A case that was changed on the way can name no code of its own: the name is one of Scotty's models or nothing runs."""
    monkeypatch.chdir(tmp_path)
    run = tmp_path / "run"
    run.mkdir()
    (run / "job.json").write_text(json.dumps(dict(tool="run_model", args=dict(model="../../evil", spec={}, out_dir="@files/s0"))))
    remote.work(run)
    assert "no model called" in json.loads((run / "result.json").read_bytes())["error"]
    assert not (run / "out").exists() or not any((run / "out").rglob("*.step"))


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
