"""Fixed wing: a plane's static margin, trim and dynamic modes from its design, checked by flying it in JSBSim.

The surfaces (wing, tails, a flying wing's elevons) are given as sections in the design's "flight" block; mass, centre of
mass and inertia come from the placed parts (flight.mass_props, as flight_margins). Then:
- aerodynamics: AeroSandbox's vortex lattice (VLM: lift and moment slopes, the rate damping, the neutral point, with the
  wing's downwash on the tail) and its AeroBuildup on NeuralFoil polars (the drag polar, the stall). The elevator is a
  change in its surfaces' incidence times a flap's effectiveness (thin-airfoil theory x 0.85, est). The downwash lag
  (alpha-dot terms) is the q damping times d(eps)/d(alpha) = 2 CLa / (pi AR) (est); a fuselage, if given, adds
  AeroBuildup's own increments (Munk moment, side force)
- trim at each speed: alpha, elevator and thrust for level flight, the thrust along the body axis through the centre
  of mass (est), constant with speed
- the modes from the linearised equations (longitudinal in stability axes, lateral in body axes) against MIL-F-8785C
  level 1, Class I, Category B
- JSBSim (LGPL, NASA's NESC 6-DOF check cases) flies a model made from the same numbers: held at trim, then an elevator
  doublet and a sideslip, against the linear model's own response
run() starts this file under uv (AeroSandbox, NeuralFoil, JSBSim; about 100 MB the first time); JSON in on stdin, out
on stdout. Seconds.
"""
from __future__ import annotations

import json
import math
import shutil
import subprocess
import sys
from pathlib import Path

PKGS = ["neuralfoil==0.3.3", "jsbsim==1.3.3"]                           # neuralfoil brings AeroSandbox 4.2
G, RHO = 9.80665, 1.225
N_LBF, M_FT = 4.4482216, 0.3048


def run(spec: dict) -> dict:
    """The fixed_wing tool: check the design and its flight block here, then the aerodynamics and JSBSim under uv."""
    import numpy as np
    job = job_of(spec)
    if "error" in job:
        return job
    cg, R = np.array(job.pop("cg")), np.array(job.pop("R"))
    uv = shutil.which("uv")
    if not uv:
        return {"error": "uv is not installed: see https://docs.astral.sh/uv/ (it fetches AeroSandbox and JSBSim)"}
    r = subprocess.run([uv, "run", "--no-project", "--quiet"] + [x for p in PKGS for x in ("--with", p)]
                       + ["python", "-I", __file__], input=json.dumps(job), capture_output=True, text=True, timeout=900)
    lines = r.stdout.strip().splitlines()
    if r.returncode or not lines or not lines[-1].startswith("{"):
        return {"error": (r.stderr or r.stdout).strip()[-2000:]}
    res = json.loads(lines[-1])
    res.update(mass_kg=round(job["mass"], 3), cg_mm=np.round(cg * 1000, 1).tolist())
    if "neutral_point_aft_of_cg_mm" in res.get("static", {}):              # back to the design's axes
        res["static"]["neutral_point_mm"] = np.round(cg * 1000 + R[0] * -res["static"]["neutral_point_aft_of_cg_mm"], 1).tolist()
    return res


