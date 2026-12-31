"""The actuator's sizing: plain Python and numpy, no network, no randomness. The motor is the motor model's, called.

  [S14]  Shigley's Mechanical Engineering Design, 10th ed., ch. 14, after ANSI/AGMA 2001-D04: allowable stresses for
         grade 1 steel at 1e7 cycles and 99 % reliability (tables 14-3 and 14-6, through-hardened by Brinell number),
         70 % of it for a tooth bent both ways (a planet's), the stress-cycle factors YN and ZN, K = Kv Km
  [IEC]  IEC 61400-4: the heaviest loaded planet's share, by how many share
  [SKF]  SKF Rolling bearings catalogue, 17000 EN (2018): sizes and load ratings of the 618 series (ISO 15) and of
         needle roller and cage assemblies (K, ISO 3030); s0 = C0 / P; life L10 = (C / P)^p x 1e6 turns (ISO 281)
  [N]    Niemann & Winter, Maschinenelemente II: mesh loss = friction x Hv

1. Each stage is a planetary one: sun driven, ring held, carrier out, ratio 1 + ring / sun. Every tooth count, planet
   count and module that goes together is tried at once (numpy); its face width is the least that carries bending and
   contact, at the continuous torque for life and at the peak torque; its planets' bearing is the lightest that lasts.
2. Trains are built from the joint back to the motor, the lightest kept for each ratio reached so far.
3. The motor model gives the lightest motor that holds the continuous torque for good and the peak for a second at full
   speed, then the lightest in each narrower limit; each is laid out with every kept train, part by part. The lightest
   inside the length limit is the actuator. A further stage has to earn its parts (FEWER).
"""
from __future__ import annotations

import importlib
import math
from functools import lru_cache

import numpy as np

from . import gears as G

MODULES = (0.12, 0.15, 0.2, 0.25, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 1.0, 1.25, 1.5, 2.0, 2.5, 3.0)     # mm, ISO 54 and its fine sizes
M_MIN = 0.004                                       # x the diameter: finer teeth than this ask for more than quality 8 (est)
#        allowable bending and contact at 1e7 cycles, MPa [S14]; YN at PEAK_N cycles; density
STEELS = {"8620 carburised": (379.0, 1240.0, 1.56, 7850.0),       # HRC 58-62 case, grade 1
          "17-4 PH H900": (0.533 * 385 + 88.3, 2.22 * 385 + 200, 1.6, 7780.0)}   # HB 385 = 1310 MPa / 3.4: est, AGMA has no
#                                                                                  row for a precipitation-hardened steel
PEAK_N, ZN_PEAK = 1e5, 2.466 * 1e5 ** -0.056       # tooth loads at peak torque in its life (est), and their ZN
REVERSED = 0.7
SF_BEND, SF_CONTACT = 1.5, 1.1                      # on stress
ZE = 191.0                                          # sqrt(MPa), steel on steel
SHARE = {3: 1.10, 4: 1.25, 5: 1.35, 6: 1.44}        # [IEC]
RIM = 1.2 * (G.HA + G.HF)                           # a rim this thick (x module) adds no stress: KB = 1 [S14]
MU = 0.08                                           # grease, mixed friction (est)
DRAG = 0.01                                         # of a stage's power, its bearings and churned grease (est)
LIFE_H = 5000.0                                     # hours at the continuous torque and full speed
#           pin, outside, width, C and C0 kN [SKF]: the sizes whose pin ISO 8734 also has
NEEDLES = [(3, 5, 7, 1.51, 1.34), (3, 5, 9, 1.68, 1.53), (4, 7, 7, 1.72, 1.32), (4, 7, 10, 2.29, 1.9), (5, 8, 8, 2.29, 2.0),
           (5, 8, 10, 2.92, 2.7), (6, 9, 8, 2.55, 2.36), (6, 9, 10, 3.3, 3.2), (8, 11, 10, 3.8, 4.25), (8, 11, 13, 5.01, 5.85),
           (10, 13, 10, 4.57, 5.7), (10, 13, 13, 5.94, 8.0), (12, 15, 10, 4.73, 6.2), (12, 15, 13, 6.16, 8.65),
           (16, 20, 10, 7.48, 10.0), (16, 20, 13, 8.58, 12.0), (16, 20, 17, 11.2, 17.0), (20, 24, 10, 8.58, 12.9),
           (20, 24, 13, 9.52, 14.6), (20, 24, 17, 12.5, 20.8)]
PLAIN = (1.0, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0)    # mm: a planet straight on its hardened, greased pin
P_PLAIN, PV_PLAIN = 50.0, 1.0                       # MPa at peak; MPa m/s at the continuous torque (est)
PIN_OK = 500.0                                      # MPa, bending in a hardened 100Cr6 pin at peak (est: half its yield)
#            bore, outside, width, C and C0 kN [SKF]
THIN = [(4, 9, 2.5, .423, .116, "618/4"), (5, 11, 3, .468, .143, "618/5"), (6, 13, 3.5, .715, .224, "618/6"),
        (7, 14, 3.5, .78, .26, "618/7"), (8, 16, 4, .819, .3, "618/8"), (9, 17, 4, .871, .34, "618/9"),
        (10, 19, 5, 1.72, .83, "61800"), (12, 21, 5, 1.74, .915, "61801"), (15, 24, 5, 1.9, 1.1, "61802"),
        (17, 26, 5, 2.03, 1.27, "61803"), (20, 32, 7, 4.03, 2.32, "61804"), (25, 37, 7, 4.36, 2.6, "61805"),
        (30, 42, 7, 4.49, 2.9, "61806"), (35, 47, 7, 4.36, 3.35, "61807"), (40, 52, 7, 4.49, 3.75, "61808"),
        (45, 58, 7, 6.63, 6.1, "61809"), (50, 65, 7, 6.76, 6.8, "61810"), (55, 72, 9, 9.04, 8.8, "61811"),
        (60, 78, 10, 11.9, 11.4, "61812"), (65, 85, 10, 12.4, 12.7, "61813"), (70, 90, 10, 12.4, 13.2, "61814"),
        (75, 95, 10, 12.5, 10.8, "61815"), (80, 100, 10, 12.7, 11.2, "61816"), (85, 110, 13, 19.5, 16.6, "61817"),
        (90, 115, 13, 19.5, 17.0, "61818"), (100, 125, 13, 17.8, 18.3, "61820"), (110, 140, 16, 28.1, 26.0, "61822")]
