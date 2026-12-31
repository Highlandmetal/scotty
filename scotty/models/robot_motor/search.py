"""The lightest robot-joint motor for a torque, found on its own magnetic field. Runs under uv with numpy and scipy (run()
in __init__.py starts it): the spec as JSON on stdin, the motor as JSON on the last line of stdout. Seeded: the same spec
gives the same motor.

Each candidate is a cross-section (VARS) and a current density. Its iron is shaped by its own field (field.asks), the
field solved at three rotor positions; the stack is then exactly as long as the torque needs, the winding as heavy as the slot
holds, and heat, voltage and envelope say whether it may stand. A search by differential evolution runs over every slot and pole
family with plain and with steered (Halbach) magnets, briefly, then goes on with the best few. The winner is solved again on a
fine mesh: ripple, cogging, the peak torque, and the magnets' margin to demagnetisation.
"""
from __future__ import annotations

import json
import math
import sys
import time
from pathlib import Path

if __package__ in (None, ""):
    sys.path[:0] = [str(Path(__file__).parent), str(Path(__file__).parents[3])]
import numpy as np

try:
    from . import field as F
except ImportError:
    import field as F
from scotty.heat import EPS, film

# slots, poles: all repeat at least twice a turn, or the pull is lopsided; six slots to seven poles and nine to ten run smoothly (three to four does not: 20 % ripple)
FAMILIES = [(12, 14), (18, 20), (24, 28), (36, 42), (36, 40), (48, 56), (54, 60), (60, 70), (72, 84), (72, 80)]
VARS = dict(ro=(0.72, 1.0),            # of the widest stator the envelope allows
            lm=(0.7, 4.0),             # mm, magnet thickness
            arc=(0.45, 0.97),          # radially magnetised share of the pole
            ht=(0.035, 0.25),           # tooth length / stator radius
            j=(2.0, 20.0),             # A/mm2 RMS in the copper
            b_tooth=(1.0, 1.95), b_yoke=(0.9, 1.8), b_ring=(1.2, 2.0),       # T the iron is shaped to
            shoe=(0.3, 1.4),          # mm
            open=(0.08, 0.5),          # slot opening / slot pitch
            fins=(0.0, 1.0))           # cooling webs between the screws' own, share of the most that leave air room between them
RHO_CU, CU_TC = 1.724e-8, 0.00393
D_CU, D_FE, D_CO, D_MAG, D_STEEL, D_BEARING = 8960, 7650, 8120, 7550, 7850, 5100   # kg/m3
METAL = dict(aluminium=(2810, 2700, 150.0, 503), magnesium=(1770, 1770, 96.0, 200), auto=(1770, 1770, 96.0, 200))      # the bell's and the base's density, W/m K, the bell's yield MPa: both are as thin as they can be cut, so the lighter metal wins
METAL_E = dict(aluminium=70e3, magnesium=45e3)               # MPa
BELL_TILT = 3.0
RESIN = 1.04                           # winding mass / copper mass: enamel and varnish (est)
AIR = 25.0
LIB = {k: v["value"] for k, v in json.loads((Path(__file__).parent / "library.json").read_text()).items() if k != "note"}     # published numbers, with their sources
K_GAP, K_COAT, K_COIL = 0.028, 0.2, LIB["coil_k"]              # W/m K: air, the coat (est), a coil across its wires
IRON_W, EDDY_W, IRON_F = 12.0, 2.6, 400.0                     # W/kg at 1 T and 400 Hz, 0.2 mm steel [IEC 60404-8-4 NO20-1200]
COBALT_W = 1.6                                                # x silicon's loss at the same field, 0.2 mm 49 % Co (est from data sheets)
BUILT = LIB["iron_built"]                                     # built stator / its sheet
SHAFTS = [(3, 6, 2.5), (4, 7, 2.5), (5, 8, 2.5), (6, 10, 3), (8, 12, 3.5), (10, 15, 4), (12, 18, 4), (15, 24, 5), (20, 32, 7), (25, 37, 7), (30, 42, 7)]
BORE = 0.66                                                  # the shaft's bore / its diameter
SHAFT_TAU = 100e6                                             # shear at the peak torque, Pa: hardened steel shafting, yield over 800 MPa (est)
AWG = [(g, math.pi / 4 * (0.127 * 92 ** ((36 - g) / 39)) ** 2) for g in range(18, 37)]
SCREW = {"M2.5": (2.05, 2.2), "M3": (2.5, 2.6), "M4": (3.3, 3.4), "M5": (4.2, 4.2)}      # tap drill, the boss round it (radius), mm
WINDOW = 0.45                                                 # share of the bell's and base's discs cut away
MU0 = F.MU0


def remanence(grade, c):
    """A typical magnet's Br, T: an ideal one's from its energy product, which is the top of what makers sell, less 2 % (est)."""
    return 0.98 * 2 * math.sqrt(MU0 * F.MU_R * grade * 7957.7) * (1 - 0.0012 * (c - 20))


