"""Heat pipes worked out from the parts: what a pipe really touches, what it can carry at each attitude, and a bent
pipe that reaches its source and its sink with room round it.

measure() reads a pipe already drawn: the area of it lying on each part it is joined to, from the two surfaces. A joint
called "bonded" that touches over 12 mm counts as 12 mm.

design() makes one. For each pipe: a source's face (a chip, a module) and the sink's face. Then
1. Ends. The pipe lies along a plate on the source and along a saddle under the sink, flattened where the room is thin
   (to no less than 0.4 of its diameter: an 8 mm pipe loses nothing until 60 % flat, Meyer fig. 3).
2. Way. Straight out of each end, two bends of at least 3 diameters (Meyer 2016; ACT's guide), one straight between:
   the ends' places, the pipe's turn on its source and the bends are searched, and the shortest pipe with `gap_mm` round it kept.
3. What it carries. Q = Q0 (Leff0 / Leff) (1 - s h / L0): a wick's capillary pressure less the head of water it lifts, h
   (Darcy's flow in the wick). Q0 and s are read off Meyer's measured curves by diameter and attitude (his fig. 4; the
   law meets them within 3 W). He does not give the length they were measured at: L0 is ASSUMED 150 mm, and the answer
   is given for 100 and 200 too. Less 2.5 % a 45 degree bend, and 75 % of that is used (both his).
4. Temperatures: the pad, the plate, the solder or epoxy, the pipe's wall and wick over the area that touches, the same at
   the cold end, the sheet that spreads it there (wide_mm a pipe's share), and the sink, in series. The vapour's own drop is left out (under a degree at these powers, est).

run() starts this file under uv; JSON in on stdin, JSON out on the last line of stdout.
"""
from __future__ import annotations

import itertools
import json
import math
import shutil
import sys
from pathlib import Path

PKGS = ["numpy==2.5.5", "scipy==1.18.1"]
# G. Meyer (Celsia), "Design Considerations When Using Heat Pipes", Electronics Cooling, 2016-08-25, fig. 4: Qmax (W) with
# the evaporator below (+90 degrees) and above (-90), read off the curves. Copper, sintered wick, water.
CURVES = {(3, "standard"): (30, 2), (4, "standard"): (44, 2), (5, "standard"): (53, 2), (6, "standard"): (59, 3),
          (8, "standard"): (130, 6), (8, "gravity"): (54, 24)}
L0, SHARE = 150.0, 0.70                # mm: the length those were measured at, and its effective part: ASSUMED (not published)
USE, BEND_LOSS = 0.75, 0.025           # the share of Qmax to use; the loss a 45 degree bend (the same article)
LIFT_MAX = 250.0                       # mm: ACT's heat pipe design guide, the most a water pipe lifts against gravity
R_BEND, FLAT = 3.0, 0.4                # least bend radius in diameters; least thickness flattened, in diameters
WALL, WICK = 0.4, 1.0                  # mm (est: an 8 mm pipe's; order it and ask)
K_CU, K_WICK, K_AL = 390.0, 40.0, 167.0   # W/m K: copper; a sintered copper wick full of water (est: 30-60); 6061
JOINT = dict(solder=(0.05, 50.0), epoxy=(0.10, 1.0))   # mm, W/m K: Meyer's groove is 0.1 over the pipe, 0.05 a side; epoxy's est
RHO_CU = 8.96e-3                       # g/mm3
TOUCH = 0.12                           # mm: surfaces this near are in contact (a joint's own line)


def run(spec: dict) -> dict:
    design_f = Path(spec["design"])
    if not design_f.is_file():
        return {"error": f"no design at {design_f}"}
    uv = shutil.which("uv")
    if not uv:
        return {"error": "uv is not installed: see https://docs.astral.sh/uv/ (it fetches scipy)"}
    from .cfd import uv_python
    return uv_python(uv, __file__, PKGS, dict(spec, design=str(design_f.resolve())), 1800, python="3.12")


