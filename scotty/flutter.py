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

free: the whole plane free in the air (mass, centre of mass and inertia from the assembly): the structured surfaces bend
and twist on a rigid body that heaves and pitches (symmetric) or rolls (antisymmetric), surfaces without a structure
block ride it. The time-domain form (Jones's C as two lag states a strip) gives every root at a speed in one eigenvalue
solve, rigid modes included, where V-g has none for modes without stiffness.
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


def weights(s):
    """Trapezoid weights along s."""
    import numpy as np
    w = np.gradient(s)
    w[0] *= 0.5
    w[-1] *= 0.5
    return w


def shapes(s, nb, nt, k_flap=None, k_pitch=None):
    """Polynomial bending (and its curvature) and torsion (and its twist rate) shapes of a beam clamped at s=0, or on
    root springs: a rigid flap and a rigid pitch shape added."""
    import numpy as np
    L = s[-1]
    eta = s / L
    bp = ([1] if k_flap is not None else []) + list(range(2, nb + 2))
    tp = ([0] if k_pitch is not None else []) + list(range(1, nt + 1))
    return (np.array([eta ** p for p in bp]), np.array([p * (p - 1) * eta ** max(p - 2, 0) / L ** 2 for p in bp]),
            np.array([eta ** q for q in tp]), np.array([q * eta ** max(q - 1, 0) / L for q in tp]))


def loads(b, a, k, bref, rho):
    """Theodorsen's lift and moment per unit length on strips of semichord b and axis a, divided by omega squared, for
    plunge h (down) and pitch alpha (nose up) at reduced frequency k on the reference semichord bref."""
    pr = math.pi * rho
    B = bref / k                                         # V / omega
    C = theodorsen(k * b / bref)
    lh = -pr * b ** 2 + 2 * pr * b * C * 1j * B
    la = pr * b ** 2 * (1j * B + b * a) + 2 * pr * b * C * (B ** 2 + 1j * B * b * (0.5 - a))
    mh = -pr * b ** 3 * a + 2 * pr * b ** 2 * (a + 0.5) * C * 1j * B
    ma = (pr * b ** 3 * (-1j * B * (0.5 - a) + b * (0.125 + a * a))
          + 2 * pr * b ** 2 * (a + 0.5) * C * (B ** 2 + 1j * B * b * (0.5 - a)))
    return lh, la, mh, ma


def flutter(s, b, a, m, s_a, i_a, ei, gj, rho, nb=6, nt=6, k_flap=None, k_pitch=None):
    """V-g flutter of a cantilever. Arrays along the elastic axis from the root (s from 0): semichord b, elastic axis a
    (semichords aft of mid-chord), mass m per length, static moment s_a (m times the centre of mass's distance aft of
    the elastic axis), inertia i_a about the elastic axis, EI, GJ. Given k_flap and k_pitch (N m/rad) the root turns on
    them. Returns the flutter speed (m/s, inf if none), its frequency and the first bending and torsion frequencies (Hz)."""
    import numpy as np
    L = s[-1]
    w = weights(s)
    ph, ph2, ps, ps1 = shapes(s, nb, nt, k_flap, k_pitch)
    nb, nt = len(ph), len(ps)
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
    pts = []
    for k in np.geomspace(3.0, 0.005, 600):
        lh, la, mh, ma = loads(b, a, k, bref, rho)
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
    return dict(s=s, b=b, a=(ea * c - b) / b, m=m, s_a=m * xa, i_a=m * ((rg * c) ** 2 + xa ** 2), c=c, ea=ea,
                le=np.array([np.interp(s, s_sec, le[:, i]) for i in range(3)]).T,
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


def model(parts, rigid, nb=4, nt=4):
    """Mass and stiffness of a half plane and its aero as a function of k. parts: [dict(g (strips), flex, x (forward of
    the centre of mass, m, per strip), y (outboard, m), kf, kp)]; rigid: the half plane's rigid mass matrix, 2x2 for
    symmetric (heave down, pitch nose up), 1x1 for antisymmetric (roll, the right wing down), None for clamped. A flex
    part bends and twists on the body; the others ride it rigidly. Returns M, K, the strip sets, bref, and M's rigid block from
    the strips alone (the body's own is rigid minus it)."""
    import numpy as np
    nr = 0 if rigid is None else len(rigid)
    sets, n = [], nr
    for q in parts:
        g = q["g"]
        if q["flex"]:
            ph, ph2, ps, ps1 = shapes(g["s"], nb, nt, q.get("kf"), q.get("kp"))
            sets.append(dict(q, off=n, ph=ph, ph2=ph2, ps=ps, ps1=ps1))
            n += len(ph) + len(ps)
        else:
            sets.append(dict(q, off=None))
    M, K = np.zeros((n, n)), np.zeros((n, n))
    for q in sets:
        g, w, npt = q["g"], weights(q["g"]["s"]), len(q["g"]["s"])
        H, Al = np.zeros((n, npt)), np.zeros((n, npt))
        if nr == 2:
            H[0], H[1], Al[1] = 1, -q["x"], 1
        elif nr == 1:
            H[0] = q["y"]
        if q["off"] is not None:
            o, nbp, ntp = q["off"], len(q["ph"]), len(q["ps"])
            H[o:o + nbp], Al[o + nbp:o + nbp + ntp] = q["ph"], q["ps"]
            K[o:o + nbp, o:o + nbp] = (q["ph2"] * g["ei"] * w) @ q["ph2"].T
            K[o + nbp:o + nbp + ntp, o + nbp:o + nbp + ntp] = (q["ps1"] * g["gj"] * w) @ q["ps1"].T
            if q.get("kf") is not None:
                K[o, o] += q["kf"] / g["s"][-1] ** 2
            if q.get("kp") is not None:
                K[o + nbp, o + nbp] += q["kp"]
        q.update(H=H, Al=Al, w=w)
        M += (H * g["m"] * w) @ H.T + (H * g["s_a"] * w) @ Al.T + (Al * g["s_a"] * w) @ H.T + (Al * g["i_a"] * w) @ Al.T
    strips_rigid = M[:nr, :nr].copy()
    if nr:
        M[:nr, :nr] = rigid
    b0 = next((q["g"]["b"] for q in sets if q["flex"]), sets[0]["g"]["b"])
    return M, K, sets, b0[int(0.75 * (len(b0) - 1))], strips_rigid


def roots(M, K, sets, rho, V):
    """Every root (growth + i omega, 1/s) at airspeed V, in the time domain: Theodorsen's strips with R.T. Jones's C as
    two lag states a strip, C w = w/2 + 0.165 z1 + 0.335 z2, z_j' = beta_j V/b (w - z_j), w the downwash at 3/4 chord.
    Rigid modes (no stiffness) come out right, with no root matching as p-k needs."""
    import numpy as np
    n = len(M)
    Qdd, Qd, Q0, Qz, Zq, Zd, Zz = np.zeros((n, n)), np.zeros((n, n)), np.zeros((n, n)), [], [], [], []
    for q in sets:
        g, H, Al, w = q["g"], q["H"], q["Al"], q["w"]
        b, a = g["b"], g["a"]
        P, Lc, e, r = math.pi * rho * b ** 2, 2 * math.pi * rho * V * b, b * (0.5 - a), b * (a + 0.5)
        Ww = lambda c: H * (-c[0] * w) + Al * (c[1] * w)                  # generalised force of lift c[0], moment c[1] per unit motion
        Hd = H.T + e[:, None] * Al.T                                       # downwash per unit rate
        Qdd += Ww((P, P * b * a)) @ H.T + Ww((-P * b * a, -P * b ** 2 * (0.125 + a * a))) @ Al.T
        Qd += Ww((P * V, -P * V * e)) @ Al.T + Ww((0.5 * Lc, 0.5 * Lc * r)) @ Hd
        Q0 += Ww((0.5 * Lc * V, 0.5 * Lc * r * V)) @ Al.T
        for c, beta in ((0.165, 0.0455), (0.335, 0.3)):
            Qz.append(Ww((c * Lc, c * Lc * r)))
            rate = beta * V / b
            Zq.append(rate[:, None] * V * Al.T)
            Zd.append(rate[:, None] * Hd)
            Zz.append(rate)
    Mi = np.linalg.inv(M - Qdd)
    nz = sum(len(z) for z in Zz)
    S = np.zeros((2 * n + nz, 2 * n + nz))
    S[:n, n:2 * n] = np.eye(n)
    S[n:2 * n, :n] = Mi @ (Q0 - K)
    S[n:2 * n, n:2 * n] = Mi @ Qd
    S[n:2 * n, 2 * n:] = Mi @ np.hstack(Qz)
    o = 2 * n
    for zq, zd, zz in zip(Zq, Zd, Zz):
        S[o:o + len(zz), :n], S[o:o + len(zz), n:2 * n] = zq, zd
        S[o:o + len(zz), o:o + len(zz)] = -np.diag(zz)
        o += len(zz)
    p = np.linalg.eigvals(S)
    return p[p.imag >= 0]


def onset(M, K, sets, rho, speeds, w_min=1.0):
    """The first speed an oscillating root grows (flutter: speed, Hz) and the first a still one does (divergence, or the
    body statically unstable): from the largest growth among each kind, speed by speed."""
    import numpy as np
    fl, dv, prev = None, None, None
    for V in speeds:
        p = roots(M, K, sets, rho, V)
        osc, still = p[p.imag > w_min], p[p.imag <= w_min]
        top = osc[np.argmax(osc.real)] if len(osc) else None
        tol = 1e-6 * V
        if fl is None and top is not None and top.real > tol:
            v = V if prev is None or prev[1] >= 0 else prev[0] + (V - prev[0]) * -prev[1] / (top.real - prev[1])
            fl = (float(v), float(top.imag / (2 * math.pi)))
        if dv is None and len(still) and still.real.max() > tol:
            dv = float(V)
        prev = (V, top.real if top is not None else -1.0)
        if fl and dv:
            break
    return fl, dv

def free_body(spec, d, fl, rho, vtop):
    """The whole plane free in the air: each structured surface bends and twists on a body that heaves, pitches and
    rolls; the other surfaces (a tail without a structure block) ride the body rigidly. Mass, centre of mass and inertia
    from the placed parts (as fixed_wing). The symmetric case (heave, pitch) and the antisymmetric (roll), each in the time domain."""
    import numpy as np
    from . import flight
    design = Path(spec["design"]).resolve()
    asm = Path(spec.get("assembly_dir") or design.parent / "assembly") / "assembly.json"
    if not asm.is_file():
        return {"error": f"free needs the plane's mass and inertia: no assembly at {asm}: run assemble_in_blender first"}
    try:
        m, cg, R, I = flight.mass_props(d, json.loads(asm.read_text()), fl)
    except ValueError as e:
        return {"error": str(e)}
    aft = -R[0]
    parts, fins = [], []
    for k, sf in enumerate(fl.get("surfaces") or []):
        name, st = sf.get("name") or f"surface {k}", sf.get("structure")
        if len(sf.get("sections") or []) < 2:
            return {"error": f"{name}: sections, 2 or more [x, y, z, chord_mm, twist_deg] root to tip"}
        g = strips(sf["sections"], st or dict(mass_kg_m=0.0, ea_frac=0.25), 31 if st is None else 61)
        r = (g["le"] + (g["ea"] * g["c"])[:, None] * aft - cg) @ R.T       # the axis's points: forward, right, down
        if np.ptp(r[:, 2]) > np.ptp(r[:, 1]):
            fins.append(name)                                              # shortcut: fins left out (yaw and sideslip not modelled), add them for tail flutter
            continue
        root = (st or {}).get("root") or {}
        parts.append(dict(g=g, flex=st is not None, x=r[:, 0], y=np.abs(r[:, 1]), kf=root.get("k_flap_Nm_rad"), kp=root.get("k_pitch_Nm_rad")))
    V = np.linspace(vtop / 100, vtop, 100)
    out = dict(mass_kg=round(m, 3), Iyy_kgm2=round(float(I[1, 1]), 4), Ixx_kgm2=round(float(I[0, 0]), 4), fins_left_out=fins)
    for case, rigid in (("symmetric", np.diag([m / 2, I[1, 1] / 2])), ("antisymmetric", np.diag([I[0, 0] / 2]))):
        M, K, sets, bref, own = model(parts, rigid)
        if np.linalg.eigvalsh(rigid - own).min() <= 0:
            return {"error": f"free, {case}: the structure blocks' panels carry more mass or inertia ({np.round(np.diag(own), 4).tolist()} a side) "
                             f"than the placed parts give the half plane ({np.round(np.diag(rigid), 4).tolist()}): check mass_kg and the parts' mass_g"}
        fl_, dv = onset(M, K, sets, rho, V)
        out[case] = dict(flutter_ms=round(fl_[0], 1) if fl_ else None, flutter_Hz=round(fl_[1], 2) if fl_ else None,
                         still_root_grows_ms=round(dv, 1) if dv else None)
    return out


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
    free = None
    if spec.get("free"):
        fv = [r["flutter_ms"] for r in out.values() if r["flutter_ms"]]
        free = free_body(spec, d, fl, rho, 1.5 * v_dive if v_dive else 2 * min(fv) if fv else 300.0)
        if "error" in free:
            return free
        bend = min(r["bend_Hz"] for r in out.values())
        for case in ("symmetric", "antisymmetric"):
            c = free[case]
            if c["flutter_ms"] and c["flutter_Hz"] < 1.2 * bend:                 # at the wing's bending, not between it and torsion
                c["kind"] = "body freedom: the body's pitch or roll couples with the wing's bending"
            vf = c["flutter_ms"]
            if vf and v_dive and vf < MARGIN * v_dive:
                sev = "safety" if v_max and vf < v_max else "function"
                findings.append(dict(severity=sev, id=f"free_{case}_flutter", what=f"the whole plane flutters {case}ally at {vf} m/s "
                                     f"({c['flutter_Hz']} Hz), under {'its top speed' if sev == 'safety' else f'{MARGIN} x its dive speed'}",
                                     fix="stiffer wing in bending and torsion; for body freedom, more pitch inertia or the centre of mass forward"))
            if c["still_root_grows_ms"] and v_dive and c["still_root_grows_ms"] < v_dive:
                findings.append(dict(severity="function", id=f"free_{case}_still_root", what=f"a non-oscillating root grows from "
                                     f"{c['still_root_grows_ms']} m/s ({case}): wing divergence or the plane statically unstable",
                                     fix="fixed_wing's static margin settles which; downwash on the tail is not modelled here"))
    notes = [f"Sea-level air ({rho} kg/m3) unless rho is given; strips square to the beam at the full airspeed (no credit for sweep), "
             "incompressible (above Mach 0.5 it reads high), no structural damping credited.",
             "Each surface clamped at its root (or on root's springs); free: true adds the whole plane free in the air."]
    if v_max and not (spec.get("v_dive_ms") or fl.get("v_dive_ms")):
        notes.append(f"Dive speed taken as {DIVE} x top speed: give v_dive_ms if it is known.")
    if not v_max:
        notes.append("No top speed given (v_max_ms): flutter speeds only, no margin.")
    if free:
        notes.append("free: the plane free in heave, pitch and roll (time domain); the body itself rigid (its bending not coupled), fins "
                     "left out, no downwash on the tail (it reads the plane more stable than it is).")
    return dict(surfaces=out, free=free, findings=findings, notes=notes, v_max_ms=v_max, v_dive_ms=v_dive and round(v_dive, 1))