def cross_section(x, fam, halbach, spec):
    slots, poles = fam
    room = spec["max_diameter_mm"] / 2
    ro = x["ro"] * (room - 0.5 - x["lm"] - spec["ring_min_mm"])
    gap = spec["gap_mm"] or max(0.4, 0.25 + 0.006 * ro)
    d_sh, od, bw = next((s for s in SHAFTS if s[0] >= (16 / (1 - BORE ** 4) * (spec["peak_nm"] or 3 * spec["torque_nm"]) / math.pi / SHAFT_TAU) ** (1 / 3) * 1e3), SHAFTS[-1])
    return dict(slots=slots, poles=poles, ro=ro, gap=gap, lm=x["lm"], arc=x["arc"], halbach=halbach, shoe=x["shoe"], ht=x["ht"] * ro,
                open=max(1.0, x["open"] * 2 * math.pi * ro / slots), br=remanence(spec["magnet_grade"], spec["magnet_c"]), iron=spec["iron"],
                b_tooth=x["b_tooth"] * (1.18 if spec["iron"] == "cobalt" else 1), b_yoke=x["b_yoke"] * (1.18 if spec["iron"] == "cobalt" else 1),
                b_ring=x["b_ring"], ring_min=spec["ring_min_mm"], yoke_min=spec["yoke_min_mm"], d_sh=d_sh, bear_od=od, bear_w=bw, j=x["j"],
                coat=spec["coat_mm"], fins=x["fins"])


def slot(d, s):
    """Copper of one coil side (mm2), the coil side's width, the mean turn's length without the stack's two sides (mm)."""
    ra, rb = d["ro"] - d["shoe"], d["ro"] - d["shoe"] - d["ht"]
    wt = s["tooth"].mean()
    COAT = d.get("coat", 0.2)
    room = math.pi * (ra * ra - rb * rb) / d["slots"] - wt * d["ht"]
    edge = 2 * d["ht"] + max(0, 2 * math.pi * rb / d["slots"] - s["tooth"][0]) + max(0, 2 * math.pi * ra / d["slots"] - s["tooth"][-1] - d["open"])
    side = (room - COAT * edge) / 2
    coil = side / d["ht"]
    return side, coil, 2 * (wt + 4 * COAT) + math.pi * max(coil, 0)


def bare(d, s):
    """The whole slot between the teeth, coat and all, mm2."""
    ra, rb = d["ro"] - d["shoe"], d["ro"] - d["shoe"] - d["ht"]
    return math.pi * (ra * ra - rb * rb) / d["slots"] - s["tooth"].mean() * d["ht"]


PACKED = 0.62                                                 # round enamelled wire laid side by side, no better (est)


def bent(y, r, n=200):
    """Mean over the angle of the area a thickness y takes outward from r (or inward, r negative), mm2 a turn."""
    t = np.interp(np.linspace(0, 1, n), np.linspace(0, 1, len(y)), y)
    return math.pi * np.abs((abs(r) + math.copysign(1, r) * t) ** 2 - r * r).mean()


def axis(S, turn):
    """What stands in for the flux linkages when the current is set in quadrature: the magnets' axis seen by the winding with the
    rotor turned so many columns. Teeth and poles alone set it, so no solution is spent on it."""
    q = np.arange(S.S)
    turned = turn * S.step + math.pi / S.d["poles"] - math.pi / S.d["slots"]          # both meshes start at the same column: half a pole, half a slot
    ph, sign = np.array(F.phases(S.d["slots"], S.d["poles"])[:S.S]).T
    z = (sign * np.cos(S.d["poles"] / 2 * (2 * math.pi * q / S.d["slots"] - turned)) * F.VEC[ph]).sum()
    return z / abs(z) * F.VEC.conj()


def solve(d, s, at, level="coarse", passes=2, plain=False):
    """The iron shaped by its field, and the section's numbers a metre of stack at at ampere-turns (peak): torque, flux, field."""
    tol, spots, u = (1e-4, 2, None) if level == "coarse" else (1e-5, 3, None)
    for p in range(passes + 1):
        S, last = F.Section(d, s, level), p == passes
        S.u = u                                                          # the last shape's field is a close first guess
        m, asks, pull, lam0, lam1, bt, by = S.N // S.P, [], [], [], [], [], []
        for k in sorted({round(m / 3 * q / spots) for q in range(spots)}):
            e = S.at(k)
            i = F.currents(axis(S, k), at)
            l1 = S.solve(e, i, tol if last else 1e-3)
            asks.append(S.asks(e))
            if last:
                b = np.hypot(e["Bx"], e["By"])
                row = np.where(e["rotor"], "", S.row_s[np.minimum(e["row"], len(S.row_s) - 1)])
                for keep, name in ((bt, "tooth"), (by, "yoke")):
                    w = (e["k"] == 1) & (row == name)
                    keep.append(math.sqrt((b[w] ** 2 * e["S"][w]).sum() / e["S"][w].sum()))
                pull.append(S.pull(l1, i)); lam1.append(abs((l1 * F.VEC).sum()) * 2 / 3)
        if last:
            lam0.append(abs((S.solve(e, [0, 0, 0], tol) * F.VEC).sum()) * 2 / 3)
            break
        u = S.u
        q = {k: np.max([a[k] for a in asks], 0) for k in asks[0]}
        lim = 0.7 * 2 * math.pi * np.linspace(d["ro"] - d["shoe"] - d["ht"], d["ro"] - d["shoe"], 9) / d["slots"]
        s = dict(ring=np.maximum(d["ring_min"], q["ring"] / d["b_ring"]), yoke=np.maximum(d["yoke_min"], q["yoke"] / d["b_yoke"]),
                 tooth=np.minimum(np.maximum(1.0, q["tooth"] / d["b_tooth"]), lim))
        if plain:                                                      # what a motor drawn with arcs and straight teeth has
            s = {k: np.full_like(v, v.max()) for k, v in s.items()}
        if d["ro"] - d["shoe"] - d["ht"] - s["yoke"].max() < d["bear_od"] / 2 + 2.5:
            raise ValueError("no room inside the stator")
    return s, dict(pull=float(np.mean(pull)), flux0=float(np.mean(lam0)), flux1=float(np.mean(lam1)), b_tooth=float(np.mean(bt)), b_yoke=float(np.mean(by)))