def job_of(spec: dict) -> dict:
    """The design's mass, inertia and surfaces in AeroSandbox's axes about the centre of mass (cg and R: the design's)."""
    import numpy as np
    from . import flight
    design = Path(spec["design"]).resolve()
    asm = Path(spec.get("assembly_dir") or design.parent / "assembly") / "assembly.json"
    if not design.is_file():
        return {"error": f"no design file at {design}"}
    if not asm.is_file():
        return {"error": f"no assembly at {asm}: run assemble_in_blender first"}
    d, a = json.loads(design.read_bytes()), json.loads(asm.read_bytes())
    fl = dict(d.get("flight") or {}, **(spec.get("flight") or {}))
    try:
        m, cg, R, inertia = flight.mass_props(d, a, fl)
    except ValueError as e:
        return {"error": str(e)}
    surfs = fl.get("surfaces") or []
    if not surfs:
        return {"error": "flight.surfaces: the wing first, then the tails: [{name, sections: [[x, y, z, chord_mm, twist_deg], "
                         "...] leading edges root to tip in design mm, airfoil (naca2412...), elevator: {chord_frac}}]"}
    geo = np.diag([-1.0, 1.0, -1.0]) @ R                                 # design axes to AeroSandbox's (aft, right, up)
    out = []
    for k, s in enumerate(surfs):
        sec = np.array(s.get("sections") or [], float)
        if sec.ndim != 2 or len(sec) < 2 or sec.shape[1] not in (4, 5) or (sec[:, 3] <= 0).any():
            return {"error": f"flight.surfaces[{k}]: sections need 2 or more [x, y, z, chord_mm, twist_deg] rows, chords above 0"}
        p = (sec[:, :3] / 1000 - cg) @ geo.T
        sym = s.get("symmetric", np.ptp(p[:, 1]) > np.ptp(p[:, 2]))      # a fin rises; a wing or tailplane spans
        if sym:
            p[:, 1] = np.abs(p[:, 1])                                    # the half given, mirrored
        el = s.get("elevator")
        if el is not None and not 0 < float(el.get("chord_frac", 0.3)) <= 1:
            return {"error": f"flight.surfaces[{k}].elevator.chord_frac: 0 to 1 (1 for an all-moving tail)"}
        out.append(dict(name=s.get("name") or f"surface {k + 1}", xyz=p.tolist(), chord=(sec[:, 3] / 1000).tolist(),
                        twist=(sec[:, 4] if sec.shape[1] == 5 else np.zeros(len(sec))).tolist(), symmetric=bool(sym),
                        airfoil=s.get("airfoil") or ("naca2412" if k == 0 else "naca0012"),
                        elevator=float(el.get("chord_frac", 0.3)) if el is not None else None))
    if not any(s["elevator"] for s in out):
        return {"error": "no surface has an elevator: give one {chord_frac} (a tailplane's elevator, a flying wing's elevons)"}
    if not (fl.get("thrust_N") or 0) > 0:
        return {"error": "flight.thrust_N: the motor's thrust at full throttle (static, est constant with speed)"}
    fus = None
    if fl.get("fuselage"):
        f_ = np.array(fl["fuselage"], float)
        if f_.ndim != 2 or f_.shape[1] != 4:
            return {"error": "flight.fuselage: [[x, y, z, radius_mm], ...] along its axis, design mm"}
        fus = dict(xyz=((f_[:, :3] / 1000 - cg) @ geo.T).tolist(), radius=(f_[:, 3] / 1000).tolist())
    job = dict(mass=m, inertia=inertia.tolist(), surfaces=out, fuselage=fus, thrust=float(fl["thrust_N"]),
               cda=float(fl.get("cda_m2", 0.0)), speeds=spec.get("speeds_ms") or fl.get("speeds_ms"),
               elevator_max_deg=float(fl.get("elevator_max_deg", 20.0)), jsbsim=spec.get("jsbsim", True))
    return dict(job, cg=np.asarray(cg).tolist(), R=np.asarray(R).tolist())


# ---------------------------------------------------------------------------------------- below: run under uv only
def tau(cf):
    """A plain flap's effectiveness (thin-airfoil theory, x 0.85 for its gap and thickness, est); 1 all-moving."""
    if cf >= 1:
        return 1.0
    th = math.acos(1 - 2 * cf)
    return 0.85 * (1 - (th - math.sin(th)) / math.pi)


def airplane(job, extra_deg=0.0, fuselage=True):
    import aerosandbox as asb
    wings = []
    for s in job["surfaces"]:
        add = extra_deg if s["elevator"] else 0.0
        wings.append(asb.Wing(name=s["name"], symmetric=s["symmetric"], xsecs=[
            asb.WingXSec(xyz_le=p, chord=c, twist=t + add, airfoil=asb.Airfoil(s["airfoil"]))
            for p, c, t in zip(s["xyz"], s["chord"], s["twist"])]))
    fus = []
    if fuselage and job["fuselage"]:
        f = job["fuselage"]
        fus = [asb.Fuselage(xsecs=[asb.FuselageXSec(xyz_c=p, radius=r) for p, r in zip(f["xyz"], f["radius"])])]
    return asb.Airplane(wings=wings, fuselages=fus, xyz_ref=[0.0, 0.0, 0.0])


