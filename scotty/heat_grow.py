"""A heat spreader grown by computation: metal put only where heat flows.

Heat comes in where pipes (or chips) lie on the part and leaves through one face, through a pad or a film. Between them
the room it may fill is cut into cubes, and the metal allowed is shared out among them so the heat gets out with the
least rise: steady conduction solved over the cubes (finite volumes), then each cube's metal raised or cut by how much
heat it carries (SIMP with a density filter and optimality criteria: Bendsoe & Sigmund, Topology Optimization, 2003,
ch. 1 and 5.1), round and round until it settles. What a press or a pad needs is kept solid: a skin under the face, a
wall round each pipe.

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
        if it > 30 and moved < 0.02:
            break
    return np.where(keep, 1.0, smooth(x)), hist


def solid(b, y, share):
    """Cut to solid or empty at the level that keeps the mass, and what hangs loose dropped."""
    import numpy as np
    from scipy.ndimage import label
    keep = b.keep[b.room]
    n = int(round(share * b.n))
    lev = np.sort(y[~keep])[::-1][max(min(n - int(keep.sum()), (~keep).sum() - 1), 0)]
    g = np.zeros(b.room.shape, bool)
    g[b.room] = keep | (y > lev)
    lab, _ = label(g)
    big = np.bincount(lab[b.keep]).argmax() if b.keep.any() else 1
    return (lab == big) & g


def judge(b, g):
    """A solid's rise: at its hottest pipe cube and on the average."""
    x = g[b.room].astype(float)
    T, rise, *_ = b.solve(x)
    return dict(mean_c=round(rise, 3), hottest_c=round(float(T[b.q > 0].max()), 3))


