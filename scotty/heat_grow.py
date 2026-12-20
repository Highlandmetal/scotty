"""A heat spreader grown by computation: metal put only where heat flows.

Two kinds, the same sums. A sink's shoe: heat comes in where pipes lie on it and leaves through one face, through a pad
or a film. A chip's cap ("chip"): heat comes in over a patch and leaves where a pipe lies on it. Between the two ends
the room it may fill, clear of every part of the design by gap_mm, is cut into cubes, and the metal allowed is shared out among them so the heat gets out with the
least rise: steady conduction solved over the cubes (finite volumes), then each cube's metal raised or cut by how much
heat it carries (SIMP with a density filter and optimality criteria: Bendsoe & Sigmund, Topology Optimization, 2003,
ch. 1 and 5.1), round and round until it settles. What a press or a pad needs is kept solid: a skin under the face or
over the chip, a wall round each pipe, a pad at each screw (holds: each is given a little heat, 2 %, so metal grows out
to it as well).

The answer is then made real and judged as made: cut to solid or empty, loose bits dropped, solved again, and set
against the best ordinary design of the same mass (a solid web from each pipe to an even sheet, every web width tried),
by the same sums. If the ordinary one is as good, use that: it is cheaper to make.

run() starts this file under uv; JSON in on stdin, JSON out on the last line of stdout.
"""
from __future__ import annotations

import json
import math
import shutil
import sys
from pathlib import Path

PKGS = ["numpy==2.5.5", "scipy==1.18.1", "scikit-image==0.26.0"]
ROUND = 1.2                            # mm: the ball a part's underside is rounded to, over the small parts below it
EMPTY = 1e-3                           # an empty cube's share of the metal's conductivity (air's is 2e-4 of it: this keeps the sums solvable)
PENAL = 3.0                            # SIMP's power: half-dense cubes carry an eighth, so cubes settle solid or empty


def run(spec: dict) -> dict:
    uv = shutil.which("uv")
    if not uv:
        return {"error": "uv is not installed: see https://docs.astral.sh/uv/ (it fetches scipy)"}
    from .cfd import uv_python
    return uv_python(uv, __file__, PKGS, spec, 3600, python="3.12")


class Block:
    """The room, as cubes h mm: which may hold metal, which must, where heat comes in and where it leaves."""

    def __init__(self, room, keep, heat, out, h, k):
        import numpy as np
        self.room, self.keep, self.h, self.k = room, keep & room, h / 1000, k
        self.n = int(room.sum())
        self.ix = np.full(room.shape, -1)
        self.ix[room] = np.arange(self.n)
        self.q, self.g = heat[room], out[room]                       # W into each cube; W/K out of each
        self.faces = []
        for a in range(3):
            lo, hi = [slice(None)] * 3, [slice(None)] * 3
            lo[a], hi[a] = slice(None, -1), slice(1, None)
            i, j = self.ix[tuple(lo)].ravel(), self.ix[tuple(hi)].ravel()
            on = (i >= 0) & (j >= 0)
            self.faces.append((i[on], j[on]))
        self.i, self.j = (np.concatenate([f[s] for f in self.faces]) for s in (0, 1))
        self.T = np.zeros(self.n)

    def solve(self, x):
        """The cubes' temperatures over the sink's, for metal x (0 to 1): (T, the rise weighted by heat, k each, face W/K)."""
        import numpy as np
        from scipy.sparse import coo_matrix, diags
        from scipy.sparse.linalg import cg
        k = self.k * (EMPTY + (1 - EMPTY) * x ** PENAL)
        g = 2 * k[self.i] * k[self.j] / (k[self.i] + k[self.j]) * self.h
        out = 1 / (1 / np.maximum(self.g, 1e-30) + 1 / (2 * k * self.h)) * (self.g > 0)      # half a cube, then the pad
        A = coo_matrix((np.r_[-g, -g], (np.r_[self.i, self.j], np.r_[self.j, self.i])), (self.n, self.n)).tocsr()
        d = np.bincount(self.i, g, self.n) + np.bincount(self.j, g, self.n) + out
        s = diags(1 / np.sqrt(d))
        y, bad = cg(s @ (A + diags(d)) @ s, s @ self.q, x0=self.T * np.sqrt(d), rtol=1e-7, maxiter=6000)
        if bad:
            raise ValueError("the heat sums did not settle")
        self.T = s @ y
        return self.T, float(self.q @ self.T / self.q.sum()), k, g, out

    def slope(self, x, T, k, g, out):
        """How much each cube's metal lowers the rise: -d(q.T)/dx (the sums are self-adjoint)."""
        import numpy as np
        dk = self.k * (1 - EMPTY) * PENAL * x ** (PENAL - 1)
        dT = (T[self.i] - T[self.j]) ** 2
        a = dT * 2 * k[self.j] ** 2 / (k[self.i] + k[self.j]) ** 2 * self.h
        b = dT * 2 * k[self.i] ** 2 / (k[self.i] + k[self.j]) ** 2 * self.h
        s = np.bincount(self.i, a, self.n) + np.bincount(self.j, b, self.n)
        return (s + T ** 2 * out ** 2 / (2 * k ** 2 * self.h)) * dk