def aero(job):
    """The derivatives (per rad; rates on p b / 2V, q c / 2V), the drag polar CD(CL) and CLmax."""
    import aerosandbox as asb
    import numpy as np
    sc = lambda x: float(np.asarray(x).ravel()[0])                      # noqa: E731
    ap = airplane(job)
    S, c, b = ap.s_ref, ap.c_ref, ap.b_ref
    op = asb.OperatingPoint(velocity=20.0, alpha=0.0)
    res = dict(spanwise_resolution=10, chordwise_resolution=6)
    v = asb.VortexLatticeMethod(airplane(job, fuselage=False), op, **res).run_with_stability_derivatives()
    D = {k: sc(v[k]) for k in ("CL", "Cm", "CLa", "Cma", "CYb", "Clb", "Cnb", "Clp", "Cnp", "Clr", "Cnr", "CLq", "Cmq",
                               "CYp", "CYr", "x_np")}
    D["CL0"], D["Cm0"] = D.pop("CL"), D.pop("Cm")
    up = asb.VortexLatticeMethod(airplane(job, 1.0, fuselage=False), op, **res).run()
    el = [tau(s["elevator"]) for s in job["surfaces"] if s["elevator"]]
    t = sum(el) / len(el)                                                # shortcut: one effectiveness for all elevator surfaces
    D["CLde"], D["Cmde"] = (sc(up["CL"]) - D["CL0"]) * math.degrees(1) * t, (sc(up["Cm"]) - D["Cm0"]) * math.degrees(1) * t
    ar = b * b / S
    deda = min(2 * D["CLa"] / (math.pi * ar), 0.6)                       # (est) the downwash's lag at the tail
    D["CLad"], D["Cmad"] = deda * D["CLq"], deda * D["Cmq"]
    if job["fuselage"]:                                                  # the body's own increments (Munk, side force)
        fo = asb.Airplane(fuselages=airplane(job).fuselages, xyz_ref=[0.0, 0.0, 0.0], s_ref=S, c_ref=c, b_ref=b)
        f = asb.AeroBuildup(fo, op).run_with_stability_derivatives(p=False, q=False, r=False)
        for k in ("CLa", "Cma", "CYb", "Cnb", "Clb"):
            D[k] += sc(f[k])
        D["x_np"] = -D["Cma"] / D["CLa"] * c                             # about the centre of mass (the origin)
    # the drag polar and the stall, at a Reynolds number near the stall's (AeroBuildup, viscous)
    alphas = np.linspace(-6, 24, 61)
    W = job["mass"] * G

    def polar(V):
        r = asb.AeroBuildup(airplane(job), asb.OperatingPoint(velocity=V, alpha=alphas)).run()
        return np.asarray(r["CL"]), np.asarray(r["CD"])
    CL, CD = polar(15.0)
    for _ in range(2):
        vs = math.sqrt(2 * W / (RHO * S * max(float(CL.max()), 0.3)))
        CL, CD = polar(max(1.4 * vs, 5.0))
    k = int(np.argmax(CL))
    cl, cd = CL[:k + 1], CD[:k + 1] + job["cda"] / S
    keep = np.r_[True, np.diff(cl) > 1e-4]
    return D, dict(S=S, c=c, b=b, ar=ar, deda=deda, elev_tau=t), dict(cl=cl[keep].tolist(), cd=cd[keep].tolist(),
                                                                     clmax=float(CL.max()))


def cd_of(pol, cl):
    import numpy as np
    return float(np.interp(cl, pol["cl"], pol["cd"]))


def trim(job, D, ref, pol, V, rho=RHO):
    """Level flight at V: alpha, elevator, thrust (along the body axis through the centre of mass)."""
    import numpy as np
    W, qS = job["mass"] * G, 0.5 * rho * V * V * ref["S"]
    A = np.array([[D["CLa"], D["CLde"]], [D["Cma"], D["Cmde"]]])
    T, al, de = 0.0, 0.0, 0.0
    for _ in range(30):
        CL = (W - T * math.sin(al)) / qS
        al, de = np.linalg.solve(A, [CL - D["CL0"], -D["Cm0"]])
        T = qS * cd_of(pol, CL) / math.cos(al)
    return dict(V=V, alpha=float(al), de=float(de), CL=float(CL), CD=cd_of(pol, CL), T=float(T), qS=qS, rho=rho)


