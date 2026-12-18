"""Is this design clean? One look at every part against every other, from the shapes alone: no Blender.

1. Clash: no part runs into another. How deep is measured from points on each surface that lie inside the other.
2. Gap: parts that are not joined keep the design's own gap. "clean": {"gap_mm": 0.5, "gaps": [{"parts": [a, b], "mm": 2,
   "why": ...}]} in the design; with no rule written there only parts that touch unsaid are named.
3. Joint: each held_by pair really touches, and over how much: a joint that claims "area_mm2" and has less is short.
4. Way out: the design is taken apart along straight lines, parts and groups of parts. What never comes apart is locked:
   it can't be put together that way either. No build order is needed. A part's own "approach" (the way it comes from) is
   tried too. "flexible": true (a hose, a lead) or a rubbery material leaves a part out of this one; clips and straps give.
   A part that goes in by a turn or a dogleg gives its "path": its legs from home outwards, each {"move": [x, y, z]} or
   {"turn": degrees, "axis": [x, y, z], "about": [x, y, z]} (about: a point on the part, where it is at home; the right-hand
   rule). Where the straight lines leave it locked in with others, it is moved along that path pose by pose (0.25 mm, 1
   degree) and then on along its last move till clear of them all; if nothing is met it is out, and the rest is tried again.
   "path_with": [ids] go along with it as one (a camera and the plate screwed to it).

What can't be known (no shape, a mesh with holes in it, a joint that doesn't say how) is listed as unknown, not passed.

Way out is worked out from height maps: seen along a line, a part leaves towards the eye unless another stands in front of
it in some column. Where that is only at an edge, as a tab in its slot, rays settle it, the part drawn in by 0.2 mm first. A
turn or a bend on the way is tried only where the design gives the path, and a catch under 0.2 mm is not seen.

run() starts this file under uv; JSON in on stdin, JSON out on the last line of stdout.
"""
from __future__ import annotations

import itertools
import json
import math
import shutil
import sys
import time
from pathlib import Path

PKGS = ["numpy==2.5.5", "scipy==1.18.1"]
TOUCH = 0.15            # mm: closer than this is touching (blender_assemble.py's TOL)
DEEP = 0.3              # mm: a surface this far inside another part is a clash, not two meshes' chords (its CLASH_MM)
PASTE = 0.5             # mm: what a gap-filling paste bridges (its BOND_GAP)
THREAD = 0.4            # mm: a screw drawn without its thread stands this far off its tapped hole (its THREAD_MM)
BONDS = ("bond", "glue", "epoxy")
GIVES = ("clip", "strap", "tape", "tie")   # joints that flex or wrap to go on: neither part blocks the other
SOFT = ("tpu", "silicone", "rubber", "foam", "nbr", "fkm", "viton", "epdm")        # materials that stretch over what they go on
PIECE = 0.8             # mm: the size each surface is cut to for measuring
SIZES = (12.0, 3.0, PIECE)              # first this coarse, then finer where two parts come near
ASKED = 20_000          # points a part, at most, asked whether they are in the other, all over
SNUG = 0.2              # mm: a part is drawn in by this before it is slid out, so a snug fit is no catch
GRAZE = 0.5             # mm: what stands less than this in front of a point only grazes it (blender_assemble.py's GRAZE_MM)
CELLS = 1_000_000       # about how many cells of surface the way out looks at, all parts together
RAYS = 4000             # at most, a part a pair a way
POINT_MM2 = 1.0         # a joint over less than this is a point or a line, not a face
SHOWN = 40              # findings of one kind written out; the rest are counted


def run(spec: dict) -> dict:
    f = Path(spec["design"])
    if not f.is_file():
        return {"error": f"no design at {f}"}
    uv = shutil.which("uv")
    if not uv:
        return {"error": "uv is not installed: see https://docs.astral.sh/uv/ (it fetches scipy)"}
    from .cfd import uv_python
    return uv_python(uv, __file__, PKGS, dict(spec, design=str(f.resolve())), 1800, python="3.12")


