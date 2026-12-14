"""airflow (OpenFOAM, RANS k-omega SST) on a smooth sphere, 100 mm at 20 m/s (Re 1.3e5), against the standard
drag curve: Cd about 0.47 in the subcritical range 1e4 < Re < 2e5 (Achenbach, J. Fluid Mech. 54, 1972; Hoerner,
Fluid-Dynamic Drag, 1965). Four mesh levels from two runs: mesh=coarse (levels 4-5 and 5-6) and mesh=fine (6-7 and 7-8).

Fully turbulent RANS is known to place a sphere's laminar separation poorly, so this case measures that error; nothing is
tuned. `airflow_sphere.py transition` runs it with transition: true (Langtry-Menter, the wall resolved) and saves
results/airflow_sphere_transition.json; `coarse` or `fine` after it runs that mesh only.
"""
import json
import math
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import err_pct, icosphere, save, wait  # noqa: E402

from scotty import cfd, server  # noqa: E402

D, V, CD = 0.1, 20.0, 0.47


def main():
    t0 = time.time()
    work = Path(tempfile.mkdtemp(prefix="vv-sphere-"))
    cfd.write_stl(work / "ball.stl", icosphere(D * 500, 5))
    (work / "d.json").write_text(json.dumps(dict(name="sphere", parts=[dict(id="ball", mesh="ball.stl")])))
    area = math.pi * D ** 2 / 4
    tr = "transition" in sys.argv[1:]
    meshes = [m for m in ("coarse", "fine") if m in sys.argv[1:]] or ["coarse", "fine"]
    levels = []
    for mesh in meshes:
        t = time.time()
        r = server.airflow(str(work / "d.json"), V, mesh=mesh, where="local", cores=8, transition=tr, fresh=True)
        assert "error" not in r, r
        s = wait(server.airflow_status, r["run_dir"])
        run = Path(r["run_dir"])
        if not (run / "asked").is_dir():                 # a rented run: its result came back, not the solver's folders
            levels.append(dict(level=f"{mesh}/asked", cells=s["cells"], cd=round(s["drag_N"] / (0.5 * 1.225 * V ** 2 * area), 4),
                               iterations=s["settled"]["iterations"], drag_spread_pct=s["settled"]["drag_spread_pct"],
                               coarse_cells=s["mesh_check"]["coarse_cells"], drag_change_pct=s["mesh_check"]["change_pct"]["drag"]))
        for tag in ("check", "asked") if (run / "asked").is_dir() else ():
            got = cfd.read(json.loads((run / "job.json").read_text()) | {"run": str(run)}, run / tag)
            levels.append(dict(level=f"{mesh}/{tag}", cells=got["cells"], cd=round(float(got["force"][0]) / (0.5 * 1.225 * V ** 2 * area), 4),
                               iterations=got["iterations"], drag_spread_pct=round(got["spread_pct"], 2)))
        levels[-1].update(minutes=round((time.time() - t) / 60, 1), y_plus=s.get("y_plus"), settled=s.get("settled"),
                          findings=[f["code"] for f in s.get("findings", [])])
        print(levels[-2:], flush=True)
    cd = levels[-1]["cd"]
    rows = [dict(quantity="Cd (finest mesh)", published=CD, scotty=cd, error_pct=err_pct(cd, CD))]
    save("airflow_sphere" + ("_transition" if tr else ""), rows, t0, levels=levels, re=round(V * D / 1.5e-5), transition=tr)


if __name__ == "__main__":
    main()