def linear(job, D, ref, pol, tr):
    """State matrices: longitudinal [u, w, q, theta] in stability axes (with B for the elevator), lateral [beta, p, r,
    phi] in body axes."""
    import numpy as np
    m, V, qS, c, b = job["mass"], tr["V"], tr["qS"], ref["c"], ref["b"]
    I = np.array(job["inertia"])
    Iy = I[1, 1]
    eps = 1e-3
    CDa = (cd_of(pol, tr["CL"] + eps * D["CLa"]) - cd_of(pol, tr["CL"])) / eps
    Xu, Xw = -2 * tr["CD"] * qS / (m * V), (tr["CL"] - CDa) * qS / (m * V)
    Zu, Zw = -2 * tr["CL"] * qS / (m * V), -(D["CLa"] + tr["CD"]) * qS / (m * V)
    Zwd, Zq = -D["CLad"] * qS * c / (2 * m * V * V), -D["CLq"] * qS * c / (2 * m * V)
    Mw, Mwd, Mq = D["Cma"] * qS * c / (Iy * V), D["Cmad"] * qS * c * c / (2 * Iy * V * V), D["Cmq"] * qS * c * c / (2 * Iy * V)
    Zde, Mde = -D["CLde"] * qS / m, D["Cmde"] * qS * c / Iy
    k = 1 / (1 - Zwd)
    wrow = np.array([Zu, Zw, Zq + V, 0.0]) * k
    Alon = np.array([[Xu, Xw, 0.0, -G], wrow, np.array([0.0, Mw, Mq, 0.0]) + Mwd * wrow, [0.0, 0.0, 1.0, 0.0]])
    Blon = np.array([0.0, Zde * k, Mde + Mwd * Zde * k, 0.0])
    Ix, Iz, Ixz = I[0, 0], I[2, 2], -I[0, 2]                              # Ixz: the product, + for a nose-down principal axis
    a0 = tr["alpha"]
    Yb, Yp, Yr = qS * D["CYb"] / m, qS * b * D["CYp"] / (2 * m * V), qS * b * D["CYr"] / (2 * m * V)
    L = np.array([D["Clb"], D["Clp"] * b / (2 * V), D["Clr"] * b / (2 * V)]) * qS * b / Ix
    N = np.array([D["Cnb"], D["Cnp"] * b / (2 * V), D["Cnr"] * b / (2 * V)]) * qS * b / Iz
    den = 1 - Ixz * Ixz / (Ix * Iz)
    Lp_, Np_ = (L + Ixz / Ix * N) / den, (N + Ixz / Iz * L) / den
    Alat = np.array([[Yb / V, Yp / V + math.sin(a0), Yr / V - math.cos(a0), G * math.cos(a0) / V],
                     [Lp_[0], Lp_[1], Lp_[2], 0.0], [Np_[0], Np_[1], Np_[2], 0.0], [0.0, 1.0, math.tan(a0), 0.0]])
    return Alon, Blon, Alat


def modes(Alon, Alat, D, tr, job, ref):
    """Short period, phugoid, dutch roll, roll and spiral, with MIL-F-8785C level 1 (Class I, Category B)."""
    import numpy as np

    def pair(ev):
        if abs(ev[0].imag) > 1e-9:
            wn = abs(ev[0])
            return dict(wn=wn, zeta=-ev[0].real / wn)
        wn = math.sqrt(abs(ev[0].real * ev[1].real))
        return dict(wn=wn, zeta=-(ev[0].real + ev[1].real) / (2 * wn) if wn else 0.0)
    el = sorted(np.linalg.eigvals(Alon), key=abs)
    ph, sp = pair(el[:2]), pair(el[2:])
    lt = np.linalg.eigvals(Alat)
    cx = [e for e in lt if abs(e.imag) > 1e-9]
    re = sorted([e.real for e in lt if abs(e.imag) <= 1e-9])
    out = dict(short_period=dict(freq_hz=sp["wn"] / 2 / math.pi, zeta=sp["zeta"]),
               phugoid=dict(period_s=2 * math.pi / (ph["wn"] * math.sqrt(max(1 - ph["zeta"] ** 2, 1e-9))), zeta=ph["zeta"]))
    if cx and len(re) == 2:
        dr = pair(cx)
        out["dutch_roll"] = dict(freq_hz=dr["wn"] / 2 / math.pi, zeta=dr["zeta"])
        out["roll"] = dict(tau_s=-1 / re[0] if re[0] < 0 else None)
        s = re[1]
        out["spiral"] = dict(time_to_double_s=math.log(2) / s if s > 0 else None, time_to_half_s=-math.log(2) / s if s < 0 else None)
    else:                                                                # no oscillatory pair: a roll-spiral coupling
        out["lateral_roots"] = [complex(e).__repr__() for e in lt]
    n_a = tr["qS"] * D["CLa"] / (job["mass"] * G)
    out["short_period"]["cap"] = sp["wn"] ** 2 / n_a
    k = froude(ref)                                                      # times x k, rates / k: the limits Froude-scaled
    lv = {}
    lv["short_period"] = 0.3 <= sp["zeta"] <= 2.0 and 0.085 / k ** 2 <= out["short_period"]["cap"] <= 3.6 / k ** 2
    lv["phugoid"] = ph["zeta"] >= 0.04
    if "dutch_roll" in out:
        z, w = out["dutch_roll"]["zeta"], out["dutch_roll"]["freq_hz"] * 2 * math.pi
        lv["dutch_roll"] = z >= 0.08 and w >= 0.4 / k and z * w >= 0.15 / k
        lv["roll"] = out["roll"]["tau_s"] is not None and out["roll"]["tau_s"] <= 1.4 * k
        lv["spiral"] = out["spiral"]["time_to_double_s"] is None or out["spiral"]["time_to_double_s"] >= 20 * k
    for k, ok in lv.items():
        out[k]["level_1"] = bool(ok)
    return out, el, lt


