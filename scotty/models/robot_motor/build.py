"""The robot motor as eight parts, and its drive, about the Z axis, the stack centred on z = 0, the base down. A build_cad script:
search.py sizes the motor on its own magnetic field and __init__.py hands over every dimension (params, mm).

The iron's outline is the field's: the ring is thick between the magnets, where the flux turns, and thin behind their
middles; the stator's bore is scalloped the same way behind the teeth; the teeth are as wide at each radius as the flux
there. Points on those outlines are joined by a smooth closed curve.

Simplifications: each coil is one solid block round its tooth, not wire; magnets are blocks with arcs concentric with the
motor; no fillets or thread; the board is its outline and one block for what stands on it; the parts that are glued (magnets to ring, ring to bell, stator to base)
touch.
"""
from math import asin, atan2, cos, hypot, pi, sin, sqrt, tan

from build123d import *

p = params
L, n, poles = p["stack"], int(p["slots"]), int(p["poles"])


def at(r, a):
    return (r * cos(a), r * sin(a))


def tube(ro, ri, h, z0):
    return Pos(0, 0, z0 + h / 2) * (Cylinder(ro, h) - Cylinder(ri, h + 1))


def wavy(r, y, sign, k):
    """A closed smooth curve r + sign y(angle): y runs over half of each of k periods, mirrored. One curve a period, square to
    the radius where they meet: a single curve round the whole motor has more points than the CAD kernel measures well."""
    y = y[::4]                                                    # 9 of the 33: the curve between them is smooth
    m, edges = len(y) - 1, []
    for i in range(k):
        a = [2 * pi * (i + q / 2 / m) / k for q in range(2 * m + 1)]
        pts = [at(r + sign * y[q if q <= m else 2 * m - q], x) for q, x in enumerate(a)]
        edges.append(Spline(*pts, tangents=[(-sin(x), cos(x)) for x in (a[0], a[-1])]))
    return Wire(edges)


def bends(pts, r):
    """A line through these points with its corners turned at radius r."""
    pts = [Vector(*q) for q in pts]
    here, edges = pts[0], []
    for a, b, c in zip(pts, pts[1:], pts[2:]):
        u, v = (b - a).normalized(), (c - b).normalized()
        half = u.get_angle(v) * pi / 360
        t, d = r * tan(half), (v - u).normalized()
        edges += [Line(here, b - u * t), ThreePointArc(b - u * t, b + d * (r / cos(half) - r), b + v * t)]
        here = b + v * t
    return Wire(edges + [Line(here, pts[-1])])


def slab(outer, inner, h, z0):
    f = Face(outer, [inner]) if inner else Face(outer)
    return Pos(0, 0, z0) * extrude(f, h, dir=(0, 0, 1))


def web(a, c, w, r, at=0, boss=0):
    """A web along +x from a tube of radius a to a ring's inside at c, w thick, its corners filleted at r where a mill turns, round a screw's boss
    at at. The end fillets run 0.12 mm into the round walls: a true tangent leaves the CAD kernel a sliver."""
    a, c, h, y = a - 0.12, c + 0.12, w / 2, w / 2 + r
    mid = lambda o, p, q: (lambda m: (o[0] + m[0] * r / hypot(*m), o[1] + m[1] * r / hypot(*m)))((p[0] + q[0] - 2 * o[0], p[1] + q[1] - 2 * o[1]))
    xa, xc = sqrt((a + r) ** 2 - y * y), sqrt((c - r) ** 2 - y * y)
    qa, qc = (xa * a / (a + r), y * a / (a + r)), (xc * c / (c - r), y * c / (c - r))
    top = [(qa[0] - 0.2, qa[1]), qa, ((xa, h), mid((xa, y), qa, (xa, h)))]
    if boss:
        dx = sqrt((boss + r) ** 2 - y * y)
        p0, p1 = (at - dx * boss / (boss + r), y * boss / (boss + r)), (at + dx * boss / (boss + r), y * boss / (boss + r))
        top += [(at - dx, h), (p0, mid((at - dx, y), (at - dx, h), p0)), (p1, (at, boss)), ((at + dx, h), mid((at + dx, y), p1, (at + dx, h)))]
    top += [(xc, h), (qc, mid((xc, y), (xc, h), qc)), (qc[0] + 0.2, qc[1])]
    flat = [t if isinstance(t[0], tuple) else (t, None) for t in top]
    pts = [q for q, _ in flat]
    edges = [ThreePointArc(u, m, v) if m else Line(u, v) for u, (v, m) in zip(pts, flat[1:])]
    under = [e.mirror(Plane.XZ) for e in edges]
    lip = lambda q: Line((q[0], q[1]), (q[0], -q[1]))
    return Face(Wire([*edges, *under, lip(pts[0]), lip(pts[-1])]))