BOND = 15.0                                         # MPa, a retaining compound's shear in service (est: half a data sheet's 30)
AL_YIELD, AL_SHEAR = 503.0, 0.577 * 503.0           # MPa, 7075-T6: carriers and output
HOUSING_SHEAR = 0.577 * 276.0                       # MPa, 6061-T6
SF_METAL = 2.0                                      # on yield in the carriers, hub and housing
SPLINE = 80.0                                       # MPa on a sun's teeth pressed into its 7075 carrier (est)
PIN_BEAR = 150.0                                    # MPa, a pin in its 7075 bore (est)
BOLT = {1.6: 1.27, 2.0: 2.07, 2.5: 3.39, 3.0: 5.03, 4.0: 8.78, 5.0: 14.2, 6.0: 20.1, 8.0: 36.6, 10.0: 58.0}   # mm2, ISO 898-1
PRELOAD = 0.75 * 970.0                              # MPa, a 12.9 screw tightened to 75 % of its proof stress
GRIP, SF_GRIP = 0.15, 1.5                           # friction at a mounting face (est) and its factor against slipping
D_AL7, D_AL6, D_PIN, D_BALL, D_CAGE, D_BOARD = 2810.0, 2700.0, 7850.0, 5100.0, 2700.0, 1900.0     # kg/m3; a ball bearing and
#                              a needle cage are lighter than solid rings ([SKF]'s masses); the board: FR4 and its parts (est)
RATIO_TOL = 0.01                                    # teeth are whole: the ratio asked for is met this closely
RATIOS = 3                                          # with the ratio left open, so many of the ladder's are worked out in full
NARROWER, HEAVIEST = 0.93, 1.3                      # each motor tried is this much narrower than the last, up to this much heavier
FEWER = 1.1                                         # a further stage has to save this much mass: it is ten more parts
POWER_MIN = 10.0                                    # W, the motor model's smallest
pi = math.pi


def motor_size():
    return importlib.import_module("scotty.models.motor.size")       # the package's size() hides the module's name


# ------------------------------------------------------------------------------------------------ a stage
@lru_cache(maxsize=None)
def teeth(coarse: bool) -> dict:
    """Every sun, planet, ring and planet count that assembles, with the numbers that depend only on the teeth."""
    rows = []
    for s in (18, 21, 24, 30) if coarse else range(G.Z_MIN, 43):
        for p in range(G.Z_MIN, int(4 * s) + 1):
            r = s + 2 * p
            # the ring's tip may not reach under the planet's involute, nor the sun's
            if G.ring_tip(r) - (s + p) / 2 * math.sin(G.PHI) < G.form(p) or (s + p) / 2 * math.sin(G.PHI) - G.tip(p) < G.form(s):
                continue
            for n in SHARE:
                web = 2 * ((s + p) / 2 * math.sin(pi / n) - p / 2 - G.HA)
                if (s + r) % n == 0 and web > 0.5:
                    rows.append((s, p, r, n, web))
    s, p, r, n, web = np.array(rows, float).T
    by = lambda f, *a: np.array([f(*x) for x in zip(*(v.astype(int).tolist() for v in a))])
    ext, e1 = G.external(s, p)
    inn, e2 = G.internal(p, r)
    i = 1 + r / s
    return dict(s=s, p=p, r=r, n=n, web=web, i=i, ext=ext, inn=inn, kg=by(lambda k: SHARE[k], n),
                js=by(lambda a, b: G.j_factor(a, float(G.highest(a, b))), s, p),
                jp=np.minimum(by(lambda a, b: G.j_factor(a, float(G.highest(a, b))), p, s),
                              by(lambda a, b: G.j_factor(a, float(G.ring_tip(b) - (b - a) / 2 * math.sin(G.PHI) + G.PB)), p, r)),
                jr=by(lambda a: G.j_factor(400, float(G.highest(400, a))), p),          # the ring's tooth as a rack's (est)
                eta=1 - (i - 1) / i * MU * (G.slip(s, p, e1) + G.slip(p, r, e2, True)) - DRAG)


def stresses(t, m, b, ft, v, steel, peak):
    """Safety factors on stress at a tangential load ft (N a planet, its share in it): bending (sun, planet, ring) and
    contact (sun on planet, planet in ring)."""
    st, sc, yn, _ = STEELS[steel]
    k = G.speed_factor(v) * G.face_factor(b, m * t["s"])
    bend, hertz = (st * yn, sc * ZN_PEAK) if peak else (st, sc)
    root = ft * k / (b * m)
    press = ZE * np.sqrt(ft / math.cos(G.PHI) * k / (b * m))
    return dict(sun_bending=bend * t["js"] / root, planet_bending=REVERSED * bend * t["jp"] / root, ring_bending=bend * t["jr"] / root,
                sun_contact=hertz / (press / np.sqrt(t["ext"])), ring_contact=hertz / (press / np.sqrt(t["inn"])))


