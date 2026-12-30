"""The bracket that carries the motor: the bearing tube, the ring inside the stator and what joins them to four (or so) screws in
a flat face beside the motor, grown from the loads. Runs in search.py's process (numpy, shapely).

Every rib that could be there starts out there: webs from the tube to the ring, struts from the ring to the face, ties along it and
posts up to the screws. All of it is one 3D frame of beams, solved for the side load from every direction with the peak torque
either way. Ribs grow where they are worked and are taken out one at a time where the rest can do without; the lightest frame that
holds every case is kept, over several depths and both metals. All ribs are upright (parallel to the motor's axis), so one part is
cut from its two ends and drilled from its face, every inside corner at the cutter's radius.

The beams size it; __init__.verify() then solves the drawn solid in 3D (stress_and_modes' solver) and has the last word.
"""
from __future__ import annotations

import math

import numpy as np

METALS = dict(aluminium=("7075-T6", 71700.0, 0.33, 2810.0, 503.0, 130.0), magnesium=("AZ31B-H24", 45000.0, 0.35, 1770.0, 200.0, 96.0))   # E MPa, nu, kg/m3, yield MPa, W/m K
SAFE = 1.5
PEAK = 1.45                                 # stress at a rib's root over the beam's own, to start with: __init__.grown() solves the drawn part in 3D and sets it from that
AROUND = 24                                 # places on the ring a rib may meet it


def beam(p, q, up, b, h, E, G, a0, a1):
    """12 x 12 stiffness of a beam p to q, b thick, h deep along up, its ends held to their nodes by rigid arms a0, a1; and what turns
    the nodes' movements into the beam's own."""
    x = q - p
    L = np.linalg.norm(x)
    x = x / L
    y = np.cross(up, x); y /= np.linalg.norm(y)
    R = np.array([x, y, np.cross(x, y)])
    A, Iy, Iz = b * h, b * h ** 3 / 12, h * b ** 3 / 12          # Iy: bent in the deep direction (z), Iz: in the thin one
    s, t = max(b, h), min(b, h)
    J = s * t ** 3 * (1 / 3 - 0.21 * t / s)
    K = np.zeros((12, 12))
    for i, j, k in ((0, 6, E * A / L), (3, 9, G * J / L)):
        K[i, i] += k; K[j, j] += k; K[i, j] -= k; K[j, i] -= k
    for w, r, I, sg in ((1, 5, Iz, 1), (2, 4, Iy, -1)):
        k = E * I / L ** 3
        ix = [w, r, w + 6, r + 6]
        K[np.ix_(ix, ix)] += k * np.array([[12, sg * 6 * L, -12, sg * 6 * L], [sg * 6 * L, 4 * L * L, -sg * 6 * L, 2 * L * L], [-12, -sg * 6 * L, 12, -sg * 6 * L], [sg * 6 * L, 2 * L * L, -sg * 6 * L, 4 * L * L]])
    T = np.zeros((12, 12))
    for k, a in ((0, a0), (6, a1)):
        S = np.array([[0, a[2], -a[1]], [-a[2], 0, a[0]], [a[1], -a[0], 0]])
        T[k:k + 3, k:k + 3], T[k:k + 3, k + 3:k + 6], T[k + 3:k + 6, k + 3:k + 6] = R, R @ S, R
    return K, T, L


