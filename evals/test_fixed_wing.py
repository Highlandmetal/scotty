"""Fixed wing: a textbook trainer's static margin against the hand formula, its linear modes against the classic
approximations, JSBSim flying the same numbers, and an aft centre of mass flagged unstable. Synthetic designs only."""
import json
import math

import numpy as np

from scotty import fixed_wing as F


def trainer(tmp_path, cg_frac=0.25, extra=None):
    """A 2 m trainer, design x forward, y left, z up: a 250 mm NACA 2412 wing (AR 8, 50 mm dihedral) with its leading
    edge at x 0, a 160 x 640 mm tailplane at x -850 (elevator 30 %), a fin; 1.7 kg with the centre of mass at cg_frac of
    the chord (a 340 g nose weight placed to put it there), 12 N of thrust."""
    m = dict(fuse=900, wing=400, tail=60, nose=340)
    xs = dict(fuse=-200, wing=-110, tail=-900)
    xs["nose"] = (-250 * cg_frac * sum(m.values()) - sum(m[k] * xs[k] for k in ("fuse", "wing", "tail"))) / m["nose"]
    box = dict(fuse=(900, 100, 100), wing=(250, 2000, 30), tail=(160, 640, 10), nose=(80, 80, 80))
    asm = dict(parts={k: dict(at=[xs[k], 0, 0], lo=[xs[k] - box[k][0] / 2, -box[k][1] / 2, -box[k][2] / 2],
                              hi=[xs[k] + box[k][0] / 2, box[k][1] / 2, box[k][2] / 2]) for k in xs})
    fl = dict(forward=[1, 0, 0], up=[0, 0, 1], thrust_N=12.0, surfaces=[
        dict(name="wing", airfoil="naca2412", sections=[[0, 0, 0, 250], [0, -1000, 50, 250]]),
        dict(name="tailplane", elevator=dict(chord_frac=0.3), sections=[[-850, 0, 0, 160, -2], [-850, -320, 0, 160, -2]]),
        dict(name="fin", sections=[[-850, 0, 0, 180], [-900, 0, 200, 120]])], **(extra or {}))
    (tmp_path / "d.json").write_text(json.dumps(dict(name="trainer", parts=[dict(id=k, mass_g=v) for k, v in m.items()], flight=fl)))
    (tmp_path / "assembly").mkdir(exist_ok=True)
    (tmp_path / "assembly" / "assembly.json").write_text(json.dumps(asm))
    return str(tmp_path / "d.json")


def test_the_trainers_static_margin_and_jsbsim_agree(tmp_path):
    """Hand formula (Etkin): h_n = h_ac + V_H (a_t / a_w)(1 - d(eps)/d(alpha)), a = 2 pi AR / (AR + 2), d(eps)/d(alpha) =
    2 a_w / (pi AR): wing AR 8, tail AR 4, V_H = 0.1024 x 0.8275 / (0.5 x 0.25) gives h_n 0.589, a 33.9 % margin at
    c/4. The vortex lattice reads within 4 % of the chord. Then JSBSim, flying the same numbers, holds the trim and
    follows the linear model through an elevator doublet and a sideslip."""
    r = F.run(dict(design=trainer(tmp_path)))
    assert "error" not in r, r
    aw, at = 2 * math.pi * 8 / 10, 2 * math.pi * 4 / 6
    hn = 0.25 + 0.1024 * 0.8275 / (0.5 * 0.25) * at / aw * (1 - 2 * aw / (math.pi * 8))
    assert abs(r["static"]["margin_pct_mac"] / 100 - (hn - 0.25)) < 0.04, (r["static"], hn)
    assert abs(r["static"]["neutral_point_mm"][0] + 250 * (0.25 + r["static"]["margin_pct_mac"] / 100)) < 0.5
    assert 5 < r["stall"]["speed_ms"] < 8 and r["max_speed_ms"] > 30 and len(r["trim"]) == 3
    assert all(t["elevator_deg"] < 0 for t in r["trim"][:2])          # nose-heavy at c/4: up elevator at the slow end
    j = r["jsbsim_check"]
    assert j["held_trim"]["speed_drift_ms"] < 0.1 and j["held_trim"]["pitch_rate_max_dps"] < 0.5, j
    assert j["doublet"]["pitch_rate_err"] < 0.15 and j["doublet"]["speed_err"] < 0.25, j
    assert j["sideslip"]["roll_rate_err"] < 0.15 and j["sideslip"]["yaw_rate_err"] < 0.15, j
    lin = next(t for t in r["trim"] if t["speed_ms"] == j["speed_ms"])["modes"]["phugoid"]["period_s"]
    assert abs(j["doublet"]["phugoid_period_s"] / lin - 1) < 0.05, (j, lin)
    assert {f["code"] for f in r["findings"]} >= {"high_static_margin"}


