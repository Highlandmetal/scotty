"""Wires routed by computation, not by hand: where each lead can go, how it lies, and where it is tied.

grade() measures the wiring a design has. route() makes it:
1. Space. Every part's surface goes on a grid (its solid inside filled). A lead's centreline keeps its radius and a gap
   off every part and every other lead; hot parts are kept clear by the insulation's rating.
2. Path. The least-cost way through that space (Dijkstra with diagonals, scikit-image's MCP_Geometric), where running
   beside another lead is cheap (so leads gather into looms), and hanging in the open, far from anything to tie to, is
   dear. A branch off another lead joins it wherever that is nearest.
3. Lay. The path becomes an elastic rod held at its two ends, square to its plugs: least bending and length, never
   tighter than the wire's least bend radius, never into a part (L-BFGS on the distance field).
4. Ties. The fewest that leave no span over the limit, each on a part with room for its foot, shared with a
   neighbouring lead where one is in reach.
5. Round again: each lead is routed against where the others now are, until no lead moves to a better place.
What can't be done is reported (the part in the way), never drawn as if it could.

run() starts this file under uv; JSON in on stdin, JSON out on the last line of stdout.
"""
from __future__ import annotations

import json
import math
import shutil
import sys
from pathlib import Path

PKGS = ["numpy==2.5.5", "scipy==1.18.1", "scikit-image==0.26.0"]
PY = "3.12"
GAP = 0.3                 # mm: clear space kept round a lead (a part's drawn surface is not its real one)
TOUCH = 0.05              # mm: two leads may lie against each other, as in a loom
OVER = 0.2                # mm: a lead drawn this far into a part or another lead is a clash (surface samples are 0.06 off at most)
STRAIGHT = 3.0            # mm: a lead leaves its plug straight this far before it turns
SQUARE = 15.0             # degrees: and within this of the plug's own direction
HELD = 25.0                # mm from its plug or pad a lead's wires count as held there (NASA-STD-8739.4 ties a harness 25-51 mm off)
END = 3.0                 # mm: at its pad a lead meets its own device
REACH = 30.0              # mm: the longest stand-off a tie mount is made on (the speed jet's clip rule)
LEAN = 0.5                 # a tie mount stands to the wire's side: at most 30 degrees off square to it
NEAR = 8.0                # mm: a lead this close to a part can be tied straight to it
FOOT = 2.5                # mm: a tie mount's foot is a 5 mm square, flat on its part
CHECKS = dict(
    not_drawn="listed but has no route", hangs="hangs further between ties than the limit", tight="bends tighter than the wire takes",
    in_part="runs through a part", in_lead="runs through another lead", not_square="doesn't leave its plug straight",
    hot="too near a part hotter than its insulation", plug_hits="its plug has no room: it stands in a part or another plug", too_fat="its wires don't fit the diameter it is drawn at",
    no_wire="no wire type given", no_plug="an end with no plug, splice or solder joint given")
ROUTING = ("not_drawn", "hangs", "tight", "in_part", "in_lead", "not_square", "hot", "plug_hits", "too_fat")


def run(spec: dict) -> dict:
    design = Path(spec["design"])
    if not design.is_file():
        return {"error": f"no design at {design}"}
    uv = shutil.which("uv")
    if not uv:
        return {"error": "uv is not installed: see https://docs.astral.sh/uv/ (it fetches scikit-image)"}
    from .cfd import uv_python
    return uv_python(uv, __file__, PKGS, dict(spec, design=str(design.resolve())), 7200, python=PY)


def step(model, out, **more):
    """The harness as one STEP: {"step", "solids", "mm3"} or {"error": ...}."""
    import subprocess
    from . import cad
    try:
        r = subprocess.run([str(cad.python()), "-I", str(Path(__file__).with_name("harness_cad.py"))], capture_output=True, text=True, timeout=1800,
                           input=json.dumps(dict(model=str(model), out=str(out), **more)))
    except (RuntimeError, subprocess.TimeoutExpired) as e:
        return {"error": str(e)[-500:]}
    return json.loads(r.stdout.strip().splitlines()[-1]) if not r.returncode else {"error": r.stderr[-1500:]}


def draw(design, out, views=("1,-1.4,0.9",), options=()):
    """Pictures of a routed design in Blender: its real wires, plugs and ties. {"pictures": [...]} or {"error": ...}."""
    import subprocess
    from . import assemble
    blender = assemble.find()
    if not blender:
        return {"error": "Blender was not found: install it from blender.org, or set SCOTTY_BLENDER to its path"}
    out = Path(out)
    was = {p: p.stat().st_mtime for p in out.glob("harness*.png")}
    r = subprocess.run([blender, "--background", "--factory-startup", "--python-exit-code", "1", "--python",
                        str(Path(__file__).with_name("blender_harness.py")), "--", str(design), str(out), *options]
                       + [x for v in views for x in ("--view", v)], capture_output=True, text=True, timeout=1800, stdin=subprocess.DEVNULL)
    if r.returncode:
        return {"error": "Blender did not finish", "log": (r.stdout + r.stderr)[-2000:]}
    return {"pictures": sorted(str(p) for p in out.glob("harness*.png") if p.stat().st_mtime != was.get(p))}


def wires(design: str, out: str = "", measure_only: bool = False, only=None, picture: bool = True, cad: bool = False) -> dict:
    """The tool: measure the wiring, or route it and write <design>-routed.json, its harness, pictures and STEP."""
    d = Path(design).resolve()
    if measure_only:
        r = run(dict(design=str(d), mode="grade"))
        return r if "error" in r else dict({k: r[k] for k in ("leads", "clean", "routing_faults", "unsaid", "by_check", "wire_mm")}, faults=bad(r))
    to = Path(out).resolve() if out else d.with_name(d.stem + "-routed.json")
    if to == d:
        return {"error": "out is the design itself: name another file (the routes go in a copy)"}
    if to.parent != d.parent:
        return {"error": f"out has to be in {d.parent}: the parts' meshes are named from there"}
    r = run(dict(design=str(d), out=str(to), only=only))
    if "error" in r:
        return r
    b, a = r["before"], r["after"]
    ans = dict(design=str(to), harness=str(to.with_name(to.stem + "-harness.json")),
               better_pct=round(100 * (1 - a["routing_faults"] / b["routing_faults"])) if b["routing_faults"] else None,
               before={k: b[k] for k in ("routing_faults", "clean", "by_check", "wire_mm")}, after={k: a[k] for k in ("routing_faults", "clean", "by_check", "wire_mm")},
               leads=a["leads"], faults=bad(a), notes={i: n for i, n in r["notes"].items() if n.get("how") != "clear" or n.get("no_tie") or n.get("spread")},
               seconds=r["seconds"])
    if cad:
        ans["cad"] = step(ans["harness"], to.with_name(to.stem + "-harness.step"))
    if picture:
        ans.update(draw(to, to.with_name(to.stem + "-pictures")))
    return ans


def bad(r):
    """The leads that still have a routing fault, and what each is."""
    out = {}
    for i, f in r["rows"].items():
        f = {k: v for k, v in f.items() if k not in ("no_wire", "no_plug")}
        if f:
            out[i] = f
    return out


# ---------------------------------------------------------------------------------------- below: run under uv only
def unit(v):
    import numpy as np
    n = float(np.linalg.norm(v))
    return np.asarray(v, float) / n if n > 1e-9 else np.zeros(3)


def resample(pts, step):
    """Points every step mm (about) along a polyline, its ends kept."""
    import numpy as np
    p = np.asarray(pts, float)
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
    keep = np.r_[True, np.diff(s) > 1e-9]
    p, s = p[keep], s[keep]
    if len(p) < 2:
        return p
    n = max(2, int(math.ceil(s[-1] / step)) + 1)
    return np.stack([np.interp(np.linspace(0, s[-1], n), s, p[:, k]) for k in range(3)], 1)


def length(p):
    import numpy as np
    return float(np.linalg.norm(np.diff(np.asarray(p, float), axis=0), axis=1).sum())


def radii(p, arm):
    """Bend radius at each point of a 0.5 mm polyline: the circle through it and the points arm mm either side. A sharp
    corner reads as arm or less, whatever its angle over about 60 degrees."""
    import numpy as np
    k = max(1, int(round(arm / max(1e-6, length(p) / (len(p) - 1)))))
    out = np.full(len(p), np.inf)
    if len(p) < 2 * k + 1:
        k = (len(p) - 1) // 2
    if k < 1:
        return out
    a, b, c = p[:-2 * k], p[k:-k], p[2 * k:]
    cr = np.linalg.norm(np.cross(b - a, c - a), axis=1)
    out[k:-k] = np.linalg.norm(b - a, axis=1) * np.linalg.norm(c - b, axis=1) * np.linalg.norm(c - a, axis=1) / np.maximum(2 * cr, 1e-9)
    return out


