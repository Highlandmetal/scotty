"""SU2's Euler settings as airflow_compressible writes them (su2.config, su2.solve), on a NACA 0012 in 2D, against the
1st International Workshop on High-Order CFD Methods, case C1.2 (Balan, May & Woopen, RWTH Aachen, adaptive hp
reference: www1.grc.nasa.gov/wp-content/uploads/C1.2_Aachen.pdf):
  subsonic, Mach 0.5 at 2 deg: CL 0.2864086, CD 4.66e-6 (nothing: inviscid and shock-free);
  transonic, Mach 0.8 at 1.25 deg: CL 0.3529140, CD 0.02274636 (the shocks' wave drag).
The airfoil (closed trailing edge, as the workshop defines it) is turned by the angle; far field a circle of 100 chords
(the reference's is 1000; one run each at 1000 shows what that costs). The tool's own entry point meshes 3D bodies, so
this 2D case drives its SU2 settings directly. Three or four meshes: the surface cell and the growth away from it halved
each level (0.35 is the fourth).
"""
import math
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from common import err_pct, save  # noqa: E402

from scotty import cfd, su2  # noqa: E402

MESH = """
import math, gmsh, sys
f, alpha, R, out = float(sys.argv[1]), math.radians(float(sys.argv[2])), float(sys.argv[3]), sys.argv[4]
gmsh.initialize(); gmsh.option.setNumber("General.Terminal", 0)
def y(x): return 0.6 * (0.2969 * math.sqrt(x) - 0.1260 * x - 0.3516 * x**2 + 0.2843 * x**3 - 0.1036 * x**4)
n = round(240 / f)
xs = [(1 - math.cos(math.pi * i / n)) / 2 for i in range(n + 1)]
up = [(x, y(x)) for x in xs[::-1]] + [(x, -y(x)) for x in xs[1:-1]]
geo = gmsh.model.geo
pts = [geo.addPoint(x * math.cos(alpha) + yy * math.sin(alpha), -x * math.sin(alpha) + yy * math.cos(alpha), 0,
                    f * (0.002 if x < 0.05 or x > 0.95 else 0.005)) for x, yy in up]
foil = geo.addCurveLoop([geo.addSpline(pts[:n + 1]), geo.addSpline(pts[n:] + [pts[0]])])
c = geo.addPoint(0.5, 0, 0, R / 12.5)
q = [geo.addPoint(0.5 + R * math.cos(t), R * math.sin(t), 0, R / 12.5) for t in (0, math.pi / 2, math.pi, 3 * math.pi / 2)]
far = geo.addCurveLoop([geo.addCircleArc(q[i], c, q[(i + 1) % 4]) for i in range(4)])
s = geo.addPlaneSurface([far, foil])
geo.synchronize()
fd = gmsh.model.mesh.field
d = fd.add("Distance"); fd.setNumbers(d, "CurvesList", [1, 2]); fd.setNumber(d, "Sampling", 400)
m = fd.add("MathEval"); fd.setString(m, "F", f"Min({f} * (0.002 + 0.1*F{d}), {R / 12.5})")
fd.setAsBackgroundMesh(m)
gmsh.option.setNumber("Mesh.MeshSizeExtendFromBoundary", 0)
gmsh.model.addPhysicalGroup(1, [1, 2], name="airfoil")
gmsh.model.addPhysicalGroup(1, list(range(3, 7)), name="farfield")
gmsh.model.addPhysicalGroup(2, [s], name="air")
gmsh.model.mesh.generate(2)
print(len(gmsh.model.mesh.getElements(2)[1][0]))
gmsh.write(out)
"""
# (size factor, far-field radius in chords): three levels on 100 chords for both; the subsonic lift also a fourth
# level, and its finest-but-one mesh again with the reference's 1000 chords, to separate the far field from the mesh
CASES = [dict(name="subsonic", mach=0.5, alpha=2.0, cl=0.2864086, cd=4.66427e-6, runs=[(2, 100), (1, 100), (0.5, 100), (0.35, 100), (0.5, 1000)]),
         dict(name="transonic", mach=0.8, alpha=1.25, cl=0.3529140, cd=0.02274636, runs=[(2, 100), (1, 100), (0.5, 100), (0.5, 1000)])]


def main(only=None):
    """only: [(case name, size factor, far chords)] to re-run a few, merged into the saved levels."""
    t0 = time.time()
    exe, note = su2.su2_cfd()
    assert exe, note
    levels, rows = [], []
    for c in CASES:
        for f, R in c["runs"]:
            if only is not None and (c["name"], f, R) not in only:
                continue
            t = time.time()
            case = Path(tempfile.mkdtemp(prefix="vv-naca-"))
            (case / "mesh.py").write_text(MESH)
            cells = int(subprocess.run([shutil.which("uv"), "run", "--no-project", "--quiet", "--python", "3.12", "--with", su2.GMSH[0],
                                        "python", str(case / "mesh.py"), str(f), str(c["alpha"]), str(R), str(case / "mesh.su2")],
                                       check=True, timeout=1200, capture_output=True, text=True).stdout.split()[-1])
            su2.config(case, ["airfoil"], c["mach"], 273.15, 101325, 4000)
            su2.solve(exe, case, cfd.default_cores())
            H = su2.history(case)
            cl, cd = (float(np.mean([h[k] for h in H[-50:]])) for k in ("CL", "CD"))
            levels.append(dict(case=c["name"], size_factor=f, far_chords=R, cells=cells, iterations=len(H), rms_rho=round(H[-1]["rms[Rho]"], 2),
                               cl=round(cl, 5), cd=round(cd, 6), seconds=round(time.time() - t, 1)))
            print(levels[-1], flush=True)
        fine = min((x for x in levels if x["case"] == c["name"] and x["far_chords"] == 100), key=lambda x: x["size_factor"])
        rows.append(dict(quantity=f"{c['name']} M{c['mach']} {c['alpha']} deg: CL", published=c["cl"], scotty=fine["cl"],
                         error_pct=err_pct(fine["cl"], c["cl"])))
        rows.append(dict(quantity=f"{c['name']} M{c['mach']} {c['alpha']} deg: CD", published=c["cd"], scotty=fine["cd"],
                         error_pct=err_pct(fine["cd"], c["cd"]) if c["cd"] > 1e-4 else None))
    save("su2_naca0012", rows, t0, levels=levels, su2=note)


if __name__ == "__main__":
    main()