def end_loss(d, L):
    """Share of the 2D torque a stack L long keeps: the field leaks out of its two ends over about a gap and a magnet."""
    return L / (L + K_END * (d["gap"] + d["lm"]))


K_END = LIB["end_leak"]


def stack(d, a_metre, torque):
    """The length whose torque, less the ends' leak, is the one asked for, mm."""
    c, x = K_END * (d["gap"] + d["lm"]), torque / a_metre * 1e3
    return (x + math.sqrt(x * x + 4 * x * c)) / 2


def structure(d, s, L, coil, spec):
    """The parts that hold the motor together, mm: one place for the search's mass and build.py's drawing."""
    rb = d["ro"] - d["shoe"] - d["ht"]
    ri, rm = rb - s["yoke"].max(), d["ro"] + d["gap"] + d["lm"]
    D = 2 * (rm + s["ring"].max())
    end = d.get("coat", 0.2) + coil + 0.3                                             # the end turns stand this far over the stack
    zc, cap, plate = L / 2 + end + 0.8, max(spec["bell_min_mm"], 0.013 * D), max(1.5, 0.018 * D)
    zb = -(L / 2 + end + 0.5)
    hub = d["d_sh"] / 2 + max(2.0, 0.35 * d["d_sh"])
    # six spokes carry the peak torque into the hub in bending, each root as wide as WINDOW leaves it (est: 0.7 of the moment at the root)
    root = (1 - WINDOW) * 2 * math.pi * (hub + 1.5) / 6
    cap = max(cap, 0.7 * (spec["peak_nm"] or 3 * spec["torque_nm"]) * 1e3 / 6 * 6 / root ** 2 / (0.6 * METAL[spec["structure"]][3]))
    if spec["back_screws"]:                                             # and thick enough that the ring's far end does not swing into the teeth: the disc tilts as BELL_TILT x moment / (E t3), read off the 3D solution of drawn bells
        far, grams = zc + L / 2, bent(s["ring"], rm) * (L + 0.6) * D_STEEL * 1e-6 + math.pi * (rm ** 2 - (rm - d["lm"]) ** 2) * (1 if d["halbach"] else d["arc"]) * L * D_MAG * 1e-6
        push = grams * 0.19613 + math.pi * (d["ro"] + d["gap"]) * L * 1e-6 * 0.5 / (2 * MU0) * 0.1 * d["gap"] / (d["gap"] + d["lm"])      # N: 20 g, and the magnets' pull a tenth of the gap off centre
        cap = max(cap, (BELL_TILT * push * zc * far / METAL_E[spec["structure"]] / max(0.24 * d["gap"] - 0.04, 0.02)) ** (1 / 3))
    wall, tube = max(1.0, 0.03 * ri), d["bear_od"] / 2 + 1.0
    web, fins = 0.0, None
    if n := spec["back_screws"]:                                        # no plate: webs from ring to tube, one through each screw's boss, all ending in the flat back
        boss, at, y = SCREW[spec["back_screw"]][1], spec["back_circle_mm"] / 2, METAL[spec["structure"]][3]
        wall, plate = spec["wall_min_mm"], 0.5
        if at - boss < tube + 1.5 or at + boss > ri - wall - 1.5: raise ValueError("screws")
        # the peak torque bends each web between its screw and the ring (est: held stiffly at both ends, 1.5 for the corners)
        bend = 1.5 * (spec["peak_nm"] or 3 * spec["torque_nm"]) * 1e3 / n / ri * (ri - at) / 2
        web = max(wall, math.sqrt(6 * bend / (L / 2 - zb + plate) / (y / 1.5)))
        fins = finned(ri - wall, wall, tube, at, boss, n, d.get("fins", 0.0), zb - plate, zc - AIRWAY - 0.5)
    tall = max(2 * d["bear_w"] + 1.0, zc - 1.0 - (zb - plate))          # the bearing tube, plate included
    return dict(ri=ri, rb=rb, ra=d["ro"] - d["shoe"], rm=rm, rg=d["ro"] + d["gap"], D=D, end=end, zc=zc, cap=cap, plate=plate, zb=zb, low=zb - plate, web=web, fins=fins, wall=wall, tube=tube,
                tall=tall, ring_h=L + 0.6, skirt_i=rm - min(0.8, 0.5 * d["lm"]), skirt_o=rm + min(0.8, float(s["ring"].min())),
                hub=hub, hub_h=cap + max(2.0, 0.4 * d["d_sh"]), length=zc + cap + max(2.0, 0.4 * d["d_sh"]) - (zb - plate))


