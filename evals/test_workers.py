"""Workers that run as plain scripts (python -I file.py, under uv, openEMS's Python or the CAD venv): no parent package,
so a relative import there crashes before any status is written."""
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

PKG = Path(__file__).resolve().parent.parent / "scotty"
# started with a file path: cfd.uv_python's callers, flight_sim/plane_sim's launches, crush and antenna's execv, cad's child
WORKERS = ["antenna", "cad", "cells", "cooling", "crush", "drop_sim", "duct", "fea", "fixed_wing", "flight_sim", "magnets", "plane_sim",
           "robot", "rocket", "rotor", "rotordyn", "step_import", "su2", "toolpaths", "turbojet"]


@pytest.mark.parametrize("name", WORKERS)
def test_worker_file_runs_as_a_plain_script(name, tmp_path):
    """Past its imports with no package: it may then stop for want of a job, gmsh or uv, but not on an import of its own."""
    env = dict(HOME=str(tmp_path), PATH=str(tmp_path), SYSTEMROOT=os.environ.get("SYSTEMROOT", ""))   # no uv: no fetches
    r = subprocess.run([sys.executable, "-I", str(PKG / f"{name}.py")], input="{}", capture_output=True, text=True,
                       cwd=tmp_path, env=env, timeout=120)
    out = r.stdout + r.stderr
    assert "relative import" not in out and "no known parent package" not in out, out[-2000:]
    assert "No module named 'scotty'" not in out, out[-2000:]


def test_crush_worker_writes_failed_as_a_plain_script(tmp_path, monkeypatch):
    """crush.work() loaded as a file (as uv runs it) gets to its own status: 'failed' here, as there is no OpenCourant."""
    monkeypatch.setenv("SCOTTY_OFFLINE", "1")
    monkeypatch.setenv("OPENCOURANT_PATH", str(tmp_path / "oc"))
    spec = importlib.util.spec_from_file_location("crush_plain", PKG / "crush.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    run = tmp_path / "run"
    run.mkdir()
    (run / "job.json").write_text("{}")
    mod.work(run)
    st = json.loads((run / "status.json").read_bytes())
    assert st["stage"] == "failed" and "OpenCourant" in st["error"], st
    assert not list(run.glob("*.tmp"))
