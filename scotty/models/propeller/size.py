"""The propeller's blade, designed for hover. Run under uv by __init__.py (NeuralFoil and numpy live there, not in
Scotty): the spec as JSON on stdin, the sized blade as JSON on stdout. No network, no randomness: the same spec gives the
same blade.

Method (each step's simplification is listed in __init__.py's docstring and docs/models.md):
1. rpm, when the spec leaves it out: the rpm that gives a thrust coefficient of CT_DESIGN, held under TIP_LIMIT.
2. The ideal hovering rotor: uniform induced velocity v = sqrt(T / (2 rho A)) through the disc (momentum theory's
   minimum induced loss), so each station's inflow angle is atan(v / (omega r)).
3. Pitch = inflow angle + one design angle of attack, the best lift / drag on rotor.py's own polars at 75 % radius.
4. Chord from blade-element = momentum at each station with Prandtl's tip loss, held between a printable floor and a
   planform cap; from 25 % radius out the cap is also rotor.WIDE x the radius, the widest blade rotor_hover is validated
   for (docs/validation.md).
5. One scale on the ideal chord, iterated until rotor.py's own bemt() (the function rotor_hover runs) gives the thrust
   at that rpm.
"""
import json
import math
import sys
from pathlib import Path

AIRFOIL = "sd7037"        # rotor_hover's default; its thickness is scaled along the blade
STATIONS = 16             # hub to tip, evenly spaced
TC_TIP, TC_INNER, TC_SHANK = 0.09, 0.16, 0.30   # thickness / chord: the airfoil's own 9 % at the tip, growing to 16 %
                          # inboard, plus a shank's 30 % more in the last tenth by the hub, where the bending is
CT_DESIGN = 0.11          # T / (rho n^2 D^4): between UIUC's static APC 10x5 (0.094-0.099) and DA4002 5x3.75 (0.12-0.13),
                          # the two measured props rotor.py is checked on (evals/test_rotor.py)
TIP_LIMIT = 120.0         # m/s, tip Mach 0.35: rotor noise climbs steeply with tip speed
C_MAX = 0.25              # chord / tip radius, the widest the blade gets
ROOT_CHORD = 1.7          # chord at the hub / hub radius: as wide as the hub holds at the root's pitch
ROOT_FLARE = 1.0          # the chord cap's growth per mm of radius out of the hub
PITCH_MAX = 35.0          # deg: the ideal root pitch runs past 50 deg, which no hub holds
PRINT_T = 1.2             # mm: the chord floor keeps each section at least this thick
TE_MM = 0.5               # trailing-edge thickness, mm (no more than TE_SHARE of the section's thickness)
TE_SHARE = 0.4
AXIS = 0.4                # the blade's straight stacking axis, as a share of chord from the leading edge
HUB_MIN, HUB_COVER = 6.0, 1.0   # mm: the hub's least height, and what it stands proud of the root section each side