# ---- what a pipe carries, and its resistances (plain Python: no packages)

def carries(d, wick, lift, l_eff, bends_deg=0.0, l0=L0):
    """The most a pipe carries (W): lift mm its evaporator stands over its condenser (negative: under it)."""
    up, down = CURVES[(d, wick)]
    q0, s = (up + down) / 2, (up - down) / (up + down)
    if lift > LIFT_MAX:
        return 0.0
    q = q0 * min(1.0, SHARE * l0 / l_eff) * (1 - s * max(-1.0, lift / l0))       # no credit for being shorter than the test's
    return max(q, 0.0) * (1 - BEND_LOSS * bends_deg / 45)


def width(d, t):
    """A round pipe's width flattened to t: its wall's length kept (Meyer's table 1: 8 mm to 2.5 is 11.14 wide)."""
    return t + math.pi * (d - t) / 2


def skin(area_mm2, joint):
    """K/W from a plate into the vapour over the area that touches: the joint's line, the wall, the wick."""
    t, k = JOINT[joint]
    return (t / k + WALL / K_CU + WICK / K_WICK) / 1000 / (area_mm2 / 1e6)


def pad_r(pad, area_mm2):
    return (pad["t"] / 1000 / pad["k"] + pad.get("contact", 0.0)) / (area_mm2 / 1e6)


def plate_r(w, l, t, on, k):
    """K/W across a plate t thick from heat spread over w by l to a pipe `on` wide along l: the far edge's rise."""
    far = max(w - on, 0.0)
    return (far / (8 * k * l * t) + t / (k * on * l)) * 1000


# ---- surfaces

def near(a_tris, b_tris, within, size=0.4):
    """The area (mm2) of surface a lying within `within` mm of surface b, each small piece measured to b's triangles."""
    import numpy as np
    from scipy.spatial import cKDTree
    lo, hi = b_tris.reshape(-1, 3).min(0) - 1, b_tris.reshape(-1, 3).max(0) + 1
    p, area = pieces(a_tris, size, lo, hi)
    if not len(p):
        return 0.0, None
    alo, ahi = p.min(0) - 2, p.max(0) + 2
    b_tris = b_tris[((b_tris.max(1) >= alo) & (b_tris.min(1) <= ahi)).all(1)]
    pb, _, of = pieces(b_tris, size, alo, ahi, True)
    if not len(pb):
        return 0.0, None
    _, ix = cKDTree(pb).query(p, k=min(12, len(pb)))
    t = b_tris[of[ix.reshape(len(p), -1)]]
    on = point_triangle(p[:, None].repeat(t.shape[1], 1).reshape(-1, 3), t.reshape(-1, 3, 3)).reshape(len(p), -1).min(1) <= within
    return float(area[on].sum()), p[on]


def pieces(tris, size, lo, hi, whose=False):
    """A surface cut into pieces under `size`, those in the box lo-hi: their middles and areas (and each one's triangle)."""
    import numpy as np
    of = np.flatnonzero(((tris.max(1) >= lo) & (tris.min(1) <= hi)).all(1))
    t, out, ofs = tris[of], [np.zeros((0, 3, 3))], [of[:0]]
    while len(t):
        e = np.stack([np.linalg.norm(t[:, (i + 1) % 3] - t[:, i], axis=1) for i in range(3)], 1)
        big = e.max(1) > size
        out.append(t[~big])
        ofs.append(of[~big])
        t, e, of = t[big], e[big], of[big]
        k = e.argmax(1)
        i = np.arange(len(t))
        a, b, c = t[i, k], t[i, (k + 1) % 3], t[i, (k + 2) % 3]
        m = (a + b) / 2
        t, of = np.concatenate([np.stack([a, m, c], 1), np.stack([m, b, c], 1)]), np.r_[of, of]
        on = ((t.max(1) >= lo) & (t.min(1) <= hi)).all(1)
        t, of = t[on], of[on]
    t = np.concatenate(out)
    area = np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1) / 2
    return (t.mean(1), area, np.concatenate(ofs)) if whose else (t.mean(1), area)