def gives(p):
    return any(w in f"{p.get('material', '')}".lower() for w in SOFT)


def finding(code, level, where, msg):
    return dict(code=code, level=level, where=where, msg=msg)


def stops(f):
    """What a clean design may not have. A touch nobody speaks for is one: else the cure for a small gap is to close it."""
    return f["level"] != "improve" or f["code"] == "touch_unsaid"


def joined(parts):
    """Who says it is joined to whom: {(a, b) sorted: the held_by entry or None}, and who may overlap whom."""
    tie, ok = {}, set()
    for p in parts:
        for h in p.get("held_by", []):
            tie.setdefault(tuple(sorted((p["id"], h["to"]))), h)
        for k in ("into", "overlap_ok"):
            ok |= {tuple(sorted((p["id"], q))) for q in p.get(k, [])}
    return tie, ok


def cut(t, of, size, lo, hi):
    """Triangles t (of: whose each is) halved until none is longer than size, those in the box kept."""
    import numpy as np
    out, ofs = [np.zeros((0, 3, 3))], [of[:0]]
    while len(t):
        on = ((t.max(1) >= lo) & (t.min(1) <= hi)).all(1)
        t, of = t[on], of[on]
        e = np.stack([np.linalg.norm(t[:, (i + 1) % 3] - t[:, i], axis=1) for i in range(3)], 1)
        big = e.max(1) > size
        out.append(t[~big])
        ofs.append(of[~big])
        t, of, k = t[big], of[big], e[big].argmax(1)
        i = np.arange(len(t))
        a, b, c = t[i, k], t[i, (k + 1) % 3], t[i, (k + 2) % 3]
        m = (a + b) / 2
        t, of = np.concatenate([np.stack([a, m, c], 1), np.stack([m, b, c], 1)]), np.r_[of, of]
    return np.concatenate(out), np.concatenate(ofs)


def spread(t, of, each):
    """Points over triangles t, one to every `each` mm2 however the surface is meshed (a lofted skin is all needles):
    (points, whose triangle, mm2 each)."""
    import numpy as np
    total = np.cumsum(np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1) / 2)
    if not len(t) or total[-1] <= 0:
        return np.zeros((0, 3)), of[:0], np.zeros(0)
    n = int(np.ceil(total[-1] / each))
    k = np.minimum(np.searchsorted(total, (np.arange(n) + 0.5) * total[-1] / n), len(t) - 1)
    u, v = (np.arange(1, n + 1) * 0.7548776662) % 1, (np.arange(1, n + 1) * 0.5698402910) % 1       # (evenly spread, no chance in it)
    over = u + v > 1
    u, v = np.where(over, 1 - u, u)[:, None], np.where(over, 1 - v, v)[:, None]
    return t[k, 0] + u * (t[k, 1] - t[k, 0]) + v * (t[k, 2] - t[k, 0]), of[k], np.full(n, total[-1] / n)


class Skin:
    """Some of a part's surface as points: their areas, whose triangle each is, and a tree of them. ask: its corners and one
    point a cell, to ask about."""

    def __init__(self, part, t, of, size, last=False):
        import numpy as np
        from scipy.spatial import cKDTree
        self.part, self.t, self.of, self.size = part, t, of, size
        if last:
            self.pts, self.of, self.area = spread(t, of, size * size / 4)
        else:
            self.pts = t.mean(1)
        self.tree = cKDTree(self.pts) if len(self.pts) else None
        ask, own = np.concatenate([t.reshape(-1, 3), self.pts]), np.r_[np.repeat(of, 3), self.of]
        c = np.floor((ask - part.lo + size) / (size / 2)).astype(np.int64)
        first = np.unique(c[:, 0] << 42 | c[:, 1] << 21 | c[:, 2], return_index=True)[1]
        self.ask, self.ask_of = ask[first], own[first]

    def off(self, pts, reach):
        """Each point's distance to this surface, exact to its triangles (inf past reach), and the triangle."""
        import numpy as np
        from heat_pipe import point_triangle
        out, tri = np.full(len(pts), np.inf), np.zeros(len(pts), np.int64)
        if self.tree is None or not len(pts):
            return out, tri
        d, ix = self.tree.query(pts, k=min(6, len(self.pts)), distance_upper_bound=reach + self.size)
        d, ix = d.reshape(len(pts), -1), ix.reshape(len(pts), -1)
        i, j = np.nonzero(np.isfinite(d))
        if len(i):
            t = self.of[ix[i, j]]
            m = point_triangle(pts[i], self.part.tris[t])
            k = np.lexsort((m, i))
            i, first = np.unique(i[k], return_index=True)
            out[i], tri[i] = m[k][first], t[k][first]
        return np.where(out <= reach, out, np.inf), tri


