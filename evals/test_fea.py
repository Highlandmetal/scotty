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
    assert "findings" not in r, r
    assert abs(r["mesh_check"]["change_pct"]["deflection"]) < 2, r["mesh_check"]
    ext = r["mesh_check"]["extrapolated"]                                       # Richardson from the two meshes, and its band
    assert abs(ext["deflection"]["extrapolated"] / tip - 1) < 0.03 and ext["deflection"]["band_pct"] < 5, ext
    assert abs(ext["first_mode"]["extrapolated"] / f1 - 1) < 0.03, ext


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


@needs_uv
def test_a_tip_mass_and_a_free_beam_ring_as_beam_theory_says():
    """A 50 g motor-like mass on the tip (the exact root of the tip-mass frequency equation), and the same beam free."""
    mu = 50e-6 / (RHO * B * H * L)
    g = lambda x: 1 + math.cos(x) * math.cosh(x) + mu * x * (math.cos(x) * math.sinh(x) - math.sin(x) * math.cosh(x))
    a, b = 0.5, 1.8751
    for _ in range(60):
        a, b = (a, (a + b) / 2) if g(a) * g((a + b) / 2) <= 0 else ((a + b) / 2, b)
    beam = math.sqrt(E * I / (RHO * B * H * L ** 4)) / (2 * math.pi)
    r = server.stress_and_modes(BEAM, "6061-T6", HELD, masses=[dict(TIP, mass_g=50)], modes=1, mesh_check=False)
    assert abs(r["modes"][0]["hz"] / (a ** 2 * beam) - 1) < 0.02, r["modes"]                 # 120.0 Hz
    free = server.stress_and_modes(BEAM, "6061-T6", modes=1, mesh_check=False)["modes"][0]
    assert free["moves"] == "z" and abs(free["hz"] / (4.7300 ** 2 * beam) - 1) < 0.02, free   # 1298 Hz, rigid modes left out


@needs_uv
def test_a_spinning_disc_on_a_beam_splits_its_modes_as_the_exact_model_does():
    """A 50 g disc (Ip 22500, tilt 11250 g mm2) on a nearly massless beam's tip, spinning about the beam's axis, against
    the exact 4-degree-of-freedom model: the tip's stiffness from beam theory, the disc's mass, tilt inertia and spin."""
    import numpy as np
    m, It, Ip = 50e-6, 11250e-6, 22500e-6

    def exact(rpm):
        kp = lambda EI, s: np.linalg.inv(np.array([[L ** 3 / 3, s * L ** 2 / 2], [s * L ** 2 / 2, L]]) / EI)
        K = np.zeros((4, 4))
        K[:2, :2], K[2:, 2:] = kp(E * H * B ** 3 / 12, 1), kp(E * I, -1)          # [v, tilt z, w, tilt y]
        G = np.zeros((4, 4))
        G[3, 1], G[1, 3] = Ip * rpm * math.pi / 30, -Ip * rpm * math.pi / 30
        M = np.diag([m, It, m, It])
        im = np.linalg.eigvals(np.block([[np.zeros((4, 4)), np.eye(4)], [-np.linalg.solve(M, K), -np.linalg.solve(M, G)]])).imag
        return np.sort(im[im > 0]) / (2 * math.pi)
    r = server.stress_and_modes(BEAM, dict(E_GPa=68.9, nu=0.33, density=1, yield_MPa=276), HELD, modes=6, mesh_check=False,
                                masses=[dict(TIP, mass_g=50, inertia_g_mm2=[22500, 11250, 11250], spin_axis=[1, 0, 0],
                                             spin_ip_g_mm2=22500)])
    bending = [0, 1, 3, 4]                                                          # mode 3 is the disc twisting the beam
    rest = np.array(server.vibration_check(r["modes"], 1, 30000, rotors=r["rotors"])["hz_at_hover"])[bending]
    fast = np.array(server.vibration_check(r["modes"], 24000, 30000, rotors=r["rotors"])["hz_at_hover"])[bending]
    assert np.all(abs(fast / exact(24000) - 1) < 0.015), (fast, exact(24000))
    assert np.all(abs((fast - rest) - (exact(24000) - exact(0)))[2:] < 0.1 * abs(exact(24000) - exact(0))[2:]), (fast - rest)


