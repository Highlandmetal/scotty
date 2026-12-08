"""stress_and_modes against answers known exactly: a cantilever beam (beam theory) and NAFEMS LE1, the elliptic membrane
(NAFEMS, "The Standard NAFEMS Benchmarks", 1990: sigma yy at D is 92.7 MPa).

Both parts are made up from their published dimensions with gmsh (evals/cases/fea). LE1 is a quarter of the plate and half
its 100 mm thickness, held on its three symmetry planes, with 10 MPa pulling on the outer edge.
"""
import math
import shutil
from pathlib import Path

import pytest

from scotty import server

needs_uv = pytest.mark.skipif(shutil.which("uv") is None, reason="uv is not installed")
CASES = Path(__file__).parent / "cases" / "fea"
BEAM = str(CASES / "cantilever.step")                 # 200 x 20 x 10 mm along x, root at x = 0
E, RHO, L, B, H = 68900, 2.7e-9, 200, 20, 10          # 6061-T6 in N/mm2 and t/mm3
I = B * H ** 3 / 12
HELD = [{"box": [-1, -1, -1, 1, 99, 99]}]              # the root face, picked by its centre
TIP = {"box": [199, -1, -1, 201, 99, 99]}


@needs_uv
def test_a_cantilever_bends_and_rings_as_beam_theory_says():
    r = server.stress_and_modes(BEAM, "6061-T6", HELD, [dict(TIP, force_N=[0, 0, -100])], probes=[[100, 10, 10]])
    assert "error" not in r, r
    tip = 100 * L ** 3 / (3 * E * I) + 100 * L / (5 / 6 * E / 2.66 * B * H)     # bending + shear: 2.327 mm
    assert abs(-r["max_deflection_mm"]["xyz"][2] / tip - 1) < 0.03, r["max_deflection_mm"]
    assert abs(r["probes"][0]["stress_MPa"]["xx"] / (100 * 100 * H / 2 / I) - 1) < 0.03, r["probes"]   # 30 MPa mid-span
    f1 = 1.8751 ** 2 / (2 * math.pi) * math.sqrt(E * I / (RHO * B * H * L ** 4))  # 204 Hz, and twice that sideways
    m1, m2 = r["modes"][:2]
    assert m1["moves"] == "z" and abs(m1["hz"] / f1 - 1) < 0.03, r["modes"]
    assert m2["moves"] == "y" and abs(m2["hz"] / (2 * f1) - 1) < 0.03, r["modes"]
    assert r["peak_MPa"]["on_a_fixed_face"] and r["safety_factor"] > 4, r
    assert abs(r["mesh_check"]["change_pct"]["deflection"]) < 2, r["mesh_check"]


@needs_uv
def test_a_cantilever_under_50_g_sags_as_beam_theory_says():
    r = server.stress_and_modes(BEAM, "6061-T6", HELD, accel_g=[0, 0, -50], modes=0, mesh_check=False)
    w = RHO * B * H * 9810 * 50                                                  # N/mm along the beam
    assert abs(-r["max_deflection_mm"]["xyz"][2] / (w * L ** 4 / (8 * E * I)) - 1) < 0.03, r


@needs_uv
def test_nafems_le1():
    faces = server.part_faces(str(CASES / "nafems-le1-quarter.step"))["faces"]
    plane = lambda axis: [f["id"] for f in faces if f["kind"] == "plane" and abs(f["normal"][axis]) > 0.99
                          and abs(f["centre"][axis]) < 1]
    outer = [f["id"] for f in faces if f["kind"] != "plane" and math.hypot(*f["centre"][:2]) > 2500]
    r = server.stress_and_modes(str(CASES / "nafems-le1-quarter.step"),
                                dict(E_GPa=210, nu=0.3, density=7800, yield_MPa=1000),
                                [dict(faces=plane(0), dofs="x"), dict(faces=plane(1), dofs="y"), dict(faces=plane(2), dofs="z")],
                                [dict(faces=outer, pressure_MPa=-10)], modes=0, mesh_mm=50, probes=[[2000, 0, 0]])
    assert abs(r["probes"][0]["stress_MPa"]["yy"] / 92.7 - 1) < 0.02, r      # 92.68 at 50 mm, 92.76 at 30 mm
    assert not r["peak_MPa"]["on_a_fixed_face"], r                            # symmetry faces are not holds


def test_bad_inputs_are_refused_before_meshing():
    assert "fixed" in server.stress_and_modes(BEAM, "6061-T6", loads=[dict(TIP, force_N=[0, 0, -1])])["error"]
    assert "PETG" in server.stress_and_modes(BEAM, "unobtainium", HELD)["error"]
    assert "no file" in server.stress_and_modes("nope.step", "PLA", HELD)["error"]
