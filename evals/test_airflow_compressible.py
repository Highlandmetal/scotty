"""Compressible airflow (SU2 Euler on a gmsh mesh) against published numbers. The solver runs fetch SU2's release build
into ~/.cache/scotty/su2 and gmsh through uv the first time, as a user's first run does."""
import json
import math
import shutil
import subprocess
import time

import numpy as np
import pytest

from scotty import cfd, su2

need_su2 = pytest.mark.skipif(not su2.build() or not shutil.which("uv"), reason="no SU2 release build here, or no uv")


def test_standard_air():
    T, p, rho, a, mu = su2.isa(0)
    assert (T, round(p), round(rho, 3), round(a, 1)) == (288.15, 101325, 1.225, 340.3)
    T, p, rho, a, mu = su2.isa(11000)
    assert abs(T - 216.65) < 0.01 and abs(p - 22632) < 5 and abs(mu - 1.422e-5) < 2e-8


def test_bad_input(tmp_path):
    (tmp_path / "d.json").write_text(json.dumps(dict(parts=[dict(id="a", box=[1, 1, 1])])))
    d = str(tmp_path / "d.json")
    assert "no design" in su2.start(dict(design=str(tmp_path / "x.json"), mach=0.6))["error"]
    assert "mach" in su2.start(dict(design=d, mach=0.05))["error"]
    assert "mesh" in su2.start(dict(design=d, mach=0.6, mesh="huge"))["error"]
    assert "along each other" in su2.start(dict(design=d, mach=0.6, forward=[0, 0, 1]))["error"]
    assert "leave_out" in su2.start(dict(design=d, mach=0.6, leave_out=["b"]))["error"]
    assert "airflow_run" in su2.start(dict(design=d, mach=0.6, airflow_run=str(tmp_path)))["error"]


NACA = """
import math, gmsh, sys
gmsh.initialize(); gmsh.option.setNumber("General.Terminal", 0)
a = math.radians(1.25)
def y(x): return 0.6 * (0.2969 * math.sqrt(x) - 0.1260 * x - 0.3516 * x**2 + 0.2843 * x**3 - 0.1036 * x**4)
xs = [(1 - math.cos(math.pi * i / 240)) / 2 for i in range(241)]
up = [(x, y(x)) for x in xs[::-1]] + [(x, -y(x)) for x in xs[1:-1]]      # TE, upper surface, LE, lower surface
geo = gmsh.model.geo
pts = [geo.addPoint(x * math.cos(a) + yy * math.sin(a), -x * math.sin(a) + yy * math.cos(a), 0, 0.002 if x < 0.05 or x > 0.95 else 0.005)
       for x, yy in up]
foil = geo.addCurveLoop([geo.addSpline(pts[:241]), geo.addSpline(pts[240:] + [pts[0]])])
R = 100
c = geo.addPoint(0.5, 0, 0, 8)
q = [geo.addPoint(0.5 + R * math.cos(t), R * math.sin(t), 0, 8) for t in (0, math.pi / 2, math.pi, 3 * math.pi / 2)]
far = geo.addCurveLoop([geo.addCircleArc(q[i], c, q[(i + 1) % 4]) for i in range(4)])
s = geo.addPlaneSurface([far, foil])
geo.synchronize()
f = gmsh.model.mesh.field
d = f.add("Distance"); f.setNumbers(d, "CurvesList", [1, 2]); f.setNumber(d, "Sampling", 400)
m = f.add("MathEval"); f.setString(m, "F", f"Min(0.002 + 0.1*F{d}, 8)")
f.setAsBackgroundMesh(m)
gmsh.option.setNumber("Mesh.MeshSizeExtendFromBoundary", 0)
gmsh.model.addPhysicalGroup(1, [1, 2], name="airfoil")
gmsh.model.addPhysicalGroup(1, [b for b in range(3, 7)], name="farfield")
gmsh.model.addPhysicalGroup(2, [s], name="air")
gmsh.model.mesh.generate(2)
gmsh.write(sys.argv[1])
"""


