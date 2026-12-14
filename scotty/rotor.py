"""A rotor in hover: blade-element momentum on NeuralFoil polars, and its noise.

The numbers come from NeuralFoil (an XFOIL-trained net, MIT) through AeroSandbox (MIT, with the UIUC airfoil database).
They are not Scotty's dependencies: run() starts this file as its own program under uv, which fetches them once (about
100 MB) and caches them. JSON goes in on stdin and comes back on stdout.

The method is the one Highland's Scout props were sized with (polars at each element's Reynolds number), with Prandtl's
tip and hub losses, swirl (the tangential induction, Ning 2014), rotation's stall delay on the inner blade (Du & Selig
1998), Prandtl-Glauert on each element's lift at its own Mach number, and the profile drag scaled by CD_FACTOR, fitted to
one measured prop. It is static hover only: no climb, no forward flight (a warning past tip Mach 0.5, where
Prandtl-Glauert gets rough). The noise is an
isolated rotor's: Gutin's loading tones and the Brooks-Pope-Marcolini broadband (bpm.py, ported from AcousticAnalogies.jl).
It leaves out the tones an arm, a duct or another rotor adds, which on a small drone are often louder, so a bench
microphone has the last word.
"""
from __future__ import annotations

import json
import math
import shutil
import sys
from pathlib import Path

NEURALFOIL = "neuralfoil==0.3.3"
RHO, MU, C0, G = 1.225, 1.81e-5, 340.3, 9.81
CD_FACTOR = 1.6        # NeuralFoil's profile drag x this: fitted to UIUC's APC 10x5 power (3 rpm, mean -0.2 %); across UIUC's 77
                       # volume-1 props (that one among them) power reads -1.6 % mean (a drag-only fit to all of them gives 1.64): docs/validation.md
LOW_RE = 20000         # at 75 % radius: under it the polars (XFOIL's teacher) are unreliable
WIDE = 0.85            # chord / local radius between 25 and 60 % radius: over it strip theory on 2D polars reads far high
TRANSITION = dict(clean=dict(n_crit=9.0), rotor=dict(n_crit=5.0), tripped=dict(n_crit=9.0, xtr_upper=0.25))


def run(spec: dict) -> dict:
    """Run the model in its own uv environment."""
    uv = shutil.which("uv")
    if not uv:
        return {"error": "uv is not installed: see https://docs.astral.sh/uv/ (it fetches the airfoil model)"}
    from .cfd import uv_python
    return uv_python(uv, __file__, [NEURALFOIL], spec, 900)


# ---------------------------------------------------------------------------------------- below: run under uv only
def polars(airfoil, tcs, transition):
    """CL, CD and NeuralFoil's confidence on a (t/c, alpha, log Re) grid: the airfoil's shape, its thickness scaled."""
    import aerosandbox as asb
    import neuralfoil as nf
    import numpy as np
    from scipy.interpolate import RegularGridInterpolator

    base = foil(airfoil)
    if base.coordinates is None:
        raise ValueError(f"no airfoil called {airfoil!r} in the UIUC database")
    x = (1 - np.cos(np.linspace(0, np.pi, 81))) / 2
    yc, yt = base.local_camber(x), base.local_thickness(x)
    A, R = np.meshgrid(np.arange(-12.0, 20.01, 0.5), np.logspace(4, 6.5, 11), indexing="ij")
    tables = []
    for tc in tcs:
        y = yt * tc / base.max_thickness()
        shape = asb.Airfoil(name=f"{base.name}_t{tc:.3f}", coordinates=np.vstack([
            np.column_stack([x[::-1], (yc + y / 2)[::-1]]), np.column_stack([x[1:], (yc - y / 2)[1:]])]))
        r = nf.get_aero_from_airfoil(shape, alpha=A.ravel(), Re=R.ravel(), model_size="large", **TRANSITION[transition])
        tables.append([np.asarray(r[k]).reshape(A.shape) for k in ("CL", "CD", "analysis_confidence")])
    grid = (np.array(tcs), A[:, 0], np.log(R[0]))
    cl, cd, conf = (np.array([t[k] for t in tables]) for k in range(3))
    f = lambda v: RegularGridInterpolator(grid, v, bounds_error=False, fill_value=None)
    return f(cl), f(np.maximum(cd, 0.004)), f(conf), grid


def foil(airfoil):
    """A UIUC database name, or the airfoil's own [x, y] coordinates (Selig order: trailing edge over the top to the nose and back)."""
    import aerosandbox as asb
    import numpy as np
    if isinstance(airfoil, str):
        return asb.Airfoil(airfoil)
    return asb.Airfoil(name="own", coordinates=np.array(airfoil, float))