def design(s):
    import numpy as np
    import rotor                                         # scotty/rotor.py, as a plain module (see main)
    R, rh, B, T = s["diameter_mm"] / 2000, s["hub_diameter_mm"] / 2000, int(s["blades"]), float(s["thrust_n"])
    D = 2 * R
    rpm = s.get("rpm")
    chosen = not rpm
    if chosen:
        rpm = 60 * min(math.sqrt(T / (CT_DESIGN * rotor.RHO * D ** 4)), TIP_LIMIT / (math.pi * D))
        rpm = max(10 * math.floor(rpm / 10), 10)
    om = rpm * math.pi / 30
    x = np.linspace(0, 1, STATIONS)
    r = rh + (R - rh) * x
    tc = np.round(TC_TIP + (TC_INNER - TC_TIP) * (1 - x) ** 2 + TC_SHANK * (1 - x) ** 8, 3)
    pol = rotor.polars(AIRFOIL, sorted(set(tc.tolist())), "rotor")       # the grid rotor_hover builds for these stations
    cl_f, cd_f = pol[0], pol[1]

    v = math.sqrt(T / (2 * rotor.RHO * math.pi * R * R))
    phi = np.arctan2(v, om * r)
    W = om * r / np.cos(phi)

    def aero(tcs, alpha, chord, speed):
        pts = np.column_stack([tcs, np.full(len(tcs), alpha), np.log(np.maximum(rotor.RHO * speed * chord / rotor.MU, 1e4))])
        return cl_f(pts), rotor.CD_FACTOR * cd_f(pts)

    i75 = int(np.argmin(np.abs(r - 0.75 * R)))
    alphas = np.arange(2.0, 8.01, 0.25)
    ld = [float(a[0] / b[0]) for a, b in (aero(tc[i75:i75 + 1], al, 0.12 * R, W[i75:i75 + 1]) for al in alphas)]
    alpha = float(alphas[int(np.argmax(ld))])

    F = 2 / np.pi * np.arccos(np.minimum(1.0, np.exp(-B * (R - r) / (2 * r * np.sin(phi)))))
    ideal = np.full(STATIONS, 0.12 * R)
    for _ in range(4):                                   # the chord sets the Reynolds number that sets the lift
        cl, cd = aero(tc, alpha, ideal, W)
        ideal = 8 * np.pi * r * F * v * v / (B * W * W * np.maximum(cl * np.cos(phi) - cd * np.sin(phi), 0.05))
    hi = np.minimum(C_MAX * R, ROOT_CHORD * rh + ROOT_FLARE * (r - rh))
    inner = r >= 0.25 * R - (R - rh) / (STATIONS - 1)   # from the station inside 25 % radius out: rotor_hover's check reads
    hi = np.where(inner, np.minimum(hi, rotor.WIDE * r), hi)   # 0.25-0.6 R, and measured blades wider there read 26 % high
    lo = np.minimum(PRINT_T / 1000 / tc, hi)             # a blade too small to print keeps its planform: the check says so
    pitch = np.minimum(np.degrees(phi) + alpha, PITCH_MAX)

    def blade(scale):
        st = np.column_stack([r * 1000, np.clip(scale * ideal, lo, hi) * 1000, pitch, tc]).round(3)
        st[:, :3] = st[:, :3].round(2)
        geo = np.column_stack([st[:, 0] / 1000, st[:, 1] / 1000, np.radians(st[:, 2]), st[:, 3]])
        return st, rotor.bemt(geo, R, B, rpm, pol)

    scale = 1.0
    for _ in range(40):                                  # thrust rises a little slower than chord: this closes in a few turns
        st, (Ta, Q, rows) = blade(scale)
        if abs(Ta / T - 1) < 0.002 or Ta <= 0:
            break
        new = min(max(scale * T / Ta, 0.2), 5.0)
        if new == scale:                                 # pinned at a limit: this rpm and diameter cannot make the thrust
            break
        scale = new

    base = rotor.foil(AIRFOIL)
    u = (1 - np.cos(np.linspace(0, np.pi, 31))) / 2      # dense at the nose and the trailing edge
    yc, yt = base.local_camber(u), base.local_thickness(u) / base.max_thickness()
    sections, te = [], []
    for _, c, _, t in st:                                # each station's outline in mm about the stacking axis: trailing
        e = min(TE_MM, TE_SHARE * t * c)                 # edge, over the top to the nose, and back along the bottom
        up, dn = (yc + t * yt / 2) * c + e / 2 * u, (yc - t * yt / 2) * c - e / 2 * u
        xs = (u - AXIS) * c
        sections.append(np.round(np.vstack([np.column_stack([xs[::-1], up[::-1]]), np.column_stack([xs[1:], dn[1:]])]), 4).tolist())
        te.append(round(float(e), 3))
    c0, p0, t0 = st[0, 1], math.radians(st[0, 2]), st[0, 1] * st[0, 3]
    lift = rows["w"] ** 2 * rows["c"] * rows["cl"] * np.cos(np.radians(rows["phi"])) * rows["dr"]
    return dict(rpm=rpm, rpm_chosen=chosen, alpha_design_deg=alpha, chord_scale=round(scale, 4), airfoil=AIRFOIL,
                thrust_n=round(Ta, 4), shaft_W=round(Q * om, 3), stations=st.tolist(), sections=sections, te_mm=te,
                hub_height_mm=round(max(HUB_MIN, c0 * math.sin(p0) + t0 * math.cos(p0) + 2 * HUB_COVER), 2),
                hub_z_mm=round((AXIS - 0.5) * c0 * math.sin(p0), 3),
                loads=dict(r_mm=(rows["r"] * 1000).round(3).tolist(),         # one blade's thrust on each element, N
                           thrust_n=(lift / lift.sum() * Ta / B).round(6).tolist()))


if __name__ == "__main__":
    sys.path.append(str(Path(__file__).resolve().parents[2]))    # scotty/: -I leaves it off the path
    try:
        print(json.dumps(design(json.load(sys.stdin))))
    except Exception as e:                               # the caller shows this line, never a traceback
        print(json.dumps({"error": f"propeller sizing failed: {type(e).__name__}: {e}"}))