class Parts:
    """The design's solids near the pipes: triangles, and points over their surfaces half a millimetre apart."""

    def __init__(self, d, base, boxes, drawn):
        import numpy as np
        from drop_sim import box_tris, read_stl
        self.parts, raw = {}, {}
        for p in d.get("parts", []):
            at = np.array(p.get("pos", (0, 0, 0)), float)
            if p.get("mesh"):
                raw[p["id"]] = np.concatenate([read_stl(base / f) for f in ([p["mesh"]] if isinstance(p["mesh"], str) else p["mesh"])]) + at
            elif p.get("box"):
                raw[p["id"]] = np.asarray(box_tris(at - np.array(p["box"], float) / 2, at + np.array(p["box"], float) / 2), float)
        boxes = boxes + [(raw[i].reshape(-1, 3).min(0) - 2, raw[i].reshape(-1, 3).max(0) + 2) for i in drawn if i in raw]
        if not boxes:
            return
        lo, hi = np.min([b[0] for b in boxes], 0), np.max([b[1] for b in boxes], 0)
        for i, t in raw.items():
            t = t[((t.max(1) >= lo) & (t.min(1) <= hi)).all(1)]
            if len(t):
                x = pieces(t, 0.6, lo, hi)[0]
                c = np.floor((x - lo + 1) / 0.3).astype(np.int64)        # one point a 0.3 mm cell is enough
                self.parts[i] = dict(tris=t, pts=x[np.unique(c[:, 0] << 40 | c[:, 1] << 20 | c[:, 2], return_index=True)[1]])


def point_triangle(p, t):
    """The distance from each point to its triangle."""
    import numpy as np
    a, b, c = t[:, 0], t[:, 1], t[:, 2]
    dot = lambda x, y: (x * y).sum(1)
    n = np.cross(b - a, c - a)
    nn = np.maximum(dot(n, n), 1e-18)
    w = p - a
    g = dot(np.cross(b - a, w), n) / nn
    f = dot(np.cross(w, c - a), n) / nn
    flat = np.abs(dot(w, n)) / np.sqrt(nn)
    best = np.where((f >= 0) & (g >= 0) & (f + g <= 1), flat, np.inf)
    for u, v in ((a, b), (b, c), (c, a)):
        s = np.clip(dot(p - u, v - u) / np.maximum(dot(v - u, v - u), 1e-18), 0, 1)
        best = np.minimum(best, np.linalg.norm(p - u - s[:, None] * (v - u), axis=1))
    return best


def measure(scene, pipe, hosts):
    """What a drawn pipe lies on: for each part it is said to be joined to, the area and the length along the pipe."""
    import numpy as np
    q = scene.parts[pipe]["tris"]
    v = np.unique(q.reshape(-1, 3).round(4), axis=0)
    ax = np.linalg.svd(v - v.mean(0), full_matrices=False)[2][0]
    out = []
    for h in hosts:
        if h not in scene.parts:
            continue
        a, p = near(q, scene.parts[h]["tris"], TOUCH)
        out.append(dict(part=h, touch_mm2=round(a, 1), along_mm=round(float(np.ptp(p @ ax)), 1) if p is not None and len(p) else 0.0))
    return out


# ---- the pipe's way

def unit(v):
    import numpy as np
    v = np.asarray(v, float)
    return v / np.linalg.norm(v)


