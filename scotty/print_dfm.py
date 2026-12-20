"""Additive / metal-printed parts checked on the mesh: overhang, thin walls, trapped powder and drainage.

Limits are the process's own and may be overridden. An overhang, a wall under the minimum, or a sealed hollow that
cannot drain powder is a function fail: the part as drawn cannot be printed. FDM does not trap powder, so that check
runs only for powder-bed processes (LPBF, DMLS, SLM, SLS).

Overhang angle is measured from the horizontal: a ceiling is 0 deg, a vertical wall 90 deg. Faces shallower than the
self-supporting angle (45 deg unless the process says otherwise) need support and fail, unless the connected patch
is a short self-bridging span (a gyroid saddle, a small channel roof) within the process's bridge limit.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

# est: typical published floors; a printer's own numbers override them.
PROCESS = {
    "lpbf": dict(overhang_deg=45.0, wall_mm=0.4, drain_mm=2.0, powder=True, bridge_mm=5.0),
    "dmls": dict(overhang_deg=45.0, wall_mm=0.4, drain_mm=2.0, powder=True, bridge_mm=5.0),
    "slm": dict(overhang_deg=45.0, wall_mm=0.4, drain_mm=2.0, powder=True, bridge_mm=5.0),
    "sls": dict(overhang_deg=45.0, wall_mm=0.7, drain_mm=2.0, powder=True, bridge_mm=5.0),
    "sla": dict(overhang_deg=45.0, wall_mm=0.5, drain_mm=1.0, powder=False, bridge_mm=5.0),
    "fdm": dict(overhang_deg=45.0, wall_mm=0.8, drain_mm=0.0, powder=False, bridge_mm=10.0),
    "print": dict(overhang_deg=45.0, wall_mm=0.4, drain_mm=2.0, powder=True, bridge_mm=5.0),
    "additive": dict(overhang_deg=45.0, wall_mm=0.4, drain_mm=2.0, powder=True, bridge_mm=5.0),
}
PRINTS = tuple(PROCESS)
PLATE_MM = 0.25         # faces this close to the lowest point, facing down, sit on the build plate
SHOWN = 12
LIMIT_KEYS = ("overhang_deg", "wall_mm", "drain_mm", "powder", "bridge_mm", "build")


def process_of(name):
    n = f"{name or ''}".lower()
    return next((k for k in PROCESS if k in n), None)


def limits_for(process, override=None):
    key = process_of(process) or "print"
    lim = dict(PROCESS[key])
    if override:
        lim.update({k: override[k] for k in override if k in LIMIT_KEYS})
    return key, lim


def _read_stl(path):
    try:
        from .drop_sim import read_stl
    except ImportError:
        from drop_sim import read_stl
    return read_stl(path)


def _normals_areas(tris):
    import numpy as np
    n = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
    a = np.linalg.norm(n, axis=1) / 2
    n = n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-30)
    if (n * tris.mean(1)).sum() < 0:                                    # wound inside out
        n = -n
    return n, a


class TriIndex:
    """Triangles binned by AABB so a ray or a voxel column tests a handful of faces, not the whole mesh."""

    def __init__(self, tris, bins=48):
        import numpy as np
        self.tris = np.asarray(tris, float)
        self.lo = self.tris.reshape(-1, 3).min(0)
        self.hi = self.tris.reshape(-1, 3).max(0)
        span = np.maximum(self.hi - self.lo, 1e-6)
        self.n = np.clip(np.ceil(span / max(float(span.max()) / bins, 1e-6)).astype(int), 4, bins)
        self.cell = span / self.n
        tlo, thi = self.tris.min(1), self.tris.max(1)
        i0 = np.clip(np.floor((tlo - self.lo) / self.cell).astype(int), 0, self.n - 1)
        i1 = np.clip(np.floor((thi - self.lo) / self.cell).astype(int), 0, self.n - 1)
        self.bins = {}
        self.yz = {}
        for t in range(len(self.tris)):
            for i in range(i0[t, 0], i1[t, 0] + 1):
                for j in range(i0[t, 1], i1[t, 1] + 1):
                    self.yz.setdefault((j, ), []).append(t)
                    for k in range(i0[t, 2], i1[t, 2] + 1):
                        self.bins.setdefault((i, j, k), []).append(t)
        self.yz = {k: np.unique(v) for k, v in self.yz.items()}
        self.bins = {k: np.unique(v) for k, v in self.bins.items()}

    def ray_hits(self, p, d):
        """Hit distances along the ray, nearest first. Uses 3D DDA through the bins."""
        import numpy as np
        p, d = np.asarray(p, float), np.asarray(d, float)
        nrm = np.linalg.norm(d) or 1.0
        d = d / nrm
        # walk the ray through bins from the first intersection with the mesh box
        tmin, tmax = 0.0, 1e9
        for a in range(3):
            if abs(d[a]) < 1e-15:
                if p[a] < self.lo[a] or p[a] > self.hi[a]:
                    return np.zeros(0)
                continue
            t0 = (self.lo[a] - p[a]) / d[a]
            t1 = (self.hi[a] - p[a]) / d[a]
            tmin, tmax = max(tmin, min(t0, t1)), min(tmax, max(t0, t1))
        if tmax < tmin:
            return np.zeros(0)
        pos = p + d * (tmin + 1e-9)
        ijk = np.clip(np.floor((pos - self.lo) / self.cell).astype(int), 0, self.n - 1)
        step = np.where(d >= 0, 1, -1)
        with np.errstate(divide="ignore", invalid="ignore"):
            tdelta = np.where(np.abs(d) < 1e-15, 1e30, np.abs(self.cell / np.where(np.abs(d) < 1e-15, 1, d)))
            next_b = self.lo + (ijk + (step > 0)) * self.cell
            tmax_a = np.where(np.abs(d) < 1e-15, 1e30, (next_b - p) / np.where(np.abs(d) < 1e-15, 1, d))
        seen, hits = set(), []
        for _ in range(int(self.n.sum()) * 3 + 8):
            key = tuple(int(x) for x in ijk)
            for t in self.bins.get(key, ()):
                if t in seen:
                    continue
                seen.add(int(t))
                hit = _ray_tri(p, d, self.tris[t])
                if hit is not None:
                    hits.append(hit)
            axis = int(np.argmin(tmax_a))
            if tmax_a[axis] > tmax:
                break
            ijk[axis] += step[axis]
            if ijk[axis] < 0 or ijk[axis] >= self.n[axis]:
                break
            tmax_a[axis] += tdelta[axis]
        return np.array(sorted(hits), float) if hits else np.zeros(0)

    def ray_first(self, p, d, skip_near=1e-4):
        hits = self.ray_hits(p, d)
        hits = hits[hits > skip_near]
        return float(hits[0]) if len(hits) else None

    def inside(self, p):
        hits = self.ray_hits(p, (1.0, 0.013, 0.017))
        if not len(hits):
            return False
        ts = np_unique_round(hits)
        return len(ts) % 2 == 1


def np_unique_round(hits):
    import numpy as np
    return np.unique(np.round(hits, 6))


def _ray_tri(p, d, tri):
    e1, e2 = tri[1] - tri[0], tri[2] - tri[0]
    h = (d[1] * e2[2] - d[2] * e2[1], d[2] * e2[0] - d[0] * e2[2], d[0] * e2[1] - d[1] * e2[0])
    det = e1[0] * h[0] + e1[1] * h[1] + e1[2] * h[2]
    if abs(det) < 1e-18:
        return None
    inv = 1.0 / det
    s = p - tri[0]
    u = inv * (s[0] * h[0] + s[1] * h[1] + s[2] * h[2])
    if u < 0 or u > 1:
        return None
    q = (s[1] * e1[2] - s[2] * e1[1], s[2] * e1[0] - s[0] * e1[2], s[0] * e1[1] - s[1] * e1[0])
    v = inv * (d[0] * q[0] + d[1] * q[1] + d[2] * q[2])
    if v < 0 or u + v > 1:
        return None
    t = inv * (e2[0] * q[0] + e2[1] * q[1] + e2[2] * q[2])
    return float(t) if t > 1e-8 else None


def overhangs(tris, build, angle_deg, plate_mm=PLATE_MM):
    """Downward faces shallower than angle_deg from the horizontal, not sitting on the build plate."""
    import numpy as np
    n, a = _normals_areas(tris)
    up = np.asarray(build, float)
    up = up / (np.linalg.norm(up) or 1)
    down = n @ up < -1e-6
    from_horiz = np.degrees(np.arccos(np.clip(np.abs(n @ up), 0, 1)))
    z = tris.mean(1) @ up
    on_plate = down & (z <= z.min() + plate_mm) & (from_horiz < 5)
    bad = down & ~on_plate & (from_horiz < angle_deg) & (a > 0.05)
    return bad, from_horiz, a


def unsupported_overhangs(tris, bad, build, bridge_mm):
    """Drop overhang patches whose horizontal span is within the process self-bridging limit."""
    import numpy as np
    if not bad.any() or not bridge_mm or bridge_mm <= 0:
        return bad
    up = np.asarray(build, float)
    up = up / (np.linalg.norm(up) or 1)
    # two axes across the build
    tmp = np.array([1.0, 0, 0]) if abs(up[0]) < 0.9 else np.array([0, 1.0, 0])
    ax = np.cross(up, tmp)
    ax /= np.linalg.norm(ax) or 1
    ay = np.cross(up, ax)
    idx = np.flatnonzero(bad)
    # union-find on shared edges among the bad triangles
    parent = {int(i): int(i) for i in idx}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    edges = {}
    verts = np.round(tris[idx].reshape(-1, 3), 5)
    for n, t in enumerate(idx):
        for a, b in ((0, 1), (1, 2), (2, 0)):
            e = tuple(sorted((tuple(verts[n * 3 + a]), tuple(verts[n * 3 + b]))))
            if e in edges:
                ra, rb = find(int(t)), find(int(edges[e]))
                parent[rb] = ra
            else:
                edges[e] = int(t)
    groups = {}
    for t in idx:
        groups.setdefault(find(int(t)), []).append(int(t))
    keep = np.zeros(len(tris), bool)
    for members in groups.values():
        pts = tris[members].reshape(-1, 3)
        span = min(float(np.ptp(pts @ ax)), float(np.ptp(pts @ ay)))   # the bridge width, not the channel's length
        if span > bridge_mm:
            keep[members] = True
    return keep


def wall_thickness(tris, samples=800, index=None):
    """Least thickness from inward rays at triangle centroids (mm)."""
    import numpy as np
    n, a = _normals_areas(tris)
    c = tris.mean(1)
    idx = np.linspace(0, len(tris) - 1, min(samples, len(tris))).astype(int)
    index = index or TriIndex(tris)
    least, at = math.inf, None
    for i in idx:
        if a[i] < 0.05:
            continue
        origin = c[i] - n[i] * 1e-3
        hit = index.ray_first(origin, -n[i])
        if hit is not None and 0.02 < hit < least:
            least, at = hit, c[i]
    return (None if least is math.inf else float(least)), at


def trapped_voids(tris, cell_mm=1.0, drain_mm=2.0, index=None):
    """Empty regions inside the bounding box that the outside cannot reach, and openings smaller than drain_mm."""
    import numpy as np
    lo, hi = tris.reshape(-1, 3).min(0), tris.reshape(-1, 3).max(0)
    span = np.maximum(hi - lo, cell_mm)
    n = np.clip(np.ceil(span / cell_mm).astype(int) + 2, 4, 48)
    cell = span / (n - 2)
    axes = [lo[i] - cell[i] + (np.arange(n[i]) + 0.5) * cell[i] for i in range(3)]
    index = index or TriIndex(tris)
    empty = np.ones(tuple(n), bool)
    # occupancy by columns: one accelerated ray per (y, z), then mark voxels by hit parity
    for j, y in enumerate(axes[1]):
        for k, z in enumerate(axes[2]):
            yj, zk = y + 0.017 * cell[1], z + 0.019 * cell[2]
            origin = np.array([axes[0][0] - cell[0], yj, zk])
            hits = index.ray_hits(origin, (1.0, 0.0, 0.0))
            xs = origin[0] + hits
            for i, x in enumerate(axes[0]):
                empty[i, j, k] = int((xs < x + 0.013 * cell[0]).sum()) % 2 == 0
    seen = np.zeros_like(empty)
    stack = []
    for i in range(n[0]):
        for j in range(n[1]):
            for k in (0, n[2] - 1):
                stack.append((i, j, k))
            if j in (0, n[1] - 1):
                for k in range(n[2]):
                    stack.append((i, j, k))
        if i in (0, n[0] - 1):
            for j in range(n[1]):
                for k in range(n[2]):
                    stack.append((i, j, k))
    while stack:
        i, j, k = stack.pop()
        if not (0 <= i < n[0] and 0 <= j < n[1] and 0 <= k < n[2]) or seen[i, j, k] or not empty[i, j, k]:
            continue
        seen[i, j, k] = True
        stack.extend(((i + 1, j, k), (i - 1, j, k), (i, j + 1, k), (i, j - 1, k), (i, j, k + 1), (i, j, k - 1)))
    trapped = empty & ~seen
    trapped_n = int(trapped.sum())
    openings = []
    if drain_mm > 0:
        for axis in range(3):
            for side, sl in ((0, 1), (n[axis] - 1, n[axis] - 2)):
                slc = [slice(None)] * 3
                slc[axis] = sl
                face = empty[tuple(slc)] & seen[tuple(slc)]
                if face.any():
                    area = float(face.sum()) * float(cell[(axis + 1) % 3] * cell[(axis + 2) % 3])
                    openings.append(math.sqrt(max(area, 0)))
    small = [s for s in openings if s < drain_mm]
    return dict(trapped_voxels=trapped_n, trapped_mm3=round(trapped_n * float(np.prod(cell)), 2),
                openings_mm=[round(s, 2) for s in openings], small_openings_mm=[round(s, 2) for s in small],
                cell_mm=[round(float(c), 3) for c in cell])


def check_mesh(path, process="print", limits=None, build=(0, 0, 1), where=None):
    """One STL: findings (function on a hard fail) and the numbers they rest on."""
    path = Path(path)
    where = where or path.stem
    if not path.is_file():
        return dict(error=f"no mesh at {path}", findings=[
            dict(code="print_no_mesh", level="function", where=where, msg=f"no mesh at {path}")])
    tris = _read_stl(path)
    if len(tris) < 4:
        return dict(error=f"{path}: not a solid mesh", findings=[
            dict(code="print_open", level="function", where=where, msg="the mesh has too few triangles to be a solid")])
    key, lim = limits_for(process, limits)
    findings, measured = [], {}
    bad, from_horiz, area = overhangs(tris, build, lim["overhang_deg"])
    bad = unsupported_overhangs(tris, bad, build, lim.get("bridge_mm", 5.0))
    measured["overhang_deg"] = lim["overhang_deg"]
    measured["bridge_mm"] = lim.get("bridge_mm", 5.0)
    measured["overhang_area_mm2"] = round(float(area[bad].sum()), 2) if bad.any() else 0.0
    measured["worst_overhang_deg"] = round(float(from_horiz[bad].min()), 1) if bad.any() else None
    if bad.any():
        pts = tris.mean(1)[bad][:SHOWN]
        findings.append(dict(code="print_overhang", level="function", where=where,
                             msg=(f"{int(bad.sum())} faces ({measured['overhang_area_mm2']:g} mm2) overhang at "
                                  f"{measured['worst_overhang_deg']:g} deg from the horizontal, under the "
                                  f"{lim['overhang_deg']:g} deg {key} holds without support. Steepen them, reorient "
                                  "the part, or add a support that the process allows"),
                             points=[[round(float(x), 2) for x in p] for p in pts],
                             size=round((lim["overhang_deg"] - (measured["worst_overhang_deg"] or 0)) / lim["overhang_deg"], 3)))
    index = TriIndex(tris)
    thick, at = wall_thickness(tris, index=index)
    measured["wall_mm"] = None if thick is None else round(thick, 3)
    if thick is not None and thick < lim["wall_mm"]:
        findings.append(dict(code="print_thin_wall", level="function", where=where,
                             msg=(f"walls down to {thick:.2f} mm, under the {lim['wall_mm']:g} mm {key} prints. "
                                  f"Thicken them to {lim['wall_mm']:g} mm or more"),
                             points=[[round(float(x), 2) for x in at]] if at is not None else [],
                             size=round((lim["wall_mm"] - thick) / lim["wall_mm"], 3)))
    if lim.get("powder"):
        voids = trapped_voids(tris, drain_mm=lim["drain_mm"], index=index)
        measured["voids"] = voids
        if voids["trapped_voxels"]:
            findings.append(dict(code="print_trapped_powder", level="function", where=where,
                                 msg=(f"a sealed hollow of about {voids['trapped_mm3']:g} mm3 cannot drain powder. "
                                      f"Open a drain of at least {lim['drain_mm']:g} mm, or split the part"),
                                 size=1.0))
        elif voids["small_openings_mm"]:
            findings.append(dict(code="print_drain", level="function", where=where,
                                 msg=(f"a drainage opening of {min(voids['small_openings_mm']):g} mm is under the "
                                      f"{lim['drain_mm']:g} mm powder needs to leave. Widen the drain"),
                                 size=round((lim["drain_mm"] - min(voids["small_openings_mm"])) / lim["drain_mm"], 3)))
    return dict(process=key, limits=lim, measured=measured, findings=findings,
                passed=not findings)


def check_design(design_path, limits=None):
    """Every made part whose process is additive, from its mesh (or none: a missing mesh is a fail)."""
    d = json.loads(Path(design_path).read_bytes())
    over = dict(d.get("print") or {}, **(limits or {}))
    parts, findings = {}, []
    for p in d.get("parts", []):
        if p.get("kind") == "bought":
            continue
        proc = p.get("process", "")
        if not process_of(proc) and not over:
            continue
        mesh = p.get("mesh")
        if not mesh:
            findings.append(dict(code="print_no_mesh", level="function", where=p["id"],
                                 msg="a printed part with no mesh cannot be checked for overhang, walls or trapped powder"))
            continue
        r = check_mesh(Path(design_path).parent / mesh, proc or "print", over or None,
                       build=p.get("build") or over.get("build") or (0, 0, 1), where=p["id"])
        parts[p["id"]] = {k: v for k, v in r.items() if k != "findings"}
        findings.extend(r.get("findings") or [])
    return dict(parts=parts, findings=findings)
