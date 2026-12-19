"""Additive / metal-printed parts checked on the mesh: overhang, thin walls, trapped powder and drainage.

Limits are the process's own and may be overridden. An overhang, a wall under the minimum, or a sealed hollow that
cannot drain powder is a function fail: the part as drawn cannot be printed. FDM does not trap powder, so that check
runs only for powder-bed processes (LPBF, DMLS, SLM, SLS).

Overhang angle is measured from the horizontal: a ceiling is 0 deg, a vertical wall 90 deg. Faces shallower than the
self-supporting angle (45 deg unless the process says otherwise) need support and fail.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

# est: typical published floors; a printer's own numbers override them.
PROCESS = {
    "lpbf": dict(overhang_deg=45.0, wall_mm=0.4, drain_mm=2.0, powder=True),
    "dmls": dict(overhang_deg=45.0, wall_mm=0.4, drain_mm=2.0, powder=True),
    "slm": dict(overhang_deg=45.0, wall_mm=0.4, drain_mm=2.0, powder=True),
    "sls": dict(overhang_deg=45.0, wall_mm=0.7, drain_mm=2.0, powder=True),
    "sla": dict(overhang_deg=45.0, wall_mm=0.5, drain_mm=1.0, powder=False),
    "fdm": dict(overhang_deg=45.0, wall_mm=0.8, drain_mm=0.0, powder=False),
    "print": dict(overhang_deg=45.0, wall_mm=0.4, drain_mm=2.0, powder=True),
    "additive": dict(overhang_deg=45.0, wall_mm=0.4, drain_mm=2.0, powder=True),
}
PRINTS = tuple(PROCESS)
PLATE_MM = 0.25         # faces this close to the lowest point, facing down, sit on the build plate
SHOWN = 12


def process_of(name):
    n = f"{name or ''}".lower()
    return next((k for k in PROCESS if k in n), None)


def limits_for(process, override=None):
    key = process_of(process) or "print"
    lim = dict(PROCESS[key])
    if override:
        lim.update({k: override[k] for k in override if k in lim or k in ("build",)})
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


def overhangs(tris, build, angle_deg, plate_mm=PLATE_MM):
    """Downward faces shallower than angle_deg from the horizontal, not sitting on the build plate."""
    import numpy as np
    n, a = _normals_areas(tris)
    up = np.asarray(build, float)
    up = up / (np.linalg.norm(up) or 1)
    down = n @ up < -1e-6
    # angle from horizontal: 0 = ceiling (|n·up| = 1), 90 = vertical wall (|n·up| = 0)
    from_horiz = np.degrees(np.arccos(np.clip(np.abs(n @ up), 0, 1)))
    z = tris.mean(1) @ up
    on_plate = down & (z <= z.min() + plate_mm) & (from_horiz < 5)
    bad = down & ~on_plate & (from_horiz < angle_deg) & (a > 0.05)
    return bad, from_horiz, a


def wall_thickness(tris, samples=800):
    """Least thickness from inward rays at triangle centroids (mm)."""
    import numpy as np
    n, a = _normals_areas(tris)
    c = tris.mean(1)
    idx = np.linspace(0, len(tris) - 1, min(samples, len(tris))).astype(int)
    least, at = math.inf, None
    for i in idx:
        if a[i] < 0.05:
            continue
        origin = c[i] - n[i] * 1e-3
        hit = _ray_first(origin, -n[i], tris, skip=i)
        if hit is not None and 0.02 < hit < least:
            least, at = hit, c[i]
    return (None if least is math.inf else float(least)), at


def _ray_first(p, d, tris, skip=None):
    import numpy as np
    e1, e2 = tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0]
    h = np.cross(d, e2)
    det = np.einsum("ij,ij->i", e1, h)
    ok = np.abs(det) > 1e-18
    inv = np.where(ok, 1 / np.where(ok, det, 1), 0)
    s = p - tris[:, 0]
    u = np.einsum("ij,ij->i", s, h) * inv
    q = np.cross(s, e1)
    v = (q @ d) * inv
    t = np.einsum("ij,ij->i", e2, q) * inv
    hit = ok & (u >= 0) & (v >= 0) & (u + v <= 1) & (t > 1e-4)
    if skip is not None:
        hit[skip] = False
    return float(t[hit].min()) if hit.any() else None


def _inside(p, tris):
    """Odd-even ray crossings: inside a closed mesh. The ray is skewed so it misses triangle diagonals."""
    import numpy as np
    e1, e2 = tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0]
    d = np.array([1.0, 0.013, 0.017])
    d = d / np.linalg.norm(d)
    h = np.cross(d, e2)
    det = np.einsum("ij,ij->i", e1, h)
    ok = np.abs(det) > 1e-18
    inv = np.where(ok, 1 / np.where(ok, det, 1), 0)
    s = p - tris[:, 0]
    u = np.einsum("ij,ij->i", s, h) * inv
    q = np.cross(s, e1)
    v = (q @ d) * inv
    t = np.einsum("ij,ij->i", e2, q) * inv
    hit = ok & (u >= 0) & (v >= 0) & (u + v <= 1) & (t > 1e-6)
    if not hit.any():
        return False
    # a hit on a shared edge can count twice: unique distances
    ts = np.unique(np.round(t[hit], 6))
    return len(ts) % 2 == 1


def trapped_voids(tris, cell_mm=1.0, drain_mm=2.0):
    """Empty regions inside the bounding box that the outside cannot reach, and openings smaller than drain_mm.

    Voxel flood-fill from the box faces. A remaining empty voxel is trapped powder. An opening is a run of empty
    voxels on the boundary; its size is the smaller of its two spans.
    """
    import numpy as np
    lo, hi = tris.reshape(-1, 3).min(0), tris.reshape(-1, 3).max(0)
    span = np.maximum(hi - lo, cell_mm)
    n = np.clip(np.ceil(span / cell_mm).astype(int) + 2, 4, 48)
    cell = span / (n - 2)
    # voxel centres, padded by one empty layer so the outside is connected
    axes = [lo[i] - cell[i] + (np.arange(n[i]) + 0.5) * cell[i] for i in range(3)]
    empty = np.ones(tuple(n), bool)
    for i, x in enumerate(axes[0]):
        for j, y in enumerate(axes[1]):
            for k, z in enumerate(axes[2]):
                if _inside(np.array([x + 0.013 * cell[0], y + 0.017 * cell[1], z + 0.019 * cell[2]]), tris):
                    empty[i, j, k] = False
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
    # openings: empty boundary voxels reachable from outside, grouped roughly by face
    openings = []
    if drain_mm > 0:
        for axis in range(3):
            for side, sl in ((0, 1), (n[axis] - 1, n[axis] - 2)):
                slc = [slice(None)] * 3
                slc[axis] = sl
                face = empty[tuple(slc)] & seen[tuple(slc)]
                if face.any():
                    # size: sqrt of open area on that face
                    area = float(face.sum()) * float(cell[(axis + 1) % 3] * cell[(axis + 2) % 3])
                    openings.append(math.sqrt(max(area, 0)))
    small = [s for s in openings if s < drain_mm]
    return dict(trapped_voxels=trapped_n, trapped_mm3=round(trapped_n * float(np.prod(cell)), 2),
                openings_mm=[round(s, 2) for s in openings], small_openings_mm=[round(s, 2) for s in small],
                cell_mm=[round(float(c), 3) for c in cell])


def check_mesh(path, process="print", limits=None, build=(0, 0, 1), where=None):
    """One STL: findings (function on a hard fail) and the numbers they rest on."""
    import numpy as np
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
    measured["overhang_deg"] = lim["overhang_deg"]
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
    thick, at = wall_thickness(tris)
    measured["wall_mm"] = None if thick is None else round(thick, 3)
    if thick is not None and thick < lim["wall_mm"]:
        findings.append(dict(code="print_thin_wall", level="function", where=where,
                             msg=(f"walls down to {thick:.2f} mm, under the {lim['wall_mm']:g} mm {key} prints. "
                                  f"Thicken them to {lim['wall_mm']:g} mm or more"),
                             points=[[round(float(x), 2) for x in at]] if at is not None else [],
                             size=round((lim["wall_mm"] - thick) / lim["wall_mm"], 3)))
    if lim.get("powder"):
        voids = trapped_voids(tris, drain_mm=lim["drain_mm"])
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