AIRWAY = 5.0                                                  # mm, least width of a passage the air is counted on to use


def finned(ri, t, tube, at, boss, n, share, lo, top):
    """Cooling webs from the ring's inside (ri) inward between the n screws' webs: how many in each gap, the radius they stop at so that the
    air keeps AIRWAY on both sides of each and round the screws' bosses, and their top, that far under the bell so air crosses over them."""
    most = int(2 * math.pi * ri / (AIRWAY + 0.5 + t) / n) - 1
    k = min(most, int(share * (most + 1)))
    if k < 1 or top - lo < 5: return None
    N, clear = n * (k + 1), AIRWAY + 0.3
    a = max((clear + t) / 2 / math.sin(math.pi / N), tube + clear)
    off = 2 * math.pi / N                                      # the nearest one to a screw's web
    reach = boss + clear + t / 2
    if at * math.sin(off) < reach: a = max(a, at * math.cos(off) + math.sqrt(max(reach ** 2 - (at * math.sin(off)) ** 2, 0)))
    return dict(k=k, a=a, h=top - lo, long=ri - a) if ri - a > 3 else None


def masses(d, s, L, side, turn, fill, g, spec):
    """Each part's grams, from the shapes build.py draws."""
    pi = math.pi
    body = bent(s["yoke"], -g["rb"]) + d["slots"] * (s["tooth"].mean() * d["ht"]) + 0.86 * (pi * (d["ro"] ** 2 - g["ra"] ** 2) - d["slots"] * d["open"] * d["shoe"])   # its underside slopes
    iron = D_CO if spec["iron"] == "cobalt" else D_FE
    disc = lambda ro, ri, h, lip: (pi * (ro * ro - ri * ri) - WINDOW * pi * max(0, (ro - lip) ** 2 - max(ri + 1.5, 1.8 * 6 / pi / WINDOW) ** 2)) * h      # windows between two rims
    v = dict(stator=body * L * iron * F.K_STACK, winding=d["slots"] * fill * side * (2 * L + turn) * D_CU * RESIN,
             magnets=pi * (g["rm"] ** 2 - g["rg"] ** 2) * (1 if d["halbach"] else d["arc"]) * L * D_MAG,
             back_iron=bent(s["ring"], g["rm"]) * g["ring_h"] * D_STEEL,
             bell=(disc(g["skirt_i"], g["hub"], g["cap"], 1.5) + pi * (g["skirt_o"] ** 2 - g["skirt_i"] ** 2) * (g["zc"] + g["cap"] - L / 2 - 0.3)
                   + pi * (g["hub"] ** 2 - d["d_sh"] ** 2 / 4) * g["hub_h"]) * METAL[spec["structure"]][0],
             base=webbed(d, g, L, spec) * METAL[spec["structure"]][1] if spec["back_screws"] else (disc(g["ri"], g["tube"], g["plate"], g["wall"] + 1) + pi * (g["ri"] ** 2 - (g["ri"] - g["wall"]) ** 2) * (L / 2 - g["zb"])
                   + pi * (g["tube"] ** 2 - d["bear_od"] ** 2 / 4) * g["tall"]) * METAL[spec["structure"]][1],
             shaft=pi / 4 * d["d_sh"] ** 2 * (1 - BORE ** 2) * (g["length"] + spec["shaft_out_mm"]) * D_STEEL,          # bored through
             bearings=2 * pi / 4 * (d["bear_od"] ** 2 - d["d_sh"] ** 2) * d["bear_w"] * D_BEARING)
    return {k: x * 1e-6 for k, x in v.items()}


def webbed(d, g, L, spec):
    """The base with a screwed back, mm3: bearing tube, ring, and a web through each screw's boss."""
    n, (_, boss) = spec["back_screws"], SCREW[spec["back_screw"]]
    high = L / 2 - g["low"]
    return (math.pi * (g["tube"] ** 2 - d["bear_od"] ** 2 / 4) * g["tall"] + math.pi * (g["ri"] ** 2 - (g["ri"] - g["wall"]) ** 2) * high
            + (n * g["fins"]["k"] * g["fins"]["long"] * g["fins"]["h"] * g["wall"] if g["fins"] else 0)
            + n * ((g["ri"] - g["wall"] - g["tube"] - 2 * boss) * g["web"] + math.pi * boss ** 2 + 5) * high - n * math.pi / 4 * SCREW[spec["back_screw"]][0] ** 2 * tapped(spec))


def tapped(spec):
    """Depth of thread in the back, mm: twice the screw."""
    return 2 * float(spec["back_screw"][1:])