def bent(p0, p1, p2, p3, r, step=1.0):
    """A pipe p0-p1-p2-p3 with its two corners rounded to r: (points, the two bends in degrees, length) or None."""
    import numpy as np
    P = [np.asarray(x, float) for x in (p0, p1, p2, p3)]
    u = [unit(P[i + 1] - P[i]) for i in range(3)]
    th = [math.acos(float(np.clip(u[i] @ u[i + 1], -1, 1))) for i in range(2)]
    cut = [r * math.tan(t / 2) for t in th]
    seg = [float(np.linalg.norm(P[i + 1] - P[i])) for i in range(3)]
    if max(th) > 2.4 or cut[0] + cut[1] > seg[1] or cut[0] > seg[0] or cut[1] > seg[2]:
        return None
    line = lambda a, b: a + (b - a) * np.linspace(0, 1, max(2, int(np.linalg.norm(b - a) / step) + 1))[:, None]
    out, at = [], P[0]
    for i in range(2):
        a, b = P[i + 1] - u[i] * cut[i], P[i + 1] + u[i + 1] * cut[i]
        out.append(line(at, a))
        if th[i] > 1e-6:
            n = unit(u[i + 1] - (u[i + 1] @ u[i]) * u[i])
            f = np.linspace(0, th[i], max(3, int(r * th[i] / step) + 1))[:, None]
            out.append(a + r * np.sin(f) * u[i] + r * (1 - np.cos(f)) * n)
        at = b
    out.append(line(at, P[3]))
    c = np.concatenate(out)
    c = c[np.r_[True, np.linalg.norm(np.diff(c, axis=0), axis=1) > 1e-6]]
    return c, [math.degrees(t) for t in th], float(np.linalg.norm(np.diff(c, axis=0), axis=1).sum())


def shape(c, d, ends):
    """The pipe's section at each point of c: its flat way (unit), and its width and thickness, easing from round to flat
    over two diameters off each flattened end. ends: ((length, thickness, normal) hot, the same cold)."""
    import numpy as np
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(c, axis=0), axis=1))]
    tan = np.gradient(c, axis=0)
    tan /= np.linalg.norm(tan, axis=1)[:, None]
    (lh, th, nh), (lc, tc, nc) = ends
    far = lambda x, l: np.clip((x - l) / (2 * d), 0, 1)
    fh, fc = far(s, lh), far(s[-1] - s, lc)
    t = d - (d - th) * (1 - fh) - (d - tc) * (1 - fc)
    w = t + math.pi * (d - t) / 2
    mix = np.clip(s / s[-1], 0, 1)[:, None]
    n = (1 - mix) * unit(nh) + mix * unit(nc)
    n = np.where((fh < 1)[:, None], unit(nh), np.where((fc < 1)[:, None], unit(nc), n))
    n = n - (n * tan).sum(1)[:, None] * tan
    n /= np.linalg.norm(n, axis=1)[:, None]
    return n, np.cross(tan, n), w, t


def room(c, sec, pts, tree=None):
    """The least clear space (mm) between a pipe and surface points (negative: inside it), and which point."""
    import numpy as np
    from scipy.spatial import cKDTree
    n, side, w, t = sec
    k = cKDTree(c).query(pts)[1]
    v = pts - c[k]
    y, z = np.abs((v * side[k]).sum(1)), np.abs((v * n[k]).sum(1))
    tan = np.cross(n[k], side[k])
    x = np.where((k == 0) | (k == len(c) - 1), np.abs((v * tan).sum(1)), 0.0)        # past its ends
    g = np.hypot(np.hypot(np.maximum(y - (w[k] - t[k]) / 2, 0), z), x) - t[k] / 2     # a stadium: a flat with round edges
    i = int(g.argmin())
    return float(g[i]), i