def froude(ref):
    """Time scale against a 10 m-span Class I aircraft (est), for MIL-F-8785C's limits in seconds; 1 at full size."""
    return min(1.0, math.sqrt(ref["b"] / 10.0))


def rk4(A, x, u, B, dt):
    f = lambda x_: A @ x_ + (B * u if B is not None else 0)             # noqa: E731
    k1 = f(x)
    k2 = f(x + dt / 2 * k1)
    k3 = f(x + dt / 2 * k2)
    k4 = f(x + dt * k3)
    return x + dt / 6 * (k1 + 2 * k2 + 2 * k3 + k4)


def jsbsim_xml(job, D, ref, pol):
    S, b, c = ref["S"], ref["b"], ref["c"]
    I = job["inertia"]
    v = lambda x: f"<value>{x:.6g}</value>"                              # noqa: E731
    p = lambda name: f"<property>{name}</property>"                      # noqa: E731

    def coef(*terms):
        return "<sum>" + "".join(v(t) if isinstance(t, float) else "<product>" + "".join(p(x) for x in t[1:]) + v(t[0])
                                 + "</product>" for t in terms) + "</sum>"
    ext = lambda *ts: tuple((D[k], x) for k, x in ts if k in D)          # noqa: E731  plane_sim's ailerons and rudder
    cl = f"<min>{p('aero/cl')}{v(D['CLmax'])}</min>" if "CLmax" in D else p("aero/cl")  # plane_sim: no more lift past the stall
    rows = "\n".join(f"{a:.6g} {b_:.6g}" for a, b_ in zip(pol["cl"], pol["cd"]))
    qs = p("aero/qbar-psf") + p("metrics/Sw-sqft")
    return f"""<?xml version="1.0"?>
<fdm_config name="scotty" version="2.0" release="ALPHA">
 <metrics>
  <wingarea unit="M2">{S:.6g}</wingarea><wingspan unit="M">{b:.6g}</wingspan><chord unit="M">{c:.6g}</chord>
  <htailarea unit="M2">0</htailarea><htailarm unit="M">0</htailarm><vtailarea unit="M2">0</vtailarea><vtailarm unit="M">0</vtailarm>
  <location name="AERORP" unit="M"><x>0</x><y>0</y><z>0</z></location>
  <location name="EYEPOINT" unit="M"><x>0</x><y>0</y><z>0</z></location>
  <location name="VRP" unit="M"><x>0</x><y>0</y><z>0</z></location>
 </metrics>
 <mass_balance>
  <ixx unit="KG*M2">{I[0][0]:.6g}</ixx><iyy unit="KG*M2">{I[1][1]:.6g}</iyy><izz unit="KG*M2">{I[2][2]:.6g}</izz>
  <ixz unit="KG*M2">{-I[0][2]:.6g}</ixz>
  <emptywt unit="KG">{job['mass']:.6g}</emptywt>
  <location name="CG" unit="M"><x>0</x><y>0</y><z>0</z></location>
 </mass_balance>
 <ground_reactions/>
 <external_reactions>
  <force name="thrust" frame="BODY"><location unit="M"><x>0</x><y>0</y><z>0</z></location>
   <direction><x>1</x><y>0</y><z>0</z></direction></force>
 </external_reactions>
 <aerodynamics>
  <function name="aero/cl">{coef(D['CL0'], (D['CLa'], 'aero/alpha-rad'), (D['CLq'], 'aero/ci2vel', 'velocities/q-aero-rad_sec'),
                                  (D['CLad'], 'aero/ci2vel', 'aero/alphadot-rad_sec'), (D['CLde'], 'fcs/elevator-pos-rad'))}</function>
  <axis name="LIFT"><function name="aero/force/lift"><product>{qs}{cl}</product></function></axis>
  <axis name="DRAG"><function name="aero/force/drag"><product>{qs}<table><independentVar>aero/cl</independentVar>
   <tableData>
{rows}
   </tableData></table></product></function></axis>
  <axis name="SIDE"><function name="aero/force/side"><product>{qs}{coef((D['CYb'], 'aero/beta-rad'),
     (D['CYp'], 'aero/bi2vel', 'velocities/p-aero-rad_sec'), (D['CYr'], 'aero/bi2vel', 'velocities/r-aero-rad_sec'), *ext(("CYdr", "fcs/rudder-pos-rad")))}</product></function></axis>
  <axis name="ROLL"><function name="aero/moment/roll"><product>{qs}{p('metrics/bw-ft')}{coef((D['Clb'], 'aero/beta-rad'),
     (D['Clp'], 'aero/bi2vel', 'velocities/p-aero-rad_sec'), (D['Clr'], 'aero/bi2vel', 'velocities/r-aero-rad_sec'),
     *ext(("Clda", "fcs/left-aileron-pos-rad"), ("Cldr", "fcs/rudder-pos-rad")))}</product></function></axis>
  <axis name="PITCH"><function name="aero/moment/pitch"><product>{qs}{p('metrics/cbarw-ft')}{coef(D['Cm0'], (D['Cma'], 'aero/alpha-rad'),
     (D['Cmq'], 'aero/ci2vel', 'velocities/q-aero-rad_sec'), (D['Cmad'], 'aero/ci2vel', 'aero/alphadot-rad_sec'),
     (D['Cmde'], 'fcs/elevator-pos-rad'))}</product></function></axis>
  <axis name="YAW"><function name="aero/moment/yaw"><product>{qs}{p('metrics/bw-ft')}{coef((D['Cnb'], 'aero/beta-rad'),
     (D['Cnp'], 'aero/bi2vel', 'velocities/p-aero-rad_sec'), (D['Cnr'], 'aero/bi2vel', 'velocities/r-aero-rad_sec'),
     *ext(("Cnda", "fcs/left-aileron-pos-rad"), ("Cndr", "fcs/rudder-pos-rad")))}</product></function></axis>
 </aerodynamics>
</fdm_config>
"""


