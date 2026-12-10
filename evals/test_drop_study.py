"""The drop study (MuJoCo) against hand answers, on made-up boxes with their assembly written by hand (no Blender)."""
import json
import math

import numpy as np

from scotty import drop_sim

V = math.sqrt(2 * 9.81 * 2.0)


def study(tmp_path, parts, where, **spec):
    (tmp_path / "assembly").mkdir()
    (tmp_path / "design.json").write_text(json.dumps(dict(name="t", parts=parts)))
    (tmp_path / "assembly" / "assembly.json").write_text(json.dumps(dict(parts=where)))
    r = drop_sim.run(dict(spec, design=str(tmp_path / "design.json")))
    assert "error" not in r, r
    return r


def box(lo, hi):
    return dict(at=[(a + b) / 2 for a, b in zip(lo, hi)], lo=list(lo), hi=list(hi))


def test_a_box_flat_on_a_rigid_floor_and_the_pack_it_carries(tmp_path):
    """700 g flat on its belly at 2000 N/mm, undamped: F = v sqrt(K m), 7,412 N; half and twice K move it by sqrt 2.
    The 200 g pack held by 50 N lets go."""
    r = study(tmp_path, [dict(id="body", mass_g=500, drop=dict(k_n_mm=2000, zeta=0)),
                         dict(id="pack", mass_g=200, held_by=[dict(to="body", strength_n=50)])],
              dict(body=box((-50, -30, -20), (50, 30, 20)), pack=box((-20, -15, -10), (20, 15, 10))),
              grounds=["rigid"], attitudes=[dict(down=[0, 0, -1])])
    want = V * math.sqrt(2e6 * 0.7)
    assert abs(r["runs"][0]["ground_n"] / want - 1) < 0.005, (r["runs"], want)
    assert r["stiffness_spread"]["ground_force_x"] == [0.71, 1.41], r["stiffness_spread"]
    assert r["joints"][0]["sf"] < 0.05 and "joint_breaks" in [f["code"] for f in r["findings"]], r["joints"]


def test_an_edge_hit_turns_the_bar_and_slides(tmp_path):
    """1 kg bar 200 x 20 x 20 landing on its end's lower edge at 45 degrees, 600 N/mm, mu 0.3. The edge would need
    0.53 of friction to stick, so it slides the whole hit: m_eff = 1 / (W_nn - mu |W_tn|) = 0.568 kg, the push on the
    ground sqrt(1 + mu^2) v sqrt(K m_eff) = 3,816 N."""
    r = study(tmp_path, [dict(id="bar", mass_g=1000, drop=dict(k_n_mm=600, zeta=0))],
              dict(bar=box((-100, -10, -10), (100, 10, 10))), grounds=["rigid"], attitudes=[dict(down=[-1, 0, -1])])
    inertia = np.diag([0.02 ** 2 + 0.02 ** 2, 0.2 ** 2 + 0.02 ** 2, 0.2 ** 2 + 0.02 ** 2]) / 12
    c = np.array([-0.1, 0, -0.01])
    cx = np.array([[0, -c[2], c[1]], [c[2], 0, -c[0]], [-c[1], c[0], 0]])
    w = np.eye(3) - cx @ np.linalg.inv(inertia) @ cx
    n, t = np.array([1, 0, 1]) / math.sqrt(2), np.array([1, 0, -1]) / math.sqrt(2)
    assert abs(t @ w @ n) / (t @ w @ t) > 0.3
    want = math.sqrt(1.09) * V * math.sqrt(6e5 / (n @ w @ n - 0.3 * abs(t @ w @ n)))
    assert abs(r["runs"][0]["ground_n"] / want - 1) < 0.015, (r["runs"], want)


def test_turf_gives_way_at_its_yield(tmp_path):
    """5 kg slab flat on turf: the soil yields at 0.5 MPa under the 100 x 60 mm face, 3,000 N, however deep it sinks
    (its walls don't bear)."""
    r = study(tmp_path, [dict(id="slab", mass_g=5000, drop=dict(k_n_mm=2000, zeta=0))],
              dict(slab=box((-50, -30, -20), (50, 30, 20))), grounds=["turf"], attitudes=[dict(down=[0, 0, -1])])
    assert abs(r["runs"][0]["ground_n"] - 3000) < 30, r["runs"]