def section(pol, tc, th, phi, u, c, ap, cr, rR):
    """Each element's CL and CD at inflow angle phi with swirl ap (u the blade's speed there, cr its chord / radius, rR
    its radius / the tip's): NeuralFoil's, incompressible, with rotation's stall delay on CL (Du & Selig, AIAA
    98-0021, 1998, hovering so Lambda = 1, a = b = d = 1: CL + f (CL_lin - CL), f = (1.6 (c/r) / 0.1267 (1 - (c/r)^(R/r))
    / (1 + (c/r)^(R/r)) - 1) / 2 pi held to 0-1, CL_lin the polar's own slope from 0 to 4 deg carried on) and
    Prandtl-Glauert's 1 / sqrt(1 - M^2) at the element's own Mach number."""
    import numpy as np
    cl_f, cd_f, _, (TC, AL, LRE) = pol
    W = u * (1 - ap) / np.cos(phi)
    re = RHO * W * c / MU
    pts = np.column_stack([np.clip(tc, TC[0], TC[-1]), np.clip(np.degrees(th - phi), AL[0], AL[-1]), np.clip(np.log(re), LRE[0], LRE[-1])])
    cl = stall_delay(cl_f, pts, cr, rR)
    return cl / np.sqrt(1 - np.minimum(W / C0, 0.9) ** 2), CD_FACTOR * cd_f(pts), pts, W, re


def stall_delay(cl_f, pts, cr, rR):
    """CL at pts ([t/c, alpha deg, log Re] rows) with rotation's stall delay, as section() describes; ducted_rotor gives
    DuctAPE the same blades through it."""
    import numpy as np
    cl, p0, p4 = cl_f(pts), pts.copy(), pts.copy()
    p0[:, 1], p4[:, 1] = 0.0, 4.0
    c0 = cl_f(p0)
    lin = c0 + (cl_f(p4) - c0) / 4 * pts[:, 1]
    e = cr ** (1 / rR)
    f = np.clip((1.6 * cr / 0.1267 * (1 - e) / (1 + e) - 1) / (2 * math.pi), 0.0, 1.0)
    return cl + f * np.maximum(lin - cl, 0)


def bemt(geo, R, B, rpm, pol, n=60):
    """Thrust (N), torque (N m) and the span's rows at one rpm, hovering. geo: rows of r, chord (m), pitch (rad), t/c."""
    import numpy as np
    conf_f = pol[2]
    edges = np.linspace(geo[0, 0], min(geo[-1, 0], R), n + 1)
    rs, dr = (edges[:-1] + edges[1:]) / 2, np.diff(edges)
    c, th, tc = (np.interp(rs, geo[:, 0], geo[:, k]) for k in (1, 2, 3))
    om = rpm * math.pi / 30
    hub = geo[0, 0]
    lo, hi = np.full(n, 1e-5), np.full(n, 0.9)
    for _ in range(50):                                  # bisection on each element's inflow angle, all at once
        phi = (lo + hi) / 2
        sp, cp = np.sin(phi), np.cos(phi)
        F = (2 / np.pi * np.arccos(np.minimum(1.0, np.exp(-B * (R - rs) / (2 * rs * sp))))           # Prandtl's tip loss
             * 2 / np.pi * np.arccos(np.minimum(1.0, np.exp(-B * (rs - hub) / (2 * hub * sp)))))     # and hub loss
        cl, cd, pts, W, re = section(pol, tc, th, phi, om * rs, c, 0.0, c / rs, rs / R)
        for _ in range(3):                               # swirl: a' / (1 - a') = sigma' Cy / (4 F sin cos) (Ning, 2014)
            k = B * c * (cl * sp + cd * cp) / (8 * np.pi * rs * np.maximum(F, 1e-3) * sp * cp)
            ap = np.clip(k / (1 + k), 0, 0.5)
            cl, cd, pts, W, re = section(pol, tc, th, phi, om * rs, c, ap, c / rs, rs / R)
        dT = B * 0.5 * RHO * W ** 2 * c * (cl * cp - cd * sp)
        more = dT > 4 * np.pi * RHO * rs * F * (W * sp) ** 2
        lo, hi = np.where(more, phi, lo), np.where(more, hi, phi)
    dQ = B * 0.5 * RHO * W ** 2 * c * (cl * sp + cd * cp) * rs
    rows = dict(r=rs, dr=dr, c=c, w=W, phi=np.degrees(phi), alpha=np.degrees(th - phi), cl=cl, re=re, conf=conf_f(pts))
    return float(np.sum(dT * dr)), float(np.sum(dQ * dr)), rows


def a_weight(f):
    f2 = f * f
    ra = 12194 ** 2 * f2 * f2 / ((f2 + 20.6 ** 2) * math.sqrt((f2 + 107.7 ** 2) * (f2 + 737.9 ** 2)) * (f2 + 12194 ** 2))
    return 20 * math.log10(ra) + 2.0


