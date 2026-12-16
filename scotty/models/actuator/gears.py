"""Spur gear teeth on the 20 degree basic rack of ISO 53 (profile A: addendum 1, dedendum 1.25, tool tip radius 0.38, all
x module): the tooth as it is cut, its bending geometry factor and the contact's radii. What is stressed is what is
drawn: size.py and build.py both take their teeth from here. Lengths are for a module of 1 unless a name says mm.

  [S14]  Budynas & Nisbett, Shigley's Mechanical Engineering Design, 10th ed., ch. 14 (after ANSI/AGMA 2001-D04 and
         908-B89): the stress equations, J's parts (the load at the highest point of single-tooth contact, the inscribed
         parabola, the stress-correction factor Kf of eqs. 14-9 and 14-10) and the factors Kv, Km
"""
from __future__ import annotations

import math
from functools import lru_cache

import numpy as np

PHI = math.radians(20)
HA, HF, RHO = 1.0, 1.25, 0.38        # addendum, dedendum, the cutting rack's tip radius [ISO 53 profile A]
HA_RING = 0.8                        # a ring's teeth are cut short: at 1.0 their tips would run into the planets' fillets
THIN = 0.03                          # each tooth is cut this much thinner (x module): the pair's backlash is 0.06 (est)
Z_MIN = 18                           # 2 / sin^2(20 deg) = 17.1: no sun or planet is undercut, so no profile shift is used
INV = math.tan(PHI) - PHI
PB = math.pi * math.cos(PHI)         # base pitch


def half_tooth(z: int, thin: float = THIN, rho: float = RHO, hf: float = HF) -> tuple[np.ndarray, np.ndarray]:
    """An external tooth's one side as (radius, half angle) rows from the root up: the fillet the rack's tip leaves
    (rolled point by point: each contact's normal passes the pitch point) and the involute to the tip."""
    r, rb = z / 2, z / 2 * math.cos(PHI)
    xc = math.pi / 4 + thin / 2 - (hf - rho) * math.tan(PHI) - rho / math.cos(PHI)      # the tip arc's centre on the rack
    X = np.linspace(0, (hf - rho) / math.tan(PHI), 14)
    n = np.hypot(X, hf - rho)
    qx, qy, u = X + rho * X / n, r - (hf - rho) * (1 + rho / n), X - xc
    fillet = np.c_[np.hypot(qx, qy), math.pi / z - (np.arctan2(qx, qy) - u / r)]
    R = np.linspace(fillet[-1, 0], r + HA, 12)
    a = np.arccos(np.minimum(rb / R, 1.0))
    return fillet, np.c_[R, (math.pi / 2 - thin) / z + INV - (np.tan(a) - a)]


def ring_space(z: int) -> np.ndarray:
    """An internal gear's tooth space, one side, as (radius, half angle) from the teeth's tips out to the root."""
    R = np.linspace(z / 2 - HA_RING, z / 2 + HF, 14)
    a = np.arccos(z / 2 * math.cos(PHI) / R)
    return np.c_[R, (math.pi / 2 + THIN) / z + INV - (np.tan(a) - a)]


def tip(z):
    """Distance from the base circle's tangent point to the tip, along the line of action."""
    return np.sqrt((z / 2 + HA) ** 2 - (z / 2 * math.cos(PHI)) ** 2)


def ring_tip(z):
    return np.sqrt(np.maximum((z / 2 - HA_RING) ** 2 - (z / 2 * math.cos(PHI)) ** 2, 0.0))


def form(z):
    """Where a tooth's involute starts above its fillet, along the line of action."""
    return z / 2 * math.sin(PHI) - (HF - RHO * (1 - math.sin(PHI))) / math.sin(PHI)


@lru_cache(maxsize=None)
def j_factor(z: int, rho_w: float, thin: float = THIN, rho: float = RHO, hf: float = HF) -> float:
    """AGMA's J [S14]: root stress = W K / (b m J), the load W at the point rho_w along the line of action."""
    fillet, _ = half_tooth(z, thin, rho, hf)
    rb = z / 2 * math.cos(PHI)
    lean = rho_w / rb - ((math.pi / 2 - thin) / z + INV)        # the load's angle off the tooth's cross direction
    apex = rb / math.cos(lean)                                    # where its line crosses the tooth's centre line
    h, t = apex - fillet[:, 0] * np.cos(fillet[:, 1]), 2 * fillet[:, 0] * np.sin(fillet[:, 1])
    s = (6 * h * math.cos(lean) / t ** 2 - math.sin(lean) / t) / math.cos(PHI)
    k = int(np.argmax(s))
    rf = rho + (hf - rho) ** 2 / (z / 2 + hf - rho)                                       # eq. 14-10
    H, L, M = 0.34 - 0.4583662 * PHI, 0.316 - 0.4583662 * PHI, 0.290 + 0.4583662 * PHI    # eq. 14-9
    return 1 / (s[k] * (H + (t[k] / rf) ** L * (t[k] / h[k]) ** M))


def highest(z, mate):
    """The highest point of single-tooth contact on z, meshed with an external mate, along the line of action."""
    return (z + mate) / 2 * math.sin(PHI) - tip(mate) + PB


def external(z1, z2):
    """Two external gears: the contact's smallest reduced radius while one pair carries the load (the pitch point or the
    lowest point of single-tooth contact on z1), and the contact ratio."""
    path = (z1 + z2) / 2 * math.sin(PHI)
    red = lambda r: r * (path - r) / path
    return np.minimum(red(z1 / 2 * math.sin(PHI)), np.minimum(red(tip(z1) - PB), red(path - tip(z2) + PB))), \
        (tip(z1) + tip(z2) - path) / PB


def internal(zp, zr):
    """A planet in its ring: as external(). The ring's surface is hollow, so the radii differ by the centre distance."""
    gap = (zr - zp) / 2 * math.sin(PHI)
    red = lambda r: r * (r + gap) / gap
    return np.minimum(red(zp / 2 * math.sin(PHI)), red(tip(zp) - PB)), (tip(zp) - ring_tip(zr) + gap) / PB


def slip(z1, z2, contact, inside=False):
    """Niemann's mesh loss factor Hv: the loss is the friction coefficient x Hv of the power through the mesh."""
    e1 = (tip(z1) - z1 / 2 * math.sin(PHI)) / PB
    e2 = contact - e1
    return math.pi * (1 / z1 - 1 / z2 if inside else 1 / z1 + 1 / z2) * (1 - contact + e1 ** 2 + e2 ** 2)


def speed_factor(v, quality=8):
    """Kv, eqs. 14-27 and 14-28 (v m/s)."""
    B = 0.25 * (12 - quality) ** (2 / 3)
    A = 50 + 56 * (1 - B)
    return ((A + np.sqrt(200 * v)) / A) ** B


def face_factor(b, d, cma=(0.0675, 0.0128, -0.926e-4)):
    """Km, eq. 14-30 (mm): uncrowned teeth, a straddled pinion; cma is table 14-9's, precision enclosed units."""
    inch = b / 25.4
    cpf = np.maximum(b / (10 * d), 0.05) - 0.025 + np.where(b > 25.4, 0.0125 * inch - 0.0125, 0.0)
    return 1 + cpf + cma[0] + cma[1] * inch + cma[2] * inch ** 2