def tube(c, sec, n=48):
    """The pipe as triangles."""
    import numpy as np
    nrm, side, w, t = sec
    a = np.linspace(0, 2 * np.pi, n, endpoint=False)
    y = (t[:, None] / 2) * np.cos(a) + np.sign(np.cos(a).round(9)) * (w - t)[:, None] / 2
    z = (t[:, None] / 2) * np.sin(a)
    ring = c[:, None] + y[..., None] * side[:, None] + z[..., None] * nrm[:, None]
    i, j = np.meshgrid(np.arange(len(c) - 1), np.arange(n), indexing="ij")
    k = (j + 1) % n
    q = np.stack([ring[i, j], ring[i + 1, j], ring[i + 1, k], ring[i, j], ring[i + 1, k], ring[i, k]], -2).reshape(-1, 3, 3)
    caps = [np.stack([np.repeat(c[e][None], n, 0), ring[e][np.arange(n) if f else (np.arange(n) + 1) % n],
                      ring[e][(np.arange(n) + 1) % n if f else np.arange(n)]], 1) for e, f in ((0, True), (-1, False))]
    return np.concatenate([q, *caps])


def region(p):
    """The box a pipe and its neighbours lie in."""
    import numpy as np
    r = np.array([np.asarray(p[e]["at"], float) + s * unit(p[e]["along"]) * p[e]["length_mm"] / 2 for e in ("hot", "cold") for s in (-1, 1)])
    return r.min(0) - 30, r.max(0) + 30


