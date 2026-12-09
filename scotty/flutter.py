"""Flutter of each lifting surface: a wing, tailplane or fin panel as a beam clamped at its root (or on its joint's
springs), polynomial bending and torsion modes, Theodorsen strip theory (R.T. Jones's C(k)) and the V-g method.
Highland's method for the speed jet (its scripts/turbojet/airframe.py flutter and goland), cut to what holds for any
plane. Checked against the Goland wing's published 137 m/s.

Each surface in the flight block (fixed_wing's sections) carries a `structure` block: the beam's EI and GJ (N m2, one
number or [root, tip]), or the panel's first bending and torsion frequencies (Hz: from stress_and_modes, or a tap test
with a phone on the tip), which scale an EI and GJ shaped as chord cubed; its mass (mass_kg spread as the chord, or
mass_kg_m); where its elastic axis and centre of mass sit (fractions of the chord from the leading edge, 0.35 and 0.40)
and its radius of gyration about the centre of mass (0.25 chords); root {k_flap_Nm_rad, k_pitch_Nm_rad} for a panel
on a joint.

Strips square to the beam at the full airspeed (no credit for sweep), incompressible, no tip loss, no structural damping.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

RHO = 1.225
MARGIN = 1.2            # flutter-free to 1.2 x the dive speed (14 CFR 23.629)
DIVE = 1.4              # the dive speed as top speed x 1.4 when not given (est)


def theodorsen(k):
    """C(k) by R.T. Jones's two-term approximation, within about 1-2 % of the exact Hankel form."""
    import numpy as np
    k = np.maximum(k, 1e-6)
    return 1 - 0.165 / (1 - 0.0455j / k) - 0.335 / (1 - 0.3j / k)


def flutter(s, b, a, m, s_a, i_a, ei, gj, rho, nb=6, nt=6, k_flap=None, k_pitch=None):
    """V-g flutter of a cantilever. Arrays along the elastic axis from the root (s from 0): semichord b, elastic axis a
    (semichords aft of mid-chord), mass m per length, static moment s_a (m times the centre of mass's distance aft of
    the elastic axis), inertia i_a about the elastic axis, EI, GJ. Given k_flap and k_pitch (N m/rad) the root turns on
    them. Returns the flutter speed (m/s, inf if none), its frequency and the first bending and torsion frequencies (Hz)."""
    import numpy as np
    L = s[-1]
    w = np.gradient(s)
    w[0] *= 0.5
    w[-1] *= 0.5
    eta = s / L
    bp = ([1] if k_flap is not None else []) + list(range(2, nb + 2))
    tp = ([0] if k_pitch is not None else []) + list(range(1, nt + 1))
    ph = np.array([eta ** p for p in bp])
    ph2 = np.array([p * (p - 1) * eta ** max(p - 2, 0) / L ** 2 for p in bp])
    ps = np.array([eta ** q for q in tp])
    ps1 = np.array([q * eta ** max(q - 1, 0) / L for q in tp])
    nb, nt = len(bp), len(tp)
    n = nb + nt
    M, K = np.zeros((n, n)), np.zeros((n, n))
    M[:nb, :nb] = (ph * m * w) @ ph.T
    M[:nb, nb:] = (ph * s_a * w) @ ps.T
    M[nb:, :nb] = M[:nb, nb:].T
    M[nb:, nb:] = (ps * i_a * w) @ ps.T
    K[:nb, :nb] = (ph2 * ei * w) @ ph2.T
    K[nb:, nb:] = (ps1 * gj * w) @ ps1.T
    if k_flap is not None:
        K[0, 0] += k_flap / L ** 2                       # the flap mode's slope at the root is 1/L
    if k_pitch is not None:
        K[nb, nb] += k_pitch
    f_bend = math.sqrt(min(np.linalg.eigvals(np.linalg.solve(M[:nb, :nb], K[:nb, :nb])).real)) / (2 * math.pi)
    f_tors = math.sqrt(min(np.linalg.eigvals(np.linalg.solve(M[nb:, nb:], K[nb:, nb:])).real)) / (2 * math.pi)
    Kinv = np.linalg.inv(K)
    bref = b[int(0.75 * (len(b) - 1))]
    pr = math.pi * rho
    pts = []
    for k in np.geomspace(3.0, 0.005, 600):
        B = bref / k                                     # V / omega
        C = theodorsen(k * b / bref)
        lh = -pr * b ** 2 + 2 * pr * b * C * 1j * B
        la = pr * b ** 2 * (1j * B + b * a) + 2 * pr * b * C * (B ** 2 + 1j * B * b * (0.5 - a))
        mh = -pr * b ** 3 * a + 2 * pr * b ** 2 * (a + 0.5) * C * 1j * B
        ma = (pr * b ** 3 * (-1j * B * (0.5 - a) + b * (0.125 + a * a))
              + 2 * pr * b ** 2 * (a + 0.5) * C * (B ** 2 + 1j * B * b * (0.5 - a)))
        A = np.zeros((n, n), complex)
        A[:nb, :nb] = -(ph * lh * w) @ ph.T
        A[:nb, nb:] = -(ph * la * w) @ ps.T
        A[nb:, :nb] = (ps * mh * w) @ ph.T
        A[nb:, nb:] = (ps * ma * w) @ ps.T
        for lam in np.linalg.eigvals(Kinv @ (M + A)):
            if lam.real > 0:
                om = 1 / math.sqrt(lam.real)
                pts.append((om * bref / k, lam.imag / lam.real, om))
    pts.sort()
    v_f, f_f = next(((v, om / (2 * math.pi)) for v, g, om in pts if g > 0), (math.inf, 0.0))
    return v_f, f_f, f_bend, f_tors