def grow(b, share, radius, rounds=80, log=lambda *a: None):
    """The metal's best place, `share` of the room filled: each cube 0 to 1."""
    import numpy as np
    from scipy.ndimage import gaussian_filter
    w = gaussian_filter(b.room.astype(float), radius / 2)

    def smooth(v):
        f = np.zeros(b.room.shape)
        f[b.room] = v
        return (gaussian_filter(f, radius / 2) / np.maximum(w, 1e-9))[b.room]
    keep = b.keep[b.room]
    x = np.where(keep, 1.0, 0.0)
    free = ~keep
    left = share * b.n - keep.sum()
    if left <= 0:
        raise ValueError(f"the skin and the walls alone take {keep.sum() / b.n:.2f} of the room, over the {share:.2f} allowed")
    x[free] = left / free.sum()
    hist = []
    for it in range(rounds):
        y = np.where(keep, 1.0, smooth(x))
        T, rise, *net = b.solve(np.maximum(y, 1e-3))
        hist.append(rise)
        s = smooth(np.where(keep, 0, b.slope(np.maximum(y, 1e-3), T, *net)))
        lo, hi = 0.0, float(s.max()) * 1e3
        for _ in range(60):
            m = (lo + hi) / 2
            z = np.clip(x * np.sqrt(np.maximum(s, 0) / max(m, 1e-30)), np.maximum(x - 0.15, 0), np.minimum(x + 0.15, 1))
            z[keep] = 1
            lo, hi = (m, hi) if z.sum() > share * b.n else (lo, m)
        moved = float(np.abs(z - x).max())
        x = z
        if it % 10 == 0:
            log(f"round {it}: {rise:.3f} C")
        if it > 25 and (moved < 0.02 or hist[-6] - rise < 1e-3 * rise):
            break
    return np.where(keep, 1.0, smooth(x)), hist