def windows(r0, r1, k, h, z0, share):
    """k openings between two radii, taking this share of the ring there."""
    a = pi / k * min(0.9, share)
    r0 = max(r0, 1.8 / a)                                          # no narrower than a 3 mm end mill turns in
    f = Face(Wire([ThreePointArc(at(r1, -a), at(r1, 0), at(r1, a)), Line(at(r1, a), at(r0, a)), ThreePointArc(at(r0, a), at(r0, 0), at(r0, -a)), Line(at(r0, -a), at(r1, -a))]))
    f = Pos(0, 0, 0) * fillet(f.vertices(), 1.56)
    return [Rot(0, 0, 360 * i / k) * Pos(0, 0, z0 - 1) * extrude(f, h + 2, dir=(0, 0, 1)) for i in range(k)]


# ---- stator: one closed outline outside (teeth and shoes), the field's scallops inside
ro, ra, rb, w = p["ro"], p["ra"], p["rb"], p["tooth"]
half = pi / n - p["open"] / 2 / ro
out = []
for t in range(n):
    c = 2 * pi * t / n
    right = [at(rb + (ra - rb) * q / (len(w) - 1), asin(v / 2 / (rb + (ra - rb) * q / (len(w) - 1)))) for q, v in enumerate(w)]
    edge = right + [at(ra + (ro - ra) * 0.35, half), at(ro, half)]                   # the shoe's underside slopes up to its lip
    side = [(hypot(x, y), atan2(y, x)) for x, y in edge]
    out += [at(r, c - a) for r, a in side] + [at(ro, c - half + 2 * half * q / 8) for q in range(1, 8)] + [at(r, c + a) for r, a in reversed(side)]
stator = slab(Wire(Polyline(*out, close=True)), wavy(rb, p["yoke"], -1, n), L, -L / 2)

# ---- a coil on every tooth: the slot's two sides and the end turns over the tooth, clear of its neighbour
coat, coil, end = p["coat"], p["coil"], p["end"]
coils = []
for t in range(n):
    inner, outer = [], []
    for q, v in enumerate(w):
        r = rb + coat + (ra - rb - 2 * coat) * q / (len(w) - 1)
        inner.append((r, v / 2 + coat))
        outer.append((r, min(v / 2 + coat + coil, r * sin(pi / n) - 0.05)))
    f = Wire(Polyline(*[(r, y) for r, y in outer], *[(r, -y) for r, y in reversed(outer)], close=True))
    g = Wire(Polyline(*[(r, y) for r, y in inner], *[(r, -y) for r, y in reversed(inner)], close=True))
    block = extrude(Face(f), L + 2 * end, dir=(0, 0, 1)) - Pos(0, 0, end - coat) * extrude(Face(g), L + 2 * coat, dir=(0, 0, 1))
    coils.append(Rot(0, 0, 360 * t / n) * Pos(0, 0, -L / 2 - end) * block)
winding = Compound(children=[s for c in coils for s in c.solids()])

