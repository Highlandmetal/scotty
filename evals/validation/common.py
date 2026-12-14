"""Shared by the validation cases: each case writes what it got to results/<case>.json, beside the published value.

The cases are plain scripts, not tests: pytest (testpaths = evals) only collects test_*.py, so none of them runs in the
default suite or in CI. Run one with `uv run python evals/validation/<case>.py`.
"""
import json
import platform
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).parent
RESULTS = HERE / "results"


def err_pct(got, want):
    return round(100 * (got / want - 1), 2)


def save(case: str, rows: list[dict], t0: float, **extra):
    """rows: [{quantity, published, scotty, error_pct, ...}]. Adds the runtime, the commit and the machine. A record
    belongs to the machine that first made it: a run on another kind of machine is kept under "machines", beside it."""
    RESULTS.mkdir(exist_ok=True)
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=HERE, capture_output=True, text=True).stdout.strip()
    out = dict(case=case, rows=rows, runtime_s=round(time.time() - t0, 1), commit=commit,
               machine=f"{platform.system()} {platform.machine()}", date=time.strftime("%Y-%m-%d"), **extra)
    path = RESULTS / f"{case}.json"
    old = json.loads(path.read_text()) if path.is_file() else {}
    if old.get("machine") not in (None, out["machine"]):     # another machine's record stays; this run goes beside it
        old.setdefault("machines", {})[out["machine"]] = {k: v for k, v in out.items() if k not in ("case", "machine")}
        out = old
    elif "machines" in old:
        out["machines"] = old["machines"]
    path.write_text(json.dumps(out, indent=1) + "\n")
    for r in rows:
        print(f"{case}: {r['quantity']}: published {r['published']}, Scotty {r['scotty']}, error {r.get('error_pct')} %")
    print(f"{case}: {round(time.time() - t0, 1)} s")
    return out


def icosphere(r, n=4):
    """A sphere of radius r as triangles: an icosahedron split n times, pushed out to r (as evals/test_airflow_compressible)."""
    import numpy as np
    t = (1 + 5 ** 0.5) / 2
    v = np.array([[-1, t, 0], [1, t, 0], [-1, -t, 0], [1, -t, 0], [0, -1, t], [0, 1, t], [0, -1, -t], [0, 1, -t],
                  [t, 0, -1], [t, 0, 1], [-t, 0, -1], [-t, 0, 1]], float)
    f = [[0, 11, 5], [0, 5, 1], [0, 1, 7], [0, 7, 10], [0, 10, 11], [1, 5, 9], [5, 11, 4], [11, 10, 2], [10, 7, 6],
         [7, 1, 8], [3, 9, 4], [3, 4, 2], [3, 2, 6], [3, 6, 8], [3, 8, 9], [4, 9, 5], [2, 4, 11], [6, 2, 10], [8, 6, 7], [9, 8, 1]]
    T = v[np.array(f)]
    for _ in range(n):
        a, b, c = T[:, 0], T[:, 1], T[:, 2]
        ab, bc, ca = (a + b) / 2, (b + c) / 2, (c + a) / 2
        T = np.concatenate([np.stack(x, 1) for x in ([a, ab, ca], [ab, b, bc], [ca, bc, c], [ab, bc, ca])])
    return T / np.linalg.norm(T, axis=2, keepdims=True) * r


def wait(status, run_dir, limit_s=3 * 3600, key="drag_N"):
    """Poll a background run's status until it has its result."""
    t0 = time.time()
    while key not in (s := status(run_dir)) and "error" not in s and time.time() - t0 < limit_s:
        time.sleep(10)
    if "error" in s or key not in s:
        raise RuntimeError(s)
    return s


def gmsh_step(body: str, path) -> str:
    """Build a STEP file with gmsh's OpenCascade kernel (the gmsh stress_and_modes uses), from code using `occ`."""
    import shutil
    from scotty import fea
    code = ("import sys, gmsh\ngmsh.initialize(); gmsh.option.setNumber('General.Terminal', 0)\n"
            "gmsh.option.setString('Geometry.OCCTargetUnit', 'MM')\nocc = gmsh.model.occ\n" + body +
            "\nocc.synchronize(); gmsh.write(sys.argv[1])\n")
    subprocess.run([shutil.which("uv"), "run", "--no-project", "--quiet", "--with", fea.PKGS[0], "python", "-c", code, str(path)],
                   check=True, timeout=600)
    return str(path)


def from_tests():
    """Let a case reuse the benchmark data and builders already in evals/test_*.py, so the two never drift apart."""
    sys.path.insert(0, str(HERE.parent))