def fly_jsbsim(job, D, ref, pol, V):
    """JSBSim holds the trim 3 s, then flies an elevator doublet (2 deg, 0.5 s each way) for 60 s; separately a 2 deg
    sideslip for 20 s. Each against the linear model's own response."""
    import tempfile
    import jsbsim
    import numpy as np
    root = Path(tempfile.mkdtemp())
    (root / "aircraft" / "scotty").mkdir(parents=True)
    (root / "aircraft" / "scotty" / "scotty.xml").write_text(jsbsim_xml(job, D, ref, pol))

    def start(beta_deg=0.0):
        fdm = jsbsim.FGFDMExec(str(root), None)
        fdm.set_debug_level(0)
        fdm.load_model("scotty")
        fdm["ic/h-sl-ft"] = 1000.0
        fdm["ic/vt-fps"] = V / M_FT
        fdm["ic/gamma-deg"] = 0.0
        fdm.run_ic()
        rho = fdm["atmosphere/rho-slugs_ft3"] * 515.379
        tr = trim(job, D, ref, pol, V, rho)
        fdm["ic/alpha-rad"] = tr["alpha"]
        fdm["ic/theta-rad"] = tr["alpha"]
        fdm["ic/beta-deg"] = beta_deg
        fdm["fcs/elevator-pos-rad"] = tr["de"]
        fdm["external_reactions/thrust/magnitude"] = tr["T"] / N_LBF
        fdm.run_ic()
        fdm["fcs/elevator-pos-rad"] = tr["de"]
        return fdm, tr

    fdm, tr = start()
    dt = fdm.get_delta_t()
    Alon, Blon, Alat = linear(job, D, ref, pol, tr)
    v0 = fdm["velocities/vt-fps"] * M_FT
    hold, x, t = [], np.zeros(4), 0.0
    js, ln = [], []
    while t < 63.0:
        de = math.radians(2.0) if 3.0 <= t < 3.5 else (-math.radians(2.0) if 3.5 <= t < 4.0 else 0.0)
        fdm["fcs/elevator-pos-rad"] = tr["de"] + de
        fdm.run()
        x = rk4(Alon, x, de, Blon, dt)
        t += dt
        sv = (fdm["velocities/vt-fps"] * M_FT - v0, fdm["velocities/q-rad_sec"])
        if t < 3.0:
            hold.append(sv)
        else:
            js.append(sv)
            ln.append((x[0], x[2]))
    hold, js, ln = np.array(hold), np.array(js), np.array(ln)
    err = lambda a, b_: float(np.sqrt(((a - b_) ** 2).mean()) / max(np.sqrt((b_ ** 2).mean()), 1e-9))  # noqa: E731
    # the phugoid's period in JSBSim: its speed's zero crossings after the short period has died (t > 10 s)
    tt = np.arange(len(js)) * dt
    s_ = js[:, 0][tt > 10] - js[:, 0][tt > 10].mean()
    z = np.where(np.diff(np.sign(s_)) != 0)[0]
    period = float(2 * np.mean(np.diff(z)) * dt) if len(z) >= 3 else None
    fdm2, tr2 = start(2.0)
    x = np.array([math.radians(2.0), 0.0, 0.0, 0.0])
    jl, ll = [], []
    for _ in range(int(20.0 / dt)):
        fdm2.run()
        x = rk4(Alat, x, 0.0, None, dt)
        jl.append((fdm2["velocities/p-rad_sec"], fdm2["velocities/r-rad_sec"]))
        ll.append((x[1], x[2]))
    jl, ll = np.array(jl), np.array(ll)
    return dict(speed_ms=round(V, 2), held_trim=dict(speed_drift_ms=round(float(np.abs(hold[:, 0]).max()), 4),
                                                       pitch_rate_max_dps=round(math.degrees(float(np.abs(hold[:, 1]).max())), 4)),
                doublet=dict(speed_err=round(err(js[:, 0], ln[:, 0]), 3), pitch_rate_err=round(err(js[:, 1], ln[:, 1]), 3),
                             phugoid_period_s=round(period, 1) if period else None),
                sideslip=dict(roll_rate_err=round(err(jl[:, 0], ll[:, 0]), 3), yaw_rate_err=round(err(jl[:, 1], ll[:, 1]), 3)),
                note="err: the RMS of JSBSim's response less the linear model's, over the linear model's RMS")