@need_su2
def test_naca0012_transonic(tmp_path):
    """NACA 0012 (closed trailing edge) at Mach 0.8 and 1.25 degrees, Euler: the shock on the upper surface sets the
    drag. Reference CL 0.3529, CD 0.02275 (adaptive hp, the 1st High-Order CFD Workshop's case C1.2, RWTH Aachen:
    www1.grc.nasa.gov/wp-content/uploads/C1.2_Aachen.pdf). This checks SU2's settings as the tool writes them."""
    (tmp_path / "naca.py").write_text(NACA)
    subprocess.run([shutil.which("uv"), "run", "--no-project", "--quiet", "--python", "3.12", "--with", su2.GMSH[0], "python",
                    str(tmp_path / "naca.py"), str(tmp_path / "mesh.su2")], check=True, timeout=600)
    exe, note = su2.su2_cfd()
    assert exe, note
    su2.config(tmp_path, ["airfoil"], 0.8, 273.15, 101325, 4000)
    t0 = time.time()
    su2.solve(exe, tmp_path, cfd.default_cores())
    H = su2.history(tmp_path)
    cl, cd = np.mean([h["CL"] for h in H[-50:]]), np.mean([h["CD"] for h in H[-50:]])
    print(f"NACA 0012: CL {cl:.4f} CD {cd:.5f} in {len(H)} iterations, {time.time() - t0:.0f} s")
    assert abs(cl / 0.3529 - 1) < 0.05, (cl, cd)
    assert abs(cd / 0.02275 - 1) < 0.08, (cl, cd)


def icosphere(r, n=4):
    """A sphere of radius r as triangles: an icosahedron split n times, pushed out to r."""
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


def wait(run_dir):
    t0 = time.time()
    while "drag_N" not in (s := su2.status(run_dir)) and "error" not in s and time.time() - t0 < 3600:
        time.sleep(3)
    assert "error" not in s, s
    return s


@need_su2
def test_a_sphere_either_side_of_its_critical_mach(tmp_path):
    """A 100 mm sphere, coarse mesh. Its critical Mach is 0.562 (Wallerstein & Keshet, J. Fluid Mech. 2022; Kaplan's
    0.57 in NACA TN 762): at 0.5 the air on it stays subsonic and the inviscid pressure drag is nearly nothing
    (d'Alembert); at 0.65 a supersonic pocket ends in a shock and the pressure drag rises. The front's stagnation
    pressure against the isentropic one. A battery sealed inside drops out of the air; an airflow run compares."""
    cfd.write_stl(tmp_path / "ball.stl", icosphere(50))
    (tmp_path / "d.json").write_text(json.dumps(dict(name="ball", parts=[
        dict(id="ball", mesh="ball.stl"), dict(id="battery", box=[30, 20, 10])])))
    (tmp_path / "of").mkdir()
    (tmp_path / "of" / "result.json").write_text(json.dumps(dict(mach=0.06, cda_m2=0.0037)))   # Cd 0.47, as RANS reads it
    runs = {m: su2.start(dict(design=str(tmp_path / "d.json"), mach=m, mesh="coarse", where="local", cores=2,
                              run_dir=str(tmp_path / f"M{m}"), airflow_run=str(tmp_path / "of") if m == 0.5 else None))
            for m in (0.5, 0.65)}
    assert all("error" not in r for r in runs.values()), runs
    lo, hi = (wait(r["run_dir"]) for r in runs.values())
    area = math.pi * 0.05 ** 2
    cdp = [s["pressure_drag_N"] / s["air"]["q_Pa"] / area for s in (lo, hi)]
    print(f"sphere: top Mach {lo['top_surface_mach']} at 0.5, {hi['top_surface_mach']} at 0.65; pressure Cd {cdp[0]:.4f}, "
          f"{cdp[1]:.4f}; {lo['cells']} cells, {lo['minutes']} and {hi['minutes']} min")
    assert lo["top_surface_mach"] < 1 < hi["top_surface_mach"], (lo, hi)
    assert "shock" not in {f["code"] for f in lo["findings"]} and "shock" in {f["code"] for f in hi["findings"]}
    assert abs(cdp[0]) < 0.02 and cdp[1] > cdp[0] + 0.01, cdp
    qa = lo["air"]["q_Pa"] * area                                          # a coarse mesh is not quite round: 1 % of q·A
    assert abs(lo["lift_N"]) < 0.01 * qa and abs(lo["side_N"]) < 0.01 * qa, lo
    assert [p["part"] for p in lo["parts"]] == ["ball"] and any("battery" in n for n in lo["notes"]), lo
    assert abs(lo["parts"][0]["wetted_m2"] / (4 * area) - 1) < 0.01, lo["parts"]
    assert lo["vs_airflow"]["ratio"] == round(lo["cda_m2"] / 0.0037, 3), lo["vs_airflow"]
    S = su2.csv_rows(tmp_path / "M0.5" / "asked" / "surface.csv")
    p = max(0.4 * (s["Energy"] - 0.5 * (s["Momentum_x"] ** 2 + s["Momentum_y"] ** 2 + s["Momentum_z"] ** 2) / s["Density"]) for s in S)
    cp0 = 2 / (1.4 * 0.25) * ((1 + 0.2 * 0.25) ** 3.5 - 1)              # 1.0641
    assert abs((p - lo["air"]["p_Pa"]) / lo["air"]["q_Pa"] / cp0 - 1) < 0.05, p