def stage(tc, tp, w, d_max, steel, ring=None, sun=0.0, near=None, shaft=0.0, coarse=False) -> dict | None:
    """Every stage that turns w (rad/s) out at tc and tp (N m, continuous and peak) inside d_max (mm): arrays, one row for
    each, with the face width and planet bearing it needs. ring: the next ring out, which this one's
    goes into the housing before and may not be wider than. sun: the tip radius of the next sun, which sits in this one's
    carrier between its pins. near: only ratios this close. shaft: the sun fits over it."""
    t = teeth(coarse)
    pick = np.arange(len(t["s"])) if near is None else np.nonzero(np.abs(t["i"] / near - 1) <= RATIO_TOL)[0]
    if not len(pick):
        return None
    k, m = (x.ravel() for x in np.meshgrid(pick, np.array(MODULES), indexing="ij"))
    keep = (m >= M_MIN * d_max) & (m * (t["r"][k] + 2 * G.HF + 2 * RIM) <= (ring or d_max) + 1e-9) & (m * (t["s"][k] - 2 * G.HF) >= 1.4 * shaft) & (m * t["web"][k] >= 1.0)
    k, m = k[keep], m[keep]
    t = {a: v[k] for a, v in t.items()}
    d = m * t["s"]
    a = m * (t["s"] + t["p"]) / 2
    share = t["kg"] / t["n"]
    ft_c, ft_p = (2000 * x / t["i"] / d * share for x in (tc, tp))
    rel = w * (t["i"] - 1)                                            # the sun's speed seen from its carrier
    v = rel * d / 2000
    b = 10 * m
    for _ in range(4):                                                # Km moves with the width; contact stress with 1 / sqrt(b)
        short = [(SF_CONTACT / f) ** 2 if "contact" in q else SF_BEND / f for ft, pk in ((ft_c, False), (ft_p, True))
                 for q, f in stresses(t, m, b, ft, v, steel, pk).items()]
        b = np.clip(b * np.max(short, axis=0), np.maximum(4 * m, 2.0), 2 * d)
    b = np.ceil(b * 2 + 1e-6) / 2
    ok = b <= d
    f_c, f_p = 2 * ft_c, 2 * ft_p                                     # a planet's pin carries both its meshes
    wp = rel * t["s"] / t["p"]
    room = m * (t["p"] - 2 * G.HF - 2 * RIM)
    best = dict(mass=np.full(len(m), np.inf), b=b.copy(), pin=np.zeros(len(m)), nd=np.full(len(m), -1))
    dens = STEELS[steel][3]
    gap = clearance(d_max)
    for j, (pin, od, u, c, c0) in enumerate(NEEDLES + [(x, x, 0, 0, 0) for x in PLAIN]):
        bj = np.maximum(b, u)
        fits = ok & (od <= room) & (bj <= d) & (a + 0.9 * pin + gap <= m * (t["r"] / 2 - G.HA_RING)) & (a - pin / 2 >= sun + 2 * gap * (sun > 0))
        if u:
            fits &= (c0 * 1000 >= f_p) & ((c * 1000 / f_c) ** (10 / 3) * 1e6 / (wp / (2 * pi) * 3600) >= LIFE_H)
        else:
            fits &= (f_p / (bj * pin) <= P_PLAIN) & (f_c / (bj * pin) * wp * pin / 2000 <= PV_PLAIN)
        plate = plate_mm(f_p, pin, d_max)
        fits &= 32 * f_p * (bj + 2 * gap + plate) / 8 / (pi * pin ** 3) <= PIN_OK
        tall = bj + 2 * gap + plate
        fits &= web_stress(t, m, a, pin, f_p, tall, gap) <= AL_YIELD / SF_METAL
        rp = a + 0.9 * pin
        grams = 1e-3 * pi / 4 * (dens / 1000 * bj * (d ** 2 + t["n"] * ((m * t["p"]) ** 2 - od ** 2)
                                             + (m * (t["r"] + 2 * G.HF + 2 * RIM)) ** 2 - (m * t["r"]) ** 2)
                                + t["n"] * pin ** 2 * (bj + 2 * plate) * 7.85 + 2.81 * 8 * rp ** 2 * plate
                                + 2.7 * 4 * wall_mm(d_max) * m * (t["r"] + 8) * (tall + plate + gap))
        take = fits & (grams < best["mass"])
        for q, x in (("mass", grams), ("b", bj), ("pin", pin), ("nd", j if u else -1)):
            best[q] = np.where(take, x, best[q])
    good = np.isfinite(best["mass"])
    if not good.any():
        return None
    out = {q: x[good] for q, x in dict(t, m=m, a=a, v=v, ft_c=ft_c, ft_p=ft_p, wp=wp, **best).items()}
    out["tc"], out["tp"], out["w"] = tc, tp, w
    return out


def wall_mm(d_max):
    return max(0.8, 0.018 * d_max)                                    # what a thin turned aluminium tube keeps (est)


def clearance(d_max):
    return max(0.2, 0.004 * d_max)                                    # between parts that turn past each other (est)


def plate_mm(f, pin, d_max):
    """A carrier plate: half the planet's load in each, on its pin's bore."""
    return np.maximum(np.ceil(f / 2 / (pin * PIN_BEAR) * 10) / 10, max(0.8, 0.02 * d_max))


def web_stress(t, m, a, pin, f, tall, gap):
    """Bending in a carrier's webs, which hand the lower plate's half of the load up to the top plate: each a bar built in
    at both ends, as wide as the space left between two planets and (est) half as deep as the plate's ring."""
    w = np.maximum(m * t["web"] - 2 * gap, 1e-3)
    deep = 0.5 * np.maximum(a + 0.9 * pin - m * (t["s"] / 2 + G.HA) - gap, 1e-3)
    return 6 * (f / 2) * tall / 2 / (deep * w ** 2)