def noise(T, Q, rpm, R, dist, B, rows, obs_deg, tripped, te):
    """One rotor at dist m: Gutin's loading tones (harmonics 1-3, at their loudest angle) and the BPM broadband in
    1/3-octave bands, obs_deg below the rotor plane."""
    import bpm
    import numpy as np
    from scipy.special import jv
    W, Re = rpm * math.pi / 30, 0.8 * R
    tones = []
    for h in (1, 2, 3):
        th = np.radians(np.arange(5, 176, 1.0))
        p = h * B * W / (2 * math.sqrt(2) * math.pi * C0 * dist) * np.abs(-T * np.cos(th) + Q * C0 / (W * Re ** 2)) \
            * np.abs(jv(h * B, h * B * W * Re * np.sin(th) / C0))
        f, L = h * B * rpm / 60, 20 * math.log10(max(float(p.max()), 1e-12) / 20e-6)
        tones.append(dict(f_Hz=round(f), dB=round(L, 1), dBA=round(L + a_weight(f), 1)))
    f = bpm.third_octaves(100, 20000)                    # 24 bands; labelled below by their nominal centres
    s = bpm.rotor(f, rows["r"], rows["dr"], rows["c"], rows["w"], rows["alpha"], rows["phi"], rpm, B, dist, obs_deg, tripped,
                  *te, c0=C0, nu=MU / RHO)
    s["total"] = sum(s.values())
    db = lambda e: 10 * math.log10(max(e, 1e-30))
    bb = {k: [round(db(e), 1) if e > 1 else None for e in v]       # None: under 0 dB; a source under it throughout is left out
          for k, v in s.items() if v.max() > 1 or k == "total"}
    bb = dict(f_Hz=[n * 10 ** e for e in range(3) for n in (100, 125, 160, 200, 250, 315, 400, 500, 630, 800)][:24],
              **bb, dB=round(db(s["total"].sum()), 1),
              dBA=round(db(sum(e * 10 ** (a_weight(x) / 10) for x, e in zip(f, s["total"]))), 1))
    return dict(tones=tones, broadband=bb, dBA=round(10 * math.log10(sum(10 ** (x["dBA"] / 10) for x in tones + [bb])), 1))


