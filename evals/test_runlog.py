"""The run log, the answers kept per tool, a mesh used again, and what may be shared: no solver, no network."""
import json
import time
from pathlib import Path

import pytest

from scotty import cfd, highland, record, runlog, server, sharing

AT = "2026-12-01T00:00:00Z"


@pytest.fixture
def air(tmp_path, monkeypatch):
    """airflow's two tools as recorded, their run a folder this test fills in."""
    made = []

    def airflow(design_path: str, speed_ms: float, fresh: bool = False) -> dict:
        d = tmp_path / f"run{len(made)}"
        d.mkdir()
        (d / "job.json").write_text(json.dumps(dict(speed_ms=speed_ms, mesh="normal", lo=[0, 0, 0], hi=[0.3042, 0.4218, 0.0641], cores=6,
                                                    parts=dict(p_body="secret body"), facing_m2=0.00613, skin_m2=0.0717, design=design_path, alpha_deg=0)))
        made.append(d)
        return dict(run_dir=str(d), status="started")

    def airflow_status(run_dir: str) -> dict:
        f = Path(run_dir) / "result.json"
        return json.loads(f.read_bytes()) if f.is_file() else dict(run_dir=run_dir, stage="solving")
    monkeypatch.setattr(record, "CACHE", tmp_path / "cache")
    design = tmp_path / "hush" / "quad.json"
    design.parent.mkdir()
    design.write_text("{}")
    return record.recorded(airflow), record.recorded(airflow_status), str(design), made


RESULT = dict(drag_N=1.03149, lift_N=4.2123, side_N=0.0, cells=412345, minutes=21, settled=dict(iterations=431, transient=False, drag_spread_pct=0.31),
              mesh_check=dict(coarse_cells=90123, change_pct=dict(drag=2.2)), y_plus=dict(average=31.2), parts=[dict(part="secret body", drag_N=1.0)],
              findings=[dict(code="x", msg="the secret body")], notes=["a note"])


def test_a_started_run_is_one_row_finished_by_its_status(air):
    start, status, design, made = air
    r = start(design, 25.0)
    assert [x["status"] for x in runlog.rows()["runs"]] == ["started"]
    status(r["run_dir"])                                                     # still going: no row of its own
    (made[0] / "result.json").write_text(json.dumps(RESULT | dict(run_dir=r["run_dir"])))
    for _ in range(2):                                                       # asked twice, still one run
        status(r["run_dir"])
    got = runlog.rows(tool="airflow")
    assert got["matched"] == 1 and got["runs"][0]["status"] == "done" and got["runs"][0]["seconds"] == 1260
    assert got["runs"][0]["conditions"]["speed_ms"] == 25 and got["runs"][0]["result"]["drag_N"] == 1.03149
    assert got["totals"] == [dict(tool="airflow", runs=1, done=1, failed=0, hours=0.35)]
    assert runlog.rows(text="quad 1.03")["matched"] == 1 and runlog.rows(text="rotor")["matched"] == 0


def test_a_failed_run_says_so_before_it_is_tried_again(air):
    start, _, design, made = air
    start(design, 25.0)
    (made[0] / "status.json").write_text(json.dumps(dict(stage="failed", error="snappyHexMesh failed: /Users/x/secret.stl")))
    again = start(design, 25.0)                                              # nobody had asked for the first one's status
    assert "snappyHexMesh failed" in again["failed_before"]["error"] and again["status"] == "started"
    assert "failed_before" not in start(design, 30.0)
    assert runlog.rows(status="failed")["matched"] == 1


def test_a_tool_that_raises_is_logged_and_still_raises():
    def heat_check(design_path: str) -> dict:
        raise RuntimeError("boom")
    with pytest.raises(RuntimeError):
        record.recorded(heat_check)("x")
    assert runlog.rows()["runs"][0]["error"] == "RuntimeError: boom"


def test_a_broken_or_absent_log_never_stops_a_run(tmp_path, monkeypatch):
    def heat_check(design_path: str) -> dict:
        return dict(ok=1)
    (tmp_path / "bad.db").write_text("not a database, and long enough to be read as a broken one" * 20)
    for v in (str(tmp_path / "bad.db"), "off"):
        monkeypatch.setenv("SCOTTY_RUNLOG", v)
        assert record.recorded(heat_check)("x")["ok"] == 1
        assert "error" in server.run_history()


def test_an_answer_is_kept_until_its_own_physics_changes():
    """Each tool's key covers its module and what that imports, with the data it names, and not the rest of Scotty."""
    import ast
    root = Path(record.__file__).parent
    assert len({record.physics_sha(m) for m in record.CACHED.values()}) == len(record.CACHED)
    for m in record.CACHED.values():
        assert (root / f"{m}.py").is_file()
    src = (root / "record.py").read_text(encoding="utf-8")
    key = next(n for n in ast.parse(src).body if isinstance(n, ast.FunctionDef) and n.name == "cache_key")
    assert "code_sha" not in ast.unparse(key) and "solvers" not in ast.unparse(key)