class Part:
    """A part's triangles, and which way is out of its material at each."""

    def __init__(self, p, base):
        import numpy as np
        from drop_sim import box_tris, read_stl
        at = np.array(p.get("pos", (0, 0, 0)), float)
        if p.get("mesh"):
            files = [p["mesh"]] if isinstance(p["mesh"], str) else p["mesh"]
            self.shells = [read_stl(base / f) + at for f in files]      # each file is a closed body of its own
        else:
            half = np.array(p["box"], float) / 2
            self.shells = [np.asarray(box_tris(at - half, at + half), float)]
        self.tris = np.concatenate(self.shells)
        self.tmin, self.tmax = self.tris.min(1), self.tris.max(1)
        self.lo, self.hi = self.tmin.min(0), self.tmax.max(0)
        n = np.cross(self.tris[:, 1] - self.tris[:, 0], self.tris[:, 2] - self.tris[:, 0])
        long = np.linalg.norm(n, axis=1)
        way = np.concatenate([np.full(len(t), np.sign(np.einsum("ij,ij->", t[:, 0], np.cross(t[:, 1], t[:, 2]))) or 1.0) for t in self.shells])
        self.out = n * (way / np.maximum(long, 1e-12))[:, None]
        self.area = float(long.sum() / 2)
        self.open = sum(holes(t) for t in self.shells)

    def look(self, cell):
        """Its points for the way out: about four a cell, each drawn in by SNUG (what a snug fit can't catch)."""
        import numpy as np
        s = Skin(self, self.tris, np.arange(len(self.tris)), cell, last=True)
        self.ask, self.core = s.pts, s.pts - SNUG * self.out[s.of]
        self.deep = s.off(self.core, SNUG)[0] > 0.9 * SNUG              # (not by an edge, whose other face is nearer)

    def within(self, pts):
        """Which points are in its material."""
        import numpy as np
        from harness import inside
        out = np.zeros(len(pts), bool)
        for t in self.shells:
            out |= inside(t, pts)
        return out


def holes(tris):
    """How many edges of a mesh are not shared evenly: 0 is a closed body."""
    import numpy as np
    v = np.round(tris.reshape(-1, 3) * 1e3).astype(np.int64)
    _, ix = np.unique(v, axis=0, return_inverse=True)
    t = ix.reshape(-1, 3)
    t = t[(t[:, 0] != t[:, 1]) & (t[:, 1] != t[:, 2]) & (t[:, 2] != t[:, 0])]
    e = np.sort(np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]]), axis=1)
    return int((np.unique(e, axis=0, return_counts=True)[1] % 2).sum())