@needs_uv
def test_a_beam_in_two_bonded_pieces_bends_and_rings_as_one():
    load = [dict(TIP, force_N=[0, 0, -100])]
    one = server.stress_and_modes(BEAM, "6061-T6", HELD, load, modes=2, mesh_check=False)
    two = server.stress_and_modes(str(CASES / "split-beam.step"), "6061-T6", HELD, load, modes=2, mesh_check=False)
    assert two["joints"] == [dict(solids=[1, 2], kind="bonded")], two
    assert abs(two["max_deflection_mm"]["value"] / one["max_deflection_mm"]["value"] - 1) < 0.01, (one, two)
    assert all(abs(a["hz"] / b["hz"] - 1) < 0.01 for a, b in zip(one["modes"], two["modes"])), (one["modes"], two["modes"])


@needs_uv
def test_part_faces_gives_a_holes_radius_and_axis():
    """The M4 clearance hole (Ø4.5) through both blocks. gmsh signs a cylinder's curvature, so 1/r can come back as
    either principal curvature: until 11 Dec 2026 every cylinder read radius inf and a tangent for its axis."""
    holes = [f for f in server.part_faces(str(CASES / "bolted-blocks.step"))["faces"] if f["kind"] == "cylinder"]
    assert [(f["radius_mm"], f["axis"]) for f in holes] == [(2.25, [0, 0, 1])] * 2, holes


def test_a_face_wholly_on_a_bigger_face_is_found_touching(tmp_path):
    """A pad on a plate's top and an end plate over the plate's end (edges shared): each common is all of the smaller
    face, which gmsh hands back only in its map; both joints were missed and the parts left loose."""
    make = tmp_path / "make.py"
    make.write_text("import sys, gmsh\ngmsh.initialize()\no = gmsh.model.occ\no.addBox(0, 0, 0, 100, 100, 10)\n"
                    "o.addBox(20, 20, 10, 30, 30, 5)\no.addBox(100, 0, -10, 3, 100, 30)\no.synchronize()\ngmsh.write(sys.argv[1])\n")
    step = tmp_path / "pads.step"
    __import__("subprocess").run(["uv", "run", "--no-project", "--quiet", "--with", "gmsh==4.15.2", "python", "-I", str(make),
                                  str(step)], check=True, capture_output=True)
    faces = server.part_faces(str(step))
    assert [(t["solids"], t["area_mm2"]) for t in faces["touching"]] == [([1, 2], 900.0), ([1, 3], 1000.0)], faces["touching"]


@needs_uv
def test_a_bolted_joint_holds_its_preload_carries_its_shear_and_all_of_a_load_that_opens_it():
    """Two 30 x 30 x 5 mm blocks and an M4 at 2000 N, the lower block held by its sides. With no friction the bolt
    carries all of a sideways load; pulled apart at three times the preload the joint opens and the bolt carries the
    whole pull. Both follow from balancing the top block's forces, whatever the mesh."""
    blocks = str(CASES / "bolted-blocks.step")
    faces = server.part_faces(blocks)
    assert [(t["solids"], t["area_mm2"]) for t in faces["touching"]] == [([1, 2], 884.1)], faces["touching"]   # 900 - the hole
    sides = lambda v: [f["id"] for f in faces["faces"] if f["solid"] == v and f["kind"] == "plane" and abs(f["normal"][2]) < 0.1]
    bolt = [dict(at=[15, 15, 5], axis=[0, 0, -1], size="M4", preload_N=2000)]
    held = [dict(faces=sides(2))]
    r = server.stress_and_modes(blocks, "6061-T6", held, [dict(faces=sides(1), force_N=[500, 0, 0])], modes=3, mesh_mm=2,
                                mesh_check=False, bolts=bolt)
    b = r["bolts"][0]
    assert abs(b["force_N"] / 2000 - 1) < 0.01 and abs(b["shear_N"] / 500 - 1) < 0.01 and not b["friction_holds"], b
    assert r["joints"] == [dict(solids=[1, 2], kind="contact")] and b["clamps"] == [1, 2] and b["grip_mm"] == 10, r
    assert r["loose_modes"] >= 1 and r["modes"][0]["hz"] > 5000, r["modes"]  # the top block turning on its one bolt is left out
    r = server.stress_and_modes(blocks, "6061-T6", held, [dict(box=[-1, -1, 4.9, 31, 31, 5.1], force_N=[0, 0, 6000])],
                                modes=0, mesh_mm=2, mesh_check=False, bolts=bolt)
    pulled = r["bolts"][0]
    assert [f["code"] for f in r["findings"]][-1] == "bolt_yields" and r["findings"][-1]["level"] == "safety", r["findings"]
    assert abs(pulled["force_N"] / 6000 - 1) < 0.005 and pulled["safety_factor"] < 1, pulled      # 683 MPa on 8.8