def row(st, k, steel) -> dict:
    r = {q: float(v[k]) if isinstance(v, np.ndarray) else v for q, v in st.items()}
    for q in ("s", "p", "r", "n", "nd"):
        r[q] = int(r[q])
    c, p = (stresses(r, r["m"], r["b"], r[x], r["v"], steel, pk) for x, pk in (("ft_c", False), ("ft_p", True)))
    r["sf"] = {q: round(float(min(c[q], p[q])), 2) for q in c}
    return r


def trains(spec, d_max, ratio, counts=(1, 2, 3, 4), keep=5) -> list[dict]:
    """The lightest trains of planetary stages to this ratio, each a list of stages from the motor out."""
    T, Tp, w, steel = spec["continuous_nm"], spec["peak_nm"], spec["speed_rad_s"], spec["gear_material"]
    out = []
    for n in counts:
        i_min, i_max = teeth(n > 2)["i"].min(), teeth(n > 2)["i"].max()
        if not i_min ** n * 0.99 <= ratio <= i_max ** n * 1.01:
            continue
        partial = [dict(stages=[], i=1.0, eta=1.0, mass=0.0, ring=None, sun=0.0)]
        for left in range(n - 1, 0, -1):                              # from the joint back; the last one meets the ratio
            bins: dict = {}
            for q in partial:
                st = stage(T / (q["i"] * q["eta"]), Tp / (q["i"] * q["eta"]), w * q["i"], d_max, steel, q["ring"], q["sun"],
                           coarse=n > 2)
                if st is None:
                    continue
                i = q["i"] * st["i"]
                can = (ratio / i <= i_max ** left) & (ratio / i >= i_min ** left)
                for b in np.unique(slot := np.round(np.log(i) / (0.01 if n == 2 else 0.06))):
                    j = np.nonzero((slot == b) & can)[0]
                    if len(j):
                        j = j[np.argmin(st["mass"][j])]
                        mass = q["mass"] + st["mass"][j]
                        if b not in bins or mass < bins[b]["mass"]:
                            bins[b] = dict(st=st, j=j, q=q, mass=mass)
            partial = [dict(stages=[row(x["st"], x["j"], steel)] + x["q"]["stages"], i=x["q"]["i"] * float(x["st"]["i"][x["j"]]),
                            eta=x["q"]["eta"] * float(x["st"]["eta"][x["j"]]), mass=x["mass"],
                            ring=float((x["st"]["m"] * (x["st"]["r"] + 2 * G.HF + 2 * RIM))[x["j"]]),
                            sun=float((x["st"]["m"] * (x["st"]["s"] / 2 + G.HA))[x["j"]])) for x in bins.values()]
            partial = sorted(partial, key=lambda x: x["mass"])[:60 if n == 2 else 16]
        for q in partial:
            first = T / (ratio * q["eta"] * 0.97)
            st = stage(T / (q["i"] * q["eta"]), Tp / (q["i"] * q["eta"]), w * q["i"], d_max, steel, q["ring"], q["sun"], near=ratio / q["i"],
                       shaft=motor_size().shaft(first)[0])
            if st is not None:
                j = int(np.argmin(st["mass"]))
                out.append(dict(stages=[row(st, j, steel)] + q["stages"], i=q["i"] * float(st["i"][j]),
                                eta=q["eta"] * float(st["eta"][j]), mass=q["mass"] + float(st["mass"][j])))
    return sorted(out, key=lambda x: x["mass"])[:keep]


# ------------------------------------------------------------------------------------------------ the motor
@lru_cache(maxsize=256)
def motor_at(power, rpm, volts, airflow, d, peak, still):
    """The motor model's own motor inside d mm, checked by it: (spec, sized, its check), or its reason."""
    from .. import declaration, motor, validate
    clean, bad = validate(declaration("motor"), dict(power_w=power, rpm=rpm, volts=volts, airflow_m_s=airflow, max_diameter_mm=d, peak_nm=peak,
                                                      hold_still=still))
    if bad:
        return bad
    s = motor.size(clean, "")
    return s["error"] if "error" in s else (clean, s, motor.check(clean, s))


def motors(spec, ratio, eta, d, most) -> tuple[list, str]:
    """The lightest motor inside d mm that passes the motor model's checks, the peak torque's with them, then the lightest
    inside each narrower limit in turn: a heavier motor may save more on its housing. And why there is none."""
    power = round(max(POWER_MIN, spec["continuous_nm"] * spec["speed_rad_s"] / eta), 1)
    rpm = round(spec["speed_rad_s"] * ratio * 30 / pi, 1)
    peak = float(f"{max(power / (rpm * pi / 30), spec['peak_nm'] / (ratio * eta)):.6g}")
    got, why = [], ""
    while True:
        m = motor_at(power, rpm, spec["volts"], spec["airflow_m_s"], round(max(12.0, d), 1), peak, spec["hold_still"])
        if isinstance(m, str):
            why = m
        else:
            why = next((f["msg"] for f in m[2]["findings"] if f["level"] != "improve"), "")
        if why:
            return got, why
        got.append(m)
        if len(got) == most or d <= 12 or m[2]["checks"]["mass_g"] > HEAVIEST * got[0][2]["checks"]["mass_g"]:
            return got, why
        d = NARROWER * m[1]["summary"]["outer_diameter_mm"]