def surface(tris, size):
    """Points over every triangle no further apart than size: rows along its longest edge, narrowing to its far corner,
    so a long thin facet of a tube costs its area and no more."""
    import numpy as np
    e = np.stack([np.linalg.norm(tris[:, (i + 1) % 3] - tris[:, i], axis=1) for i in range(3)], 1)
    k = e.argmax(1)
    i = np.arange(len(tris))
    a, b, c = tris[i, k], tris[i, (k + 1) % 3], tris[i, (k + 2) % 3]
    L = e[i, k]
    H = np.linalg.norm(np.cross(b - a, c - a), axis=1) / np.maximum(L, 1e-9)
    up = lambda x: np.where(x <= size, 1, np.ceil(2 ** (np.ceil(2 * np.log2(np.maximum(x / size, 1))) / 2))).astype(int)   # few sizes, so few groups
    nl, nh = up(L), up(H)
    out = []
    for key in np.unique(nl.astype(np.int64) * 1_000_000 + nh):
        n, m = int(key // 1_000_000), int(key % 1_000_000)
        at = np.flatnonzero((nl == n) & (nh == m))
        u, v = (x.ravel() for x in np.meshgrid(np.linspace(0, 1, n + 1), np.linspace(0, 1, m + 1)))
        for g in np.array_split(at, max(1, len(at) * len(u) // 4_000_000)):
            p = (1 - v)[None, :, None] * (a[g][:, None] + u[None, :, None] * (b[g] - a[g])[:, None]) + v[None, :, None] * c[g][:, None]
            p = p.reshape(-1, 3).astype(np.float32)
            out.append(p[np.unique(np.floor(p / (size * 0.7)).astype(np.int32), axis=0, return_index=True)[1]])
    return np.concatenate(out)


def inside(tris, pts):
    """Which points lie in a closed mesh: rays along +z, counted (a slanted sheared ray, so it misses edges)."""
    return above(tris, pts, (0.0137, 0.0071)) % 2 == 1


def above(tris, pts, shear=(0.0, 0.0), clear=0.0):
    """How many triangles stand over each point along +z, more than `clear` off. The points are sorted into square cells
    first, so a triangle is tried on the points under it and no others."""
    import numpy as np
    tris, pts, out = np.asarray(tris), np.asarray(pts), np.zeros(len(pts), np.int64)
    if not len(tris) or not len(pts):
        return out
    sh = np.array(shear)
    xy, q = tris[:, :, :2] - tris[:, :, 2:] * sh, pts[:, :2] - pts[:, 2:] * sh
    lo, hi, qlo, qhi = xy.min(1), xy.max(1), q.min(0), q.max(0)
    a, b, c = (xy[:, i] for i in range(3))
    den = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])
    t = np.flatnonzero((lo <= qhi).all(1) & (hi >= qlo).all(1) & (np.abs(den) > 1e-12))
    if not len(t):
        return out
    n = np.clip(np.sqrt(len(pts)), 1, 512).astype(int)                # cells a side
    size = np.maximum((qhi - qlo) / n, 1e-9)
    cell = lambda p: np.clip(((p - qlo) / size).astype(np.int64), 0, n - 1)
    at = cell(q) @ [n, 1]
    order = np.argsort(at, kind="stable")
    start = np.searchsorted(at[order], np.arange(n * n + 1))
    c0 = cell(np.maximum(lo[t], qlo))
    span = cell(np.minimum(hi[t], qhi)) - c0 + 1
    many = lambda k: np.arange(k.sum()) - np.repeat(np.cumsum(k) - k, k)  # 0..k-1 for each k
    work = span.prod(1)
    cuts = np.r_[0, np.flatnonzero(np.diff(np.cumsum(work) // 2_000_000)) + 1, len(t)]
    for i0, i1 in zip(cuts[:-1], cuts[1:]):
        tt, w = t[i0:i1], work[i0:i1]
        k, r = many(w), np.repeat(np.arange(len(tt)), w)
        sy = span[i0:i1, 1][r]
        cl = (c0[i0:i1, 0][r] + k // sy) * n + c0[i0:i1, 1][r] + k % sy
        held = start[cl + 1] - start[cl]
        r, cl, held = r[held > 0], cl[held > 0], held[held > 0]
        part = np.r_[0, np.flatnonzero(np.diff(np.cumsum(held) // 4_000_000)) + 1, len(r)]
        for j0, j1 in zip(part[:-1], part[1:]):
            h = held[j0:j1]
            p, f = order[np.repeat(start[cl[j0:j1]], h) + many(h)], tt[np.repeat(r[j0:j1], h)]
            on = ((lo[f] <= q[p]) & (hi[f] >= q[p])).all(1)
            p, f = p[on], f[on]
            d = q[p] - a[f]
            v = (d[:, 0] * (c[f, 1] - a[f, 1]) - d[:, 1] * (c[f, 0] - a[f, 0])) / den[f]
            w_ = ((b[f, 0] - a[f, 0]) * d[:, 1] - (b[f, 1] - a[f, 1]) * d[:, 0]) / den[f]
            z = tris[f, 0, 2] + v * (tris[f, 1, 2] - tris[f, 0, 2]) + w_ * (tris[f, 2, 2] - tris[f, 0, 2])
            out += np.bincount(p[(v >= 0) & (w_ >= 0) & (v + w_ <= 1) & (z > pts[p, 2] + clear)], minlength=len(pts))
    return out


sys.path.append(str(Path(__file__).parent))                      # -I leaves this file's folder off the path
import harness3d as H3  # noqa: E402


class Scene:
    """The design's solids: surface points, and the cells of a grid (h mm) each part fills."""

    def __init__(self, d, base, h=0.0):
        import numpy as np
        from drop_sim import box_tris, read_stl
        self.d, self.parts = d, {}
        raw = {}
        for p in d.get("parts", []):
            at = np.array(p.get("pos", (0, 0, 0)), float)
            if p.get("mesh"):
                files = [p["mesh"]] if isinstance(p["mesh"], str) else p["mesh"]
                t = np.concatenate([read_stl(base / f) for f in files]) + at
            elif p.get("box"):
                b = np.array(p["box"], float) / 2
                t = box_tris(at - b, at + b)
            else:
                continue
            raw[p["id"]] = (p, t)
        if not raw:
            raise ValueError("no part has a mesh or a box: there is nothing to route round")
        leads = [np.asarray(l["pts"], float) for l in d.get("leads", []) if len(l.get("pts") or []) > 1]
        near = np.concatenate(leads) if leads else np.concatenate([t.reshape(-1, 3) for _, t in raw.values()])
        size = float(np.ptp(near, axis=0).max())
        self.h = h or (0.5 if size < 400 else 1.0)                # (a palm-sized drone's leads are 0.6 mm through)
        for i, (p, t) in raw.items():
            s = surface(t, self.h * 0.6)
            self.parts[i] = dict(p=p, tris=t, pts=s, lo=t.reshape(-1, 3).min(0), hi=t.reshape(-1, 3).max(0), cells=None, tree=None)
        dev = d.get("devices", {})
        self.part_of = lambda end: dev.get(end.partition(".")[0], {}).get("part", end.partition(".")[0])

    def tree(self, i):
        from scipy.spatial import cKDTree
        q = self.parts[i]
        if q["tree"] is None:
            q["tree"] = cKDTree(q["pts"])
        return q["tree"]

    def cells(self, i):
        """The grid cells part i fills, as whole-number coordinates: its surface and what it shuts in."""
        import numpy as np
        from scipy import ndimage
        q = self.parts[i]
        if q["cells"] is None:
            c = np.unique(np.floor(q["pts"] / self.h).astype(np.int32), axis=0)
            lo = c.min(0) - 1
            n = c.max(0) - lo + 2
            if n.prod() < 4e7:                                    # a skin's box is bigger than this, and holds no solid
                g = np.ones(n, bool)
                g[tuple((c - lo).T)] = False
                lab, _ = ndimage.label(g)
                c = np.argwhere(lab != lab[0, 0, 0]).astype(np.int32) + lo.astype(np.int32)
            q["cells"] = c
        return q["cells"]

    def fine(self, i, h):
        """The same at a finer grid: its surface taken again, and the inside of the coarse one."""
        import numpy as np
        q = self.parts[i]
        if q.get("fine") is None:
            top = np.unique(np.floor(q["pts"] / self.h).astype(np.int32), axis=0)
            c = self.cells(i)
            k = int(round(self.h / h))
            lo = c.min(0)
            key = lambda v: np.ravel_multi_index((v - lo).T, c.max(0) - lo + 1)
            core = c[~np.isin(key(c), key(top))]
            sub = np.stack(np.meshgrid(*[np.arange(k)] * 3, indexing="ij"), -1).reshape(-1, 3)
            q["fine"] = np.concatenate([np.unique(np.floor(surface(q["tris"], h * 0.6) / h).astype(np.int32), axis=0),
                                        (core[:, None] * k + sub[None]).reshape(-1, 3).astype(np.int32)])
        return q["fine"]

    def touching(self, lo, hi):
        return [i for i, q in self.parts.items() if (q["lo"] <= hi).all() and (q["hi"] >= lo).all()]


def lead_id(l):
    return l.get("id") or f'{l["from"]}>{l["to"]}'


def made_of(l, wires):
    """The wires in a lead, from the table."""
    return [wires[k] for k in [c.get("wire") for c in l.get("cores", [])] + [l.get("wire")] if k in wires]


def bend_of(l, wires, held=False):
    """The lead's least bend radius: its own, else its wire's sheet, else three diameters (NASA's workmanship standard);
    a bundle, ten times its largest wire (FAA AC 43.13-1B 11-117) if that is more, but not held: where its wires end in a
    plug or a joint that holds them (11-96 aa: three times there). A lead nobody specified, three times its radius."""
    if l.get("bend_r"):
        return float(l["bend_r"])
    cs = l.get("cores") or ([dict(wire=l["wire"])] if l.get("wire") else [])
    each = []
    for c in cs:
        w = wires.get(c.get("wire"), {})
        od = float(c.get("od_mm") or w.get("od_mm") or 2 * l.get("r", 0.4))
        each.append((c.get("bend_mm") or (w["bend_fixed_mm"] * od / w["od_mm"] if w.get("bend_fixed_mm") else 3 * od), od))
    if not each:
        return 3.0 * float(l.get("r", 0.4))
    many = sum(int(c.get("n", 1)) for c in cs) > 1
    return max(max(b for b, _ in each), 10.0 * max(od for _, od in each) if many and not held else 0.0)


def tight(l, p, wires, share=0.95):
    """Where a 0.5 mm polyline bends tighter than the lead takes: HELD mm from an end on a device its wires are held."""
    import numpy as np
    s, bad = np.linspace(0, length(p), len(p)), None
    for held in (False, True):
        R = bend_of(l, wires, held)
        b = radii(p, max(1.5, min(R / 2, 5.0))) < share * R
        ends = (s < HELD) & (not l["from"].startswith("lead:")) | (s > s[-1] - HELD) & (not l["to"].startswith("lead:"))
        bad = b if bad is None else np.where(ends, b, bad)
    return bad


def pin_dir(d, end):
    """Where this pin is (`at`) and the way a lead leaves it (`dir`), when the design says."""
    import numpy as np
    dev, _, pin = end.partition(".")
    s = d.get("devices", {}).get(dev, {}).get("pins", {}).get(pin)
    s = s if isinstance(s, dict) else {}
    return (np.array(s["at"], float) if "at" in s else None), (unit(s["dir"]) if "dir" in s else None)


def rating(l, wires):
    return float(l.get("rated_c") or min((w["rated_c"] for w in made_of(l, wires) if w.get("rated_c")), default=105.0))


def free(l):
    """Parts this lead may meet: those it is drawn through by design (a grommet, its slot) and its own ties."""
    return set(l.get("through", [])) | set(l.get("clips", [])) | set(l.get("plugged", []))


def joined(l, m):
    """Two leads that are one wire or one bundle: spliced, sleeved, or a branch."""
    a, b = lead_id(l), lead_id(m)
    ends = (l["from"], l["to"], m["from"], m["to"])
    return f"lead:{b}" in ends[:2] or f"lead:{a}" in ends[2:] or b in l.get("through", []) or a in m.get("through", [])


def one(scene, l, fine, leads, wires, limits):
    """One lead against CHECKS, measured on its drawn curve: {check: how much}."""
    import numpy as np
    from scipy.spatial import cKDTree
    i, f, d = lead_id(l), {}, scene.d
    if i not in fine:
        return dict(not_drawn=1)
    p, r = fine[i], float(l.get("r", 0.4))
    L = length(p)
    s = np.linspace(0, L, len(p))
    at = [0.0, L] + [s[int(np.linalg.norm(p - np.array(t, float), axis=1).argmin())] for t in l.get("ties", [])]
    over = float(np.maximum(np.diff(np.sort(at)) - limits["span"], 0).sum())
    if over > 1 and not l.get("held_along"):                      # (in a conduit or a slot it is held all its length)
        f["hangs"] = round(over, 1)
    cs = H3.cores(l, wires)
    if cs and H3.pack([c["od"] for c in cs])[1] > 2 * r + 0.1:
        f["too_fat"] = round(H3.pack([c["od"] for c in cs])[1], 2)
    bad = float(tight(l, p, wires).sum() * 0.5)
    if bad > 1:
        f["tight"] = round(bad, 1)
    mid = (s > END) & (s < L - END)
    q = p[mid]
    if len(q):
        own = {scene.part_of(e) for e in (l["from"], l["to"])}
        hurt, where = np.zeros(len(q), bool), {}
        for j in scene.touching(q.min(0) - r, q.max(0) + r):
            if j in free(l):
                continue
            hit = scene.tree(j).query(q, distance_upper_bound=r + 1)[0] < r - OVER
            far = ~hit & ((q >= scene.parts[j]["lo"]) & (q <= scene.parts[j]["hi"])).all(1)
            if far.any():
                hit[far] = inside(scene.parts[j]["tris"], q[far])
            if j in own:                                          # a lead may sit in its own plug's back, not run through its device
                hit &= (s[mid] > 2 * END + r) & (s[mid] < L - 2 * END - r)
            if hit.any():
                where[j] = round(float(hit.sum() * 0.5), 1)
                hurt |= hit
        if hurt.sum() * 0.5 > 1:
            f["in_part"], f["in_parts"] = round(float(hurt.sum() * 0.5), 1), where
        hurt, where = np.zeros(len(q), bool), {}
        for m in leads:
            j = lead_id(m)
            if j == i or j not in fine or joined(l, m):
                continue
            o, rm = fine[j], float(m.get("r", 0.4))
            if ((o.min(0) - r - rm) > q.max(0)).any() or ((o.max(0) + r + rm) < q.min(0)).any():
                continue
            hit = cKDTree(o[6:-6] if len(o) > 20 else o).query(q)[0] < r + rm - OVER
            if hit.any():
                where[j] = round(float(hit.sum() * 0.5), 1)
                hurt |= hit
        if hurt.sum() * 0.5 > 1:
            f["in_lead"], f["in_leads"] = round(float(hurt.sum() * 0.5), 1), where
        rated = rating(l, wires)
        for j, c in scene.parts.items():
            if (c["p"].get("hot_c") or -300) > rated:
                near = scene.tree(j).query(q, distance_upper_bound=limits["hot"] + r)[0] < limits["hot"] + r - OVER
                if near.any():
                    f["hot"] = round(f.get("hot", 0) + float(near.sum() * 0.5), 1)
    off = 0
    for end, e, m in ((l["from"], p, l.get("dirs", {}).get("from")), (l["to"], p[::-1], l.get("dirs", {}).get("to"))):
        if end.startswith("lead:") or L < 2 * STRAIGHT:
            continue
        k = min(len(e) - 1, int(STRAIGHT / 0.5))
        want = pin_dir(d, end)[1]
        want = unit(m) if want is None and m else want
        a, b = unit(e[1] - e[0]), unit(e[k] - e[max(0, k - 2)])
        off += math.degrees(math.acos(max(-1, min(1, float((a if want is None else want) @ b))))) > SQUARE
    if off:
        f["not_square"] = off
    return f


def drawn_plug(d, end):
    """This end is on a connector or a junction that is a part of the design already."""
    v = d.get("devices", {}).get(end.partition(".")[0], {})
    return bool(v.get("mate") or v.get("joins"))


def curves(leads):
    return {lead_id(l): resample(l["pts"], 0.5) for l in leads if len(l.get("pts") or []) > 1}


def grade(scene, wires, limits):
    """Every lead against CHECKS: {lead: {check: how much}}, and the totals. Routing faults are measured on the drawn
    curves; what the design doesn't say (wire, plugs) is counted apart, so naming a wire can't pass for routing it."""
    leads = scene.d.get("leads", [])
    fine, rows = curves(leads), {}
    for l in leads:
        f = one(scene, l, fine, leads, wires, limits)
        if not (l.get("wire") or l.get("cores")):
            f["no_wire"] = 1
        n = sum(1 for k, e in (("from", l["from"]), ("to", l["to"])) if not e.startswith("lead:")
                and not (l.get("plugs") or {}).get(k) and not drawn_plug(scene.d, e))
        if n:
            f["no_plug"] = n
        rows[lead_id(l)] = f
    for q in scene.d.get("harness", {}).get("plugs", []):
        if q.get("hits"):
            rows[q["lead"]]["plug_hits"] = q["hits"]
    tot = {c: sum(1 for f in rows.values() if c in f) for c in CHECKS}
    return dict(leads=len(leads), routing_faults=sum(tot[c] for c in ROUTING), unsaid=tot["no_wire"] + tot["no_plug"],
                clean=sum(1 for f in rows.values() if not any(c in f for c in ROUTING)), by_check=tot,
                wire_mm=round(sum(length(p) for p in fine.values())), rows=rows)


# ---------------------------------------------------------------------------------------- routing
class Space:
    """A box of the grid round one lead: how far each cell is from the nearest part or other lead."""

    def __init__(self, scene, l, others, lo, hi, ends, R, rated, limits, fine=False):
        import numpy as np
        from scipy import ndimage
        h = scene.h / 2 if fine else scene.h
        while not fine and np.prod((hi - lo) / h) > 1.6e7:                     # a long lead in a big box: coarser, then checked finely
            h *= 1.25
        self.h, r = h, float(l.get("r", 0.4))
        self.o = np.floor(lo / h).astype(int)
        n = np.ceil(hi / h).astype(int) - self.o + 1
        self.n = n
        occ, hot, pts = np.zeros(n, bool), None, []
        own = {scene.part_of(e) for e in (l["from"], l["to"])}
        through = free(l)
        old = l.get("_", {}).get("old")
        old = resample(old if old is not None else l["pts"], h / 2) if old is not None or len(l.get("pts") or []) > 1 else None
        was = None
        if old is not None and through:                           # through its own slot or grommet: only where it passes now
            was = np.zeros(n, bool)
            self.paint(was, old, r + 1.0)
        near = np.zeros(n, bool)                                  # its pads: it may touch its own device here
        for e in ends:
            self.paint(near, e[None], max(END, 2 * r) + 1.5)
        for i in scene.touching(lo, hi):
            c = scene.fine(i, h) if fine else scene.cells(i)
            c = np.floor((c + 0.5) * scene.h / h).astype(int) if not fine and h != scene.h else c
            c = c - self.o
            c = c[((c >= 0) & (c < n)).all(1)]
            if not len(c):
                continue
            at = tuple(c.T)
            if i in l.get("clips", []):
                continue
            keep = np.ones(len(c), bool)
            if i in own:
                keep &= ~near[at]
            if i in through and was is not None:
                keep &= ~was[at]
            if i in l.get("plugged", []):
                keep[:] = False
            occ[tuple(c[keep].T)] = True
            if not keep.any():
                continue
            q = scene.parts[i]["pts"]                             # and the surface itself, for the lay
            q = q[((q >= lo) & (q <= hi)).all(1)]
            if len(q) and (i in own or i in through):
                k = tuple(np.clip(np.floor(q / h).astype(int) - self.o, 0, n - 1).T)
                q = q[~((near[k] if i in own else False) | (was[k] if i in through and was is not None else False))]
            pts.append(q)
            if (scene.parts[i]["p"].get("hot_c") or -300) > rated:
                hot = np.zeros(n, bool) if hot is None else hot
                hot[at] = True
        if l.get("inside"):                                       # what slides out with it, through a bore: never outside that
            k = "xyz".index(l["inside"].get("axis", "x"))
            g = np.ogrid[tuple(slice(0, int(v)) for v in n)]
            c = l["inside"].get("at", [0.0, 0.0])
            e = [(g[j] + self.o[j] + 0.5) * h for j in range(3) if j != k]
            occ |= np.broadcast_to((e[0] - c[0]) ** 2 + (e[1] - c[1]) ** 2 > l["inside"]["r"] ** 2, occ.shape) & ~near
        self.parts = np.where(occ, 0, 1).astype(bool)
        self.d_parts = ndimage.distance_transform_edt(self.parts).astype(np.float32) * h - h / 2
        self.s_parts = np.where(occ, -ndimage.distance_transform_edt(occ).astype(np.float32) * h + h / 2, self.d_parts) if occ.any() else self.d_parts
        run = np.zeros(n, bool)
        for m in others:
            if joined(l, m):
                continue
            self.paint(run, resample(m["pts"], h / 2), float(m.get("r", 0.4)) - h / 4)
        self.d_leads = (ndimage.distance_transform_edt(~run).astype(np.float32) * h - h / 2) if run.any() else None
        occ |= run
        d = self.d_parts if self.d_leads is None else np.minimum(self.d_parts, self.d_leads)
        if occ.any():
            d = np.where(occ, -ndimage.distance_transform_edt(occ).astype(np.float32) * h + h / 2, d)
        self.d, self.near = d, near
        self.d_hot = ndimage.distance_transform_edt(~hot).astype(np.float32) * h if hot is not None and hot.any() else None
        if self.d_hot is not None:                                # kept off hot parts as if they were fatter
            self.d = np.minimum(self.d, self.d_hot - limits["hot"])
            self.s_parts = np.minimum(self.s_parts, self.d_hot - limits["hot"])
        from scipy.spatial import cKDTree
        self.tree = cKDTree(np.concatenate(pts)) if pts and sum(map(len, pts)) else None
        o = [(resample(m["pts"], 0.5), float(m.get("r", 0.4))) for m in others if not joined(l, m)]
        o = [(q, r) for q, r in o if (q.min(0) - r <= hi).all() and (q.max(0) + r >= lo).all()]
        self.leads = (cKDTree(np.concatenate([q for q, _ in o])), np.concatenate([np.full(len(q), r) for q, r in o])) if o else None
        self.grad = None

    def paint(self, g, pts, r):
        import numpy as np
        k = int(math.ceil(max(r, 0) / self.h))
        b = np.stack(np.meshgrid(*[np.arange(-k, k + 1)] * 3, indexing="ij"), -1).reshape(-1, 3)
        b = b[np.linalg.norm(b, axis=1) * self.h <= max(r, 0) + 1e-6]
        c = np.unique(np.floor(np.asarray(pts) / self.h).astype(int) - self.o, axis=0)
        c = (c[:, None] + b[None]).reshape(-1, 3)
        c = c[((c >= 0) & (c < self.n)).all(1)]
        g[tuple(c.T)] = True

    def cell(self, p):
        import numpy as np
        return tuple(int(v) for v in np.clip(np.floor(np.asarray(p) / self.h).astype(int) - self.o, 0, self.n - 1))

    def at(self, p, care=3.0):
        """How far points p are from the nearest part (less than 0: in it) and which way is out: the grid says which side,
        the surface itself how far (where it is under care mm: further off, the grid is good enough)."""
        import numpy as np
        from scipy.ndimage import map_coordinates
        c = (np.asarray(p) / self.h - self.o - 0.5).T
        if self.grad is None:
            self.grad = [g.astype(np.float32) for g in np.gradient(self.s_parts, self.h)]
        f = lambda a: map_coordinates(a, c, order=1, mode="nearest")
        d, g = f(self.s_parts), np.stack([f(x) for x in self.grad], 1)
        if self.tree is not None and self.d_hot is None:
            on = np.flatnonzero((d > 0.3 * self.h) & (d < care + 1.5 * self.h))
            if len(on):
                q = np.asarray(p)[on]
                e, k = self.tree.query(q, distance_upper_bound=care + 4 * self.h)
                ok = np.isfinite(e) & (e > 1e-6)
                on, e, k, q = on[ok], e[ok], k[ok], q[ok]
                d[on] = e
                g[on] = (q - self.tree.data[k]) / e[:, None]
        return d, g

    def beside(self, p):
        """The nearest other lead's surface from points p, and which way is away from it."""
        import numpy as np
        if self.leads is None:
            return np.full(len(p), np.inf), np.zeros((len(p), 3))
        t, rr = self.leads
        e, k = t.query(p, k=min(6, t.n), distance_upper_bound=float(rr.max()) + 8.0)
        e, k = np.atleast_2d(e.T).T, np.atleast_2d(k.T).T
        v = np.where(np.isfinite(e), e - np.r_[rr, 0.0][k], np.inf)
        j = v.argmin(1)
        i = np.arange(len(p))
        d, at = v[i, j], k[i, j]
        g = np.zeros((len(p), 3))
        on = np.isfinite(d)
        w = np.asarray(p)[on] - t.data[at[on]]
        g[on] = w / np.maximum(np.linalg.norm(w, axis=1), 1e-9)[:, None]
        return d, g

    def path(self, a, b, r, worn=()):
        """The cheapest way from a to b (b: one point, or many: the nearest of them), or None; and whether it had to go
        through something."""
        import numpy as np
        from skimage.graph import MCP_Geometric
        room = self.d - (r + GAP)
        cost = 1.0 + 3.0 * np.clip(1 - room / 1.5, 0, 1)                        # not scraping along
        far = self.d_parts - r
        cost += 2.0 * np.clip((far - NEAR) / (REACH - NEAR), 0, 1)               # in reach of something to tie to
        if self.d_leads is not None:                                             # beside another lead: one loom
            cost = np.where(self.d_leads - r < 2.0 + self.h, 1 + (cost - 1) * 0.5 - 0.45, cost)
        for at, size, extra in worn:                                             # where an earlier try could not bend or fit
            g = np.zeros(self.n, bool)
            self.paint(g, np.asarray(at)[None], size)
            cost[g] += extra
        shut = room < 0
        shut &= ~self.near
        ends = [self.cell(q) for q in np.atleast_2d(b)]
        ends = [e for e in ends if self.d_parts[e] > r] or ends                  # a joint where there is room for it
        start = self.cell(a)
        for how in ("clear", "squeezed", "through"):
            c = cost.copy()
            if how == "clear":
                c[shut] = -1
            elif how == "squeezed":                                              # the gap given up, not the wire
                c[(self.d < r - self.h * 0.6) & ~self.near] = -1
                c[shut & (c > 0)] = 12.0
            else:                                                                # nothing is left but through a part: shown as that
                c[shut] = 60.0
            c[start] = max(c[start], 1.0)
            for e in ends:
                c[e] = max(c[e], 1.0)
            m = MCP_Geometric(c, fully_connected=True)
            cum, _ = m.find_costs([start], ends, find_all_ends=False)
            got = [e for e in ends if np.isfinite(cum[e])]
            if got:
                e = min(got, key=lambda q: cum[q])
                w = (np.array(m.traceback(e)) + self.o + 0.5) * self.h
                return w, how
        return None, "none"


def lay(space, path, a, b, da, db, r, R, ends=None, straight=STRAIGHT + 0.5):
    """The path as a rod: least length and bending, its ends square to their plugs, off every part. ends: its least bend
    within HELD mm of each. Returns its points."""
    import numpy as np
    from scipy.linalg import cholesky, solve_triangular
    from scipy.optimize import minimize
    ds = min(max(R / 5, 0.6), 2.0)
    s = min(straight, 0.3 * max(1e-6, float(np.linalg.norm(np.asarray(b) - a))))
    # the ends' straights: fixed
    m = max(1, round(s / ds))                                                    # (spaced as the rest: a bend is read off even steps)
    head = [a + da * s * k / m for k in range(m + 1)] if da is not None else [a]
    tail = [b + db * s * k / m for k in range(m, -1, -1)] if db is not None else [b]
    core = path[(np.linalg.norm(path - a, axis=1) > s + 1) & (np.linalg.norm(path - b, axis=1) > s + 1)]
    x = resample(np.concatenate([[head[-1]], core, [tail[0]]]), ds)
    for k in range(6):                                                           # the grid's stairs off first
        x[1:-1] = (x[:-2] + 2 * x[1:-1] + x[2:]) / 4
    full = lambda m: np.concatenate([np.reshape(head[:-1], (-1, 3)), m, np.reshape(tail[1:], (-1, 3))])
    need = r + GAP
    best = None
    for hard, aim in ((1.0, 0.92), (6.0, 0.90), (40.0, 0.86), (200.0, 0.80)):
        p0 = full(x)
        nh, nt = len(head), len(tail)
        n = len(p0)
        if n <= nh + nt:
            return p0
        step = np.linalg.norm(np.diff(p0, axis=0), axis=1).mean()
        wb = 0.35 * (R / step) ** 2
        Rv, at = np.full(n - 2, float(R)), np.arange(1, n - 1) * step            # the least bend at each point
        for end, d in zip(ends or (R, R), (at, (n - 1) * step - at)):
            Rv[d < HELD - 1] = end

        def f(v):
            p = p0.copy()
            p[nh:n - nt] = v.reshape(-1, 3)
            g = np.zeros_like(p)
            e = np.diff(p, axis=0)
            E = float((e ** 2).sum()) / step ** 2 * 0.5
            t = e / step ** 2
            g[:-1] -= t
            g[1:] += t
            c = p[:-2] - 2 * p[1:-1] + p[2:]                                     # bending
            E += 0.5 * wb * float((c ** 2).sum()) / step ** 2
            gc = wb * c / step ** 2
            q = np.maximum(np.linalg.norm(e, axis=1), 1e-9)                      # tighter than the wire takes: the turn over the
            t = e / q[:, None]                                                   # length it is made in, or the solver hides a
            u, h = np.diff(t, axis=0), (q[:-1] + q[1:]) / 2                      # hairpin by bunching its points
            turn = np.maximum(np.linalg.norm(u, axis=1), 1e-9)
            k = np.maximum(turn * Rv / h - aim, 0)
            E += 0.5 * 40 * hard * float((k ** 2).sum())
            k *= 40 * hard * Rv / h
            a0, a1 = k[:, None] * u / turn[:, None], (k * turn / h / 2)[:, None]
            g0 = -(a0 - t[:-1] * (a0 * t[:-1]).sum(1)[:, None]) / q[:-1, None] - a1 * t[:-1]
            g1 = (a0 - t[1:] * (a0 * t[1:]).sum(1)[:, None]) / q[1:, None] - a1 * t[1:]
            g[:-2] -= g0
            g[1:-1] += g0 - g1
            g[2:] += g1
            g[:-2] += gc
            g[1:-1] -= 2 * gc
            g[2:] += gc
            dist, out = space.at(p, need)                                              # into a part
            m = need + 0.1 - dist
            on = m > 0
            on[:nh] = on[n - nt:] = False
            E += 0.5 * 30 * hard * float((m[on] ** 2).sum())
            g[on] -= (30 * hard * m[on])[:, None] * out[on]
            dist, out = space.beside(p)                                          # into a lead; and one close by draws it in
            m = r + TOUCH + 0.1 - dist
            on = m > 0
            on[:nh] = on[n - nt:] = False
            E += 0.5 * 30 * hard * float((m[on] ** 2).sum())
            g[on] -= (30 * hard * m[on])[:, None] * out[on]
            on = (m < 0) & (m > -2.5)
            on[:nh] = on[n - nt:] = False
            E += 0.5 * 0.05 * float((m[on] ** 2).sum())
            g[on] -= (0.05 * m[on])[:, None] * out[on]
            return E, g[nh:n - nt].ravel()

        # solved in the rod's own stiffness, or the long soft bends never settle
        D1, D2 = np.diff(np.eye(n), axis=0), np.diff(np.eye(n), n=2, axis=0)
        U = cholesky(((D1.T @ D1 + wb * D2.T @ D2) / step ** 2)[nh:n - nt, nh:n - nt] + 0.5 * np.eye(n - nh - nt))
        U = solve_triangular(U, np.eye(len(U)))
        v0 = p0[nh:n - nt]

        def fu(y):
            E, g = f(v0 + U @ y.reshape(-1, 3))
            return E, (U.T @ g.reshape(-1, 3)).ravel()

        z = minimize(fu, np.zeros(v0.size), jac=True, method="L-BFGS-B", options=dict(maxiter=400, maxfun=600))
        p = p0.copy()
        p[nh:n - nt] = v0 + U @ z.x.reshape(-1, 3)
        q = resample(p, 0.5)
        ss = np.linspace(0, length(q), len(q))
        sharp = radii(q, max(1.5, min(R / 2, 5.0))) < 0.97 * R
        for end, on in zip(ends or (R, R), (ss < HELD, ss > ss[-1] - HELD)):
            if end < R:
                sharp = np.where(on, radii(q, max(1.5, min(end / 2, 5.0))) < 0.97 * end, sharp)
        mid = (ss > END) & (ss < ss[-1] - END)
        bad = float(sharp.sum() * 0.5) + 3 * float(((space.at(q, r)[0][mid] < r) | (space.beside(q)[0][mid] < r - 0.1)).sum() * 0.5)
        if best is None or bad < best[0] - 0.2:
            best = (bad, p)
        if bad <= 1:
            break
        x = resample(p[nh - 1:n - nt + 1], ds)
    return best[1]


def ties(scene, l, pts, others, limits, moving):
    """The fewest ties that leave no run over the limit. Each stands on the nearest part with room for its foot; one a
    neighbour already has in reach is shared. Returns the ties and what could not be held."""
    import numpy as np
    p, r = resample(pts, 1.0), float(l.get("r", 0.4))
    L = length(p)
    span = 0.95 * limits["span"]
    if L <= span:
        return [], []
    s = np.linspace(0, L, len(p))
    only, rated = l.get("tie_to"), l.get("rated_c", 105.0)
    hosts = []
    for i in scene.touching(p.min(0) - REACH, p.max(0) + REACH):
        q = scene.parts[i]["p"]
        if q.get("fastener") or q.get("no_ties") or i in moving or (q.get("hot_c") or -300) > rated or i in l.get("clips", []):
            continue
        if only and i not in only:
            continue
        hosts.append(i)
    k = np.arange(4, len(p) - 4, 3)
    reach, host, foot = np.full(len(k), np.inf), [None] * len(k), np.zeros((len(k), 3))
    tan = np.array([unit(p[a + 2] - p[a - 2]) for a in k]).reshape(-1, 3)
    for i in hosts:
        dist, at = scene.tree(i).query(p[k], distance_upper_bound=REACH + r)
        q = scene.parts[i]["pts"]
        for j in np.flatnonzero(dist < np.minimum(reach, REACH + r)):
            near = [int(at[j])]
            if abs((q[near[0]] - p[k[j]]) @ tan[j]) > LEAN * dist[j]:            # ahead of the wire, not beside it: no mount
                b = np.array(scene.tree(i).query_ball_point(p[k[j]], min(reach[j], REACH + r)), int)
                v = q[b] - p[k[j]]
                away = np.linalg.norm(v, axis=1)
                b, away = b[(m := np.abs(v @ tan[j]) < LEAN * away)], away[m]
                near = b[np.argsort(away)][::40][:4].tolist()
            for m in near:
                f = q[m]
                patch = scene.tree(i).query_ball_point(f, FOOT)                  # room for the foot: a flat as wide as it is
                if len(patch) < 4:
                    continue
                w, n = q[patch] - f, unit(p[k[j]] - f)
                up = w @ n
                flat = w[np.abs(up) < 1.2]                                       # (a thin plate's other face lies further down)
                if up.max() > 1.2 or np.ptp(flat, axis=0).max() < 2 * FOOT * 0.75:
                    continue
                reach[j], host[j], foot[j] = float(np.linalg.norm(f - p[k[j]])), i, f
                break
    rad = radii(p, 4.0)[k]
    R = 3.0 * r
    shared = {}
    for m in others:
        for t in m.get("tied", []):
            c = np.array(t["at"])
            dist = np.linalg.norm(p[k] - c, axis=1)
            j = int(dist.argmin())
            if dist[j] < r + float(m.get("r", 0.4)) + 3.0:
                shared[j] = t
    cost = 10 + 0.5 * np.maximum(reach - r, 0) + 4 * (rad < 2 * R)
    for j in shared:
        cost[j] = 2.0
        reach[j] = min(reach[j], REACH)
    ok = np.isfinite(reach)
    # the cheapest chain end to end whose every gap is in the limit; where nothing is in reach, the gap runs over and says so
    n = len(k)
    S = np.r_[0.0, s[k], L]
    C = np.r_[0.0, np.where(ok, cost, np.inf), 0.0]
    tot, prev = np.full(n + 2, np.inf), np.zeros(n + 2, int)
    tot[0] = 0
    for j in range(1, n + 2):
        if not np.isfinite(C[j]):
            continue
        g = S[j] - S[:j]
        t = tot[:j] + 50.0 * np.maximum(g - span, 0) + 0.002 * g ** 2 / span + np.where(g < 12, 6.0, 0)
        prev[j] = int(t.argmin())
        tot[j] = t[prev[j]] + C[j]
    out, j = [], prev[n + 1]
    while j:
        a = k[j - 1]
        t = shared.get(j - 1)
        tan = unit(p[min(a + 2, len(p) - 1)] - p[max(a - 2, 0)])
        if t:
            out.append(dict(at=[round(float(v), 2) for v in p[a]], dir=tan.round(4).tolist(), shared_with=t["id"]))
        else:
            out.append(dict(at=[round(float(v), 2) for v in p[a]], dir=tan.round(4).tolist(), host=host[j - 1],
                            foot=[round(float(v), 2) for v in foot[j - 1]], reach_mm=round(float(reach[j - 1] - r), 1)))
        j = prev[j]
    out = out[::-1]
    for x, t in enumerate(out):
        t["id"] = f"tie_{lead_id(l)}_{x}"
    at = np.r_[0.0, [s[int(np.linalg.norm(p - np.array(t["at"]), axis=1).argmin())] for t in out], L]
    miss = [dict(mm=round(float(b - a)), at=[round(float(v)) for v in p[int(np.searchsorted(s, (a + b) / 2))]])
            for a, b in zip(at, at[1:]) if b - a > limits["span"]]
    return out, miss


WEIGH = dict(in_part=3.0, in_lead=2.0, tight=1.0, hot=3.0, not_square=8.0)      # how much a mm of each fault counts (a crooked plug, as 8)


def spots(scene, l, pts, wires, limits, leads):
    """Where a route failed, as places to keep away from next time: (point, radius mm, cost)."""
    import numpy as np
    p = resample(pts, 0.5)
    s = np.linspace(0, length(p), len(p))
    R = bend_of(l, wires)
    bad = tight(l, p, wires)
    bad &= (s > 2 * STRAIGHT) & (s < s[-1] - 2 * STRAIGHT)
    out, last = [], -math.inf
    for k in np.flatnonzero(bad):
        if s[k] - last > R:
            out.append((p[k].tolist(), max(R * 0.6, 2.0), 1.5))
            last = s[k]
    return out


def once(scene, l, leads, best, wires, limits, worn, first, todo, score):
    """One lead against where the others are now: its points and how it got through. The straight way first; while that has
    faults, leaving its plugs further before it turns, then the way it was drawn. The best of them by score."""
    import numpy as np
    i, u, r, R = lead_id(l), l["_"], float(l["r"]), bend_of(l, wires)
    others = [m for j, m in leads.items() if j != i and len(m.get("pts") or []) > 1 and (not first or j in best or j not in todo)]
    a, b, da, db = u["a"], u["b"], u["da"], u["db"]
    goal, flip = None, False
    for key in ("from", "to"):                                                   # a branch: onto its trunk, wherever that now is
        t = leads.get(l[key][5:]) if l[key].startswith("lead:") else None
        if t is None or len(t.get("pts") or []) < 2:
            continue
        tp, was = resample(t["pts"], scene.h), a if key == "from" else b
        ot = t.get("_", {}).get("old")
        ot = resample(ot, 1.0) if ot is not None else tp
        if min(np.linalg.norm(was - ot[0]), np.linalg.norm(was - ot[-1])) < r + t["r"] + 2:
            head = np.linalg.norm(was - ot[0]) < np.linalg.norm(was - ot[-1])
            e = tp[0] if head else tp[-1]                                        # end to end: where the
            a, b = (e, b) if key == "from" else (a, e)                           # trunk ends now (at its plug's back)
            if any(np.linalg.norm(np.array(q) - e) < 1 for c in scene.d["harness"]["plugs"] for q in [c["back"], *c["ends"].values()]):
                out = unit(tp[min(3, len(tp) - 1)] - tp[0] if head else tp[max(0, len(tp) - 4)] - tp[-1])
                da, db = (out, db) if key == "from" else (da, out)               # both are in that plug: both leave it square,
                q = next(c for c in scene.d["harness"]["plugs"] for k in [c["back"], *c["ends"].values()] if np.linalg.norm(np.array(k) - e) < 1)
                w = np.array(q["wide"])                                          # each from its own pins
                x = (was - e) @ w
                x = np.sign(x or 1) * min(max(abs(x), r + t["r"]), max(0.0, q["size"][1] / 2 - r))
                a, b = (e + w * x, b) if key == "from" else (a, e + w * x)
            continue
        if key == "from":
            a, b, da, db, flip = b, a, db, da, True
        k = min(int((10.0 + r + t["r"]) / scene.h), len(tp) // 2 - 1) if len(tp) > 3 else 0
        goal, db = tp[k:len(tp) - k], None                                       # clear of the trunk's own plugs
    to = goal[np.linalg.norm(goal - a, axis=1).argmin()] if goal is not None else b
    box = np.array([a, to] + ([] if u["old"] is None else [u["old"].min(0), u["old"].max(0)]))
    far = float(np.linalg.norm(a - to))
    pad = max(25.0, 2 * R, 0.2 * far)
    lo, hi = box.min(0) - pad, box.max(0) + pad
    held = bend_of(l, wires, True)
    ends = tuple(R if goal is not None and k else R if l[e].startswith("lead:") else held for k, e in enumerate(("to", "from") if flip else ("from", "to")))
    tries = []
    for fine in (False, True):
        if fine and (min((t[0][0] for t in tries), default=1) == 0 or all(t[2] == "clear" for t in tries) and tries
                     or np.prod((hi - lo) / scene.h * 2) > 1.6e7):
            break                                                                # (a gap under two cells wide is shut on the first grid)
        sp = Space(scene, l, others, lo, hi, [a, to], R, rating(l, wires), limits, fine)
        for out in (STRAIGHT, 0.6 * R, 1.2 * R):
            out = min(out, 0.4 * far)
            path, how = sp.path(a + (da * out if da is not None else 0), goal if goal is not None else b + (db * out if db is not None else 0), r, worn)
            if path is None:
                break
            x = lay(sp, path, a, path[-1] if goal is not None else b, da, db, r, R, ends)
            tries.append((score(x[::-1] if flip else x), [[round(float(v), 3) for v in q] for q in (x[::-1] if flip else x)], how))
            if tries[-1][0][0] == 0:
                break
    ways = [np.array(min(tries, key=lambda t: sum(t[0]))[1])[::-1 if flip else 1]] if tries else []
    if u["old"] is not None and goal is None:
        ways.append(resample(u["old"], sp.h)[::-1 if flip else 1])               # as it was drawn
    for w in ways:                                                               # a short hop: its plugs' straights shorter
        if min((t[0][0] for t in tries), default=1) == 0:
            break
        x = lay(sp, w, a, w[-1] if goal is not None else b, da, db, r, R, ends, 1.0)
        tries.append((score(x[::-1] if flip else x), [[round(float(v), 3) for v in q] for q in (x[::-1] if flip else x)], "clear"))
    return min(tries, key=lambda t: sum(t[0]))[1:] if tries else None


def plugs(scene, conns, wires):
    """Every plug the leads name, set on its device: leads whose ends stand in a row at its pitch share one. It is turned
    the way it has most room, pushes its leads' starts back by how far it stands out, and is in the others' way."""
    import numpy as np
    d, ends = scene.d, []
    clips = {k for l in d.get("leads", []) for k in l.get("clips", [])}          # (the router takes them off)
    for l in d.get("leads", []):
        u = l.get("_")
        for key, at, way in (("from", "a", "da"), ("to", "b", "db")):
            t = (l.get("plugs") or {}).get(key)
            if u and t in conns and u[way] is not None and not l[key].startswith("lead:"):
                ends.append(dict(l=l, key=key, type=t, dev=l[key].partition(".")[0], at=np.array(u[at], float), dir=unit(u[way])))
    out = []
    while ends:
        row = [ends.pop(0)]
        c = conns[row[0]["type"]]
        pitch = c.get("pitch_mm") or 0.0
        grew = len(H3.cores(row[0]["l"], wires)) < 2
        while grew:
            grew = False
            for e in list(ends):
                if e["dev"] == row[0]["dev"] and e["type"] == row[0]["type"] and e["dir"] @ row[0]["dir"] > 0.95 \
                        and len(H3.cores(e["l"], wires)) < 2 and min(np.linalg.norm(e["at"] - q["at"]) for q in row) < 1.3 * pitch + 0.05:
                    row.append(e)
                    ends.remove(e)
                    grew = True
        z = row[0]["dir"]
        at = np.mean([e["at"] for e in row], axis=0)
        n = max(len(row), sum(len(H3.cores(e["l"], wires)) or 1 for e in row))
        n = next((k for k in c["pins"] if k >= n), c["pins"][-1])
        size = [H3.out_by(c), H3.width(c, n), c["plug"]["H_mm"]]
        if len(row) > 1:
            far = max((e["at"] - at for e in row), key=np.linalg.norm)
            wide = [unit(far - z * (far @ z))]
        else:
            wide = []
            for k in np.eye(3):
                w = k - z * (k @ z)
                if np.linalg.norm(w) > 0.5:
                    wide.append(unit(w))
        best = None
        for w in wide:
            q = dict(type=row[0]["type"], dir=z.round(5).tolist(), wide=w.round(5).tolist(), face=at.round(3).tolist(), size=[round(v, 2) for v in size])
            p = surface(H3.plug_tris(dict(q, size=[max(0.6, size[0] - 0.5)] + [max(0.6, v - 1.0) for v in size[1:]])), 1.0)
            p = p[(p - at) @ z > 0.6]                                            # half a mm in on every side: resting on a part is not a hit
            hits = {}
            for j in scene.touching(p.min(0), p.max(0)):
                if j == scene.part_of(row[0]["l"][row[0]["key"]]) or j in {k for e in row for k in free(e["l"])} | clips:
                    continue
                hit = scene.tree(j).query(p, distance_upper_bound=0.5)[0] < 0.5
                far = ~hit & ((p >= scene.parts[j]["lo"]) & (p <= scene.parts[j]["hi"])).all(1)
                if far.any():
                    hit[far] = inside(scene.parts[j]["tris"], p[far])
                k = float(hit.mean())
                if k > 0.02:
                    hits[j] = round(k, 2)
            if best is None or sum(hits.values()) < sum(best["hits"].values()):
                best = dict(q, hits=hits)
        z_out = size[0]
        back = at + z * z_out
        pins = sorted(row, key=lambda e: float((e["at"] - at) @ np.array(best["wide"])))
        best.update(id=f"plug_{lead_id(row[0]['l'])}_{row[0]['key']}", lead=lead_id(row[0]["l"]), pitch=pitch, back=back.round(3).tolist(),
                    pins=[[lead_id(e["l"]), e["key"], k] for e in pins for k in range(max(1, len(H3.cores(e["l"], wires))))], ends={}, n=n)
        for e in row:                                            # the lead starts at the plug's back now
            new = e["at"] + z * z_out
            e["l"]["_"]["a" if e["key"] == "from" else "b"] = new
            best["ends"][f"{lead_id(e['l'])}.{e['key']}"] = new.round(3).tolist()
            e["l"].setdefault("plugged", []).append(best["id"])
        t = H3.plug_tris(best)
        scene.parts[best["id"]] = dict(p=dict(id=best["id"], plug=True, no_ties=True), tris=t, pts=surface(t, scene.h * 0.6), lo=t.reshape(-1, 3).min(0),
                                       hi=t.reshape(-1, 3).max(0), cells=None, tree=None)
        out.append(best)
    d.setdefault("harness", {})["plugs"] = out
    return out


def spread(d, leads):
    """Leads drawn out of one device closer together than they are thick, when no pin says where they are: set side by
    side at their own width (a motor's three wires drawn half a millimetre inside one another). Returns who moved."""
    import numpy as np
    ends, moved = [], []
    for l in leads:
        for key, at in (("from", "a"), ("to", "b")):
            if "_" in l and not l[key].startswith("lead:") and pin_dir(d, l[key])[0] is None:
                ends.append((l, at, l[key].partition(".")[0]))
    while ends:
        row = [ends.pop(0)]
        grew = True
        while grew:
            grew = False
            for e in list(ends):
                if e[2] == row[0][2] and min(np.linalg.norm(e[0]["_"][e[1]] - q[0]["_"][q[1]]) - e[0]["r"] - q[0]["r"] for q in row) < TOUCH:
                    row.append(e)
                    ends.remove(e)
                    grew = True
        if len(row) < 2:
            continue
        p = np.array([e[0]["_"][e[1]] for e in row], float)
        c = p.mean(0)
        w = np.linalg.svd(p - c)[2][0]
        order = np.argsort((p - c) @ w)
        r = np.array([row[k][0]["r"] for k in order])
        x = np.r_[0, np.cumsum(r[:-1] + r[1:] + 2 * TOUCH)]
        if np.ptp((p - c) @ w) >= x[-1] - 1e-6:
            continue
        for k, v in zip(order, x - x[-1] / 2):
            row[k][0]["_"][row[k][1]] = c + w * v
            moved.append(lead_id(row[k][0]))
    return moved


def leaves(p):
    """The way a drawn lead leaves its end: over its first few mm, as its first step may be a spline's whim."""
    import numpy as np
    q = resample(p, 0.5)
    return unit(q[min(int(STRAIGHT / 0.5), len(q) - 1)] - q[0])


def route(scene, wires, conns, limits, only=None, rounds=6, log=lambda *a: None):
    """Every lead not marked keep, routed against the parts and one another. Changes the design's leads in place and
    returns what could not be done."""
    import numpy as np
    d = scene.d
    leads = {lead_id(l): l for l in d.get("leads", [])}
    moving = {p["id"] for p in d.get("parts", []) if p.get("moves")}
    notes, todo, best = {}, [], {}
    thin = {i: l.get("r", 0.4) for i, l in leads.items()}
    for i, l in leads.items():
        cs = H3.cores(l, wires)
        if cs:                                                    # as thick as what is in it, its path kept or not
            l["r"] = round(H3.pack([c["od"] for c in cs])[1] / 2 + (H3.SLEEVE if H3.sleeved(l, cs) else 0), 2)
        l.setdefault("r", 0.4)
        fixed = l.get("keep") or (only and i not in only)
        pa, pb = pin_dir(d, l["from"]), pin_dir(d, l["to"])
        old = np.asarray(l["pts"], float) if len(l.get("pts") or []) > 1 else None
        a = pa[0] if pa[0] is not None else (old[0] if old is not None else None)
        b = pb[0] if pb[0] is not None else (old[-1] if old is not None else None)
        dirs = l.get("dirs", {})
        da = pa[1] if pa[1] is not None else unit(dirs["from"]) if dirs.get("from") else (leaves(old) if old is not None else None)
        db = pb[1] if pb[1] is not None else unit(dirs["to"]) if dirs.get("to") else (leaves(old[::-1]) if old is not None else None)
        if fixed:
            continue
        if a is None or b is None:
            notes[i] = dict(how="none", why="an end has no place: give its pin `at`, or draw the lead once")
            continue
        l["_"] = dict(a=a, b=b, da=da, db=db, old=old)
        todo.append(i)
    plugs(scene, conns, wires)                                   # the old routes are graded with the plugs in, as the new ones are
    real = {i: l["r"] for i, l in leads.items()}
    for i, l in leads.items():
        l["r"] = thin[i]
    before = grade(scene, wires, limits)
    log(f"graded: {before['by_check']}")
    for i, l in leads.items():
        l["r"] = real[i]
    if not rounds:
        return before, notes
    for i in spread(d, leads.values()):
        notes.setdefault(i, {})["spread"] = True
    # the stiffest and longest first: the thin ones find their way round them
    todo.sort(key=lambda i: (-leads[i]["r"], -float(np.linalg.norm(leads[i]["_"]["a"] - leads[i]["_"]["b"]))))
    trunk = lambda i: any(f"lead:{i}" in (m["from"], m["to"]) for m in leads.values())
    todo.sort(key=lambda i: not trunk(i))
    worn, stuck = {i: [] for i in todo}, dict.fromkeys(todo, 0)
    cost = lambda f: sum(WEIGH[c] * f[c] for c in WEIGH if c in f)
    wire = lambda p: 0.05 * length(np.array(p))                                   # 20 mm of wire is worth 1 mm of a fault
    for rnd in range(rounds):
        all_, moved = list(leads.values()), 0
        for i in todo:
            l = leads[i]
            fine = curves(all_)
            was = cost(one(scene, l, fine, all_, wires, limits)) if i in best else math.inf
            far = float(np.linalg.norm(l["_"]["a"] - l["_"]["b"]))
            short = len(l.get("pts") or []) > 1 and length(np.array(l["pts"])) < 1.6 * far + 20
            if rnd > 1 and (was == 0 and short or stuck[i] > 1):                 # two rounds for all, then only what may still get better
                continue

            def score(pts):
                was_, l["pts"] = l.get("pts"), [list(map(float, q)) for q in pts]
                fine[i] = resample(pts, 0.5)
                try:
                    return cost(one(scene, l, fine, all_, wires, limits)), wire(pts)
                finally:
                    l["pts"] = was_

            got = once(scene, l, leads, best, wires, limits, worn[i], first=not rnd, todo=todo, score=score)
            if got is None:
                notes[i] = dict(how="none", why="no way through, even through the parts")
                continue
            pts, how = got
            old, l["pts"] = l.get("pts"), pts
            fine[i] = resample(pts, 0.5)
            f = one(scene, l, fine, all_, wires, limits)
            f.pop("hangs", None)                                                 # ties come last
            how = "through" if f.get("in_part") else how
            now = cost(f)
            if i in best and now + wire(pts) > was + wire(old) - 0.05:
                l["pts"], stuck[i] = old, stuck[i] + 1
            else:
                stuck[i] = 0
                best[i], moved = how, moved + 1
                u = l["_"]["old"]
                notes[i] = dict({k: v for k, v in notes.get(i, {}).items() if k == "spread"}, how=how, mm=round(length(np.array(pts)), 1), was_mm=None if u is None else round(length(u), 1))
                if how == "through":
                    notes[i]["blocked_by"] = sorted(f.get("in_parts", {}))
            if now:                                                              # this way costs more from now on, where it failed
                worn[i] += spots(scene, l, pts, wires, limits, all_)
            log(f"round {rnd + 1} {i}: {how}, {length(np.array(pts)):.0f} mm, {now:.0f} {({k: v for k, v in f.items() if k in WEIGH or k == 'in_parts'}) or ''}" + (f" (kept {was:.0f})" if l["pts"] is old else ""))
        if not moved:
            break
    order = sorted((l for l in leads.values() if len(l.get("pts") or []) > 1 and (not only or lead_id(l) in only)), key=lambda l: -l["r"])
    done = []
    for l in order:
        i = lead_id(l)
        if l.get("flexes") or l.get("held_along"):                                                      # a fold's loop: it must move
            continue
        t, miss = ties(scene, l, l["pts"], done, limits, moving)
        l["tied"], l["ties"] = t, [q["at"] for q in t]
        if miss:
            notes.setdefault(i, {})["no_tie"] = miss
        done.append(l)
    gone = {c for i in todo for c in leads[i].pop("clips", [])} if not only else set()
    d["parts"] = [p for p in d["parts"] if p["id"] not in gone]
    for l in leads.values():
        l.pop("_", None)
    return before, notes


def main():
    import time
    job = json.load(sys.stdin)
    f = Path(job["design"])
    d = json.loads(f.read_bytes())
    table = Path(__file__).with_name("wires.json")
    table = json.loads(table.read_bytes())
    wires, conns = table["wires"], table["connectors"]
    q = d.get("requirements", {})
    limits = dict(span=float(q.get("max_free_span_mm", 100.0)), hot=float(q.get("hot_clear_mm", 10.0)))
    t0 = time.time()
    log = lambda *a: print(f"{time.time() - t0:6.0f} s", *a, file=sys.stderr, flush=True)
    sc = Scene(d, f.parent, job.get("cell_mm") or 0)
    log(f"{len(sc.parts)} parts on a {sc.h:g} mm grid")
    if job.get("mode") == "grade":
        print(json.dumps(dict(route(sc, wires, conns, limits, rounds=0, log=log)[0], cell_mm=sc.h, checks=CHECKS)))
        return
    before, notes = route(sc, wires, conns, limits, job.get("only"), job.get("rounds", 6), log)
    for i in set(sc.parts) - {p["id"] for p in d["parts"]} - {q["id"] for q in d["harness"]["plugs"]}:
        sc.parts.pop(i, None)                                    # the ties it had, taken off
    after = grade(sc, wires, limits)
    log(f"graded: {after['by_check']}")
    out = Path(job["out"])
    d["harness"]["model"] = out.stem + "-harness.json"
    out.with_name(out.stem + "-harness.json").write_text(json.dumps(H3.describe(d, wires)))
    out.write_text(json.dumps(d, indent=1))
    print(json.dumps(dict(design=str(out), before=before, after=after, notes=notes, cell_mm=sc.h, checks=CHECKS, seconds=round(time.time() - t0))))


if __name__ == "__main__":
    main()