def strips(sec, st, n=61):
    """A surface's beam from its sections ([x, y, z, chord_mm, ...] root to tip) and its structure block: SI arrays."""
    import numpy as np
    sec = np.array(sec, float)
    le, ch = sec[:, :3] / 1000, sec[:, 3] / 1000
    s_sec = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(le, axis=0), axis=1))])   # shortcut: span along the leading edge, not the elastic axis
    s = np.linspace(0, s_sec[-1], n)
    c = np.interp(s, s_sec, ch)
    along = lambda v: np.interp(s / s[-1], [0, 1], v if isinstance(v, (list, tuple)) else [v, v])
    ea, cg, rg = along(st.get("ea_frac", 0.35)), along(st.get("cg_frac", 0.40)), along(st.get("r_cg_frac", 0.25))
    if "mass_kg_m" in st:
        m = along(st["mass_kg_m"])
    else:
        m = st["mass_kg"] * c / np.trapezoid(c, s)
    xa = (cg - ea) * c                                     # the centre of mass aft of the elastic axis, m
    b = c / 2
    return dict(s=s, b=b, a=(ea * c - b) / b, m=m, s_a=m * xa, i_a=m * ((rg * c) ** 2 + xa ** 2), c=c,
                ei=along(st["EI_Nm2"]) if "EI_Nm2" in st else (c / c[0]) ** 3,
                gj=along(st["GJ_Nm2"]) if "GJ_Nm2" in st else (c / c[0]) ** 3)


def surface(sec, st, rho):
    """One surface's flutter, its EI and GJ fitted to the given frequencies when it has them."""
    import numpy as np
    g = strips(sec, st)
    root = st.get("root") or {}
    kf, kp = root.get("k_flap_Nm_rad"), root.get("k_pitch_Nm_rad")
    args = lambda: (g["s"], g["b"], g["a"], g["m"], g["s_a"], g["i_a"], g["ei"], g["gj"], rho)
    fitted = []
    for _ in range(3):                                     # the joint springs make the fit not quite square: settle it
        if not ("f_bend_Hz" in st and "EI_Nm2" not in st or "f_tors_Hz" in st and "GJ_Nm2" not in st):
            break
        _, _, fb, ft = flutter(*args(), k_flap=kf, k_pitch=kp)
        if "f_bend_Hz" in st and "EI_Nm2" not in st:
            g["ei"] = g["ei"] * (st["f_bend_Hz"] / fb) ** 2
            fitted.append("EI")
        if "f_tors_Hz" in st and "GJ_Nm2" not in st:
            g["gj"] = g["gj"] * (st["f_tors_Hz"] / ft) ** 2
            fitted.append("GJ")
    v, f, fb, ft = flutter(*args(), k_flap=kf, k_pitch=kp)
    return dict(flutter_ms=round(float(v), 1) if v < math.inf else None, flutter_Hz=round(float(f), 2), bend_Hz=round(fb, 2), torsion_Hz=round(ft, 2),
                span_m=round(float(g["s"][-1]), 3), mass_kg=round(float(np.trapezoid(g["m"], g["s"])), 3),
                EI_root_Nm2=round(float(g["ei"][0]), 4), GJ_root_Nm2=round(float(g["gj"][0]), 4),
                fitted_to_frequencies=sorted(set(fitted)))


