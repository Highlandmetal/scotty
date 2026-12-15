"""A build_cad script: a routed harness as solids, one STEP: every lead swept along its route (or each of its
conductors, strands=True), the plugs at their makers' sizes, the ties and their mounts. params: model (the
<design>-harness.json harness.py writes), strands, only (lead ids)."""
import json
import math

from build123d import Box, Circle, Compound, Cylinder, Face, Plane, Pos, Solid, Spline, Vector, Wire

h = json.load(open(params["model"]))                             # noqa: F821 (build_cad gives params)
only = set(params.get("only") or [])                             # noqa: F821
strands = params.get("strands", False)                           # noqa: F821
parts, safe = {}, lambda s: "".join(c if c.isalnum() or c in "_-." else "_" for c in s)


def swept(pts, r, every):
    """A round wire along its points: a spline through one every few mm, its ends' directions kept."""
    s = [0.0]
    for a, b in zip(pts, pts[1:]):
        s.append(s[-1] + math.dist(a, b))
    n = max(2, round(s[-1] / every))
    at, k = [], 0
    for j in range(n + 1):
        t = s[-1] * j / n
        while k < len(s) - 2 and s[k + 1] < t:
            k += 1
        f = (t - s[k]) / max(1e-9, s[k + 1] - s[k])
        at.append(tuple(a + (b - a) * f for a, b in zip(pts[k], pts[k + 1])))
    way = lambda a, b: tuple(Vector(*b) - Vector(*a))
    line = Spline(*at, tangents=(way(pts[0], pts[1]), way(pts[-2], pts[-1])))
    return Solid.sweep(Face(Wire.make_circle(r, Plane(origin=line @ 0, z_dir=line % 0))), Wire(line.edges()))


for l in h["leads"]:
    if only and l["id"] not in only:
        continue
    if strands and l["conductors"]:
        parts[safe(l["id"])] = Compound(children=[swept(c["pts"], c["od"] / 2, max(2.0, c["od"] * 1.5)) for c in l["conductors"]])
    else:
        parts[safe(l["id"])] = swept(l["pts"], l["r"], max(3.0, 1.5 * l["r"]))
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
