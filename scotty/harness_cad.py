"""A routed harness as solids, one STEP: every lead swept along its route, the plugs at their makers' sizes, the ties and
their mounts. Runs in build_cad's Python: {"model": the <design>-harness.json harness.py writes, "out", "only"} on stdin.
(build_cad itself also makes print meshes: half an hour of them for wires nobody prints.)"""
import json
import math
import sys

from OCP.BRepOffsetAPI import BRepOffsetAPI_MakePipe, BRepOffsetAPI_MakePipeShell
from OCP.GeomFill import GeomFill_Trihedron
from build123d import Box, Compound, Cylinder, Face, Plane, Pos, Solid, Spline, Vector, Wire, export_step

job = json.load(sys.stdin)
h = json.load(open(job["model"]))
only = set(job.get("only") or [])
parts, failed, safe = {}, [], lambda s: "".join(c if c.isalnum() or c in "_-." else "_" for c in s)
OFF = 0.1                                                        # mm: how far a swept wire may stand off its route


def pipe(line, ring):
    b = BRepOffsetAPI_MakePipe(line.wrapped, Face(ring).wrapped, GeomFill_Trihedron.GeomFill_IsDiscreteTrihedron, True)
    b.Build()
    return Solid(b.Shape())


def shell(line, ring):
    b = BRepOffsetAPI_MakePipeShell(line.wrapped)
    b.SetDiscreteMode()
    b.Add(ring.wrapped, False, False)
    b.Build()
    b.MakeSolid()
    return Solid(b.Shape())


def swept(pts, r):
    """A round wire along its points: a spline through as few of them as keep it within OFF, its ends' directions kept."""
    s = [0.0]
    for a, b in zip(pts, pts[1:]):
        s.append(s[-1] + math.dist(a, b))

    def along(t):
        k = min(max(0, next((i for i, v in enumerate(s) if v >= t), len(s) - 1) - 1), len(s) - 2)
        f = (t - s[k]) / max(1e-9, s[k + 1] - s[k])
        return tuple(a + (b - a) * f for a, b in zip(pts[k], pts[k + 1]))

    way = lambda a, b: Vector(*b) - Vector(*a)
    for every in (12, 6, 3, 1.5):
        n = max(2, math.ceil(s[-1] / every))
        line = Spline(*[along(s[-1] * j / n) for j in range(n + 1)], tangents=(way(pts[0], pts[1]), way(pts[-2], pts[-1])))
        if every > 1.5 and max(line.distance_to(Vector(*p)) for p in pts[::2]) > OFF:
            continue
        track, ring = Wire(line.edges()), Wire.make_circle(r, Plane(origin=line @ 0, z_dir=line % 0))
        for how in (pipe, shell):                                # (the plain sweep twists up on a third of real leads)
            try:
                o = how(track, ring)
            except Exception:
                continue
            if abs(o.volume / (math.pi * r * r * s[-1]) - 1) < 0.05:                 # OCCT can return half a wire and say nothing
                return o
    return None


for l in h["leads"]:
    if only and l["id"] not in only:
        continue
    o = swept(l["pts"], l["r"])
    if o:
        parts[safe(l["id"])] = o
    else:
        failed.append(l["id"])
for q in h["plugs"]:
    if only and q["lead"] not in only:
        continue
    L, W, H = q["size"]
    p = Plane(origin=tuple(q["face"]), x_dir=tuple(q["wide"]), z_dir=tuple(q["dir"]))
    round_ = q["type"].startswith(("bullet", "sma", "mcx", "ufl"))
    parts[safe(q["id"])] = p * Pos(0, 0, L / 2) * (Cylinder(W / 2, L) if round_ else Box(W, H, L))
for t in h["ties"]:
    if only and t["lead"] not in only:
        continue
    z, c = Vector(*t["dir"]), Vector(*t["at"])
    r = max((Vector(*q["at"]) - c).length + q["r"] for q in t["round"])
    band = Plane(origin=c - z * 1.25, z_dir=z) * Pos(0, 0, 1.25) * (Cylinder(r + 0.9, 2.5) - Cylinder(r + 0.03, 3))
    f = Vector(*t["foot"])
    up = (c - f) - z * (c - f).dot(z)
    gap = up.length - r
    mount = [band]
    if gap > 0.6:
        u = up.normalized()
        mount.append(Plane(origin=f, x_dir=z, z_dir=u) * Pos(0, 0, 0.6) * Box(5, 5, 1.2))
        mount.append(Plane(origin=f, x_dir=z, z_dir=u) * Pos(0, 0, gap / 2) * Box(2.6, 2.6, gap))
    parts[safe(t["id"])] = Compound(children=mount)
for i, p in parts.items():
    p.label = i
export_step(Compound(label="harness", children=list(parts.values())), job["out"])
print(json.dumps(dict(step=job["out"], solids=len(parts), failed=failed, mm3=round(sum(p.volume for p in parts.values())))))