def test_physics_sha_follows_imports_and_data(tmp_path, monkeypatch):
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    files = {"record.py": "", "su2.py": "def f():\n    from . import cfd\nT = 'x'\n", "cfd.py": 'from .drop import a\nD = open("mat.json")\n',
             "drop.py": "a = 1\n", "mat.json": "{}", "heat.py": "b = 1\n", "highland.py": "c = 1\n"}
    for n, t in files.items():
        (pkg / n).write_text(t)
    monkeypatch.setattr(record, "__file__", str(pkg / "record.py"))
    def now(m="su2"):
        record.physics_sha.cache_clear()
        return record.physics_sha(m)
    try:
        first = now()
        (pkg / "heat.py").write_text("b = 2\n")
        assert now() == first                                                # another tool's code: the answer still holds
        for n in ("drop.py", "mat.json", "cfd.py", "su2.py"):                # imported, named, imported in a function, itself
            was = now()
            (pkg / n).write_text((pkg / n).read_text() + "\n")
            assert now() != was, n
    finally:
        record.physics_sha.cache_clear()


# ---------------------------------------------------------------------------------------------- a mesh used again
def cube(tmp_path, monkeypatch, **spec):
    d = tmp_path / "d.json"
    d.write_text(json.dumps(dict(name="cube", parts=[dict(id="c", box=[100, 100, 100])])))
    monkeypatch.setattr(cfd, "launch", lambda *a, **k: None)
    monkeypatch.setattr(cfd, "openfoam", lambda: "openfoam")
    run = tmp_path / f"r{time.time_ns()}"
    cores = spec.pop("cores", 4)
    monkeypatch.setattr(cfd, "place", lambda s, kind="airflow": ("local", cores, "here"))
    out = cfd.start(dict(design=str(d), speed_ms=20, mesh="coarse", run_dir=str(run)) | spec)
    return run, json.loads((run / "job.json").read_bytes()), out


def finish(run, cores=4):
    for t in ("check", "asked"):
        for i in range(cores):
            p = run / t / f"processor{i}" / "constant" / "polyMesh"
            p.mkdir(parents=True)
            (p / "owner").write_text(f"{t}{i}")
        (run / t / "log.checkMesh").write_text("cells: 10")
    (run / "result.json").write_text(json.dumps(dict(RESULT, run_dir=str(run))))
    runlog.note("airflow_status", dict(run_dir=str(run)), dict(RESULT, run_dir=str(run)), time.time())


def test_the_same_shape_at_another_speed_takes_the_mesh(tmp_path, monkeypatch):
    run, job, out = cube(tmp_path, monkeypatch)
    assert abs(job["facing_m2"] - 0.01) < 1e-9 and abs(job["skin_m2"] - 0.06) < 1e-9 and "donor" not in job
    finish(run)
    _, job, out = cube(tmp_path, monkeypatch, speed_ms=35, cores=6)
    assert job["donor"] == str(run) and job["cores"] == 6 and out["mesh_from"] == str(run)   # its 4 pieces are cut again for 6
    for other in (dict(alpha_deg=3), dict(mesh="normal"), dict(transition=True), dict(fresh=True), dict(meshes=3)):
        assert "donor" not in cube(tmp_path, monkeypatch, **(dict(speed_ms=35) | other))[1], other
    case = tmp_path / "case"
    case.mkdir()
    ran = []
    monkeypatch.setattr(cfd, "of_run", lambda job, case, cmd, log: ran.append(cmd))
    cfd.take_mesh(dict(cores=4), case, run / "asked")
    assert (case / "processor3/constant/polyMesh/owner").read_text() == "asked3" and (case / "log.checkMesh").is_file() and not ran
    cfd.take_mesh(dict(cores=6), case, run / "asked")
    assert ran == ["reconstructParMesh -constant", "decomposePar -force"] and not (case / "processor3").exists()
    (run / "asked" / "processor2" / "constant" / "polyMesh" / "owner").unlink()   # half deleted: not taken
    assert "donor" not in cube(tmp_path, monkeypatch, speed_ms=35)[1]