# ------------------------------------------------------------------------------------------------ the layout
def covered(r0, r1, n, a, rc, slot=False):
    """Area (mm2) between radii r0 and r1 covered by n circles of radius rc centred at radius a; slot: each runs on
    outward, as wide, the way the planets go into their carrier."""
    r = np.linspace(r0, r1, 2001)
    r = (r[1:] + r[:-1]) / 2
    half = np.where(r <= rc - a, pi, np.arccos(np.clip((r ** 2 + a ** 2 - rc ** 2) / np.maximum(2 * r * a, 1e-9), -1, 1)))
    if slot:
        side = np.arcsin(np.minimum(rc / r, 1.0))
        half = np.where(r * np.cos(side) >= a, side, half)
    return float(np.sum(2 * half * r) * (r1 - r0) / 2000) * n


def tooth_area(r0, side):
    """Area (mm2) inside one outline: the round at r0 and z x the strip between it and the tooth's two sides."""
    R, h = side[:, 0], side[:, 1]
    return float(np.sum((h[1:] + h[:-1]) / 2 * (R[1:] ** 2 - R[:-1] ** 2)))


def screws(torque, radius, sizes=BOLT):
    """(size, count) of the smallest ring of 12.9 screws whose grip carries the torque by friction; radius(size) mm."""
    for d in sizes:
        for n in (6, 8, 12):
            r = radius(d)
            if 2 * pi * r / n > 2.5 * d and n * PRELOAD * sizes[d] * GRIP * r / 1000 >= SF_GRIP * torque:
                return d, n
    return None