def heat(d, s, g, L, side, turn, fill, spec, amps_mm2, rpm, iron, copper_t=None):
    """Winding, stator and rotor temperature (C) and copper loss (W) with the current held. rpm 0: the arm held still, the worst
    rotor angle, one phase carrying the full peak and so twice its mean loss.

    Copper -> stator through the coat and half the coil; end turns -> air; stator -> base; stator -> rotor across the gap; base and rotor -> room.
    The base stands on nothing: no heat into the mount."""
    m, pi = 1e-3, math.pi
    w = rpm * pi / 30
    vol = d["slots"] * fill * side * (2 * L + turn) * 1e-9
    area_c = d["slots"] * (2 * d["ht"] + max(0, 2 * pi * g["rb"] / d["slots"] - s["tooth"][0])) * L * m * m
    r_in = (d.get("coat", 0.2) * m / K_COAT + side / d["ht"] * m / 3 / (spec["coil_w_mk"] or K_COIL)) / area_c
    joint = (spec["joint_w_m2k"] or K_GAP / LIB["glue_gap_mm"] * 1e3) * 2 * pi * g["ri"] * L * m * m
    rim = pi * g["D"] * (g["zc"] + g["cap"] + L / 2 + .3) * m * m
    disc = pi / 4 * g["D"] ** 2 * m * m
    ends = d["slots"] * turn * (side / d["ht"] + 2 * d["ht"] * 0.5) * m * m                 # the end turns' outer faces, both ends
    air = 0.35 * w * d["ro"] * m
    ts = tc = 90.0; tr = tb = 60.0
    for _ in range(80):
        p = RHO_CU * (1 + CU_TC * (min(tc, 400) - 20)) * (amps_mm2 * 1e6) ** 2 * vol
        # rotor to the room: its rim and the bell's face; the open back of the ring is left out
        gr = still(spec, rim + 2 * disc * (1 - WINDOW), rim + disc, tr) or film(rim + disc * (1 - WINDOW), g["D"] * m, w * g["D"] / 2 * m, disc * (1 - WINDOW), max(g["zc"] + L / 2, 5) * m, g["D"] / 4 * m, EPS, tr, AIR)
        base = pi * g["ri"] ** 2 * (1 - WINDOW) * m * m
        skin = 0
        if n := spec["back_screws"]:                                       # the pockets between the webs, open to the front; a web is cooler towards its far end
            high, k, u = L / 2 - g["low"], METAL[spec["structure"]][2], math.sqrt(2 * (spec["air_w_m2k"] or 6) / METAL[spec["structure"]][2] / m)
            good = lambda t, long: 2 * long * math.tanh(u / math.sqrt(t) * long * m) / (u / math.sqrt(t) * long * m)
            boss = SCREW[spec["back_screw"]][1]
            skin = 2 * pi * (g["ri"] - g["wall"]) * high + 2 * pi * g["tube"] * g["tall"] + n * (2 * pi - 4) * boss * high + n * good(g["web"], g["ri"] - g["wall"] - g["tube"]) * high + (n * g["fins"]["k"] * good(g["wall"], g["fins"]["long"]) * g["fins"]["h"] if g["fins"] else 0)
        gb = still(spec, skin * m * m or 2 * base + 2 * pi * g["ri"] * L * m * m * .5, 0 if spec["back_screws"] else disc, tb) or film(skin * m * m or 2 * base + 2 * pi * g["ri"] * L * m * m * .5, 2 * g["ri"] * m, 0.0, base, 5e-3, g["ri"] / 2 * m, EPS, tb, AIR)
        ge = film(ends, d["ht"] * m, air, 0.0, 2 * g["end"] * m, d["ht"] / 2 * m, 0.5 * EPS, tc, AIR) * OPEN if not spec["air_w_m2k"] else spec["air_w_m2k"] * WINDOW * pi * (g["ra"] ** 2 - g["rb"] ** 2) * m * m      # with a given film, what the bell's windows show
        gg = K_GAP / (d["gap"] * m) * 2 * pi * d["ro"] * L * m * m + K_GAP / 2e-3 * pi * (d["ro"] ** 2 - g["rb"] ** 2) * m * m
        gc = joint                                                          # into webs that stand on the ring all along the stack
        if not spec["back_screws"]:                                        # or down the carrier into the plate
            gc = 1 / ((L / 2 + g["end"]) / (METAL[spec["structure"]][2] * 2 * pi * g["ri"] * g["wall"] * m) + 1 / joint)
        A = np.array([[1 / r_in + ge, -1 / r_in, 0, 0], [-1 / r_in, 1 / r_in + gg + gc, -gg, -gc], [0, -gg, gg + gr, 0], [0, -gc, 0, gc + gb]])
        n = np.linalg.solve(A, np.array([p + ge * AIR, iron, gr * AIR, gb * AIR]).astype(float) + np.array([0, 0, 0, 0]))
        was, (tc, ts, tr, tb) = tc, (0.5 * np.array([tc, ts, tr, tb]) + 0.5 * n)
        if tc > 900: break
        if abs(tc - was) < .02: break
    hot = tc if rpm else ts + 2 * (tc - ts)
    return float(hot), float(ts), float(tr), float(p)