def analyse(job):
    import numpy as np
    D, ref, pol = aero(job)
    W = job["mass"] * G
    vs = math.sqrt(2 * W / (RHO * ref["S"] * pol["clmax"]))
    vmax = None
    for V in np.arange(1.2 * vs, 200.0, 0.25):
        if trim(job, D, ref, pol, V)["T"] > job["thrust"]:
            break
        vmax = float(V)
    speeds = job["speeds"] or [1.3 * vs, 1.8 * vs] + ([0.9 * vmax] if vmax and 0.9 * vmax > 1.9 * vs else [])
    c = ref["c"]
    sm = -D["Cma"] / D["CLa"]
    out = dict(reference=dict(area_m2=round(ref["S"], 4), span_m=round(ref["b"], 3), mac_m=round(c, 4), aspect_ratio=round(ref["ar"], 2)),
               static=dict(margin_pct_mac=round(100 * sm, 1), neutral_point_aft_of_cg_mm=round(1000 * sm * c, 1),
                           downwash_deda=round(ref["deda"], 3)),
               stall=dict(clmax=round(pol["clmax"], 3), speed_ms=round(vs, 2)), max_speed_ms=round(vmax, 1) if vmax else None,
               derivatives={k: round(v, 4) for k, v in D.items() if k != "x_np"}, trim=[], findings=[], notes=[
                   "est: VLM is inviscid (no stall, no separation) and leaves out the downwash's lag, taken as the pitch "
                   "damping times d(eps)/d(alpha); the elevator is its surfaces' incidence times a flap's effectiveness "
                   f"({ref['elev_tau']:.2f}); thrust acts along the body axis through the centre of mass, constant with speed",
                   f"MIL-F-8785C level 1 (Class I, Category B) is written for piloted aircraft: its limits in seconds and its "
                   f"CAP are Froude-scaled here by the span against 10 m (times x {froude(ref):.2f}, est); damping ratios as "
                   "written. An autopilot can add damping but not fix an unstable mode"])
    if not job["fuselage"]:
        out["notes"].append("no flight.fuselage: the body's own pitch-up (Munk) moment is left out, so the static margin "
                            "reads a few % of the chord high (est)")
    for V in speeds:
        tr = trim(job, D, ref, pol, float(V))
        Alon, Blon, Alat = linear(job, D, ref, pol, tr)
        md, _, _ = modes(Alon, Alat, D, tr, job, ref)
        row = dict(speed_ms=round(float(V), 2), alpha_deg=round(math.degrees(tr["alpha"]), 2), elevator_deg=round(math.degrees(tr["de"]), 2),
                   CL=round(tr["CL"], 3), lift_to_drag=round(tr["CL"] / tr["CD"], 1), thrust_N=round(tr["T"], 2),
                   thrust_frac=round(tr["T"] / job["thrust"], 3),
                   modes={k: {a: (round(b, 3) if isinstance(b, float) else b) for a, b in v_.items()} if isinstance(v_, dict) else v_
                          for k, v_ in md.items()})
        out["trim"].append(row)
        why = []
        if abs(math.degrees(tr["de"])) > job["elevator_max_deg"]:
            why.append(f"elevator {math.degrees(tr['de']):.1f} deg (limit {job['elevator_max_deg']:g})")
        if tr["CL"] > 0.9 * pol["clmax"]:
            why.append(f"CL {tr['CL']:.2f} near the stall's {pol['clmax']:.2f}")
        if tr["T"] > job["thrust"]:
            why.append(f"thrust {tr['T']:.1f} N of {job['thrust']:g}")
        if why:
            out["findings"].append(dict(code="cant_trim", level="function", where=f"{V:.1f} m/s", msg="level flight needs " + ", ".join(why)))
        for k, v_ in md.items():
            if isinstance(v_, dict) and v_.get("level_1") is False:
                unstable = (k in ("short_period", "dutch_roll") and v_.get("zeta", 1) < 0)
                out["findings"].append(dict(code=f"{k}_below_level_1", level="function" if unstable else "improve",
                                            where=f"{V:.1f} m/s", msg=f"{k.replace('_', ' ')}: " + ", ".join(
                                                f"{a} {b:.3g}" for a, b in v_.items() if isinstance(b, float))
                                            + (": unstable" if unstable else ": under MIL-F-8785C level 1")))
    if sm < 0:
        out["findings"].insert(0, dict(code="unstable_in_pitch", level="safety", where="centre of mass", msg=(
            f"static margin {100 * sm:.1f} % of the chord: the centre of mass is {-1000 * sm * c:.0f} mm behind the neutral "
            "point. Move it forward, or enlarge the tailplane or its arm")))
    elif sm < 0.05:
        out["findings"].insert(0, dict(code="low_static_margin", level="function", where="centre of mass", msg=(
            f"static margin {100 * sm:.1f} % of the chord: 5-15 % is the usual band; it will be twitchy in pitch")))
    elif sm > 0.3:
        out["findings"].append(dict(code="high_static_margin", level="improve", where="centre of mass", msg=(
            f"static margin {100 * sm:.1f} %: nose-heavy, it trims with a lot of up elevator and loses speed range")))
    if job["jsbsim"] and out["trim"] and sm < 0:
        out["jsbsim_check"] = dict(skipped="unstable in pitch: there is no trim to hold")
    elif job["jsbsim"] and out["trim"]:
        V = sorted(speeds)[len(speeds) // 2]
        try:
            out["jsbsim_check"] = fly_jsbsim(job, D, ref, pol, float(V))
        except Exception as e:                                           # the static and linear results still stand
            out["jsbsim_check"] = dict(error=f"{type(e).__name__}: {e}")
    return out


if __name__ == "__main__":
    print(json.dumps(analyse(json.loads(sys.stdin.read())), default=float))