# ---------------------------------------------------------------------------------------------- what may be shared
def test_only_the_listed_numbers_rounded(air):
    start, status, design, made = air
    r = start(design, 25.123)
    (made[0] / "result.json").write_text(json.dumps(RESULT | dict(run_dir=r["run_dir"])))
    status(r["run_dir"])
    with runlog.db() as c:
        n = json.loads(c.execute("select share from runs").fetchone()[0])
    assert n["drag_N"] == 1.03 and n["speed_ms"] == 25.1 and (n["length_mm"], n["width_mm"], n["height_mm"]) == (300, 420, 64)
    assert n["facing_m2"] == 0.0061 and n["cells"] == 412000 and n["mesh"] == "normal" and n["status"] == "done" and n["mesh_reused"] is False
    assert set(n) - {"tool"} <= set(runlog.FIELDS["every"]) | set(runlog.FIELDS["airflow"])
    assert not any(w in json.dumps(n).lower() for w in ("secret", "quad", "hush", "/", "note"))


def test_a_failure_is_shared_as_one_word():
    n = runlog.numbers("airflow", {}, {"error": "snappyHexMesh failed (/Users/me/secret/case)"}, 5)
    assert n["error"] == "mesh" and n["status"] == "failed" and "secret" not in json.dumps(n)
    assert runlog.numbers("flutter_check", {}, {}, 1) is None and runlog.numbers("every", {}, {}, 1) is None


def test_every_model_number_has_its_place():
    """run_fields.json covers each model's spec and numbers, within its ranges: a new model adds its own."""
    from scotty import models
    for m in models.names():
        d, f = models.declaration(m), runlog.FIELDS[f"run_model {m}"]
        assert {"spec_" + s["name"] for s in d["spec"]} | {"out_" + k for k in d["numbers"]} | {"passed"} == set(f), m


@pytest.fixture
def site(monkeypatch):
    """A site with the switch on, and what it was sent."""
    s = dict(settings=dict(share_runs=True, share_runs_at=AT, share_ok_at=None, keep_local=False), sent=[])

    class Site:
        def call(self, method, path, body=None):
            assert (method, path) == ("POST", "/api/learn/run")
            s["sent"].append(body)
            s["settings"]["share_ok_at"] = AT
            return dict(stored=len(body["runs"]))
    monkeypatch.delenv("SCOTTY_SHARE_RUNS")
    monkeypatch.setattr(highland, "sims_settings", lambda: dict(settings=dict(s["settings"])))
    monkeypatch.setattr(highland, "Site", Site)
    monkeypatch.setattr(sharing, "_seen", (0.0, None))
    monkeypatch.setattr(sharing, "_shown", [])
    return s


def stress(mass, tmp_path):
    def stress_and_modes(step: str, material: str, fresh: bool = True) -> dict:
        return dict(mass_g=mass, mesh_mm=1.0, elements=1000, safety_factor=2.0)
    return record.recorded(stress_and_modes)(str(tmp_path / "part.step"), "PLA")


def test_nothing_goes_before_the_user_has_seen_the_numbers(site, tmp_path):
    out = stress(12.34, tmp_path)
    assert out["share"]["waiting"] == 1 and not site["sent"]
    r = server.share_runs()                                                  # an app that can't ask: shown, not sent
    assert r["sent"] is False and r["would_send"][0]["mass_g"] == 12 and not site["sent"]
    stress(99, tmp_path)                                                     # another run ends before they answer
    r = sharing.ask(True)
    assert [x["mass_g"] for x in site["sent"][0]["runs"]] == [12] and site["sent"][0]["consent"] is True   # only what they saw
    assert '"mass_g": 12' in site["sent"][0]["question"] and "99" not in site["sent"][0]["question"]
    sharing.finished(wait=True)                                              # after the yes the rest go by themselves, once
    sharing.finished(wait=True)
    assert len(site["sent"]) == 2 and site["sent"][1]["runs"][0]["mass_g"] == 99 and "consent" not in site["sent"][1]


def test_no_means_no(site, tmp_path):
    stress(5, tmp_path)
    sharing.show()
    assert sharing.ask(False)["sent"] is False and not site["sent"]


@pytest.mark.parametrize("change", [dict(share_runs=False), dict(keep_local=True)])
def test_the_switches_win(site, tmp_path, change):
    site["settings"].update(change, share_ok_at=AT)
    out = stress(5, tmp_path)
    sharing.finished(wait=True)
    assert "share" not in out and sharing.ask(True)["sent"] is False and not site["sent"]


def test_runs_from_before_the_switch_and_imported_ones_stay(site, tmp_path):
    site["settings"].update(share_runs_at="2999-01-01T00:00:00Z", share_ok_at=AT)
    stress(5, tmp_path)
    assert runlog.add("airflow", 1.0, dict(speed_ms=200), dict(drag_N=49.3), source="jet log", key="jet:1")
    assert not runlog.add("airflow", 1.0, {}, {}, source="jet log", key="jet:1")        # once
    sharing.finished(wait=True)
    assert not site["sent"] and runlog.rows(text="jet")["runs"][0]["source"] == "jet log"