def route(scene, p, others, gap):
    """The shortest way for one pipe with gap round it: its numbers and centreline, or what stands in its way."""
    import numpy as np
    d, hot, cold = p["d_mm"], p["hot"], p["cold"]
    r = max(p.get("bend_mm", 0), R_BEND * d)
    nh, nc = unit(hot["normal"]), unit(cold["normal"])                  # from the source up to the pipe; from the pipe to the sink
    uh, uc = unit(hot["along"]), unit(cold["along"])
    th, tc = (max(e.get("flat_mm") or d, 0) for e in (hot, cold))
    if min(th, tc) < FLAT * d - 1e-9:
        return dict(error=f"flattened to {min(th, tc):g} mm: an {d:g} mm pipe goes to {FLAT * d:g} at the least")
    h0 = np.asarray(hot["at"], float) + nh * (hot["pad"]["t"] + hot["plate_mm"] + th / 2)
    c0 = np.asarray(cold["at"], float) - nc * (cold["plate_mm"] + tc / 2)
    ac = np.cross(nc, uc)
    slide = lambda e: np.arange(e.get("slide_mm", [0, 0])[0], e.get("slide_mm", [0, 0])[1] + 1e-9, 1.0)
    ends = ((hot["length_mm"], th, nh), (cold["length_mm"], tc, nc))
    skip = set(p.get("through") or []) | {p["id"]} | set(p.get("replaces") or [])
    lo, hi = region(p)
    pts, who = [], []
    for i, q in scene.parts.items():
        if i in skip:
            continue
        x = q["pts"][((q["pts"] >= lo) & (q["pts"] <= hi)).all(1)]
        pts.append(x)
        who += [i] * len(x)
    for o in others:                                                     # the pipes already laid
        x = tube(o["c"], o["sec"]).reshape(-1, 3)
        pts.append(x)
        who += [o["id"]] * len(x)
    pts = np.concatenate(pts) if pts else np.zeros((0, 3))
    if len(pts):
        from scipy.spatial import cKDTree
        tree = cKDTree(pts)
    best, why, tried = None, {}, 0
    ways = [(g, sh, sc, x, y) for g in hot.get("turn_deg", [0]) for sh in slide(hot) for sc in slide(cold) for x in range(0, 61, 2) for y in range(0, 41, 2)]
    made = []
    for g, sh, sc, x, y in ways:
        g = math.radians(g)
        u = uh * math.cos(g) + np.cross(nh, uh) * math.sin(g)            # turned on its source's face
        a = h0 + np.cross(nh, uh) * sh
        b = c0 + ac * sc
        m = bent(a - u * hot["length_mm"] / 2, a + u * (hot["length_mm"] / 2 + x), b - uc * (cold["length_mm"] / 2 + y), b + uc * cold["length_mm"] / 2, r)
        if m and all(r * math.tan(math.radians(t) / 2) <= e + 1e-6 for t, e in zip(m[1], (x, y))):      # a bend starts past its end's flat
            made.append((m[2], sh, sc, m, math.degrees(g)))
    short = min((m[0] for m in made), default=0)
    made.sort(key=lambda m: m[0])
    hits = []
    for at0 in range(0, len(made), 4000):                                # in batches, shortest first: most fall at the first look
        some = made[at0:at0 + 4000]
        look = np.full(len(some), np.inf), np.zeros(len(some), int)
        if len(pts):
            q = np.stack([m[3][0][np.linspace(0, len(m[3][0]) - 1, 60).astype(int)] for m in some])
            sq = np.concatenate([np.zeros((len(q), 1)), np.cumsum(np.linalg.norm(np.diff(q, axis=1), axis=2), axis=1)], 1)
            half = np.maximum(d - (d - th) * (1 - np.clip((sq - hot["length_mm"]) / (2 * d), 0, 1))
                              - (d - tc) * (1 - np.clip((sq[:, -1:] - sq - cold["length_mm"]) / (2 * d), 0, 1)), min(th, tc)) / 2
            far, ix = tree.query(q.reshape(-1, 3), workers=-1)
            far = far.reshape(half.shape) - half
            k = far.argmin(1)
            look = far[np.arange(len(q)), k], ix.reshape(half.shape)[np.arange(len(q)), k]
        for (L, sh, sc, (c, deg, _), turn), g, i in zip(some, *look):
            tried += 1
            if g >= gap:                                                 # the thin way of its section clears: now the whole of it
                sec = shape(c, d, ends)
                if hits:                                                 # what stopped the last ones likely stops this one
                    old = np.array(hits)
                    g, k = room(c, sec, pts[old])
                    i = int(old[k])
                close = [] if g < gap else np.unique(np.concatenate([np.asarray(x, int) for x in tree.query_ball_point(c, sec[2].max() / 2 + gap + 1.5)])) if len(pts) else []
                if len(close):
                    g, k = room(c, sec, pts[close])
                    i = int(close[k])
                if g < gap:
                    hits[:] = [i] + [x for x in hits if x != i][:299]
                else:
                    best = dict(c=c, sec=sec, L=L, bends=deg, room=float(g), by=who[i] if len(close) else None, slide=[float(sh), float(sc)], turn=round(turn, 1))
                    break
            w = why.setdefault(who[i], [0, -math.inf])
            w[0] += 1
            w[1] = max(w[1], float(g))
        if best:
            break
    if best is None:
        bad = sorted(why.items(), key=lambda kv: -kv[1][0])[:4]
        return dict(error=f"no way for {p['id']}" + (": no two bends of %g mm join its ends" % r if not made else
                          " with %g mm round it, of %d tried; in the way: %s" % (gap, tried, "; ".join(
                              f"{k} ({n} times, at best {g:.1f} mm)" for k, (n, g) in bad))))
    return dict(best, tried=tried, straightest_mm=round(short, 1), bend_mm=r)


