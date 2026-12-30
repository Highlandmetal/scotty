"""The bracket alone, as build.py draws it (without the drive's stand-offs): what __init__.grown() solves in 3D before the motor is drawn."""
from build123d import *

r = params["bracket"]


def path(q):
    at, edges = tuple(q[-1][:2]), []
    for x, y, *mid in q:
        edges.append(ThreePointArc(at, tuple(mid), (x, y)) if mid else Line(at, (x, y)))
        at = (x, y)
    return Wire(edges)


base = None
for a, c, z0, z1 in r["tubes"]:
    t = Pos(0, 0, (z0 + z1) / 2) * (Cylinder(a, z1 - z0) - Cylinder(c, z1 - z0 + 1))
    base = t if base is None else base + t
base += [Pos(0, 0, a) * extrude(Face(path(outer), [path(h) for h in holes]), b - a, dir=(0, 0, 1)) for a, b, outer, holes in r["slabs"]]
for x, z in r["holes"]:
    base -= Pos(x, -r["face"], z) * Rot(90, 0, 0) * Cylinder(r["hole"] / 2, 12)
parts = {"base": Pos(0, 0, r["dz"]) * base}