def layout(spec, train, mot, d_max) -> dict | str:
    """Every part's place and size (mm, z from the back face up to the output), as turned rings [outer radius, inner
    radius, height, z], drilled holes [radius, height, z, x, y], gears and carriers: what build.py draws and what the mass
    here is worked out from. A string says why it does not go together."""
    g, t_w, c = mot[1]["design"]["g"], round(wall_mm(d_max), 2), round(clearance(d_max), 2)
    steel = STEELS[spec["gear_material"]][3]
    turned, holes, cages, gear, pins, weld = {}, {}, {}, [], {}, {}
    big = d_max > 40
    L, d_sh, bo, bw = g["stack"], g["d_sh"], g["bear_od"] / 2, g["bear_w"]
    Tp, Tm = spec["peak_nm"], mot[0]["peak_nm"]
    # the bell keeps the motor model's cap; its boss, a propeller's mount there, is only as long as its bond to the shaft needs
    boss = round(max(0.5 * d_sh, 2000 * Tm / (pi * d_sh ** 2 * BOND / SF_GRIP) - g["cap"]), 2)
    r_boss = d_sh / 2 + max(1.0, 0.2 * d_sh)
    # ---- the motor's housing: back plate, outer tube, the two tubes inside the stator, bosses for the mounting screws
    rmi = g["rbo"] + 2 * c + 0.3
    rmo, tb = rmi + t_w, round(1.25 * t_w, 2)
    at = lambda d: rmi - 0.95 * d
    back = screws(Tp, at)
    if back is None or rmi - 2.2 * back[0] < bo + t_w:
        return f"no ring of screws at {rmi:.0f} mm from the axis grips {Tp:g} N m"
    bolt, n_bolt = back
    shelf, pcb, comp = 1.0, 1.6 if big else 0.8, 3.4 if big else 1.4
    low = max(tb + shelf + pcb + comp + 0.5, 1.5 * bolt + 1.0)                     # the winding's lower end
    zc = low + g["coil"] + L / 2                                                   # the stack's middle
    top = zc + L / 2
    tw = max(1.0, 0.6 * t_w)                                                       # wall of the tubes inside the stator
    lip = min(0.8, 0.2 * (g["bear_od"] - d_sh))
    two = g["ri"] - tw > bo + tw + 1
    stem = [[bo + tw, bo, top - tb, tb], [g["ri"], g["ri"] - tw, top - tb, tb]] if two else [[g["ri"], bo, top - tb, tb]]
    cap = zc + g["zc"] + g["cap"]                                                  # the bell's cap ends, its boss goes on up
    plug = 5.0 if big else 2.5
    zp = round(cap + 2 * c, 3)                                                     # the gear housing's plate over the bell
    zm = zp + plug
    turned["housing_back"] = [[rmo, 0, tb, 0], [rmo, rmi, zm - tb, tb], *stem, [bo, bo - lip, c, tb], [g["ri"] + 1.2, g["ri"], shelf, tb]]
    ring_of = lambda n, r, a0: [(r * math.cos(a0 + 2 * pi * k / n), r * math.sin(a0 + 2 * pi * k / n)) for k in range(n)]
    boss_h = round(1.5 * bolt - tb, 2)
    spots = ring_of(n_bolt, at(bolt), 0.0)
    bosses = [[1.25 * bolt, boss_h, tb, x, y] for x, y in spots] if boss_h > 0 else []
    boss_mm3 = covered(max(0.0, at(bolt) - 1.25 * bolt), rmi, n_bolt, at(bolt), 1.25 * bolt) * max(boss_h, 0)
    lead = max(1.0, 0.03 * d_max)                                                  # the hole for the power and data leads
    holes["housing_back"] = [[bolt / 2, 1.5 * bolt, 0, x, y] for x, y in spots] + [
        [lead, tb, 0, *ring_of(1, (g["ri"] + 1.2 + rmi) / 2 + lead / 2, pi / n_bolt)[0]]]
    r_board, cut = rmi - 0.5, 1.25 * bolt + 0.4
    notch = boss_h > shelf
    mid = (g["ri"] + at(bolt) - cut) / 2
    turned["board"] = [[r_board, g["ri"], pcb, tb + shelf], [mid + (at(bolt) - cut - g["ri"]) * 0.45, g["ri"] + 0.5, comp, tb + shelf + pcb]]
    if turned["board"][1][0] - turned["board"][1][1] < 1:
        turned["board"].pop()
    holes["board"] = [[cut, pcb, tb + shelf, x, y] for x, y in spots] if notch else []
    board_cut = covered(g["ri"], r_board, n_bolt, at(bolt), cut) * pcb if notch else 0.0
    turned["bearing_back"] = [[bo, d_sh / 2, bw, tb + c]]
    turned["bearing_front"] = [[bo, d_sh / 2, bw, top - bw]]
    # ---- the stages
    stages, front, z0, r_prev = train["stages"], [], max(cap + boss, zp + t_w) + c, 0.0
    if top - tb - c < 2 * bw + c:
        return "the motor is too short for its two bearings"
    wt = round(max(1.0, 0.8 * t_w), 2)
    r_hole = r_boss + c
    info = []
    for j, st in enumerate(stages, 1):
        m, b, a, n, pin = st["m"], st["b"], st["a"], st["n"], st["pin"]
        tip_s, tip_p, tip_r = m * (st["s"] / 2 + G.HA), m * (st["p"] / 2 + G.HA), m * (st["r"] / 2 - G.HA_RING)
        plate = float(plate_mm(2 * st["ft_p"], pin, d_max))
        ro = m * (st["r"] / 2 + G.HF + RIM)
        rp = round(min(tip_r - c, a + 0.5 * pin + max(0.4 * pin, 0.5)), 3)
        last = j == len(stages)
        grip = plate if last else max(plate, math.ceil(10 * 1000 * st["tp"] / (
            stages[j]["m"] * stages[j]["s"] / 2 * 2 * stages[j]["m"] * stages[j]["s"] / 2 * SPLINE)) / 10)
        out_r = ro + t_w
        if j == 1:                                                                  # the plate over the motor, its rim in the tube
            rim = rmi - max(1.5, t_w) if big else rmi - 1.0
            if out_r <= rim:
                front += [[rmi, rim, plug, zp], [rim, r_hole, t_w, zp]]
                zt = zp + t_w
            else:                                                                   # a first ring wider than the motor
                front += [[rmi, r_hole, plug, zp], [max(out_r, rmo), r_hole, t_w, zm]]
                zt, z0 = zm + t_w, max(z0, zm + t_w + c)
            if out_r <= r_hole:
                return "the first stage is smaller than the motor's boss"
        zg = round(z0 + plate + c, 3)                                               # where this stage's teeth start
        seat = max(tip_r + 0.1 * m, ro - 1.0)
        if j > 1:
            zt = z0 - c
        front += [[out_r, max(seat, r_prev), zg - zt, zt], [out_r, ro, b, zg]]
        ztop = round(zg + b + c + grip, 3)
        ring_ = [[ro, 0, b, zg]]
        turned[f"ring{j}"] = ring_
        # where the sun's tooth, each planet and the ring meet: planet k sits at angle th
        cages[f"carrier{j}"] = dict(r=rp, z0=z0, h=ztop - z0, bore=tip_s + c, a=a, n=n, pocket=tip_p + c, zg=zg - c, zh=b + 2 * c)
        spots_j = ring_of(n, a, 0.0)
        for k, (x, y) in enumerate(spots_j):
            th = 2 * pi * k / n
            f = (th * st["s"] / (2 * pi)) % 1
            turn = th + pi + (f + 0.5) * 2 * pi / st["p"]                         # a space where the sun's tooth comes
            gear.append(dict(id=f"planet{j}_{k + 1}", z=st["p"], m=m, b=b, z0=zg, x=x, y=y, turn=turn,
                             bore=NEEDLES[st["nd"]][1] / 2 if st["nd"] >= 0 else pin / 2))
            if k == 0:
                off = (turn - th) * st["p"] / st["r"]                               # a planet's tooth in a space of the ring
            turned[f"pin{j}_{k + 1}"] = [[pin / 2, 0, b + 2 * c + plate + min(plate, grip), z0]]
            pins[f"pin{j}_{k + 1}"] = (x, y)
            if st["nd"] >= 0:
                _, od, u, *_ = NEEDLES[st["nd"]]
                turned[f"needle{j}_{k + 1}"] = [[od / 2, pin / 2, u, zg + (b - u) / 2]]
                pins[f"needle{j}_{k + 1}"] = (x, y)
        gear.append(dict(id=f"ring{j}", z=st["r"], m=m, b=b, z0=zg, x=0.0, y=0.0, turn=off, bore=ro, inside=True))
        if j == 1:
            sun0, bore = z0, d_sh / 2
        else:
            sun0, bore = info[-1]["z_in"], max(0.0, m * (st["s"] / 2 - G.HF - RIM))
            cages[f"carrier{j - 1}"]["spline"] = f"sun{j}"
        gear.append(dict(id=f"sun{j}", z=st["s"], m=m, b=zg + b - sun0, z0=sun0, x=0.0, y=0.0, turn=0.0, bore=bore))
        info.append(dict(plate=plate, grip=grip, ro=ro, rp=rp, z_in=round(zg + b + c, 3), ztop=ztop, tip_s=tip_s))
        react = st["tp"] * (1 - 1 / (st["i"] * st["eta"]))
        weld[f"ring{j}"] = 2000 * react / (pi * (2 * ro) ** 2 * b)
        r_prev, z0 = ro, ztop + c
        if not last:
            nxt = stages[j]
            r2 = nxt["m"] * (nxt["r"] / 2 + G.HF + RIM)
            zw = z0 - c
            if max(nxt["m"] * (nxt["r"] / 2 - G.HA_RING) + 0.1 * nxt["m"], r2 - 1.0) > out_r - 0.2:      # a wider stage: a web out to it
                if zw - wt < zg + b:
                    return "no room for the housing's step between two stages"
                front += [[out_r, ro, zw - wt - zg - b, zg + b], [r2 + t_w, ro, wt, zw - wt]]
            else:
                front += [[out_r, ro, zw - zg - b, zg + b]]
    end, r_last = info[-1], r_prev
    # ---- the cover, its two bearings, the carrier's hub and the output flange
    zb = round(end["ztop"] + c, 3)
    plan = None
    for d, od, wide, cr, c0, name in THIN:
        if d < 0.3 * 2 * r_last or od / 2 + t_w > r_last - 0.5:
            continue
        bolts = screws(Tp, lambda s: d / 2 + 1.6 * s)                              # in the flange, clear of the hub
        if bolts is None:
            continue
        tf = round(max(1.5 * bolts[0], 2000 * Tp / (pi * d ** 2 * BOND / SF_GRIP), 2.0) + 0.049, 1)
        hub = next((h for h in np.arange(max(0.8, 0.06 * d), d / 2, 0.1)
                    if 1000 * Tp * d / 2 / (pi / 2 * ((d / 2) ** 4 - (d / 2 - h) ** 4)) <= AL_SHEAR / SF_METAL), None)
        # the top plate hands the whole torque to the hub: shear round the hub's foot
        if hub is None or 1000 * Tp / (2 * pi * (d / 2) ** 2 * end["grip"]) > AL_SHEAR / SF_METAL:
            continue
        rf = d / 2 + 2.85 * bolts[0]
        grams = pi * ((rf ** 2 - d * d / 4) * tf + ((od / 2 + t_w) ** 2 - od * od / 4) * 2 * wide + (od * od - d * d) / 4 * 2 * wide * 1.9
                      + (d * d / 4 - (d / 2 - hub) ** 2) * (2 * wide + tf))
        if plan is None or grams < plan[0]:
            plan = (grams, d, od, wide, cr, c0, name, bolts, tf, float(hub), rf)
    if plan is None:
        return f"no standard output bearing fits between the hub {Tp:g} N m needs and the last ring"
    _, d, od, wide, cr, c0, name, (ob, on), tf, hub, rf = plan
    zo = round(zb + 2 * wide + 0.4 + c, 3)                                          # the flange turns over the cover's lip
    seat_r = od / 2 + t_w
    lip_o = min(1.0, 0.2 * (od - d))
    front += [[r_last + t_w, r_last, zb + t_w - (end["z_in"] - c), end["z_in"] - c]]
    turned["housing_front"] = front
    turned["cover"] = [[r_last, od / 2, t_w, zb], [seat_r, od / 2, 2 * wide - t_w, zb + t_w], [od / 2, od / 2 - lip_o, 0.4, zb + 2 * wide]]
    turned["cover"].append([seat_r, od / 2, 0.4, zb + 2 * wide])
    turned["bearing_out1"] = [[od / 2, d / 2, wide, zb]]
    turned["bearing_out2"] = [[od / 2, d / 2, wide, zb + wide]]
    turned[f"carrier{len(stages)}"] = [[d / 2 + lip_o, 0, c, end["ztop"]], [d / 2, d / 2 - hub, zo + tf - zb, zb]]
    turned["output"] = [[d / 2 + lip_o, d / 2, zo - zb - 2 * wide, zb + 2 * wide], [rf, d / 2, tf, zo]]
    holes["output"] = [[ob / 2, tf, zo, x, y] for x, y in ring_of(on, d / 2 + 1.6 * ob, 0.0)]
    weld["output"] = 2000 * Tp / (pi * d ** 2 * tf)
    react = Tp - stages[0]["tp"] / (stages[0]["i"] * stages[0]["eta"])
    weld["housing"] = 2000 * react / (pi * (2 * rmi) ** 2 * plug)
    s1 = next(x for x in gear if x["id"] == "sun1")
    turned["shaft"] = [[d_sh / 2, 0, s1["z0"] + s1["b"] - tb - c, tb + c]]
    weld["sun1"] = 2000 * Tm / (pi * d_sh ** 2 * s1["b"])
    weld["bell"] = 2000 * Tm / (pi * d_sh ** 2 * (g["cap"] + boss))
    # ---- what it weighs: the rings, less the holes, the teeth by their own outline
    rings = lambda q: sum(pi * (r[0] ** 2 - r[1] ** 2) * r[2] for r in turned.get(q, []))
    drilled = lambda q: sum(pi * h[0] ** 2 * h[1] for h in holes.get(q, []))
    vol = {q: rings(q) for q in turned}
    vol["housing_back"] += boss_mm3 - drilled("housing_back")
    vol["board"] -= board_cut
    vol["output"] -= drilled("output")
    area = {}
    for x in gear:
        z, m = x["z"], x["m"]
        if x.get("inside"):
            space = G.ring_space(z) * [m, 1]
            vol[x["id"]] = (pi * (x["bore"] ** 2 - space[0, 0] ** 2) - z * tooth_area(0, space)) * x["b"]
        else:
            side = np.vstack(G.half_tooth(z)) * [m, 1]
            area[x["id"]] = pi * side[0, 0] ** 2 + z * tooth_area(0, side)
            vol[x["id"]] = (area[x["id"]] - pi * x["bore"] ** 2) * x["b"]
    for q, x in cages.items():
        k = int(q[7:]) - 1
        web = pi * (x["r"] ** 2 - x["bore"] ** 2) - covered(x["bore"], x["r"], x["n"], x["a"], x["pocket"], True)
        solid_top = x["z0"] + x["h"] - x["zg"] - x["zh"]
        low_plate = x["zg"] - x["z0"]
        pin = stages[k]["pin"]
        v = pi * x["r"] ** 2 * solid_top + pi * (x["r"] ** 2 - x["bore"] ** 2) * low_plate + web * x["zh"] \
            - x["n"] * pi / 4 * pin ** 2 * (low_plate + min(info[k]["plate"], solid_top))
        vol[q] = vol.get(q, 0.0) + v - (area[x["spline"]] * solid_top if "spline" in x else 0.0)
    dens = {"housing": D_AL6, "cover": D_AL6, "board": D_BOARD, "bearing": D_BALL, "shaft": D_PIN, "carrier": D_AL7, "output": D_AL7,
            "pin": D_PIN, "needle": D_CAGE, "sun": steel, "planet": steel, "ring": steel}
    of = lambda q: dens[q.split("_")[0].rstrip("0123456789")]
    grams = {q: v * of(q) * 1e-6 for q, v in vol.items()}
    mp = mot[1]["design"]["mass"]["parts"]
    grams.update({q: mp[q] for q in ("stator", "winding", "magnets", "flux_ring", "bell")})
    grams["bell"] += pi * ((r_boss ** 2 - d_sh ** 2 / 4) * boss - (g["r_boss"] ** 2 - d_sh ** 2 / 4) * g["boss"]) * D_AL7 * 1e-6
    return dict(turned=turned, holes=holes, bosses=bosses, cages=cages, gear=gear, at=pins, grams=grams, mass=sum(grams.values()),
                motor_z=zc, boss=boss, r_boss=r_boss, length=zo + tf, diameter=2 * max(x[0] for q in ("housing_back", "housing_front") for x in turned[q]),
                output_bearing=dict(name=name, bore=d, od=od, width=wide, C=cr, C0=c0), bolt_back=(bolt, n_bolt, at(bolt)),
                bolt_out=(ob, on, d / 2 + 1.6 * ob), hub=hub, weld=weld, info=info, r_last=r_last, wall=t_w, gap=c, rmi=rmi)