def grade(p, way, q_w, cases, up_of, joint):
    """One pipe's numbers: its areas, its resistances, what it carries and how hot its source runs in each case."""
    import numpy as np
    d, hot, cold = p["d_mm"], p["hot"], p["cold"]
    c, L = way["c"], way["L"]
    th, tc = hot.get("flat_mm") or d, cold.get("flat_mm") or d
    sl, sw = hot["source_mm"]
    k = hot.get("k", K_AL)
    # in its groove to half its thickness: its flat and the two quarter-rounds under it
    arc = lambda t: (width(d, t) - t) + math.pi * t / 2
    le, lc = min(hot["length_mm"], sl + 2 * hot["plate_mm"]), cold["length_mm"]      # the heat spreads 45 degrees through the plate
    a_h, a_c = arc(th) * le, arc(tc) * lc
    parts = dict(pad=pad_r(hot["pad"], sl * sw), plate=plate_r(sw, le, hot["plate_mm"], min(arc(th), sw), k),
                 hot_end=skin(a_h, joint), cold_end=skin(a_c, joint),
                 saddle=cold["plate_mm"] / 1000 / (cold.get("k", K_AL) * width(d, tc) * lc / 1e6),
                 sheet=plate_r(cold.get("wide_mm", 0), lc, cold.get("sheet_mm", cold["plate_mm"]), width(d, tc), cold.get("k", K_AL)) - cold.get("sheet_mm", cold["plate_mm"]) / (cold.get("k", K_AL) * width(d, tc) * lc) * 1000)   # out to the sink's edges
    res = sum(parts.values())
    l_eff = L - hot["length_mm"] / 2 - lc / 2
    a, b = c[0] + (c[1] - c[0]) * 0, c[-1]
    rows = []
    for cs in cases:
        u = unit(cs.get("up") or up_of)
        ends = [(x @ u) for x in (a, b)]
        lift = ends[0] - ends[1]
        q = float(q_w if not isinstance(q_w, dict) else q_w.get(cs["name"], max(q_w.values())))
        most = [carries(d, p["wick"], lift, l_eff, sum(way["bends"]), l) for l in (L0, 100.0, 200.0)]
        sink = cs["sink_c"] + cs["q_total"] * cold.get("sink_K_W", 0.0)
        rows.append(dict(case=cs["name"], heat_W=q, lift_mm=round(float(lift)), carries_W=round(most[0], 1), usable_W=round(USE * most[0], 1),
                         carries_W_if_tested_at_100_or_200_mm=[round(x, 1) for x in most[1:]], margin=round(USE * most[0] / q, 2) if q else None,
                         source_c=round(sink + q * res, 1), over_sink_c=round(q * res, 1)))
    return dict(id=p["id"], d_mm=d, wick=p["wick"], length_mm=round(L, 1), bends_deg=[round(x, 1) for x in way["bends"]], bend_radius_mm=way["bend_mm"],
                flat_mm=[th, tc], width_mm=[round(width(d, t), 2) for t in (th, tc)], room_mm=round(way["room"], 2), nearest=way["by"],
                touch_mm2=dict(hot=round(a_h), cold=round(a_c)), K_W={k_: round(v, 3) for k_, v in parts.items()}, K_W_total=round(res, 3),
                mass_g=round(L * (math.pi * (d - WALL) * WALL + 0.6 * math.pi * (d - 2 * WALL - WICK) * WICK) * RHO_CU + L * 0.4 * math.pi * (d - 2 * WALL - WICK) * WICK * 1e-3, 1),
                slide_mm=way["slide"], turn_deg=way["turn"], cases=rows)