def still(spec, wet, seen, t):
    """An outside surface's conductance (W/K) by the caller's own film: air_w_m2k over the wetted area, radiation from the outline seen."""
    if not spec["air_w_m2k"]: return None
    a, b = t + 273.15, AIR + 273.15
    return spec["air_w_m2k"] * wet + EPS * 5.67e-8 * (a * a + b * b) * (a + b) * seen


OPEN = 0.6                                                    # share of the end turns' film that reaches fresh air through the windows (est)


def wind(d, side, turn, L, fill, spec, flux, flux1, at, tc):
    """Turns a coil, strands and gauge: the most copper with the supply still reaching the speed, and the current, resistance and volts."""
    p, w = d["poles"] / 2, spec["rpm"] * math.pi / 30
    room, best = fill * side, None
    vmax = spec["throttle"] * spec["volts"] / math.sqrt(3)
    ends = 2 * L + turn
    for n in range(1, 400):
        i = at / n
        r1 = RHO_CU * (1 + CU_TC * (tc - 20)) * d["slots"] / 3 * n * ends * 1e-3
        if n * flux1 * L * 1e-3 * p * w > vmax: break
        for awg, a in AWG:
            z = int(room / n / a + 1e-9)
            if not 1 <= z <= 12: continue
            r = r1 / (z * a * 1e-6)
            # the drive holds the current in quadrature: E + IR along it, the armature's own flux across it
            e, x = n * flux * L * 1e-3 * p * w, n * math.sqrt(max(flux1 ** 2 - flux ** 2, 0)) * L * 1e-3 * p * w
            if math.hypot(e + i * r, x) > vmax: continue
            got = (round(n * z * a, 4), n, -z)
            if best is None or got > best[0]:
                best = got, dict(turns=n, strands=z, awg=awg, copper_mm2=z * a, amps_peak=i, ohm_phase=r, volts_phase=math.hypot(e + i * r, x), fill=n * z * a / side)
    return best[1] if best else None


def judge(x, fam, halbach, spec, level="coarse", passes=2, plain=False, full=False):
    """The motor on these numbers: its cost for the search (grams, more for every limit it breaks), or everything about it."""
    d = cross_section(x, fam, halbach, spec)
    try:
        block = 2 * math.pi * (d["ro"] + d["gap"]) / d["poles"] * (min(d["arc"], 1 - d["arc"]) if halbach else d["arc"])
        if block < spec["magnet_min_mm"]: raise ValueError("magnets too narrow to handle")
        s = F.shape0(d)
        side, coil, turn = slot(d, s)
        if side <= .3 or d["ro"] - d["shoe"] - d["ht"] < d["bear_od"] / 2 + 4: raise ValueError("no slot")
        room = min(PACKED, spec["slot_fill"] * bare(d, s) / 2 / side)      # slot_fill is copper over the whole slot; this, over the coil's own room in it
        at = math.sqrt(2) * d["j"] * room * side           # x["j"] is in the first guess's slot; the field then moves the teeth
        s, q = solve(d, s, at, level, passes, plain)
        side, coil, turn = slot(d, s)
        if side <= .3: raise ValueError("no slot")
        room = min(PACKED, spec["slot_fill"] * bare(d, s) / 2 / side)      # slot_fill is copper over the whole slot; this, over the coil's own room in it
        j = at / math.sqrt(2) / room / side
        L = stack(d, q["pull"], spec["torque_nm"])
        keep = end_loss(d, L)
        g = structure(d, s, L, coil, spec)
        wd = wind(d, side, turn, L, room, spec, q["flux0"] * keep, q["flux1"] * keep, at, 100.0)
        if wd is None: raise ValueError("no winding")
    except (ValueError, FloatingPointError, RuntimeError, ArithmeticError) as e:
        return dict(cost=1e6 if "narrow" not in str(e) else 1e5 * (2 - block / spec["magnet_min_mm"]), why=str(e))
    fill, j = wd["fill"], j * room / wd["fill"]
    wd["slot_fill"] = fill * 2 * side / bare(d, s)
    M = masses(d, s, L, side, turn, fill, g, spec)
    hz = d["poles"] / 2 * spec["rpm"] / 60
    rate = ((IRON_W - EDDY_W) * hz / IRON_F + EDDY_W * (hz / IRON_F) ** 2) * (spec["iron_built"] or BUILT) * (COBALT_W if spec["iron"] == "cobalt" else 1)
    rb = g["rb"]
    yoke_g = bent(s["yoke"], -rb) * L * D_FE * F.K_STACK * 1e-6
    iron_w = rate * ((M["stator"] - yoke_g) * q["b_tooth"] ** 2 + yoke_g * q["b_yoke"] ** 2) * 2e-3 / F.K_STACK ** 2      # b is the RMS over the teeth's phases, the sheet's loss is at a peak
    turning = heat(d, s, g, L, side, turn, fill, spec, j, max(spec["rpm"], 1), iron_w)
    still = heat(d, s, g, L, side, turn, fill, spec, j, 0, 0.0)
    total = sum(M.values())
    worst = max(turning[0], still[0]) if spec["hold_still"] else turning[0]
    out_w = spec["torque_nm"] * spec["rpm"] * math.pi / 30
    loss = turning[3] + iron_w
    # a little inside each limit: the fine mesh moves the winner by up to a percent or two after this
    over = dict(winding=(worst - AIR) / (spec["winding_max_c"] - 1.5 - AIR), diameter=g["D"] / (spec["max_diameter_mm"] - 0.1), stack=2.0 / L)
    if spec["max_length_mm"]: over["length"] = g["length"] / (spec["max_length_mm"] - 0.1)
    if spec["max_loss_w"]: over["loss"] = loss / (0.98 * spec["max_loss_w"])
    cost = total + spec["grams_per_watt"] * loss
    cost *= 1 + sum((4 if k in ("winding", "loss") else 40) * max(0, v - 1) + 10 * max(0, v - 1) ** 2 for k, v in over.items())      # heat can be traded on the way; size can't
    if not full:
        return dict(cost=float(cost), why=max(over, key=over.get))
    return dict(cost=float(cost), d=d, s=s, q=q, L=L, g=g, wd=wd, side=side, coil=coil, turn=turn, at=at, j=j, mass=M, total=total, iron_w=iron_w, turning=turning, still=still,
                loss=loss, eff=out_w / (out_w + loss), over=over, keep=keep, hz=hz)