# ---- rotor: magnets, the field-shaped ring, the bell
rg, rm, glue = p["rg"], p["rm"], 0.02
blocks = []
pole = 2 * pi / poles
for k in range(poles):
    spans = [(-p["arc"] / 2, p["arc"] / 2)] + ([(p["arc"] / 2, 1 - p["arc"] / 2)] if p["halbach"] else [])
    for a, b in spans:
        a, b = a * pole + glue / 2 / rg, b * pole - glue / 2 / rg
        f = Face(Wire(Polyline(*[at(rm, a + (b - a) * q / 6) for q in range(7)], *[at(rg, b - (b - a) * q / 6) for q in range(7)], close=True)))
        blocks.append(Rot(0, 0, 360 * k / poles) * Pos(0, 0, -L / 2) * extrude(f, L, dir=(0, 0, 1)))
magnets = Compound(children=[s for b in blocks for s in b.solids()])
back_iron = slab(wavy(rm, p["ring"], 1, poles), Wire(CenterArc((0, 0), rm, 0, 360)), p["ring_h"], -p["ring_h"] / 2)

shaft_r, top = p["d_sh"] / 2, p["zc"] + p["cap"]
z0 = p["ring_h"] / 2
bell = tube(p["skirt_o"], p["skirt_i"], top - z0, z0) + tube(p["skirt_i"] + 0.01, p["hub"] - 0.01, p["cap"], p["zc"]) + tube(p["hub"], shaft_r, p["hub_h"], p["zc"])
for x in windows(p["hub"] + 1.5, p["skirt_i"] - 1.5, 6, p["cap"], p["zc"], p["bell_open"]):
    bell -= x

# ---- base: the carrier inside the stator, a plate, the bearing tube
zb, plate = p["zb"], p["plate"]
fit = p["ri"] - 0.02                                               # the joint to the stator: a line, not a clash
back = p.get("back")
if back:                                                            # a flat back: bearing tube and ring, a web through each screw's boss
    lo = back["low"]
    base = tube(fit, p["ri"] - p["wall"], L / 2 - lo, lo) + tube(p["tube"], p["bear_od"] / 2, p["tall"], lo)
    base += [Rot(0, 0, 360 * i / back["n"]) * Pos(0, 0, lo) * extrude(web(p["tube"], p["ri"] - p["wall"], back["web"], 1.56, back["circle"] / 2, back["boss"]), L / 2 - lo, dir=(0, 0, 1)) for i in range(back["n"])]
    if fin := back.get("fins"):                                      # cooling webs between them, free at their inner ends
        blade = web(fin["a"] - 1.2, p["ri"] - p["wall"], p["wall"], 1.56) & Pos((fin["a"] + p["ri"] + 1) / 2, 0) * Rectangle(p["ri"] + 1 - fin["a"], 40)
        step = 360 / back["n"] / (fin["k"] + 1)
        base += [Rot(0, 0, 360 * i / back["n"] + step * j) * Pos(0, 0, lo) * extrude(blade, fin["h"], dir=(0, 0, 1)) for i in range(back["n"]) for j in range(1, fin["k"] + 1)]
    for i in range(back["n"]):
        base -= Rot(0, 0, 360 * i / back["n"]) * Pos(back["circle"] / 2, 0, lo + back["deep"] / 2 - 1) * Cylinder(back["drill"] / 2, back["deep"] + 2)
else:
    base = tube(fit, p["ri"] - p["wall"], L / 2 - zb, zb) + tube(fit, p["tube"] - 0.01, plate, zb - plate) + tube(p["tube"], p["bear_od"] / 2, p["tall"], zb - plate)
for x in [] if back else windows(p["tube"] + 1.5, p["ri"] - p["wall"] - 1.0, 4 if p["drive"] else 6, plate, zb - plate, p["base_open"]):
    base -= x
k = p["drive"]
low, high = zb - plate, zb - plate + p["tall"] - p["bear_w"]
foot, tip = low - (k["stub"] if k else 0), top + p["hub_h"] - p["cap"] + p.get("shaft_out", 0)
shaft = Pos(0, 0, (tip + foot) / 2) * (Cylinder(shaft_r, tip - foot) - Cylinder(shaft_r * p["bore"], 999))
bearings = tube(p["bear_od"] / 2, shaft_r, p["bear_w"], low) + tube(p["bear_od"] / 2, shaft_r, p["bear_w"], high)