def design(scene, job):
    """Every pipe in turn, each clear of the ones before. A pipe's d_mm, wick and flats may be lists: the lightest that works."""
    out, laid, find = [], [], []
    joint, gap = job.get("joint", "solder"), float(job.get("gap_mm", 1.0))
    total = {cs["name"]: sum(float(p["heat_W"] if not isinstance(p["heat_W"], dict) else p["heat_W"][cs["name"]]) for p in job["pipes"]) for cs in job["cases"]}
    cases = [dict(cs, q_total=total[cs["name"]]) for cs in job["cases"]]
    many = lambda v: v if isinstance(v, list) else [v]
    for p in job["pipes"]:
        got, why, ways = None, [], {}
        for d, wick, fh, fc in itertools.product(many(p.get("d_mm", [6, 8])), many(p.get("wick", ["standard", "gravity"])),
                                                 many(p["hot"].get("flat_mm")), many(p["cold"].get("flat_mm"))):
            if (d, wick) not in CURVES:
                continue
            q = dict(p, d_mm=float(d), wick=wick, hot=dict(p["hot"], flat_mm=fh), cold=dict(p["cold"], flat_mm=fc))
            if (d, fh, fc) not in ways:                                  # (the wick does not change the way)
                ways[(d, fh, fc)] = route(scene, q, laid, gap)
            w = ways[(d, fh, fc)]
            if "error" in w:
                why.append(f"{d:g} mm {wick}, flat {fh or d:g}/{fc or d:g}: {w['error']}")
                continue
            g = grade(q, w, p["heat_W"], cases, job.get("up", [0, 0, 1]), joint)
            lim = p["hot"].get("limit_c")
            g["short_W"] = round(max(max(r["heat_W"] - r["usable_W"] for r in g["cases"]), 0.0), 1)
            g["over_c"] = round(max(max(r["source_c"] for r in g["cases"]) - lim, 0.0), 1) if lim else 0.0
            key = (g["short_W"], g["over_c"], g["mass_g"], g["K_W_total"])
            if got is None or key < got[0]:
                got = (key, g, w)
        if got is None:
            out.append(dict(id=p["id"], error="; ".join(why)[:1200]))
            find.append(dict(code="no_way", level="function", where=p["id"], msg=out[-1]["error"]))
            continue
        _, g, w = got
        laid.append(dict(id=p["id"], c=w["c"], sec=w["sec"]))
        out.append(dict(g, pts=w["c"].round(3).tolist(), no_room_for=sorted(set(why))))
        worst = min(g["cases"], key=lambda r: r["margin"] or math.inf)
        if g["short_W"]:
            find.append(dict(code="too_much_heat", level="function", where=p["id"], msg=f"{p['id']} may carry {worst['usable_W']} W in {worst['case']} "
                             f"(its source {worst['lift_mm']} mm over its sink) against {worst['heat_W']} W: split the heat over two pipes, or lift it less"))
        if g["over_c"]:
            hot = max(g["cases"], key=lambda r: r["source_c"])
            big = max(g["K_W"], key=g["K_W"].get)
            find.append(dict(code="over_temp", level="function", where=p["id"], msg=f"its source reaches {hot['source_c']} C in {hot['case']}, {g['over_c']} C over its limit: "
                             f"{hot['over_sink_c']} C of it is the pipe's path (most of that in the {big.replace('_', ' ')}), the rest the sink's own {hot['source_c'] - hot['over_sink_c']:.1f} C"))
    return out, laid, find


def main():
    job = json.load(sys.stdin)
    sys.path.append(str(Path(__file__).parent))
    import numpy as np
    f = Path(job["design"])
    d = json.loads(f.read_bytes())
    joined = {p["id"]: [j["to"] for j in p.get("held_by") or []] for p in d["parts"]}
    look = job.get("measure") or [p for p in joined if "heat_pipe" in p]
    sc = Parts(d, f.parent, [region(p) for p in job.get("pipes") or []], look)
    drawn = []
    for i in look:
        if i not in sc.parts:
            continue
        hosts = sorted(set(joined[i]) | {p for p, to in joined.items() if i in to})
        drawn.append(dict(id=i, touches=measure(sc, i, hosts)))
    res = dict(measured=drawn)
    if job.get("pipes"):
        out, laid, find = design(sc, job)
        res.update(pipes=out, findings=find)
        if job.get("out"):
            o = Path(job["out"])
            o.mkdir(parents=True, exist_ok=True)
            for w in laid:
                t = tube(w["c"], w["sec"]).astype("<f4")
                rec = np.zeros(len(t), dtype=[("n", "<3f4"), ("v", "<9f4"), ("a", "<u2")])
                rec["v"] = t.reshape(-1, 9)
                (o / f"{w['id']}.stl").write_bytes(b"\0" * 80 + np.uint32(len(t)).tobytes() + rec.tobytes())
            (o / "heat_pipes.json").write_text(json.dumps(res, indent=1))
            res["out"] = str(o)
    print(json.dumps(res))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError) as e:
        print(json.dumps(dict(error=str(e))))
    except KeyError as e:
        print(json.dumps(dict(error=f"a pipe or a case is missing {e}")))