def solid(b, y, share):
    """Cut to solid or empty at the level that keeps the mass, what hangs loose dropped and its mass spent on the rest."""
    import numpy as np
    from scipy.ndimage import label
    keep = b.keep[b.room]
    n = int(round(share * b.n))
    order = np.sort(y[~keep])[::-1]

    def cut(m):
        g = np.zeros(b.room.shape, bool)
        g[b.room] = keep | (y > order[min(max(m, 0), len(order) - 1)])
        lab, _ = label(g)
        return (lab == (np.bincount(lab[b.keep]).argmax() if b.keep.any() else 1)) & g
    lo, hi = n - int(keep.sum()), len(order) - 1
    best = cut(lo)
    while hi - lo > max(n // 500, 1):
        m = (lo + hi) // 2
        g = cut(m)
        lo, hi, best = (m, hi, g) if g.sum() <= n else (lo, m, best)
    return best


def judge(b, g):
    """A solid's rise under the real heat alone (none at the holds): its hottest cube where heat comes in, and their average."""
    q, b.q = b.q, np_where(b.real, b.q)
    T, rise, *_ = b.solve(g[b.room].astype(float))
    hot = float(T[b.q > 0].max())
    b.q = q
    return dict(mean_c=round(rise, 3), hottest_c=round(hot, 3))


def np_where(on, v):
    import numpy as np
    return np.where(on, v, 0.0)


def main():
    import time
    import numpy as np
    job = json.load(sys.stdin)
    sys.path.append(str(Path(__file__).parent))
    from drop_sim import read_stl
    from harness import inside
    t0 = time.time()
    log = lambda *a: print(f"{time.time() - t0:6.1f} s", *a, file=sys.stderr, flush=True)
    from scipy.ndimage import distance_transform_edt, label
    h = float(job.get("cell_mm", 0.75))
    unit = lambda v: np.asarray(v, float) / np.linalg.norm(v)
    n, u = unit(job["normal"]), unit(job["along"])                   # towards the sink; along the pipes
    F = np.stack([u, np.cross(n, u), n])                             # world -> the part's own axes
    base = Path(job.get("base", "."))
    pipes = [dict(p, tris=read_stl(base / p["mesh"]) @ F.T) for p in job["pipes"]]
    at = F @ np.asarray(job["at"], float)
    chip = job.get("chip")
    half = np.array([job["length_mm"] / 2, job["width_mm"] / 2])
    under, over = (0.0, job["tall_mm"]) if chip else (job["deep_mm"], job.get("over_mm", 6.0))
    mid = at[:2] + np.asarray(job.get("shift_mm", (0, 0)), float)
    cells = np.ceil(np.r_[2 * half, under + over] / h).astype(int)
    lo = np.r_[mid - half, at[2] - under]
    X, Y, Z = np.meshgrid(*[lo[i] + (np.arange(cells[i]) + 0.5) * h for i in range(3)], indexing="ij")
    P = np.c_[X.ravel(), Y.ravel(), Z.ravel()]
    took = [inside(p["tris"], P).reshape(X.shape) for p in pipes]
    face = None
    if chip:
        room = np.ones(X.shape, bool)
    else:
        face = read_stl(base / job["face"]) @ F.T                    # the face the part's top must lie on
        top = height(face, X[:, :, 0], Y[:, :, 0])                   # it over each column
        room = (Z < top[:, :, None]) & (Z > np.maximum(top[:, :, None] - job["deep_mm"], lo[2]))
    clear = None
    if job.get("design"):
        clear = others(job, F, lo, cells, h)                         # mm to the nearest other part
        far = clear(P).reshape(X.shape) - job.get("gap_mm", 0.5) - h / 2         # (a cube's side is half of it nearer than its middle)
        room &= distance_transform_edt(far < ROUND) * h <= ROUND                 # only where a ball goes: smooth over the small parts
    for m in took:
        room &= ~m
    rim = None
    if chip:                                                         # nothing over the pipe's top: one flat rim, and the pipe lays in from above
        rim = min(float(np.median(np.where(m, Z, -np.inf).max(2)[m.any(2)])) for m in took) + h / 2
        room &= Z < rim
        for m in took:
            room &= ~np.logical_or.accumulate(m, 2)
    keep, heat, out = (np.zeros(room.shape, bool), np.zeros(room.shape), np.zeros(room.shape))
    touches, held = [], np.zeros(room.shape, bool)
    for p, m in zip(pipes, took):
        off = distance_transform_edt(~m) * h
        axis = np.where(m.any((1, 2)), (Z * m).sum((1, 2)) / np.maximum(m.sum((1, 2)), 1), np.inf)[:, None, None]     # its middle's height
        side = (Z < axis + h) if chip else (Z > axis - h)            # the half groove it is soldered in
        keep |= room & (off <= job["wall_mm"] + h / 2) & side
        touches.append(room & (off <= h * 1.01) & side)
        if not touches[-1].any():
            raise ValueError(f"{p['mesh']} does not reach the part's room")
    if chip:
        patch = (np.abs(X - at[0]) <= chip["size_mm"][0] / 2) & (np.abs(Y - at[1]) <= chip["size_mm"][1] / 2)
        keep |= room & patch & (Z < at[2] + job["skin_mm"])
        low = room & patch & (Z < lo[2] + h)
        if not low.any():
            raise ValueError("no room over the chip")
        heat[low] = chip["heat_W"] / low.sum()
        for t in touches:
            out[t] = job["h_W_m2K"] * (h / 1000) ** 2
        for q in job.get("holds", []):
            c = F @ np.asarray(q["at"], float)
            far = np.hypot(X - c[0], Y - c[1])
            room &= (far > q["r_mm"]) | ((far > q["bore_mm"] / 2) & (Z >= c[2]) & (Z <= c[2] + q["t_mm"]))     # its screw's hole, and its head's seat kept clear
            on = (far <= q["r_mm"]) & (Z >= c[2]) & (Z <= c[2] + q["t_mm"]) & room
            if not on.any():
                raise ValueError(f"no room for the hold at {q['at']}")
            keep |= on
            held |= on
            heat[on] += 0.02 * chip["heat_W"] / on.sum()
    else:
        keep |= room & (Z > top[:, :, None] - job["skin_mm"])
        for p, t in zip(pipes, touches):
            heat[t] += float(p["heat_W"]) / t.sum()
        ti = np.where(room.any(2), room.shape[2] - 1 - room[:, :, ::-1].argmax(2), -1)
        i, j = np.nonzero(ti >= 0)
        slope = np.hypot(*np.gradient(top, h))
        slope = np.where(np.isfinite(slope), slope, 0.0)             # (the face's own edge: its columns count flat)
        out[i, j, ti[i, j]] = job["h_W_m2K"] * (h / 1000) ** 2 * np.sqrt(1 + slope[i, j] ** 2)
    keep &= room
    if chip:                                                         # only the room that can be reached from the chip
        lab, _ = label(room)
        room &= lab == np.bincount(lab[low]).argmax()
        keep, heat, out = keep & room, np.where(room, heat, 0), np.where(room, out, 0)
    b = Block(room, keep, heat, out, h, job["k"])
    cm3 = (h / 10) ** 3
    b.real = (heat > 0)[room] if not chip else low[room]
    grams = lambda g: round(float(g.sum()) * cm3 * job["density"], 2)
    log(f"{b.n} cubes of {h:g} mm; the skin and the walls alone {grams(keep)} g, the room full {grams(room)} g")
    share = job["mass_g"] / cm3 / job["density"] / b.n
    y, hist = grow(b, share, job.get("radius_mm", 1.5) / h, job.get("rounds", 80), log)
    g = solid(b, y, share)
    soft = np.zeros(room.shape)
    soft[room] = y
    plain, how = block(b, keep & ~held, X, Y, Z, at, int(g.sum()), h) if chip else ordinary(b, keep, took, top[:, :, None] - Z, Y, int(g.sum()), h)
    res = dict(cubes=b.n, cell_mm=h, rounds=len(hist), rise_by_round=[round(x, 3) for x in hist[:: max(len(hist) // 12, 1)]],
               grown=dict(judge(b, g), mass_g=grams(g)), ordinary_same_mass=dict(how, mass_g=grams(plain)), solid_block=dict(judge(b, room), mass_g=grams(room)))
    pad = 1 / float(b.g.sum())
    res["way_out_c"] = round(float(b.q[b.real].sum()) * pad, 3)              # of it, the pad's or the pipe's own
    if job.get("out"):
        o = Path(job["out"])
        o.parent.mkdir(parents=True, exist_ok=True)
        fixed = dict(pipes=[p["tris"] for p in pipes], face=face, chip=(at, chip["size_mm"], rim) if chip else None, clear=clear, gap=job.get("gap_mm", 0.5),
                     holds=[(F @ np.asarray(q["at"], float), q) for q in job.get("holds", [])])
        res["mesh"], res["tris"], res["mesh_mass_g"], cutter = skin_mesh(g, soft, F, lo, h, o, job["density"], job["skin_mm"], job["wall_mm"], **fixed)
        res["machined_share"] = round(float(cutter.mean()), 2)
        if job.get("stock_mm"):
            raw = skin_mesh(g, soft, F, lo, h, o.with_name(o.stem + "_printed.stl"), job["density"], job["skin_mm"], job["wall_mm"], stock=job["stock_mm"], **fixed)
            res["as_printed"] = dict(mesh=raw[0], mass_g=raw[2], stock_mm=job["stock_mm"])
        np.savez_compressed(o.with_suffix(".npz"), solid=g, plain=plain, keep=keep, room=room, lo=lo, h=h, frame=F, machined=cutter)
        try:                                                             # grown parts get the same print and STEP gates as drawn ones
            from print_dfm import check_mesh
            printed = Path(res["as_printed"]["mesh"]) if res.get("as_printed") else o
            pr = check_mesh(printed, job.get("process") or "lpbf", job.get("print"), where=o.stem)
            res["print_dfm"] = {k: v for k, v in pr.items() if k != "findings"}
            res["findings"] = list(pr.get("findings") or [])
        except Exception as e:
            res["findings"] = [dict(code="print_unread", level="function", where=o.stem, msg=str(e))]
        res.setdefault("findings", []).append(dict(
            code="dfm_no_step", level="function", where=o.stem,
            msg="the grown part is an STL: export a STEP and run check_machining on it (the machining checks read faces "
                "and holes from the solid, not from a mesh)"))
    res["seconds"] = round(time.time() - t0)
    print(json.dumps(res))


def ordinary(b, keep, pipes, depth, Y, cubes, h):
    """The best of the usual design at the same mass: a solid web up from each pipe to an even sheet. Every web width is
    tried, the sheet taking what is left: (the solid, its numbers)."""
    import numpy as np
    best = None
    for web in np.arange(2 * h, 30.0, h):
        g = keep.copy()
        for m in pipes:
            mid, deep = float(Y[m].mean()), float(np.median(depth[m]))
            g |= b.room & (np.abs(Y - mid) <= web / 2) & (depth <= deep)
        left = cubes - int(g.sum())
        if left < 0:
            break
        d = np.where(b.room & ~g, depth, np.inf)
        if left:
            g |= d <= np.partition(d.ravel(), left - 1)[left - 1]
        j = judge(b, g)
        if best is None or j["hottest_c"] < best[1]["hottest_c"]:
            best = (g, dict(j, web_mm=round(float(web), 2), sheet_mm=round(float(depth[g & (np.abs(Y - Y.max()) < 2)].max() + h / 2), 2)))
    if best is None:
        raise ValueError("no ordinary design is this light: give mass_g more")
    return best


def height(tris, x, y):
    """The highest of a mesh over each (x, y)."""
    import numpy as np
    z = np.full(x.shape, -np.inf)
    for t in tris:
        a, b, c = t
        den = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
        if abs(den) < 1e-9:
            continue
        v = ((x - a[0]) * (c[1] - a[1]) - (y - a[1]) * (c[0] - a[0])) / den
        w = ((b[0] - a[0]) * (y - a[1]) - (b[1] - a[1]) * (x - a[0])) / den
        on = (v >= -1e-6) & (w >= -1e-6) & (v + w <= 1 + 1e-6)
        z = np.where(on, np.maximum(z, a[2] + v * (b[2] - a[2]) + w * (c[2] - a[2])), z)
    return z


def others(job, F, lo, cells, h):
    """How far points are from the design's other parts, those near the room: a function of points, in the part's axes."""
    import numpy as np
    from scipy.spatial import cKDTree
    from heat_pipe import Parts
    f = Path(job["design"])
    corner = np.array([[lo[0] + i * cells[0] * h, lo[1] + j * cells[1] * h, lo[2] + k * cells[2] * h] for i in (0, 1) for j in (0, 1) for k in (0, 1)]) @ F
    q = Parts(json.loads(f.read_bytes()), f.parent, [(corner.min(0) - 3, corner.max(0) + 3)], [])
    pts = [v["pts"] for i, v in q.parts.items() if i not in set(job.get("skip", []))]
    for m in job.get("also", []):                                     # and parts made since: the other pipes, the other caps
        pts.append(surface_points(Path(job.get("base", ".")) / m))
    if not pts:
        return lambda p: np.full(len(p), 99.0)
    pts = np.concatenate(pts) @ F.T
    if job.get("chip"):                                               # the chip's own top, its pad's thickness under the face: the face goes there
        at, w = F @ np.asarray(job["at"], float), job["chip"]["size_mm"]
        pts = pts[~((np.abs(pts[:, 0] - at[0]) < w[0] / 2 + 1) & (np.abs(pts[:, 1] - at[1]) < w[1] / 2 + 1) & (pts[:, 2] < at[2] - job.get("gap_mm", 0.5) + 0.05))]
    t = cKDTree(pts)
    return lambda p: t.query(p, distance_upper_bound=5.0, workers=-1)[0].clip(max=5.0)


def surface_points(f):
    from drop_sim import read_stl
    from heat_pipe import pieces
    t = read_stl(f).astype(float)
    return pieces(t, 0.6, t.reshape(-1, 3).min(0) - 1, t.reshape(-1, 3).max(0) + 1)[0]


def block(b, keep, X, Y, Z, at, cubes, h):
    """The best plain block over a chip at the same mass: every length and width, as tall as the room (it need not reach
    the holds: the odds are in its favour)."""
    import numpy as np
    best = None
    for l in np.arange(6.0, 2 * np.abs(X - at[0]).max(), 2.0):
        for w in np.arange(6.0, 2 * np.abs(Y - at[1]).max(), 2.0):
            g = keep | (b.room & (np.abs(X - at[0]) <= l / 2) & (np.abs(Y - at[1]) <= w / 2))
            if not 0.93 * cubes <= g.sum() <= cubes * 1.02:
                continue
            j = judge(b, g)
            if best is None or j["hottest_c"] < best[1]["hottest_c"]:
                best = (g, dict(j, long_mm=round(float(l), 1), wide_mm=round(float(w), 1)))
    if best is None:
        raise ValueError("no plain block has this mass here: change mass_g")
    return best


def skin_mesh(g, soft, F, lo, h, out, density, skin, wall, pipes, face=None, chip=None, holds=(), clear=None, gap=0.5, stock=0.0):
    """The grown solid as a smooth closed mesh in the design's own axes. What grew is the cubes smoothed; what has to fit
    is cut true from its own surface, not from the cubes: the face and the skin under it, the pad over the chip, the
    walls round the pipes and their grooves, the holds and their screws' holes, the gap to every other part. Those that fit
    are machined after printing: with stock (mm) this is the part as printed, that much over on each of them and its
    screw holes left solid to drill. Returns the file, its triangles, its mass and which triangles are machined."""
    import numpy as np
    from scipy.ndimage import distance_transform_edt, gaussian_filter, label, map_coordinates, zoom
    from skimage.measure import marching_cubes
    f = gaussian_filter(zoom(np.pad(soft * g, 2), 2, order=1, grid_mode=True, mode="nearest"), 2.4)
    level = [0.05, 0.9]                                               # the level that keeps what grew
    for _ in range(25):
        m = sum(level) / 2
        level = [m, level[1]] if (f > m).sum() / 8 > g.sum() else [level[0], m]
    ax = [lo[i] + ((np.arange(f.shape[i]) + 0.5) / 2 - 2) * h for i in range(3)]
    X, Y, Z = np.meshgrid(*ax, indexing="ij")
    P = np.c_[X.ravel(), Y.ravel(), Z.ravel()]
    slope = np.sqrt(sum(x ** 2 for x in np.gradient(f, h / 2)))
    v = np.clip((f - level[0]) / np.maximum(slope, 0.15), -3, 3)      # about mm inside its surface

    def join(v, w, r=1.2):                                            # two solids as one, the corner between them filled to a radius
        return np.maximum(v, w) + np.maximum(r - np.abs(v - w), 0) ** 2 / (4 * r)
    size = np.array(g.shape) * h
    cut = np.minimum.reduce([X - lo[0], lo[0] + size[0] - X, Y - lo[1], lo[1] + size[1] - Y])
    fit = np.full(v.shape, 9.0)                                       # the faces a cutter makes
    if face is not None:
        top = height(face, X[:, :, 0], Y[:, :, 0])
        under = np.where(np.isfinite(top), top, -1e3)[:, :, None] - Z        # mm under the face
        v = join(v, skin - under)
        fit = np.minimum(fit, under + stock)
    else:
        at, w, rim = chip
        v = join(v, np.minimum.reduce([w[0] / 2 - np.abs(X - at[0]), w[1] / 2 - np.abs(Y - at[1]), at[2] + skin - Z]))
        fit = np.minimum(fit, np.minimum(Z - lo[2], rim - Z) + stock)
    for c, q in holds:
        far = np.hypot(X - c[0], Y - c[1])
        tall = q["t_mm"] / 2 - np.abs(Z - c[2] - q["t_mm"] / 2)
        v = join(v, np.minimum(q["r_mm"] - far, tall + stock))
        fit = np.minimum(fit, np.maximum(far - q["r_mm"], tall) + stock)      # the seat faced flat for the screw's head
        if not stock:
            fit = np.minimum(fit, far - q["bore_mm"] / 2)
    for t in pipes:
        d = off(t, P).reshape(v.shape)
        m = d < 0
        mid = np.where(m.any((1, 2)), (Z * m).sum((1, 2)) / np.maximum(m.sum((1, 2)), 1), np.nan)
        mid = np.interp(ax[0], ax[0][~np.isnan(mid)], mid[~np.isnan(mid)])[:, None, None]
        if face is None:                                              # over its middle the groove goes straight up
            k = np.minimum(np.arange(len(ax[2])), np.abs(ax[2] - mid).argmin(2))
            d = np.take_along_axis(d, np.broadcast_to(k[:, None, :], d.shape), 2)
        v = join(v, np.minimum(wall - d, (Z - mid) * (1 if face is not None else -1) + h / 2 + stock), 0.8)
        fit = np.minimum(fit, d - 0.05 + stock)                       # 0.05 a side for the solder
    if clear is not None:
        far = clear(P).reshape(v.shape) - gap - 0.15                   # (the other parts are points 0.3 mm apart, and the mesh cuts its corners)
        ball = gaussian_filter(ROUND - distance_transform_edt(far < ROUND) * h / 2, 1.5)         # where a ball goes: what it cannot reach into is passed over
        cut = np.minimum(cut, np.minimum(ball, far + 0.1))
    v = np.minimum(v, np.minimum(cut, fit))
    lab, _ = label(v > 0)
    v = np.where((lab == np.bincount(lab[v > 0]).argmax()) | (v <= 0), v, -0.1)
    p, t, _, _ = marching_cubes(np.pad(v, 1, constant_values=-1.0), 0.0)
    q = ((np.array([x[0] for x in ax]) + (p - 1) * h / 2) @ F)[t]
    vol = float(np.einsum("ij,ij->i", q[:, 0], np.cross(q[:, 1], q[:, 2])).sum() / 6)
    if vol < 0:
        q, vol = q[:, ::-1], -vol
    rec = np.zeros(len(q), dtype=[("n", "<3f4"), ("v", "<9f4"), ("a", "<u2")])
    rec["v"] = q.reshape(-1, 9)
    out.write_bytes(b"\0" * 80 + np.uint32(len(q)).tobytes() + rec.tobytes())
    m = p[t].mean(1) - 1                                              # each triangle's middle: on a cut face?
    cutter = np.abs(map_coordinates(fit, m.T, order=1, mode="nearest")) < 0.24 * h
    return str(out), len(q), round(vol / 1000 * density, 2), cutter


def off(tris, P):
    """The signed distance (mm) from points to a closed mesh, negative inside: exact within 2 mm of it."""
    import numpy as np
    from scipy.spatial import cKDTree
    from harness import inside
    from heat_pipe import pieces, point_triangle
    lo, hi = P.min(0) - 3, P.max(0) + 3
    c, _, of = pieces(tris, 0.5, lo, hi, True)
    d, ix = cKDTree(c).query(P, k=8, workers=-1)
    d, on = d[:, 0], d[:, 0] < 2.0
    d[on] = point_triangle(P[on][:, None].repeat(8, 1).reshape(-1, 3), tris[of[ix[on]]].reshape(-1, 3, 3)).reshape(-1, 8).min(1)
    box = ((P >= tris.reshape(-1, 3).min(0)) & (P <= tris.reshape(-1, 3).max(0))).all(1)
    d[box] *= np.where(inside(tris, P[box]), -1, 1)
    return d


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError) as e:
        print(json.dumps(dict(error=str(e))))