def test_a_centre_of_mass_behind_the_neutral_point_is_unstable(tmp_path):
    r = F.run(dict(design=trainer(tmp_path, cg_frac=0.75)))
    assert r["static"]["margin_pct_mac"] < 0 and r["findings"][0]["code"] == "unstable_in_pitch", r["findings"][:2]
    assert r["findings"][0]["level"] == "safety" and "skipped" in r["jsbsim_check"]


def modes_of(mass, V):
    job = dict(mass=mass, inertia=(np.diag([0.14, 0.12, 0.25]) * mass / 1.7).tolist())
    ref = dict(S=0.5, c=0.25, b=2.0)
    D = dict(CL0=0.11, CLa=5.3, Cm0=0.06, Cma=-1.7, CLde=0.64, Cmde=-2.0, CLq=0.0, Cmq=-18.4, CLad=0.0, Cmad=0.0,
             CYb=-0.17, CYp=-0.02, CYr=0.17, Clb=-0.05, Clp=-0.56, Clr=0.05, Cnb=0.07, Cnp=-0.04, Cnr=-0.07)
    pol = dict(cl=[-0.5, 0.0, 0.5, 1.0, 1.4], cd=[0.035, 0.02, 0.03, 0.06, 0.1])
    tr = F.trim(job, D, ref, pol, V)
    Alon, _, Alat = F.linear(job, D, ref, pol, tr)
    return F.modes(Alon, Alat, D, tr, job, ref)[0], Alon, Alat, tr


def test_the_linear_modes_against_the_classic_approximations():
    """No downwash lag and no lift from pitch rate. Heavy for its wing (relative density 2m / (rho S c) = 220, as a
    full-size aircraft): Lanchester's phugoid (period pi sqrt2 V / g, damping 1 / (sqrt2 L/D)). Light (22, a 1.7 kg
    model): the pitch damping holds the phugoid back, period 2 pi / sqrt(-g Zu / (V - Zw Mq / Mw)), the quasi-static
    short period's. Either way the short period's 2-DOF (Zw, Mw, Mq) and the roll mode -1 / Lp."""
    md, A, Alat, tr = modes_of(17.0, 15.0 * math.sqrt(10))
    V = tr["V"]
    assert abs(md["phugoid"]["period_s"] / (math.pi * math.sqrt(2) * V / F.G) - 1) < 0.08, md["phugoid"]   # 52 % off at 22
    assert abs(md["phugoid"]["zeta"] / (1 / (math.sqrt(2) * tr["CL"] / tr["CD"])) - 1) < 0.25, md["phugoid"]
    for mass, V in ((17.0, V), (1.7, 15.0)):
        md, A, Alat, tr = modes_of(mass, V)
        Zu, Zw, Mw, Mq = A[1, 0], A[1, 1], A[2, 1], A[2, 2]
        quasi = 2 * math.pi / math.sqrt(-F.G * Zu / (V - Zw * Mq / Mw))
        assert abs(md["phugoid"]["period_s"] / quasi - 1) < 0.05, (mass, md["phugoid"], quasi)
    wsp = math.sqrt(Zw * Mq - Mw * V)
    assert abs(md["short_period"]["freq_hz"] * 2 * math.pi / wsp - 1) < 0.05, md["short_period"]
    assert abs(md["short_period"]["zeta"] / (-(Zw + Mq) / (2 * wsp)) - 1) < 0.1, md["short_period"]
    assert abs(md["roll"]["tau_s"] * -Alat[1, 1] - 1) < 0.1, md["roll"]
    assert abs(tr["CL"] * tr["qS"] - 1.7 * F.G) / (1.7 * F.G) < 0.01   # thrust nearly level: lift ~ weight


def test_what_it_needs(tmp_path):
    d = trainer(tmp_path)
    assert "surfaces" in F.run(dict(design=d, flight=dict(surfaces=[])))["error"]
    no_el = [dict(name="wing", sections=[[0, 0, 0, 250], [0, -1000, 0, 250]])]
    assert "elevator" in F.run(dict(design=d, flight=dict(surfaces=no_el)))["error"]
    assert "thrust_N" in F.run(dict(design=d, flight=dict(thrust_N=0)))["error"]
    assert "sections" in F.run(dict(design=d, flight=dict(surfaces=[dict(sections=[[0, 0, 0, 250]])])))["error"]