# ------------------------------------------------------------------------------------------------ the search
def ratios(spec) -> list[float]:
    """The ratio asked for, or a ladder of them inside the motor model's speeds (500 to 40,000 rpm)."""
    if spec["ratio"]:
        return [spec["ratio"]]
    rpm = spec["speed_rad_s"] * 30 / pi
    return [float(i) for i in np.geomspace(max(4.0, 1000 / rpm), min(300.0, 12000 / rpm), 8)] if rpm * 4 < 12000 else [4.0]


def attempt(spec, d_max, tried, most=99) -> tuple[list, dict]:
    """Every actuator of the ratios tried laid out inside d_max mm (no length or mass limit), with at most so many motors
    each, and what stopped the rest."""
    got, why = [], {}
    counts = (spec["stages"],) if spec["stages"] else (1, 2, 3, 4)
    inside = d_max - 2 * wall_mm(d_max)
    for i in tried:
        tr = trains(spec, inside, i, counts)
        if not tr:
            why["gears"] = i
            continue
        ms, no = motors(spec, i, min(t["eta"] for t in tr), inside - 4 * clearance(d_max) - 0.6, most)
        if not ms:
            why["motor"] = no
            continue
        for t in tr:
            for m in ms:
                lay = layout(spec, t, m, d_max)
                if isinstance(lay, str) or lay["diameter"] > d_max + 1e-6:
                    why["layout"] = lay if isinstance(lay, str) else "its housing is wider than the limit"
                else:
                    got.append(dict(lay, train=t, motor=m, asked=i))
    return got, why