def job(a):
    x, fam, h, spec = a
    return judge(dict(zip(VARS, x)), fam, h, spec)["cost"]


def evolve(groups, spec, gens, pool, rng, lo, hi):
    """Differential evolution (current to best) on every group at once, so the workers stay busy. groups: {(fam, halbach): (X, cost)}."""
    for _ in range(gens):
        asks = []
        for key, (X, c) in groups.items():
            n = len(X)
            top = X[np.argsort(c)[:max(2, n // 5)]]
            for i in range(n):
                a, b = X[rng.choice(n, 2, replace=False)]
                f = rng.uniform(.4, .9)
                v = X[i] + f * (top[rng.integers(len(top))] - X[i]) + f * (a - b)
                v = np.where(rng.random(len(v)) < .85, v, X[i])
                asks.append((key, i, np.where(v < lo, (lo + X[i]) / 2, np.where(v > hi, (hi + X[i]) / 2, v))))
        for (key, i, v), c in zip(asks, pool([(v, *key, spec) for key, _, v in asks])):
            X, old = groups[key]
            if c <= old[i]:
                X[i], old[i] = v, c


def design(spec, pool):
    """The search: every family and both kinds of magnets briefly, then the best few for longer. pool: map over candidates."""
    rng = np.random.default_rng(1)
    lo, hi = (np.array([v[k] for v in VARS.values()]) for k in (0, 1))
    kinds = dict(auto=(False, True), radial=(False,), halbach=(True,))[spec["magnets"]]
    pitch = math.pi * spec["max_diameter_mm"]
    fams = [f for f in FAMILIES if 2.6 < pitch / f[1] < 22 and pitch / f[0] > 3.6] or FAMILIES[:1]
    keys = [(f, h) for f in fams for h in kinds]
    n, groups, looked = 14, {}, 0
    # the starts are even over every variable (a Latin square), the same for each family
    start = np.stack([lo[k] + (hi[k] - lo[k]) * (rng.permutation(n) + rng.random(n)) / n for k in range(len(lo))], 1)
    # and from the best motors of other joints, nearest in torque for their size first: a third of each family's starts
    if SEEDS and spec.get("seeds", True):
        size = lambda m: math.log(m["torque_nm"] / m["max_diameter_mm"] ** 3)
        near = sorted(SEEDS, key=lambda m: abs(size(m) - size(spec)))
        for q, m in enumerate(near[:n // 3]):
            start[q] = np.clip([m["x"].get(k, (a + b) / 2) for k, a, b in zip(VARS, lo, hi)], lo, hi)
    costs = pool([(x, *key, spec) for key in keys for x in start])
    for q, key in enumerate(keys):
        groups[key] = start.copy(), np.array(costs[q * n:(q + 1) * n], float)
    looked += len(costs)
    for gens, left in spec["effort"]:
        evolve(groups, spec, gens, pool, rng, lo, hi)
        looked += gens * sum(len(X) for X, _ in groups.values())
        groups = dict(sorted(groups.items(), key=lambda kv: kv[1][1].min())[:left])
    return sorted(((float(c.min()), key, X[int(np.argmin(c))]) for key, (X, c) in groups.items()), key=lambda t: t[0]), looked


SEEDS = json.loads(p.read_text()) if (p := Path(__file__).parent / "seeds.json").is_file() else []      # the best motors of long searches on other joints: their joint and their x


EFFORT = dict(glance=[(0, 3), (3, 1)], quick=[(3, 4), (8, 1), (8, 1)], normal=[(5, 5), (10, 2), (22, 2)], long=[(8, 8), (16, 3), (50, 2)])


def finish(best, spec):
    """The winner on the fine mesh: everything the checks need, its ripple and cogging, the peak torque and the magnets' margin."""
    _, (fam, h), x = best
    x = dict(zip(VARS, x))
    r = judge(x, fam, h, spec, "fine", 3, full=True)
    if "d" not in r:
        return r
    # the fine mesh moves the winner a percent or two off its limits: its current is set again until the first of heat and loss just fits
    best = None
    for _ in range(4):
        hot = max(r["turning"][0], r["still"][0]) if spec["hold_still"] else r["turning"][0]
        free = min((spec["winding_max_c"] - 0.4 - AIR) / (hot - AIR), 0.995 * (spec["max_loss_w"] or 1e9) / r["loss"])
        if free >= 1 and (best is None or r["total"] < best[1]["total"]): best = x, r
        if 1 <= free < 1.006: break
        x = dict(x, j=x["j"] * min(1.15, max(0.8, free ** 0.8)))
        t = judge(x, fam, h, spec, "fine", 3, full=True)
        if "d" not in t: break
        r = t
    if best: x, r = best
    plain = judge(x, fam, h, spec, "coarse", 3, plain=True, full=True)
    d, s, L, keep = r["d"], r["s"], r["L"], r["keep"]
    S = F.Section(d, s, "fine")
    m = S.N // S.P
    run, cog = [], []
    for k in range(0, max(2, m // 3 + 1), max(1, m // 18)):              # a sixth of an electrical turn: the ripple's period
        e = S.at(k)
        l0 = S.solve(e, [0, 0, 0]); cog.append(S.torque(e))
        i = F.currents(l0, r["at"]); S.solve(e, i); run.append(abs(S.torque(e)))
    e = S.at(0)
    l0 = S.solve(e, [0, 0, 0])
    curve = []
    peak = spec["peak_nm"] or 3 * spec["torque_nm"]
    for mult in (1.5, 2, 3, 4, 6, 8):
        i = F.currents(l0, mult * r["at"]); l1 = S.solve(e, i)
        z = abs((l1 * F.VEC).sum()) * 2 / 3
        # the magnets' worst spot: field against their own direction, the most demagnetised twentieth of them
        a = S.mag[e["col"][e["mag"]]]
        back = -((e["Bx"][e["mag"]] * np.cos(a) + e["By"][e["mag"]] * np.sin(a)) - d["br"]) / MU0 / F.MU_R
        curve.append((mult, S.pull(l1, i) * L * 1e-3 * keep, z, float(np.quantile(back, .95))))
        if curve[-1][1] > peak * 1.05: break
    t = [spec["torque_nm"]] + [c[1] for c in curve]
    mult = float(np.interp(peak, t, [1.0] + [c[0] for c in curve])) if peak <= max(t) else None
    r.update(x=x, ripple=float(np.ptp(run) / 2 / np.mean(run)), cogging=float(np.ptp(cog) / 2 * L * 1e-3), two_ways=float(np.mean(run) / r["q"]["pull"]), peak_nm=peak, peak_current=mult,
             curve=[(a, float(b)) for a, b, *_ in curve], back=float(np.interp(mult or curve[-1][0], [c[0] for c in curve], [c[3] for c in curve])),
             flux_peak=float(np.interp(mult or curve[-1][0], [c[0] for c in curve], [c[2] for c in curve])),
             window=WINDOW, bore=BORE, phases=F.phases(d["slots"], d["poles"]), plain_g=plain.get("total"), plain_w=plain.get("loss"), left=S.left)
    return r


STOPS = {"screws": "the ring of screws does not fit between the bearings and the stator. Change back_circle_mm, or raise max_diameter_mm",
         "narrow": "its magnets come out narrower than magnet_min_mm. Raise max_diameter_mm or lower magnet_min_mm",
         "slot": "no room for copper between the teeth. Raise max_diameter_mm, or lower yoke_min_mm or ring_min_mm",
         "room": "no room for the bearings inside the stator. Raise max_diameter_mm, or lower yoke_min_mm",
         "winding": "no whole number of turns reaches this speed on this supply. Raise volts or throttle, or lower rpm"}


def plainly(o):
    """numpy out of an answer, for JSON."""
    if isinstance(o, dict): return {k: plainly(v) for k, v in o.items()}
    if isinstance(o, (list, tuple, np.ndarray)): return [plainly(v) for v in o]
    return o.item() if isinstance(o, np.generic) else o


def main(spec):
    from multiprocessing import get_context
    t0 = time.time()
    spec = dict(spec, effort=EFFORT[spec["effort"]])
    n = spec.pop("cores", 4)
    with get_context("spawn").Pool(n) as p:
        top, looked = design(spec, lambda jobs: p.map(job, jobs, chunksize=1))
        done = sorted((r for r in p.starmap(finish, [(b, spec) for b in top]) if "d" in r), key=lambda r: r["cost"])
    if not done or top[0][0] >= 1e5:
        _, (fam, h), x = top[0]
        why = judge(dict(zip(VARS, x)), fam, h, spec).get("why", "")
        return {"error": "no motor this model draws fits inside the limits; what stops the nearest one: " + next((v for k, v in STOPS.items() if k in why), why)}
    return plainly(dict(done[0], looked=looked, seconds=round(time.time() - t0, 1),
                        others=[dict(slots=r["d"]["slots"], poles=r["d"]["poles"], halbach=r["d"]["halbach"], mass_g=round(r["total"], 1), loss_w=round(r["loss"], 1)) for r in done[1:]]))


if __name__ == "__main__":
    print(json.dumps(main(json.loads(sys.stdin.read()))))