def test_shock_response():
    """A 2 ms half sine of 1,000 m/s2: a stiff mount feels the pulse, one near 0.8 / T rings up (1.77 undamped, less at
    5 %), a soft one hardly moves."""
    dt, T = 1e-5, 2e-3
    t = np.arange(0, 0.02, dt)
    acc = np.zeros((len(t), 3))
    acc[:, 2] = np.where(t < T, 1000 * np.sin(math.pi * t / T), 0)
    assert abs(drop_sim.srs(acc, dt, 20000) / 1000 - 1) < 0.02
    assert 1.5 < drop_sim.srs(acc, dt, 0.8 / T) / 1000 < 1.77
    assert drop_sim.srs(acc, dt, 20) / 1000 < 0.3


def test_bad_input(tmp_path):
    assert "no design" in drop_sim.run(dict(design=str(tmp_path / "none.json")))["error"]
    (tmp_path / "d.json").write_text("{}")
    assert "assemble_in_blender" in drop_sim.run(dict(design=str(tmp_path / "d.json")))["error"]
    (tmp_path / "assembly").mkdir()
    (tmp_path / "assembly" / "assembly.json").write_text("{}")
    assert "no ground" in drop_sim.run(dict(design=str(tmp_path / "d.json"), grounds=["mud"]))["error"]


def test_damping_uses_the_mass_the_contact_point_feels(tmp_path):
    """The 1 kg bar stood 60 degrees up lands on its lower end's edge, damped (zeta 0.2). The damper is c = 2 zeta
    sqrt(K m_eff), m_eff = 1 / W_nn the mass the end feels (about two thirds of the bar); the edge slides (mu 0.3), so
    the normal motion is a spring-damper on 1 / (W_nn - mu |W_tn|) as in the edge test, and the ground's push is
    sqrt(1 + mu^2) of its peak. With the whole mass in c it read 3 % low."""
    from scotty.drop_sim import turn
    down = np.array([-math.sin(math.radians(60)), 0, -math.cos(math.radians(60))])
    r = study(tmp_path, [dict(id="bar", mass_g=1000, drop=dict(k_n_mm=600, zeta=0.2))],
              dict(bar=box((-100, -10, -10), (100, 10, 10))), grounds=["rigid"], attitudes=[dict(down=down.tolist())])
    R0 = turn(down, [0, 0, -1])
    inertia = R0 @ np.diag([0.02 ** 2 + 0.02 ** 2, 0.2 ** 2 + 0.02 ** 2, 0.2 ** 2 + 0.02 ** 2]) / 12 @ R0.T
    c = R0 @ [-0.1, 0, -0.01]
    cx = np.array([[0, -c[2], c[1]], [c[2], 0, -c[0]], [-c[1], c[0], 0]])
    w = np.eye(3) - cx @ np.linalg.solve(inertia, cx)
    m_eff, m_s = 1 / w[2, 2], 1 / (w[2, 2] - 0.3 * abs(w[0, 2]))
    assert abs(w[0, 2]) / w[0, 0] > 0.3                                         # it slides
    K = 6e5
    cd = 2 * 0.2 * math.sqrt(K * m_eff)
    wn, z = math.sqrt(K / m_s), 2 * 0.2 * math.sqrt(K * m_eff) / (2 * math.sqrt(K * m_s))
    wd = wn * math.sqrt(1 - z * z)
    t = np.linspace(0, math.pi / wd, 20001)
    x = V / wd * np.exp(-z * wn * t) * np.sin(wd * t)
    xd = V * np.exp(-z * wn * t) * (np.cos(wd * t) - z * wn / wd * np.sin(wd * t))
    want = math.sqrt(1.09) * (K * x + cd * xd).max()
    assert 0.6 < m_eff < 0.7 and abs(r["runs"][0]["ground_n"] / want - 1) < 0.015, (r["runs"], want, m_eff)