def test_full_throttle_rpm_balances_the_motor_and_the_prop():
    from scotty import fea
    rpm, amps = fea.full_throttle(1950, 21.6, 0.06, 1.2, 13000, 50)              # a 1950 KV motor on 6S, 50 W at 13000
    kt, w = 60 / (2 * math.pi * 1950), rpm * math.pi / 30
    assert abs(kt * (amps - 1.2) - 50 / (13000 * math.pi / 30) ** 3 * w ** 2) < 1e-9 and abs(21.6 - amps * 0.06 - kt * w) < 1e-9
    assert 0.8 * 1950 * 21.6 < rpm < 1950 * 21.6 and 20 < amps < 80, (rpm, amps)   # 35500 rpm, 57 A
    r = server.vibration_check([300], 13000, motor=dict(kv=1950, volts=21.6, rm_ohm=0.06, i0_a=1.2), hover_shaft_W=50)
    assert r["full_rpm"] == round(rpm) and "tachometer" in r["notes"][0], r


def test_vibration_check_finds_a_mode_on_an_order_in_hover(tmp_path):
    r = server.vibration_check([{"hz": 205.1}, 406.8], hover_rpm=6000, full_rpm=15000, blades=3, plot=str(tmp_path / "c.svg"))
    hover = [c for c in r["crossings"] if c["band"] == "hover"]
    assert [(c["mode"], c["order"], c["rpm"]) for c in hover] == [(1, "2P", 6153)], r["crossings"]
    assert [f["level"] for f in r["findings"]] == ["improve", "function", "improve"], r["findings"]
    assert r["hover_margin_pct"][0] == 2.6 and (tmp_path / "c.svg").read_text().startswith("<svg"), r
    assert server.vibration_check([300], hover_rpm=6000, full_rpm=8000, blades=2)["findings"] == []   # 2P at 9000: clear


def test_a_small_mesh_is_solved_on_one_core_and_a_big_one_on_a_few(monkeypatch):
    from scotty import fea
    monkeypatch.delenv("SCOTTY_CORES", raising=False)
    monkeypatch.setattr(fea.os, "cpu_count", lambda: 10)
    assert [fea.threads(n) for n in (5_000, 14_999, 15_000, 100_000)] == ["1", "1", "4", "4"]
    assert fea.threads(5_000, nonlinear=True) == "4"                          # a bolted joint solves its mesh over and over
    monkeypatch.setattr(fea.os, "cpu_count", lambda: 2)
    assert fea.threads(100_000) == "2"
    monkeypatch.setenv("SCOTTY_CORES", "6")
    assert fea.threads(5_000) == fea.threads(100_000) == "6"


def test_bad_inputs_are_refused_before_meshing():
    assert "fixed" in server.stress_and_modes(BEAM, "6061-T6", loads=[dict(TIP, force_N=[0, 0, -1])])["error"]
    assert "PETG" in server.stress_and_modes(BEAM, "unobtainium", HELD)["error"]
    assert "no file" in server.stress_and_modes("nope.step", "PLA", HELD)["error"]
    assert "preload_N" in server.stress_and_modes(BEAM, "PLA", HELD, bolts=[dict(at=[0, 0, 0], axis=[0, 0, 1], size="M4")])["error"]
    assert "M10" in server.stress_and_modes(BEAM, "PLA", HELD, bolts=[dict(at=[0, 0, 0], axis=[0, 0, 1], size="M7")])["error"]