def meet(a, b, reach, touch):
    """(least gap, area touching: the lesser of the two sides', deepest one is in the other): inf over reach apart.
    Measured coarsely, then finely only where the two come near: two halves of a skin would be millions of pieces."""
    import numpy as np
    from scipy.spatial import cKDTree
    gap, area, m = np.inf, [0.0, 0.0], max(reach, touch)
    lo, hi = np.maximum(a.lo, b.lo) - m, np.minimum(a.hi, b.hi) + m
    cuts = [(x.tris, np.arange(len(x.tris))) for x in (a, b)]
    for size in SIZES:
        last = size == SIZES[-1]
        s = [Skin(x, *(c if last else cut(*c, size, lo, hi)), size, last) for x, c in zip((a, b), cuts)]
        if size == SIZES[0]:                                            # each one's points in the other: asked all over, coarsely
            sunk = [within(p.ask[::max(1, len(p.ask) // ASKED)], q) for p, q in zip(s, s[::-1])]
            rough = [q.off(x, 3 * size)[0] if len(x) else x[:, 0] for x, q in zip(sunk, s[::-1])]
            least = min((x.hi - x.lo).min() for x in (a, b))
        if not (len(s[0].pts) and len(s[1].pts)):                       # nowhere near: apart, or one whole inside the other
            break
        if last:
            break
        box = [np.unique(np.floor(x.pts / size).astype(np.int64), axis=0, return_inverse=True) for x in s]    # cell by cell: a lofted
        mid = [cKDTree((c + 0.5) * size) for c, _ in box]                                                    # skin's needles are many
        keep = [(mid[1 - n].query(mid[n].data, distance_upper_bound=m + 3 * size)[0] < np.inf)[box[n][1].ravel()] for n in (0, 1)]
        cuts = [(q.t[k], q.of[k]) for q, k in zip(s, keep)]
    deep = 0.0
    for n, (p, q) in enumerate((s, s[::-1])):
        d = q.off(p.ask, m)[0]
        gap = min(gap, float(d.min(initial=np.inf)))
        if gap <= touch:
            far, t = q.off(p.pts, touch)
            facing = np.einsum("ij,ij->i", p.part.out[p.of], q.part.out[t]) < -0.5      # face to face, not a side wall beside it
            area[n] = float(p.area[(far <= touch) & facing].sum())
        x = within(p.ask[d > DEEP / 2], q)
        for x, rest in ((x, np.full(len(x), 3 * PIECE)), (sunk[n], np.where(np.isfinite(rough[n]), rough[n], least))):
            d = q.off(x, 3 * PIECE)[0]                                  # to its near surface; none near: the rough figure
            deep = max(deep, deepest(x, np.where(np.isfinite(d), d, rest), q.part))
    return (0.0 if deep > DEEP else gap), min(area), deep


def deepest(x, guess, part, tries=4000):
    """How far in the deepest of these points really is: the guess is to the triangles its nearest samples lie on, and a long
    thin triangle beside the point may have no sample near it, so the guess is never too small but often too big."""
    import numpy as np
    from heat_pipe import point_triangle
    best = 0.0
    for n, k in enumerate(np.argsort(-guess)):
        if guess[k] <= max(best, DEEP):
            break
        if n == tries:                                                  # shortcut: past this many the guess stands, so it errs to a clash
            return float(guess[k])
        on = ((part.tmin <= x[k] + guess[k]) & (part.tmax >= x[k] - guess[k])).all(1)
        best = max(best, float(min(guess[k], point_triangle(np.broadcast_to(x[k], (on.sum(), 3)), part.tris[on]).min(initial=np.inf))))
    return best


def within(x, q):
    """The points in that part's material (a mesh with holes has no inside)."""
    x = x[((x > q.part.lo) & (x < q.part.hi)).all(1)]
    return x[q.part.within(x)] if len(x) and not q.part.open else x[:0]


def ways(parts):
    """The lines to try: along, across and between the axes, and each way the design gives a part."""
    import numpy as np
    out = []
    for v in [v for v in itertools.product((-1, 0, 1), repeat=3) if any(v)] + [p["approach"] for p in parts if any(p.get("approach") or ())]:
        v = np.asarray(v, float) / np.linalg.norm(v)
        v = v if tuple(v) > (0, 0, 0) else -v
        if not any(abs(v @ w) > 0.9995 for w in out):
            out.append(v)
    return out


class Seen:
    """A part seen along a line (turn: right, up, towards the eye): its cells, with the nearest and farthest of it in each."""

    def __init__(self, p, turn, cell):
        import numpy as np
        self.p, self.turn = p, turn
        x = p.ask @ turn.T
        c = np.floor(x[:, :2] / cell).astype(np.int64)
        self.at = c.min(0)
        n = c.max(0) - self.at + 1
        self.cell = c
        top, low = np.full(n.prod(), -np.inf), np.full(n.prod(), np.inf)
        k = (c - self.at) @ [n[1], 1]
        np.maximum.at(top, k, x[:, 2])
        np.minimum.at(low, k, x[:, 2])
        self.top, self.low = top.reshape(n), low.reshape(n)
        self.end = self.at + n

    def cut(self, m, a, b):
        return m[a[0] - self.at[0]:b[0] - self.at[0], a[1] - self.at[1]:b[1] - self.at[1]]

    def points(self, a, hit):
        """Its drawn-in surface in the cells marked (a: the marks' first cell)."""
        import numpy as np
        k = self.cell - a
        on = ((k >= 0) & (k < hit.shape)).all(1)
        on[on] = hit[tuple(k[on].T)]
        on &= self.p.deep
        i = np.flatnonzero(on)
        i = i[::max(1, len(i) // RAYS)]
        return self.p.core[i] @ self.turn.T

    def tris(self, pts):
        """Its triangles over or under those points, turned."""
        t = self.p.tris @ self.turn.T
        return t[((t.max(1)[:, :2] >= pts[:, :2].min(0)) & (t.min(1)[:, :2] <= pts[:, :2].max(0))).all(1)]


def meets(i, j, a, b, both):
    """Does i, going towards the eye, run into j? Sure where the cells say so well inside both; else by rays, i's points
    towards the eye and j's away from it."""
    from scipy.ndimage import minimum_filter
    from harness import above
    hit = both & (j.cut(j.top, a, b) > i.cut(i.low, a, b) + GRAZE)
    if not hit.any():
        return False
    if minimum_filter(hit, 5, mode="constant").any():
        return True
    x, y, flip = i.points(a, hit), j.points(a, hit), [1, 1, -1]
    if len(x) and (above(j.tris(x), x, clear=GRAZE) > 0).sum() > 3:
        return True
    return bool(len(y)) and (above(i.tris(y) * flip, y * flip, clear=GRAZE) > 0).sum() > 3


def blockers(P, tied, lines, cell=PIECE):
    """For each part and line, both ways: the parts it runs into. {(id, line, +1 or -1): set}"""
    import numpy as np
    out = {}
    for n, eye in enumerate(lines):
        right = np.cross(eye, [0, 0, 1] if abs(eye[2]) < 0.9 else [1, 0, 0])
        right /= np.linalg.norm(right)
        turn = np.stack([right, np.cross(eye, right), eye])
        H = {i: Seen(p, turn, cell) for i, p in P.items()}
        ids = list(H)
        lo, hi = np.array([H[i].at for i in ids]), np.array([H[i].end for i in ids])
        for x, i in enumerate(ids):
            for y in np.flatnonzero(((lo[x] < hi) & (lo < hi[x])).all(1)):
                if y <= x or tuple(sorted((i, ids[y]))) in tied:
                    continue
                a, b = np.maximum(lo[x], lo[y]), np.minimum(hi[x], hi[y])
                u, v = H[i], H[ids[y]]
                both = np.isfinite(u.cut(u.top, a, b)) & np.isfinite(v.cut(v.top, a, b))
                if meets(u, v, a, b, both):                             # towards the eye i meets j, and away j meets i
                    out.setdefault((i, n, 1), set()).add(ids[y])
                    out.setdefault((ids[y], n, -1), set()).add(i)
                if meets(v, u, a, b, both):
                    out.setdefault((ids[y], n, 1), set()).add(i)
                    out.setdefault((i, n, -1), set()).add(ids[y])
    return out


def apart(ids, block, lines):
    """Take it apart, groups and all (Wilson and Latombe's blocking graphs): along one line, parts that hold each other in a
    ring move together and the rings slide off one another, so each ring is taken on by itself. What is one ring along
    every line is locked. Returns those sets."""
    import numpy as np
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    todo, locked = [list(ids)], []
    while todo:
        g = todo.pop()
        at = {i: k for k, i in enumerate(g)}
        best = None
        for n in range(len(lines)) if len(g) > 1 else ():               # (one way along a line is the other's reverse)
            e = [(at[i], at[j]) for i in g for j in block.get((i, n, 1), ()) if j in at]
            r, c = np.array(e, int).reshape(-1, 2).T
            k, of = connected_components(coo_matrix((np.ones(len(r)), (r, c)), (len(g), len(g))), directed=True, connection="strong")
            most = np.bincount(of).max()
            if k > 1 and (best is None or most < best[0]):
                best = most, k, of
        if best:
            todo += [[i for i, o in zip(g, best[2]) if o == q] for q in range(best[1])]
        elif len(g) > 1:
            locked.append(sorted(g, key=ids.index))
    return locked


def poses(p, path, step=0.25, deg=1.0):
    """The part's poses along its path, home first: (turn, shift), a point x going to turn @ x + shift. Its last move is
    carried on as far again as the part is big, so it is seen to get clear."""
    import numpy as np
    R, s, out = np.eye(3), np.zeros(3), []
    size = float(np.linalg.norm(p.hi - p.lo))
    for n, leg in enumerate(path):
        if "move" in leg:
            m = np.asarray(leg["move"], float)
            m = m * (1 + size / max(np.linalg.norm(m), 1e-9)) if n == len(path) - 1 else m
            k = max(1, math.ceil(np.linalg.norm(m) / step))
            out += [(R, s + m * i / k) for i in range(k + 1)]
            s = s + m
        else:
            a = np.asarray(leg["axis"], float) / np.linalg.norm(leg["axis"])
            c = R @ np.asarray(leg["about"], float) + s                  # the pivot, where the part has got to
            t = math.radians(leg["turn"])
            far = float(np.abs(p.tris.reshape(-1, 3) - np.asarray(leg["about"], float)).max()) * math.sqrt(3)
            k = max(1, math.ceil(abs(math.degrees(t)) / deg), math.ceil(abs(t) * far / step))
            for i in range(k + 1):
                q = t * i / k
                K = np.array([[0, -a[2], a[1]], [a[2], 0, -a[0]], [-a[1], a[0], 0]])
                Q = np.eye(3) + math.sin(q) * K + (1 - math.cos(q)) * K @ K
                out.append((Q @ R, Q @ s - Q @ c + c))
            R, s = out[-1]
    return out


def along(movers, path, others):
    """Moved along its path (with what goes with it), what does the part run into first? (the other, which pose of how
    many) or None."""
    import numpy as np
    P_ = poses(movers[0], path)
    for n, (R, s) in enumerate(P_):
        for p in movers:
            c = np.array([[x, y, z] for x in (p.lo[0], p.hi[0]) for y in (p.lo[1], p.hi[1]) for z in (p.lo[2], p.hi[2])]) @ R.T + s
            lo, hi = c.min(0), c.max(0)
            for q in others:
                if not ((lo <= q.hi) & (q.lo <= hi)).all():
                    continue
                mine = (p.core[p.deep] @ R.T + s)
                if q.within(mine[((mine > q.lo) & (mine < q.hi)).all(1)]).sum() > 3:
                    return q, n, len(P_)
                theirs = (q.core[q.deep] - s) @ R                          # (R is a turn: its inverse is its transpose)
                if p.within(theirs[((theirs > p.lo) & (theirs < p.hi)).all(1)]).sum() > 3:
                    return q, n, len(P_)
    return None


def check(d, base, gap_mm=None, way_out=True):
    import numpy as np
    t0, parts = time.time(), d.get("parts", [])
    rule = d.get("clean", {})
    gap_mm = gap_mm if gap_mm is not None else rule.get("gap_mm")
    own = {tuple(sorted(g["parts"])): g for g in rule.get("gaps", [])}
    tie, ok = joined(parts)
    found, unknown, P = [], [], {}
    spec = {p["id"]: p for p in parts}
    for p in parts:
        if not (p.get("mesh") or p.get("box")):
            if not p.get("fastener"):
                unknown.append(dict(where=p["id"], what="no shape: not checked against anything"))
            continue
        P[p["id"]] = Part(p, base)
        if P[p["id"]].open:
            unknown.append(dict(where=p["id"], what=f"its mesh has {P[p['id']].open} open edges: parts inside it can't be told"))
    for g in own:
        unknown += [dict(where="+".join(g), what="a gap rule names a part that isn't there") for _ in [0] if not all(i in P for i in g)]
    print(f"read {len(P)} parts, {time.time() - t0:.0f} s", file=sys.stderr, flush=True)
    joints, clashed, reach0 = [], set(), max(gap_mm or 0, TOUCH)
    for i, j in itertools.combinations(P, 2):
        a, b, k = P[i], P[j], tuple(sorted((i, j)))
        h, g = tie.get(k), own.get(k)
        want = g["mm"] if g else gap_mm
        touch = TOUCH + (max(h.get("clearance_mm", 0.0), PASTE if h.get("how") in BONDS else 0.0, THREAD if k in ok else 0.0) if h else 0.0)
        reach = max(want or 0, reach0, touch)
        if not ((a.lo - reach <= b.hi) & (b.lo - reach <= a.hi)).all():
            if h:
                found.append(finding("joint_open", "function", f"{i}+{j}", f"joined by {h.get('how', 'something unsaid')} but they are over {touch:g} mm apart")
                             | dict(size=float(np.linalg.norm(np.maximum(0, np.maximum(a.lo - b.hi, b.lo - a.hi))))))
            continue
        gap, area, deep = meet(a, b, reach, touch)
        if deep > DEEP and k not in ok and (a.open or b.open):
            unknown.append(dict(where=f"{i}+{j}", what=f"may run {deep:.1f} mm into each other: a broken mesh can't say, export it again"))
            continue
        if deep > DEEP and k not in ok:
            clashed.add(k)
            found.append(finding("clash", "function", f"{i}+{j}", f"one runs {deep:.1f} mm into the other") | dict(size=deep))
        elif h is None and k not in ok and want and gap < want and not (gap <= TOUCH and not g):
            found.append(finding("gap_small", "function", f"{i}+{j}", f"{gap:.2f} mm apart; the rule is {want:g}" + (f" ({g['why']})" if g and g.get("why") else "")) | dict(size=want - gap))
        elif h is None and k not in ok and gap <= TOUCH:
            found.append(finding("touch_unsaid", "improve", f"{i}+{j}", f"they touch (over {area:.1f} mm2) but nothing says they are joined or may rub") | dict(size=want or 0.0))
        if h:
            if area == 0 and deep <= DEEP and gap > touch:
                found.append(finding("joint_open", "function", f"{i}+{j}", f"joined by {h.get('how', 'something unsaid')} but " + (
                    f"they are {gap:.2f} mm apart" if math.isfinite(gap) else f"they are over {reach:g} mm apart")) | dict(size=gap if math.isfinite(gap) else reach))
            else:
                joints.append(dict(parts=[i, j], how=h.get("how"), touches_mm2=round(area, 1)))
                if h.get("area_mm2") and area < 0.9 * h["area_mm2"]:
                    found.append(finding("joint_short", "function", f"{i}+{j}", f"said to meet over {h['area_mm2']:g} mm2; they meet over {area:.0f}"))
                elif area < POINT_MM2 and deep <= DEEP and not (spec[i].get("fastener") or spec[j].get("fastener")):
                    found.append(finding("joint_point", "improve", f"{i}+{j}", f"joined by {h.get('how')} at a point or an edge only ({area:.2f} mm2 face to face)"))
            if not h.get("how"):
                unknown.append(dict(where=f"{i}+{j}", what="joined, but not how"))
    print(f"pairs, {time.time() - t0:.0f} s", file=sys.stderr, flush=True)
    roots = {p["id"] for p in parts if p.get("root")} or ({parts[0]["id"]} if parts else set())
    held, todo = set(roots), list(roots)                                # joined, part by part, back to the root
    while todo:
        x = todo.pop()
        new = {a if b == x else b for a, b in itertools.chain(tie, ok) if x in (a, b)} - held
        held |= new
        todo += new
    for p in parts:
        if p["id"] not in held and not p.get("fastener"):
            found.append(finding("held_by_nothing", "function", p["id"], "no chain of joints leads from it back to " + ", ".join(sorted(roots))))
    out = dict(parts=len(parts), joints=len(joints), least_joints=sorted(joints, key=lambda q: q["touches_mm2"])[:15])
    if way_out:
        lines = ways(parts)
        stiff = {i: p for i, p in P.items() if not (spec[i].get("flexible") or gives(spec[i]))}
        bends = {k for k, h in tie.items() if h.get("how") in GIVES}
        cell = max(PIECE, math.sqrt(sum(p.area for p in stiff.values()) / CELLS))       # a big design is looked at more coarsely: memory
        for p in stiff.values():
            p.look(cell)
        block = blockers(stiff, ok | bends | clashed, lines, cell)            # (a clash is named already)
        locked = apart(list(stiff), block, lines)
        paths, met, by_path = {i: spec[i]["path"] for i in stiff if spec[i].get("path")}, {}, []
        skip, more = ok | bends | clashed, True
        while more:                                                     # a part with its own path, locked in: is that path clear?
            more = False
            for g, i in [(g, i) for g in locked for i in g if i in paths]:
                go = [i] + [j for j in spec[i].get("path_with", []) if j in g]
                met[i] = along([stiff[j] for j in go], paths[i], [stiff[j] for j in g if j not in go and not any(tuple(sorted((k, j))) in skip for k in go)])
                if met[i] is None:                                      # out: the rest of its group tried again without it
                    by_path += go
                    del paths[i]
                    locked.remove(g)
                    locked += apart([j for j in g if j not in go], block, lines)
                    more = True
                    break
        for i in paths:
            if met.get(i):
                q, n, of = met[i]
                who = next(j for j in stiff if stiff[j] is q)
                found.append(finding("path_blocked", "function", f"{i}+{who}", f"its own path meets {who} at pose {n} of {of}"))
        for g in locked:
            pair = [(i, j) for i, j in itertools.combinations(g, 2) if all(j in block.get((i, n, w), ()) for n in range(len(lines)) for w in (1, -1))]
            msg = f"can't be put together or taken apart in straight lines ({2 * len(lines)} ways tried, in groups too)"
            msg += "; each holds the other every way: " + ", ".join("+".join(q) for q in pair[:6]) if pair else ""
            found.append(finding("locked_in", "function", "+".join(g[:8]) + (f" and {len(g) - 8} more" if len(g) > 8 else ""), msg))
        out |= dict(locked=locked, ways_tried=2 * len(lines), out_by_path=by_path)
        print(f"way out, {time.time() - t0:.0f} s", file=sys.stderr, flush=True)
    if gap_mm is None:
        unknown.append(dict(where="design", what='no gap rule: give "clean": {"gap_mm": ...} (how near parts that are not joined may come)'))
    count = {}
    kept = []
    for f in sorted(found, key=lambda f: -f.get("size", 0)):
        count[f["code"]] = count.get(f["code"], 0) + 1
        if count[f["code"]] <= SHOWN:
            kept.append(dict(f, size=round(f["size"], 2)) if "size" in f else f)
    rank = dict(safety=0, function=1, improve=2)
    kept.sort(key=lambda f: rank[f["level"]])
    return dict(clean=not any(map(stops, found)) and not unknown, counts=count, findings=kept,
                more=sum(map(stops, found)) - sum(map(stops, kept)), unknown=unknown[:SHOWN],
                unknown_count=len(unknown), seconds=round(time.time() - t0, 1), **out)


if __name__ == "__main__":
    sys.path.append(str(Path(__file__).parent))                         # -I leaves this file's folder off the path
    job = json.loads(sys.stdin.read()) if len(sys.argv) < 2 else dict(design=sys.argv[1])
    f = Path(job["design"])
    print(json.dumps(check(json.loads(f.read_bytes()), f.parent, job.get("gap_mm"), job.get("way_out", True))))