def main():
    import time
    import numpy as np
    job = json.load(sys.stdin)
    sys.path.append(str(Path(__file__).parent))
    from drop_sim import read_stl
    from harness import inside
    t0 = time.time()
    log = lambda *a: print(f"{time.time() - t0:6.1f} s", *a, file=sys.stderr, flush=True)
    h = float(job.get("cell_mm", 0.75))
    unit = lambda v: np.asarray(v, float) / np.linalg.norm(v)
    n, u = unit(job["normal"]), unit(job["along"])                   # towards the sink; along the pipes
    F = np.stack([u, np.cross(n, u), n])                             # world -> the part's own axes
    base = Path(job.get("base", "."))
    face = read_stl(base / job["face"]) @ F.T                        # the face the part's top must lie on
    pipes = [dict(p, tris=read_stl(base / p["mesh"]) @ F.T) for p in job["pipes"]]
    at = F @ np.asarray(job["at"], float)
    half = np.array([job["length_mm"] / 2, job["width_mm"] / 2])
    cells = np.ceil(np.r_[2 * half, job["deep_mm"] + job.get("over_mm", 6.0)] / h).astype(int)
    lo = np.r_[at[:2] - half, at[2] - job["deep_mm"]]
    X, Y, Z = np.meshgrid(*[lo[i] + (np.arange(cells[i]) + 0.5) * h for i in range(3)], indexing="ij")
    top = height(face, X[:, :, 0], Y[:, :, 0])                       # the face over each column
    room = (Z < top[:, :, None]) & (Z > np.maximum(top[:, :, None] - job["deep_mm"], lo[2]))
    P = np.c_[X.ravel(), Y.ravel(), Z.ravel()]
    keep = room & (Z > top[:, :, None] - job["skin_mm"])
    heat = np.zeros(room.shape)
    from scipy.ndimage import distance_transform_edt
    took = []
    for p in pipes:
        m = inside(p["tris"], P).reshape(room.shape)
        mid = float(p["tris"][(p["tris"][:, :, 0].max(1) > lo[0]) & (p["tris"][:, :, 0].min(1) < lo[0] + 2 * half[0])][:, :, 2].mean())
        took.append((m, mid))
    for p, (m, mid) in zip(pipes, took):
        room &= ~m
    for p, (m, mid) in zip(pipes, took):
        off = distance_transform_edt(~m) * h
        wall = room & (off <= job["wall_mm"] + h / 2) & (Z > mid - h)               # the half groove it is soldered in
        keep |= wall
        touch = room & (off <= h * 1.01) & (Z > mid)
        if not touch.any():
            raise ValueError(f"{p['mesh']} does not reach the part's room")
        heat[touch] += float(p["heat_W"]) / touch.sum()
    keep &= room
    out = np.zeros(room.shape)
    ti = np.where(room.any(2), room.shape[2] - 1 - room[:, :, ::-1].argmax(2), -1)
    i, j = np.nonzero(ti >= 0)
    slope = np.hypot(*np.gradient(top, h))
    slope = np.where(np.isfinite(slope), slope, 0.0)                 # (the face's own edge: its columns count flat)
    out[i, j, ti[i, j]] = job["h_W_m2K"] * (h / 1000) ** 2 * np.sqrt(1 + slope[i, j] ** 2)
    b = Block(room, keep, heat, out, h, job["k"])
    cm3 = (h / 10) ** 3
    grams = lambda g: round(float(g.sum()) * cm3 * job["density"], 2)
    log(f"{b.n} cubes of {h:g} mm; the skin and the walls alone {grams(keep)} g, the room full {grams(room)} g")
    share = job["mass_g"] / cm3 / job["density"] / b.n
    y, hist = grow(b, share, job.get("radius_mm", 1.5) / h, job.get("rounds", 80), log)
    g = solid(b, y, share)
    plain, how = ordinary(b, keep, [m for m, _ in took], top[:, :, None] - Z, Y, int(g.sum()), h)
    res = dict(cubes=b.n, cell_mm=h, rounds=len(hist), rise_by_round=[round(x, 3) for x in hist[:: max(len(hist) // 12, 1)]],
               grown=dict(judge(b, g), mass_g=grams(g)), ordinary_same_mass=dict(how, mass_g=grams(plain)), solid_block=dict(judge(b, room), mass_g=grams(room)))
    pad = 1 / float(b.g.sum())
    res["pad_c"] = round(sum(float(p["heat_W"]) for p in pipes) * pad, 3)
    if job.get("out"):
        o = Path(job["out"])
        o.parent.mkdir(parents=True, exist_ok=True)
        res["mesh"], res["tris"], res["mesh_mass_g"] = skin_mesh(g, [off_pipe(p["tris"], 0.05) for p in pipes], face, lo, h,
                                                                  job["skin_mm"], F, o, job["density"])
        np.savez_compressed(o.with_suffix(".npz"), solid=g, plain=plain, keep=keep, room=room, lo=lo, h=h, frame=F)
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


def skin_mesh(g, pipes, face, lo, h, skin, F, out, density):
    """The grown solid as a smooth closed mesh in the design's own axes: the cubes smoothed, then the face, the skin under
    it and the pipes' grooves cut true from their own surfaces, not from the cubes."""
    import numpy as np
    from scipy.ndimage import gaussian_filter, label, zoom
    from skimage.measure import marching_cubes
    f = np.pad(g.astype(float), 2, mode="constant")
    f[:, :, -2:] = 0
    f = gaussian_filter(zoom(f, 2, order=1, grid_mode=True, mode="nearest"), 1.2)
    ax = [lo[i] + ((np.arange(f.shape[i]) + 0.5) / 2 - 2) * h for i in range(3)]
    X, Y = np.meshgrid(ax[0], ax[1], indexing="ij")
    top = height(face, X, Y)
    under = np.where(np.isfinite(top), top, -1e3)[:, :, None] - ax[2][None, None]                    # mm under the face
    edge = np.minimum.reduce([X - lo[0], lo[0] + g.shape[0] * h - X, Y - lo[1], lo[1] + g.shape[1] * h - Y])[:, :, None]
    grown = (f - 0.5) * 2.5 * h                                       # about mm from its surface
    v = np.minimum(np.maximum(grown, skin - under), np.minimum(under, edge))
    for d in pipes:                                                   # mm off the pipe (negative inside)
        v = np.minimum(v, d(ax))
    lab, _ = label(v > 0)
    v = np.where((lab == np.bincount(lab[v > 0]).argmax()) | (v <= 0), v, -0.1)
    p, t, _, _ = marching_cubes(np.pad(v, 1, constant_values=-1.0), 0.0)
    q = ((np.array([a[0] for a in ax]) + (p - 1) * h / 2) @ F)[t]
    vol = float(np.einsum("ij,ij->i", q[:, 0], np.cross(q[:, 1], q[:, 2])).sum() / 6)
    if vol < 0:
        q, vol = q[:, ::-1], -vol
    rec = np.zeros(len(q), dtype=[("n", "<3f4"), ("v", "<9f4"), ("a", "<u2")])
    rec["v"] = q.reshape(-1, 9)
    out.write_bytes(b"\0" * 80 + np.uint32(len(q)).tobytes() + rec.tobytes())
    return str(out), len(q), round(vol / 1000 * density, 2)


def off_pipe(tris, gap):
    """The signed distance (mm) from a pipe's surface grown by gap, over a grid's axes."""
    import numpy as np
    from scipy.ndimage import distance_transform_edt
    from harness import inside

    def over(ax):
        X, Y, Z = np.meshgrid(*ax, indexing="ij")
        P = np.c_[X.ravel(), Y.ravel(), Z.ravel()]
        near = ((P >= tris.reshape(-1, 3).min(0) - 1) & (P <= tris.reshape(-1, 3).max(0) + 1)).all(1)
        m = np.zeros(len(P), bool)
        m[near] = inside(tris, P[near])
        m = m.reshape(X.shape)
        s = ax[0][1] - ax[0][0]
        return (distance_transform_edt(~m) - distance_transform_edt(m)) * s - gap
    return over


if __name__ == "__main__":
    main()
