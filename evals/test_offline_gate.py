"""Phase 1's gate (docs/aerospace-plan.md): with SCOTTY_OFFLINE=1, a STEP assembly through stress, airflow and flutter,
and every result with a run record that says offline. Before a release, after `uv run scotty prefetch`:

    uv run pytest -m nightly evals/test_offline_gate.py        (or: uv run python evals/test_offline_gate.py <empty dir>)

Made-up geometry only: a 150 x 500 x 12 mm aluminium wing on a mount block with a tip plate, three solids, written
here with gmsh. The gate runs in a child process, as the offline switch can't be undone in this one. About five
minutes on a laptop (the airflow is most of it). Skipped when CalculiX, gmsh or OpenFOAM is not on this computer.
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

from scotty import cfd, fea

MAKE = """import sys, gmsh
gmsh.initialize()
o = gmsh.model.occ
o.addBox(25, -30, -20, 70, 30, 40); o.addBox(0, 0, -6, 150, 500, 12); o.addBox(0, 500, -30, 150, 3, 60)
o.synchronize()
gmsh.write(sys.argv[1])
"""
NAMES = [("1.1", "Mount"), ("1.2", "Wing"), ("1.3", "Tip plate"), ("1", "Wing assembly")]
GMSH = fea.PKGS[0]


def fetched():
    uv = shutil.which("uv")
    ccx = any((fea.CCX_ENV / p).is_file() for p in ("bin/ccx", "Library/bin/ccx.exe", "bin/ccx.exe"))
    return bool(uv and ccx and cfd.openfoam() and subprocess.run([uv, "run", "--offline", "--no-project", "--quiet", "--with",
                                                                  GMSH, "python", "-c", "pass"], capture_output=True).returncode == 0)


@pytest.mark.nightly
@pytest.mark.skipif(not fetched(), reason="CalculiX, gmsh or OpenFOAM is not fetched: uv run scotty prefetch")
def test_a_step_assembly_through_stress_airflow_and_flutter_offline(tmp_path):
    env = {k: v for k, v in os.environ.items() if k != "SCOTTY_RECORDS"} | dict(SCOTTY_OFFLINE="1")
    r = subprocess.run([sys.executable, __file__, str(tmp_path)], env=env, capture_output=True, text=True, timeout=3600)
    assert r.returncode == 0, (r.stdout + r.stderr)[-3000:]
    out = json.loads(r.stdout.strip().splitlines()[-1])
    assert out["network_tries"] == [] and set(out["seconds"]) == {"stress_and_modes", "airflow", "flutter_check"}, out


def gate(d: Path) -> dict:
    from scotty import offline, record, server
    assert offline.on() and getattr(socket, "_scotty_offline", False), "run with SCOTTY_OFFLINE=1"
    tried = []                                         # any call off this machine, refused or not, is a failure
    for name in ("getaddrinfo", "gethostbyname", "gethostbyname_ex"):
        def watch(host, *a, _f=getattr(socket, name), **k):
            if host is not None and not offline.local(host):
                tried.append(str(host))
            return _f(host, *a, **k)
        setattr(socket, name, watch)
    connect = socket.socket.connect

    def watch_connect(self, addr):
        if self.family in (socket.AF_INET, socket.AF_INET6) and not offline.local(addr[0]):
            tried.append(str(addr[0]))
        return connect(self, addr)
    socket.socket.connect = watch_connect

    d.mkdir(parents=True, exist_ok=True)
    (d / "make.py").write_text(MAKE)
    step = d / "wing.step"
    subprocess.run([shutil.which("uv"), "run", "--no-project", "--quiet", "--with", GMSH, "python", "-I", str(d / "make.py"),
                    str(step)], check=True, capture_output=True)
    t = step.read_text()
    for n, name in NAMES:
        t = t.replace(f"'Open CASCADE STEP translator 7.8 {n}'", f"'{name}'")
    step.write_text(t)
    results, seconds = {}, {}

    def call(tool, *a, **k):
        t0 = time.time()
        r = getattr(server, tool)(*a, **k)
        assert "error" not in r, (tool, r)
        seconds[tool] = round(time.time() - t0, 1)
        results[tool] = r
        return r

    imp = call("import_step", str(step), str(d / "design"), "6061-T6")
    st = call("stress_and_modes", str(step), "6061-T6", fixed=[{"box": [20, -31, -25, 100, -29, 25]}],
              loads=[{"box": [-1, 502, -31, 151, 504, 31], "force_N": [0, 0, -50]}], modes=4, mesh_mm=8, fresh=True)
    assert [j["kind"] for j in st["joints"]] == ["bonded", "bonded"], st["joints"]    # mount-wing and wing-tip plate
    t0 = time.time()
    run = call("airflow", imp["design"], 30, mesh="coarse", iterations=400, fresh=True)
    while "stage" in (a := server.airflow_status(run["run_dir"])) and "error" not in a:
        time.sleep(5)
    assert "error" not in a and a["drag_N"] > 0 and a["settled"], a
    results["airflow_status"], seconds["airflow"] = a, round(time.time() - t0, 1)
    bend = st["modes"][0]["hz"]
    tors = next(m["hz"] for m in st["modes"][1:] if m["moves"] == "z" and m["mass_pct"][2] < 5)   # a twist moves little mass
    dj = json.loads(Path(imp["design"]).read_text())
    wing = next(p for p in dj["parts"] if p["id"] == "wing")
    dj["flight"] = dict(surfaces=[dict(name="wing", sections=[[150, 0, 0, 150, 0], [150, 500, 0, 150, 0]],
                                       structure=dict(f_bend_Hz=bend, f_tors_Hz=tors, mass_kg=wing["mass_g"] / 1000,
                                                      ea_frac=0.5, cg_frac=0.5))])
    Path(imp["design"]).write_text(json.dumps(dj, indent=1))
    fl = call("flutter_check", imp["design"], v_max_ms=60)
    assert fl["surfaces"]["wing"]["flutter_ms"] > 0, fl

    beside = {"import_step": d, "stress_and_modes": d, "airflow": d / "design", "airflow_status": d / "design",
              "flutter_check": d / "design"}
    for tool, r in results.items():                     # every result's record: beside its design, offline, chained
        p = Path(r["record"])
        assert p.parent == (beside[tool] / "records").resolve(), (tool, p)
        rec = json.loads(p.read_text())
        assert rec["tool"] == tool and rec["offline"] is True and rec["inputs_sha256"], (tool, rec["offline"])
    for f in {d / "records", d / "design" / "records"}:
        assert record.check(f)["intact"], record.check(f)
    return dict(network_tries=tried, seconds={k: v for k, v in seconds.items() if k != "import_step"},
                drag_N=a["drag_N"], first_mode_hz=bend, torsion_hz=tors, flutter_ms=fl["surfaces"]["wing"]["flutter_ms"],
                records=sorted(str(r["record"]) for r in results.values()))


if __name__ == "__main__":
    print(json.dumps(gate(Path(sys.argv[1]).resolve())))