parts = {"stator": stator, "winding": winding, "magnets": magnets, "back_iron": back_iron, "bell": bell, "base": base, "shaft": shaft, "bearings": bearings}

# ---- the drive: four stand-offs on arms at 45 degrees, clear of the four windows; the board with its sensor on the axis; the
# sensor's magnet on the shaft's end; a lead from a coil of each phase to its pad
if k:
    h, under, face = k["hole"], k["under"], k["z_pcb"]
    corners = [(sx * h, sy * h) for sx in (1, -1) for sy in (1, -1)]
    reach = hypot(h, h)
    for x, y in corners:
        arm = Rot(0, 0, atan2(y, x) * 180 / pi) * Pos((p["tube"] + reach) / 2, 0, under + plate / 2) * Box(reach - p["tube"], k["arm"], plate)
        base += arm + Pos(x, y, (under + plate + face) / 2) * Cylinder(k["boss"], under + plate - face)
    hole = lambda r, z0, z1: [Pos(x, y, (z0 + z1) / 2) * Cylinder(r, abs(z1 - z0)) for x, y in corners]
    for c in hole(1.025, face - 1, under + plate + 1):
        base -= c
    a, b = k["size"]
    board = Pos(0, 0, face - k["pcb"] / 2) * Box(a, b, k["pcb"]) + Pos(0, 0, face - k["pcb"] - k["behind"] / 2) * Box(a * 0.6, b * 0.75, k["behind"])      # its parts as one block of about their volume
    for c in hole(1.3, face + 1, face - k["pcb"] - 1):
        board -= c
    magnet = Pos(0, 0, k["z_magnet"] + k["magnet"][1] / 2) * Cylinder(k["magnet"][0] / 2, k["magnet"][1])
    r = k["lead_od"] / 2
    wires = []
    for run in k["leads"].values():
        line = bends(run, 1.5 * k["lead_od"])
        wires.append(sweep(Plane(origin=line @ 0, z_dir=line % 0) * Circle(r), path=line))
    leads = Compound(children=[s for w in wires for s in w.solids()])
    screws = Compound(children=[s for x, y in corners for s in (Pos(x, y, face - k["pcb"] + 2) * Cylinder(1.02, 4 + k["pcb"]) + Pos(x, y, face - k["pcb"] - 1.0) * Cylinder(2.25, 2.0)).solids()])
    parts |= {"base": base, "drive": board, "sense_magnet": magnet, "leads": leads, "screws": screws}

if back:                                                            # the back at z = 0
    parts = {q: Pos(0, 0, -back["low"]) * v for q, v in parts.items()}

# what verify() reads: each part's volume, unsound solids, and overlaps between parts that must not touch. The motor repeats,
# so one coil and the first pole's magnets stand for all of them
facts = {f"mm3_{k}": v.volume for k, v in parts.items()}
coil1, mag1 = coils[0], blocks[: 2 if p["halbach"] else 1]
near = lambda a, b: (a & b).volume if (a & b) else 0.0
facts["overlap_mm3"] = n * sum(near(coil1, x) for x in (stator, bell, base, coils[1])) + poles * sum(near(m, x) for m in mag1 for x in (back_iron, bell)) \
    + sum(near(a, b) for a, b in ((stator, base), (back_iron, bell), (base, bell), (bearings, base), (bearings, shaft), (bell, shaft), (base, shaft)))
if k:
    facts["overlap_mm3"] += sum(near(a, b) for a, b in ((leads, base), (leads, screws), (leads, stator), (board, base), (magnet, bearings), (magnet, board), (magnet, base), (screws, board), (base, stator))) + near(leads, winding)
facts["bad"] = float(sum(not x.is_valid for v in parts.values() for x in v.solids()))