def design(spec) -> dict:
    d_max, l_max = spec["max_diameter_mm"], spec["max_length_mm"]
    better = lambda x: (max(0.0, x["length"] - (l_max or math.inf)), x["mass"] * FEWER ** len(x["train"]["stages"]))
    tried = ratios(spec)
    if len(tried) > RATIOS:                               # each with the lightest motor only, then the best of them with every motor
        tried = list(dict.fromkeys(x["asked"] for x in sorted(attempt(spec, d_max, tried, 1)[0], key=better)))[:RATIOS] or tried
    got, why = attempt(spec, d_max, tried)
    if not got:                                           # which of them needs more room, and how much
        inside = d_max - 2 * wall_mm(d_max)
        what = (f"gears: no planetary train in {spec['gear_material']} near {why['gears']:.4g}:1 carries {spec['continuous_nm']:g} N m "
                f"({spec['peak_nm']:g} peak) inside {inside:.1f} mm" if set(why) == {"gears"} else
                f"motor: {why['motor']}" if "motor" in why else f"layout: {why['layout']}")
        more = next((x for x in (1.1, 1.25, 1.5, 2.0, 3.0) if attempt(spec, x * d_max, tried, 1)[0]), None)
        return {"error": f"no actuator fits: what stops it is the {what}. " + (
            f"One fits at max_diameter_mm = {more * d_max:.0f}" if more else "Three times the diameter does not help: change the "
            "ratio, the torque, the speed or the voltage")}
    best, d = min(got, key=better), d_max
    while True:                                           # walls and clearances go with the envelope: a closer one may be lighter
        got = [(better(x), -e, i, x) for e in {min(best["diameter"], d), NARROWER * d} for i, x in enumerate(attempt(spec, e, [best["asked"]])[0])]
        less = min(got, default=None)                     # its own diameter and a step narrower: the step alone jumped over the lightest
        if less is None or less[0] >= better(best):
            return best
        d, best = -less[1], less[3]
