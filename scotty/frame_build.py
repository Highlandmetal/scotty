"""A computed frame part as one solid: its outline pushed through the width, pockets from both sides, raised seats, holes.
A build_cad script: scotty/frame.py works out the outline and the pockets and hands them over as params.

Drawn in the part's own (u, v) view, then stood in the assembly's place. A ring is a list of [x, y] (a line to there) and
[x, y, mx, my] (an arc to there through m).
"""
from build123d import *

p = params
W, floor, boss = p["width_mm"], p["floor_mm"], p["boss_mm"]


def wire(ring):
    edges, at = [], tuple(ring[-1][:2])
    for x, y, *mid in ring:
        edges.append(ThreePointArc(at, tuple(mid), (x, y)) if mid else Line(at, (x, y)))
        at = (x, y)
    return Wire(edges)


def face(rings):
    f = make_face(wire(rings[0]).edges())
    for hole in rings[1:]:
        f = f - make_face(wire(hole).edges())
    return f


def slab(f, lo, hi):
    return Pos(0, 0, lo) * extrude(f, hi - lo, dir=(0, 0, 1))


body = slab(face(p["outline"]), -W / 2, W / 2)
cuts = []
side = -1 if p["plane"] == "XZ" else 1                      # the view's own depth against the assembly's +w
plate = p["style"] == "plate"                               # ribs on its +w side only, the other side flat
for rings in p["pockets"]:
    f = face(rings)
    if floor and plate:
        a, b = sorted((side * (floor - W / 2), side * (W / 2 + 1)))
        cuts.append(slab(f, a, b))
        continue
    cuts += [slab(f, -W / 2 - 1, W / 2 + 1)] if not floor else [slab(f, floor / 2, W / 2 + 1), slab(f, -W / 2 - 1, -floor / 2)]
if cuts:
    body = body - cuts
for m in p["mounts"]:
    a, b, c, d = m["pad_mm"]
    e = m.get("end")
    rise = m.get("rise_mm", boss)
    if not e and not m.get("spread"):                       # a seat stands proud, so the mating part has a face of its own
        lo, hi = (-W / 2 if plate else -W / 2 - rise), W / 2 + rise
        for a, b, c, d in m["seats"]:
            body = body + Pos((a + c) / 2, (b + d) / 2, side * (lo + hi) / 2) * Box(c - a, d - b, hi - lo)
    for h in m.get("holes") or []:
        x, y = h["at"]
        if e:                                               # into the end face: at = [along the end, across the width]
            deep, n = h.get("depth_mm") or 3 * h["d"], {"u-": (1, 0), "u+": (-1, 0), "v-": (0, 1), "v+": (0, -1)}[e]
            at = {"u-": (a, x), "u+": (c, x), "v-": (x, b), "v+": (x, d)}[e]
            body = body - Plane(origin=(at[0], at[1], side * y), z_dir=(n[0], n[1], 0)) * Pos(0, 0, deep / 2 - 0.5) * Cylinder(h["d"] / 2, deep + 1)
        else:
            body = body - Pos(x, y, 0) * Cylinder(h["d"] / 2, W + 2 * rise + 2)
for ring, deep in zip(p.get("grooves") or [], p.get("groove_deep_mm") or []):   # a cable's groove, flush under the +w face
    a, b = sorted((side * (W / 2 - deep), side * (W / 2 + 50)))
    body = body - slab(face(ring), a, b)
where = {"XZ": ((1, 0, 0), (0, -1, 0)), "YZ": ((0, 1, 0), (1, 0, 0)), "XY": ((1, 0, 0), (0, 0, 1))}[p["plane"]]
body = Plane(origin=tuple(p["origin_mm"]), x_dir=where[0], z_dir=where[1]) * body
got = body.solids() if hasattr(body, "solids") else [body]
assert len(got) == 1, f"the part came out as {len(got)} pieces"
parts = {p["id"]: got[0]}