def main():
    import numpy as np
    sys.path.append(str(Path(__file__).parent))          # bpm.py: -I leaves this file's folder off the path
    s = json.load(sys.stdin)
    obs_deg, te = float(s.get("observer_deg", 35)), (s.get("te_thickness_mm"), s.get("te_angle_deg"))
    if not -90 <= obs_deg <= 90:
        return print(json.dumps({"error": "observer_deg is the angle below the rotor plane: -90 to 90"}))
    if (te[0] is None) != (te[1] is None) or (te[0] is not None and (te[0] <= 0 or te[1] < 0)):
        return print(json.dumps({"error": "give both te_thickness_mm (over 0) and te_angle_deg for trailing-edge bluntness"}))
    R, B = s["diameter_mm"] / 2000, int(s.get("blades", 2))
    st = np.array([row + [None] * (4 - len(row)) for row in s["stations"]], dtype=object)
    own = None
    if any(t is None for t in st[:, 3]):
        own = float(foil(s.get("airfoil", "sd7037")).max_thickness())
    geo = np.array([[r / 1000, c / 1000, math.radians(p), own if t is None else t] for r, c, p, t in st], dtype=float)
    tcs = sorted({round(t, 3) for t in geo[:, 3]})
    tcs = tcs if len(tcs) > 1 else [tcs[0] - 0.005, tcs[0] + 0.005]
    pol = polars(s.get("airfoil", "sd7037"), tcs, s.get("transition", "rotor"))
    D, out, notes = 2 * R, {}, []

    def point(rpm):
        T, Q, rows = bemt(geo, R, B, rpm, pol)
        n, P = rpm / 60, Q * rpm * math.pi / 30
        return T, Q, P, rows, dict(rpm=round(rpm), thrust_g=round(T / G * 1000, 1), torque_Nmm=round(Q * 1000, 2), shaft_W=round(P, 2),
                                   ct=round(T / (RHO * n ** 2 * D ** 4), 4), cp=round(P / (RHO * n ** 3 * D ** 5), 4))

    low_re = []

    def at75(rows):
        re75 = float(np.interp(0.75 * R, rows["r"], rows["re"]))
        if re75 < LOW_RE:
            low_re.append(re75)
        return re75

    if s.get("rpm"):
        pts = [point(float(r)) for r in s["rpm"]]
        out["curve"] = [dict(p[4], re_75=int(at75(p[3]))) for p in pts]
    if s.get("thrust_g"):
        want, rpm = s["thrust_g"] * G / 1000, 5000.0
        for _ in range(60):                              # thrust goes about as rpm squared
            T, Q, P, rows, row = point(rpm)
            if abs(T / want - 1) < 1e-4 or T <= 0:
                break
            rpm *= math.sqrt(want / T)
        if T <= 0:
            return print(json.dumps({"error": "the blade makes no thrust: check the pitch angles"}))
        i = int(np.argmin(np.abs(rows["r"] - 0.75 * R)))
        tip = rpm * math.pi / 30 * R
        h = dict(row, fm=round(T ** 1.5 / math.sqrt(2 * RHO * math.pi * R * R) / P, 3), tip_m_s=round(tip, 1), tip_mach=round(tip / C0, 3),
                 re_75=int(rows["re"][i]), cl_75=round(float(rows["cl"][i]), 3), alpha_75=round(float(rows["alpha"][i]), 2),
                 max_alpha_deg=round(float(rows["alpha"].max()), 1), min_confidence=round(float(rows["conf"].min()), 2))
        out["hover"] = h
        at75(rows)
        if tip / C0 > 0.5:
            notes.append("tip Mach over 0.5: lift is corrected by Prandtl-Glauert, which grows rough toward Mach 0.7; drag rise is not modelled")
        if h["min_confidence"] < 0.5:
            notes.append("NeuralFoil is unsure somewhere on the span (confidence under 0.5): stalled or outside its training")
        n_rot, transition = int(s.get("rotors", 1)), s.get("transition", "rotor")
        tripped = transition != "clean"
        te_m = (te[0] / 1000, float(te[1])) if te[0] is not None else (None, None)
        out["noise"] = {}
        for d in s.get("noise_at_m") or [1.0, 10.0]:
            one = noise(T, Q, rpm, R, float(d), B, rows, obs_deg, tripped, te_m)
            out["noise"][f"{d:g} m"] = dict(one, all_rotors_dBA=round(one["dBA"] + 10 * math.log10(n_rot), 1), rotors=n_rot)
        notes.append(f"broadband: Brooks-Pope-Marcolini airfoil self-noise per blade element, {obs_deg:g} deg below the rotor "
                     f"plane (tones are at their loudest angle), ported from AcousticAnalogies.jl. Its boundary layer is NACA "
                     f"0012's, {'tripped' if tripped else 'untripped'} (transition={transition}), at each element's angle of "
                     f"attack whatever the airfoil; " + ("no laminar vortex shedding (tripped)" if tripped else
                     "laminar vortex shedding on elements under Re 160,000") + "; flat tip")
        if te[0] is None:
            notes.append("trailing-edge bluntness left out: give te_thickness_mm and te_angle_deg to add it")
    inner = np.linspace(0.25, 0.6, 15) * R
    wide = round(float((np.interp(inner, geo[:, 0], geo[:, 1]) / inner).max()), 2)    # as the note shows it
    if wide > WIDE:
        notes.append(f"the blade's chord is {wide:.2f} of the local radius inboard (over {WIDE}): too wide there for blade "
                     "elements on 2D polars, which read high. On the six measured props like it (UIUC's tapered DA4052 with "
                     "2 to 4 blades, Graupner's CAM Slim 9x5) thrust read +26 % mean (up to +49 %) and power +36 % mean (up to +52 %). "
                     "Narrow the root, or read both as upper bounds")
    if low_re:
        notes.append(f"Reynolds number at 75 % radius down to {int(min(low_re)):,}: under {LOW_RE:,} the airfoil polars are "
                     "past what XFOIL (NeuralFoil's teacher) predicts well; on 15 UIUC points at 5,000-19,000 thrust read "
                     "1-24 % low, 13 % on average. Read thrust there as a lower bound")
    notes.append(f"est: hover blade-element momentum with swirl and stall delay on NeuralFoil polars (profile drag x {CD_FACTOR}, "
                 "fitted to one prop), isolated rotor. Against 90 UIUC props measured static (255 points at 75 % radius "
                 "Reynolds numbers over 20,000, wide-root blades apart): thrust -0.2 % mean, 8 % mean error, 9 % at 68 % of points "
                 "and 15 % at 90 %; power -1.6 % mean, 10 % mean error, 12 % and 21 %. With the section known (DA4002, DA4022) "
                 "thrust +4 % mean, power +9 %; power reads low on high pitch (P/D over 0.8: -8 %) and high under Re 35,000 "
                 "(+7 %). The airfoil you name moves it as much. Noise leaves out arm, duct and rotor-rotor tones, which a bench microphone measures")
    out["notes"] = notes
    print(json.dumps(out))


if __name__ == "__main__":
    main()
