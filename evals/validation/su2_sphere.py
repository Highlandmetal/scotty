"""airflow_compressible (SU2 Euler on a gmsh tetrahedral mesh) through its own entry point, on a 100 mm sphere at
Mach 0.5, sea level, against exact results:
  the stagnation pressure at its nose, the isentropic Cp0 = 2 / (gamma M^2) ((1 + (gamma - 1) / 2 M^2)^(gamma /
  (gamma - 1)) - 1) = 1.0641;
  its pressure drag, zero in inviscid flow with no shock (d'Alembert; Mach 0.5 is under the sphere's critical Mach of
  0.56-0.57, Kaplan, NACA TN 762, 1940), so whatever the solver reads is its numerical error.
Four mesh levels from two runs, mesh=coarse (L/27 and L/40 on the surface) and mesh=fine (L/60 and L/90).
"""
import json
import math
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import err_pct, icosphere, save, wait  # noqa: E402

from scotty import cfd, server, su2  # noqa: E402

M = 0.5
CP0 = 2 / (1.4 * M ** 2) * ((1 + 0.2 * M ** 2) ** 3.5 - 1)


def main():
    t0 = time.time()
    work = Path(tempfile.mkdtemp(prefix="vv-su2-sphere-"))
    cfd.write_stl(work / "ball.stl", icosphere(50, 5))
    (work / "d.json").write_text(json.dumps(dict(name="sphere", parts=[dict(id="ball", mesh="ball.stl")])))
    area = math.pi * 0.05 ** 2
    levels = []
    for mesh in ("coarse", "fine"):
        t = time.time()
        r = server.airflow_compressible(str(work / "d.json"), M, mesh=mesh, where="local")
        assert "error" not in r, r
        s = wait(server.airflow_compressible_status, r["run_dir"])
        p, q = s["air"]["p_Pa"], s["air"]["q_Pa"]
        if "rented" in s:                                # its result and logs came back, not surface.csv: no stagnation pressure
            levels.append(dict(level=f"{mesh}/asked", cells=s["cells"], cp0=None, pressure_cd=round(s["pressure_drag_N"] / q / area, 5),
                               top_surface_mach=s["top_surface_mach"], iterations=s["settled"]["iterations"]))
        for tag in ("check", "asked") if "rented" not in s else ():
            case = Path(r["run_dir"]) / tag
            got = su2.read(case)
            S = su2.csv_rows(case / "surface.csv")
            p0 = max(0.4 * (x["Energy"] - 0.5 * (x["Momentum_x"] ** 2 + x["Momentum_y"] ** 2 + x["Momentum_z"] ** 2) / x["Density"]) for x in S)
            levels.append(dict(level=f"{mesh}/{tag}", cells=got["cells"], cp0=round((p0 - p) / q, 4),
                               pressure_cd=round(got["force"][0] / area, 5), top_surface_mach=got["top_mach"], iterations=got["iterations"]))
        levels[-1].update(minutes=round((time.time() - t) / 60, 1), findings=[f["code"] for f in s["findings"]])
        print(levels[-2:], flush=True)
    f = levels[-1]
    rows = [dict(quantity="pressure drag coefficient (exact: 0)", published=0, scotty=f["pressure_cd"], error_pct=None)]
    if f["cp0"] is not None:                             # a rented run brings back no surface.csv
        rows.insert(0, dict(quantity="stagnation pressure coefficient", published=round(CP0, 4), scotty=f["cp0"], error_pct=err_pct(f["cp0"], CP0)))
    save("su2_sphere", rows, t0, levels=levels)


if __name__ == "__main__":
    main()