def run(spec: dict) -> dict:
    design = Path(spec["design"])
    if not design.is_file():
        return {"error": f"no design at {design}"}
    d = json.loads(design.read_text())
    fl = dict(d.get("flight") or {}, **(spec.get("flight") or {}))
    surfs = [s for s in fl.get("surfaces") or [] if s.get("structure")]
    if not surfs:
        return {"error": "no surface with a structure block: flight.surfaces[].structure {EI_Nm2 and GJ_Nm2, or f_bend_Hz and f_tors_Hz; "
                         "mass_kg or mass_kg_m; ea_frac 0.35, cg_frac 0.40, r_cg_frac 0.25; root {k_flap_Nm_rad, k_pitch_Nm_rad}}"}
    v_max = spec.get("v_max_ms") or fl.get("v_max_ms")
    v_dive = spec.get("v_dive_ms") or fl.get("v_dive_ms") or (v_max and DIVE * v_max)
    rho = float(spec.get("rho") or RHO)
    out, findings = {}, []
    for k, s in enumerate(surfs):
        st, name = s["structure"], s.get("name") or f"surface {k}"
        if not ("EI_Nm2" in st or "f_bend_Hz" in st) or not ("GJ_Nm2" in st or "f_tors_Hz" in st):
            return {"error": f"{name}.structure: EI_Nm2 or f_bend_Hz, and GJ_Nm2 or f_tors_Hz"}
        if not ("mass_kg" in st or "mass_kg_m" in st):
            return {"error": f"{name}.structure: mass_kg (the panel's, one side) or mass_kg_m"}
        if len(s.get("sections") or []) < 2:
            return {"error": f"{name}: sections, 2 or more [x, y, z, chord_mm, twist_deg] root to tip"}
        r = out[name] = surface(s["sections"], st, rho)
        vf = r["flutter_ms"]
        if vf and v_dive:
            r["margin"] = round(vf / v_dive, 2)
            if v_max and vf < v_max:
                findings.append(dict(severity="safety", id=f"{name}_flutters", what=f"{name} flutters at {vf} m/s, under its top speed {v_max} m/s",
                                     fix="stiffer in torsion (a closed skin or a D-box), the mass forward (a nose weight on the elastic axis), or a lower top speed"))
            elif vf < MARGIN * v_dive:
                findings.append(dict(severity="function", id=f"{name}_flutter_margin",
                                     what=f"{name} flutters at {vf} m/s, under {MARGIN} x its dive speed ({v_dive:.1f} m/s)",
                                     fix="stiffer in torsion, the centre of mass forward of the elastic axis, or the dive speed limited"))
        if r["torsion_Hz"] < 1.5 * r["bend_Hz"]:
            findings.append(dict(severity="improve", id=f"{name}_close_modes", what=f"{name}: torsion {r['torsion_Hz']} Hz is close to bending "
                                 f"{r['bend_Hz']} Hz: they couple easily", fix="more torsional stiffness: torsion at twice bending or more"))
    notes = [f"Sea-level air ({rho} kg/m3) unless rho is given; strips square to the beam at the full airspeed (no credit for sweep), "
             "incompressible (above Mach 0.5 it reads high), no structural damping credited.",
             "Each surface clamped at its root (or on root's springs): the body's own bending and the other surfaces are not coupled in."]
    if v_max and not (spec.get("v_dive_ms") or fl.get("v_dive_ms")):
        notes.append(f"Dive speed taken as {DIVE} x top speed: give v_dive_ms if it is known.")
    if not v_max:
        notes.append("No top speed given (v_max_ms): flutter speeds only, no margin.")
    return dict(surfaces=out, findings=findings, notes=notes, v_max_ms=v_max, v_dive_ms=v_dive and round(v_dive, 1))