class Frame:
    """One layout's candidate ribs. nodes: 3D points; bars: dicts with nodes a, b, end points pa, pb, depth direction up, h, kind, twin."""

    def __init__(self, g, L, mount, H, deep, dz, wall, metal, side_n, z_pinion, torque, webs, peak=PEAK, sag=0.2):
        name, self.E, nu, self.rho, sy, _ = METALS[metal]
        self.G, self.allow, self.wall, self.metal = self.E / 2 / (1 + nu), sy / SAFE / peak, wall, metal
        self.H, self.deep, self.dz, self.g, self.sag, self.reach = H, deep, dz, g, sag, 0.0
        rt, ri, face = g["tube"], g["ri"] - wall / 2, mount["face_mm"]
        top, low = L / 2, g["zb"] - H                                        # the ring runs from the ribs' lower edge to the top of the stack
        self.low, self.ring_h, zr, zl = low, top - low, (top + low) / 2, g["zb"] - H / 2
        N, B = [np.array([0, 0, zr])], []
        up, out = np.array([0, 0, 1.0]), np.array([0, 1.0, 0])
        ang = [2 * math.pi * k / AROUND - math.pi / 2 for k in range(AROUND)]
        for a in ang: N.append(np.array([ri * math.cos(a), ri * math.sin(a), zr]))
        mirror = lambda k: (AROUND - k) % AROUND

        def bar(a, b, pa, pb, h, kind, key, up=up, keep=False, bmax=6.0):
            B.append(dict(a=a, b=b, pa=np.array(pa, float), pb=np.array(pb, float), h=h, kind=kind, key=key, up=up, keep=keep, bmax=bmax))

        for k, a in enumerate(ang):
            j = (k + 1) % AROUND
            bar(1 + k, 1 + j, N[1 + k], N[1 + j], self.ring_h, "ring", "ring", keep=True)
            if (k + AROUND // webs // 2) % (AROUND // webs) == 0:             # evenly round: the ring needs holding on every side
                bar(0, 1 + k, (rt * math.cos(a), rt * math.sin(a), zr), N[1 + k], self.ring_h, "web", "webs", keep=True)
        # the face: a node at every screw column and halfway between, on the ribs' level; posts to the screws
        xs = sorted({x for x, _ in mount["holes_mm"]})
        cols = sorted(set(xs) | {(p + q) / 2 for p, q in zip(xs, xs[1:])} | ({0.0} if len(xs) == 1 else set()))
        yf = -face + deep / 2
        foot = {}
        for x in cols:
            foot[x] = len(N); N.append(np.array([x, yf, zl]))
        for x in cols:
            for k, a in enumerate(ang):
                p = N[1 + k]
                v = np.array([x - p[0], yf - p[1]])
                if p @ np.array([*v, 0]) < -1e-9 * ri or p[1] > 0.2 * ri: continue        # it would cross the ring
                q = np.array([p[0], p[1], zl])
                m = (min(k, mirror(k)), abs(x)) if (k <= AROUND // 2) == (x >= 0) or x == 0 or k == 0 else (max(k, mirror(k)), abs(x))
                bar(1 + k, foot[x], q, N[foot[x]], H, "strut", ("strut", *m))
        for p, q in zip(cols, cols[1:]):
            bar(foot[p], foot[q], N[foot[p]], N[foot[q]], H, "tie", ("tie", round(min(abs(p), abs(q)), 3), round(max(abs(p), abs(q)), 3)))
        self.fixed, self.posts = [], []
        for x, z in mount["holes_mm"]:
            n = len(N); N.append(np.array([x, yf, z - dz])); self.fixed.append(n)
            z = z - dz
            if abs(z - zl) < 0.5: z = zl + 0.5
            bar(foot[x], n, N[foot[x]], (x, yf, z), deep, "post", ("post", round(abs(z - zl), 2)), up=out, keep=True, bmax=9.0)
        self.N, self.B = N, B
        self.keys = sorted({b["key"] for b in B}, key=str)
        self.reach = z_pinion - zr
        # the side load from eight directions, the peak torque's reaction either way, felt by the ring where the stator sits on it
        P = []
        for q in range(8):
            fx, fy = side_n * math.cos(q * math.pi / 4), side_n * math.sin(q * math.pi / 4)
            for s in (1, -1):
                f = np.zeros(6 * len(N))
                f[0:6] = fx, fy, 0, -(z_pinion - zr) * fy, (z_pinion - zr) * fx, 0
                for k, a in enumerate(ang):
                    t = s * torque * 1e3 / AROUND / ri
                    f[6 * (1 + k)] += -t * math.sin(a); f[6 * (1 + k) + 1] += t * math.cos(a)
                P.append(f)
        self.P = np.array(P).T

    def solve(self, b):
        """For thicknesses b {key: mm}: each kind of rib's worst stress at its two ends (MPa), the ring's worst movement against the tube and the
        side load's own (mm), and each kind's strain energy for its weight."""
        n = 6 * len(self.N)
        K, kept = np.zeros((n, n)), []
        for q in self.B:
            t = b.get(q["key"])
            if t is None: continue
            k, T, ln = beam(q["pa"], q["pb"], q["up"], t, q["h"], self.E, self.G, q["pa"] - self.N[q["a"]], q["pb"] - self.N[q["b"]])
            ix = np.r_[6 * q["a"]:6 * q["a"] + 6, 6 * q["b"]:6 * q["b"] + 6]
            kT = k @ T
            K[np.ix_(ix, ix)] += T.T @ kT
            kept.append((q, t, kT, ix, ln, T))
        free = np.ones(n, bool)
        for f in self.fixed: free[6 * f:6 * f + 6] = False
        free &= np.diag(K) > 0
        F = np.where(free)[0]
        try:
            u = np.zeros((n, self.P.shape[1])); u[F] = np.linalg.solve(K[np.ix_(F, F)], self.P[F])
        except np.linalg.LinAlgError:
            return None
        if not np.isfinite(u).all() or np.abs(u).max() > 5: return None
        s, work, bulk = {}, {}, {}
        for q, t, kT, ix, ln, T in kept:
            f = kT @ u[ix]
            work[q["key"]] = work.get(q["key"], 0) + (f * (T @ u[ix])).sum(0) / 2
            bulk[q["key"]] = bulk.get(q["key"], 0) + t * q["h"] * ln
            f = np.abs(f)
            h = q["h"]
            wy, wz, wt = t * h * h / 6, h * t * t / 6, max(t, h) * min(t, h) ** 2 / 3
            v = max((np.hypot(f[e] / t / h + f[e + 4] / wy + f[e + 5] / wz, 1.73 * f[e + 3] / wt)).max() for e in (0, 6))
            crush = 0.4 * self.E * (min(t, h) / max(t, h) * 2) ** 2 / self.allow if q["kind"] != "ring" else 9       # a thin rib's free edge buckles
            s[q["key"]] = max(s.get(q["key"], 0), v / min(1, crush))
        move = 0.0
        for k in range(AROUND):
            r = self.N[1 + k] - self.N[0]
            d = u[6 * (1 + k):6 * (1 + k) + 3] - u[0:3] - np.cross(u[3:6].T, r).T
            move = max(move, np.abs((d[0] * r[0] + d[1] * r[1]) / np.hypot(r[0], r[1])).max())
        pin = np.hypot(u[0] + self.reach * u[4], u[1] - self.reach * u[3]).max()
        return s, move, float(pin), {k: float(w.max() / bulk[k]) for k, w in work.items()}

    def grams(self, b):
        return sum(np.linalg.norm(q["pb"] - q["pa"]) * b[q["key"]] * q["h"] for q in self.B if q["key"] in b) * self.rho * 1e-6

    def size(self, b, turns=8):
        """The thicknesses that work every rib to its limit or stand at the thinnest wall."""
        top, least = {q["key"]: q["bmax"] for q in self.B}, {q["key"]: self.wall * (1 + (q["kind"] == "post")) for q in self.B}
        b = dict(b)
        for _ in range(turns):
            r = self.solve(b)
            if r is None: return None
            # as strong as it has to be, and where it is too soft, thicker where a gram is worked hardest
            soft = r[2] / self.sag
            new = {k: float(np.clip(t * max((r[0][k] / self.allow) ** 0.6, soft * min(3.0, r[3][k] / max(r[3].values()) + 0.1) ** 0.5 if soft > 0.5 else 0), least[k], top[k])) for k, t in b.items()}
            done = max(abs(new[k] / b[k] - 1) for k in b) < 0.02
            b = new
            if done: break
        r = self.solve(b)
        return b if r and max(r[0].values()) < 1.03 * self.allow and r[1] < self.g["close_mm"] and r[2] < 1.02 * self.sag else None

    def grow(self):
        """The lightest layout: start with every rib, then leave out one after another while the rest, resized, comes out lighter."""
        keep = {q["key"] for q in self.B if q["keep"]}
        solved = 0
        b = {k: 1.0 for k in self.keys}
        # most ribs carry nothing: strike those out together first, by the work they do for their weight
        for _ in range(12):
            r = self.solve(b)
            if r is None: return None, 0
            solved += 1
            b = {k: min(6.0, t * max((r[0][k] / self.allow) ** 0.7, min(2.0, r[2] / self.sag) * (r[3][k] / max(r[3].values())) ** 0.5)) for k, t in b.items()}
            b = {k: max(t, self.wall if k in keep else 0.0) for k, t in b.items() if k in keep or t > 0.12}
            if len(b) < len(keep) + 14: break
        b = self.size({k: max(self.wall, t) for k, t in b.items()})
        if b is None: return None, solved
        best = self.grams(b)
        while True:
            tries = []
            for k in [k for k in b if k not in keep]:
                c = self.size({x: t for x, t in b.items() if x != k})
                solved += 5
                if c and (m := self.grams(c)) < best - 1e-3: tries.append((m, str(k), c))
            if not tries: return b, solved
            best, _, b = min(tries, key=lambda t: t[:2])


def arcs(coords, corners=()):
    """A closed ring of points as [x, y] for a line to there and [x, y, mx, my] for an arc there through m: the chords of a rounded corner
    read back as the arc they were, so the part has faces a mesher and a cutter can use."""
    p = [np.array(q[:2]) for q in coords[:-1]]
    kept = []
    for q in p:
        q = next((np.array(c, float) for c in corners if math.dist(c, q) < 0.05), q)            # an outline grown and shrunk again misses its own corners by a hair
        if not kept or np.hypot(*(q - kept[-1])) > 0.03: kept.append(q)
    p = kept[:-1] if np.hypot(*(kept[-1] - kept[0])) <= 0.03 else kept
    n = len(p)
    side = [np.hypot(*(p[(i + 1) % n] - p[i])) for i in range(n)]
    start = (int(np.argmax(side)) + 1) % n                                       # a corner: no arc runs over the longest line's end
    p = p[start:] + p[:start] + [p[start]]

    def fits(i, j):
        a, m, c = p[i], p[(i + j) // 2], p[j]
        A = 2 * np.array([m - a, c - a])
        if abs(np.linalg.det(A)) < 1e-9: return False
        o = np.linalg.solve(A, [m @ m - a @ a, c @ c - a @ a])
        r = np.hypot(*(a - o))
        steps = [np.hypot(*(p[k + 1] - p[k])) for k in range(i, j)]
        return r < 300 and sum(steps) / r < 2.9 and max(steps) < 3 * min(steps) and all(abs(np.hypot(*(p[k] - o)) - r) < 1.5e-3 for k in range(i, j + 1))
    out, i = [], 0
    while i < n:
        j = i + 3
        while j <= n and fits(i, j): j += 1
        j -= 1
        if j >= i + 3:
            out.append([*p[j], *p[(i + j) // 2]]); i = j
        else:
            corner = lambda q: any(math.dist(c, q) < 1e-6 for c in corners)
            if np.hypot(*(p[i + 1] - p[i])) < 0.15 and i + 1 < n and out and not corner(p[i]): out[-1][:2] = p[i + 1]          # a chord left over beside an arc: the arc goes on to its end
            else: out.append([*p[i + 1]])
            i += 1
    return [[round(float(x), 5) for x in q] for q in out]


def rib(p, q, t):
    from shapely.geometry import LineString
    return LineString([p[:2], q[:2]]).buffer(t / 2, cap_style=2)


def spoke(a, c, half, r, into):
    """The outline of a web along +x from a tube of radius a to a ring's inside at c, its four corners filleted at r, run a little into both."""
    xa, xc, y = math.sqrt((a + r) ** 2 - (half + r) ** 2), math.sqrt((c - r) ** 2 - (half + r) ** 2), half + r
    pts = []
    for x, R, k in ((xa, a, a / (a + r)), (xc, c, c / (c - r))):
        q = np.array([x, y]) * k                                          # where the fillet leaves the round wall
        d = q - (x, y); e = np.array([0, -r]); m = d + e
        pts.append((q, np.array([x, half]), np.array([x, y]) + m / np.hypot(*m) * r, q * (R - into if R == a else R + into) / np.hypot(*q)))
    (q0, l0, m0, i0), (q1, l1, m1, i1) = pts
    up = [[*i0], [*q0], [*l0, *m0], [*l1], [*q1, *m1], [*i1]]              # over the top, inside out; then the same below, mirrored
    down = [[i1[0], -i1[1]], [q1[0], -q1[1]], [l1[0], -l1[1], m1[0], -m1[1]], [l0[0], -l0[1]], [q0[0], -q0[1], m0[0], -m0[1]], [i0[0], -i0[1]]]
    return up + down


def rooted(coords, R, into, corners=()):
    """An outline that stands on a round wall of radius R, its foot moved into the wall, as arcs() gives it."""
    p = [np.array(q[:2]) for q in coords[:-1]]
    on = [abs(np.hypot(*q) - R) < 2e-3 for q in p]
    if not any(on): return arcs(coords, corners)
    n = len(p)
    first = next(i for i in range(n) if on[i] and not on[i - 1])
    p, on = p[first:] + p[:first], on[first:] + on[:first]
    last = max(i for i in range(n) if all(on[:i + 1]))
    k = (R - into) / R
    foot = [q * k for q in (p[0], p[last // 2], p[last])]
    line = arcs([*p[last:], p[0], foot[0], foot[2], p[last]], corners)                    # its closing side becomes the foot's arc
    i = min(range(len(line)), key=lambda i: math.dist(line[i][:2], foot[2]))
    line[i] = [round(float(x), 5) for x in (*foot[2], *foot[1])]
    return line


def draw(fr, b, mount, cutter):
    """The frame as upright solids, mm in the motor's frame: round tubes [r out, r in, z0, z1], slabs (z0, z1, polygon), and the volume (mm3)
    and skin (mm2) of them all. Slabs run half a wall into the tubes they stand on, so no two faces nearly meet; inside corners have the
    cutter's radius."""
    from shapely.geometry import Point, Polygon, box
    from shapely.ops import unary_union
    g, r, wall = fr.g, 0.5 * cutter * 1.04, b["ring"]
    disc = lambda q: Point(0, 0).buffer(q, 90)
    fit, tube, face, w = g["ri"] - 0.02, g["tube"], mount["face_mm"], mount["hole_mm"] + 5.0
    soft = lambda q: q.buffer(r, 32).buffer(-r, 32)                              # an end mill's corners
    webs, legs = [], []
    for q in fr.B:
        if q["key"] not in b: continue
        t, u = b[q["key"]], q["pb"][:2] - q["pa"][:2]
        u = u / (np.linalg.norm(u) or 1)
        if q["kind"] == "web": webs.append(math.atan2(u[1], u[0]))
        elif q["kind"] == "strut":
            x = q["pb"][0]
            on = any(abs(x - k) < 1e-6 for k, _ in mount["holes_mm"])          # on to the pad's wall, not out through its far cheek; or just into the tie
            legs.append(rib(q["pa"], q["pb"][:2] + u * (fr.deep / 2 if on else 0.3 * t), t).intersection(box(-1e3 if u[0] > 0 else x - w / 2, -face, x + w / 2 if u[0] > 0 else 1e3, 1e3)))
        elif q["kind"] == "tie": legs.append(rib(q["pa"], q["pb"], t))
    level = {}
    for x, z in mount["holes_mm"]: level.setdefault(x, []).append(z - fr.dz)
    pad = lambda x: box(x - w / 2, -face, x + w / 2, -face + PAD)
    # a post is two cheeks, one each side of the screw's head, on a strip as thick as the pad
    thick = {k: max(b[q["key"]] for q in fr.B if q["kind"] == "post" and abs(q["pa"][0] - k) < 1e-6) / 2 for k in level}
    post = {k: unary_union([pad(k), box(k - w / 2, -face, k - w / 2 + t, -face + fr.deep), box(k + w / 2 - t, -face, k + w / 2, -face + fr.deep)]) for k, t in thick.items()}
    low, top, z1 = fr.low, fr.low + fr.ring_h, g["zb"]
    geoms = lambda q: [p for p in (q.geoms if hasattr(q, "geoms") else [q]) if p.area > 0.2]
    half = b["webs"] / 2 if "webs" in b else 0
    web1 = spoke(tube - BITE, fit - wall + BITE, half, r, 0.3 * min(wall, tube - g["bear_od"] / 2))
    leg = soft(unary_union([disc(fit - BITE), *legs, *post.values()]).intersection(box(-1e3, -face, 1e3, 1e3))).difference(disc(fit - BITE))
    square = [c[:2] for q in post.values() for c in q.exterior.coords]
    turn = lambda q, a: [round(v, 5) for k in range(0, len(q), 2) for v in (q[k] * math.cos(a) - q[k + 1] * math.sin(a), q[k] * math.sin(a) + q[k + 1] * math.cos(a))]
    slabs = [(low, top, [turn(q, a) for q in web1], []) for a in webs] + [(low, z1, rooted(p.exterior.coords, fit - BITE, 0.3 * wall, square), [arcs(h.coords) for h in p.interiors if Polygon(h).area > 0.5]) for p in geoms(leg)]
    high = {x: (min(zs) - w / 2, max(zs) + w / 2) for x, zs in level.items()}
    for x, (lo, hi) in high.items():
        if hi > z1: slabs.append((z1, hi, arcs(post[x].exterior.coords), []))
        if lo < low: slabs.append((lo, low, arcs(post[x].exterior.coords), []))
    tubes = [(fit, fit - wall, low, top), (tube, g["bear_od"] / 2, low, g["zc"] - 1.0)]
    beyond = sum(max(0, hi - z1) + max(0, low - lo) for lo, hi in high.values())
    area = lambda q: (sum(p.area for p in geoms(q)), sum(p.length for p in geoms(q)))
    (al, ll), (ap, lp) = area(leg), area(post[next(iter(post))])
    aw, lw = len(webs) * (2 * half * (fit - wall - tube) + 0.9 * r * r), len(webs) * 2 * (fit - wall - tube)
    round_ = [(math.pi * (a * a - c * c) * (e - z), 2 * math.pi * c * (e - z)) for a, c, z, e in tubes]
    volume = sum(v for v, _ in round_) + aw * (top - low) + al * (z1 - low) + ap * beyond - sum(math.pi / 4 * mount["hole_mm"] ** 2 * PAD for _ in mount["holes_mm"])
    skin = round_[0][1] + lw * (top - low) + ll * (z1 - low) + lp * beyond + 2 * (aw + al)
    return tubes, slabs, volume, skin


BITE = 0.12                                 # mm a corner's arc runs into the round wall it meets: a true tangent leaves the CAD kernel a sliver
PAD = 3.0                                   # mm a screw clamps


def attempt(a):
    """One depth, metal, stand and number of webs: its grams, frame, thicknesses and slabs (None: it does not hold), and the frames solved."""
    spec, g, d, L, torque, metal, H, deep, at, webs = a
    m = spec["mount"]
    fr = Frame(g, L, m, H, deep, at - (g["zb"] - H / 2), spec["wall_min_mm"], metal, spec["side_load_n"],
               g["zc"] + g["hub_h"] + spec["side_load_mm"], torque, webs, spec.get("root", PEAK), 0.8 * spec["moves_max_mm"] / spec.get("give", 1.0))
    b, n = fr.grow()
    if b is None: return None, n
    tubes, slabs, volume, skin = draw(fr, b, m, spec["cutter_mm"])
    s, move, pin, _ = fr.solve(b)
    parts = [(round(z0, 4), round(z1, 4), p, holes) for z0, z1, p, holes in slabs]
    return dict(tubes=[[round(x, 4) for x in t] for t in tubes], slabs=parts, metal=metal, material=METALS[metal][0], density=fr.rho, dz=fr.dz, grams=volume * fr.rho * 1e-6, stress=float(max(s.values()) * spec.get("root", PEAK)),
                allowed=METALS[metal][4] / SAFE, moves=float(move), pinion=pin, H=H, deep=deep, webs=webs, skin=skin, wall=b["ring"],
                ribs={k if isinstance(k, str) else " ".join(map(str, k)): round(t, 2) for k, t in b.items()}), n


def levels(m, H):
    """Heights the struts may stand at, clear of the screws' heads: under the lowest row, just over it, and midway to the next."""
    zs, c = sorted({z for _, z in m["holes_mm"]}), H / 2 + m["hole_mm"] / 2 + 2.2
    out = [zs[0] - c, zs[0] + c]
    if len(zs) > 1 and zs[1] - zs[0] > 2 * c: out.append((zs[0] + zs[1]) / 2)
    return [z for z in out if all(abs(z - q) >= c - 1e-6 for q in zs)]


def shape(spec, g, d, L, torque, pool=map):
    """The lightest bracket over depths, metals and where the motor stands along its axis: what build.py draws, and its numbers."""
    g = dict(g, bear_od=d["bear_od"], close_mm=0.12 * d["gap"])
    room = spec["mount"]["face_mm"] - g["D"] / 2 - 1.0
    metals = METALS if spec["structure"] == "auto" else [spec["structure"]]
    jobs = [(spec, g, d, L, torque, metal, H, deep, at, webs) for metal in metals for H in (6.0, 10.0, 15.0, 20.0) for deep in sorted({min(room, x) for x in (4.0, 9.0)}) if deep >= PAD
            for at in levels(spec["mount"], H) for webs in (4, 6)]
    if near := spec.get("near"):                                                # grown before: the same metal, at that depth and the next ones
        jobs = [j for j in jobs if j[5] == near[0] and 0.6 < j[6] / near[1] < 1.7]
    done = list(pool(attempt, jobs))
    solved = sum(n for _, n in done)
    good = [r for r, _ in done if r]
    if not good:
        return dict(error="no bracket holds this side load in the room beside the motor: move the face away (face_mm), or ask less side_load_n or a larger motor", solved=solved)
    return dict(min(good, key=lambda r: r["grams"]), solved=solved)
