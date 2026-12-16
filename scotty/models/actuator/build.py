"""The actuator, every part its own solid, from the back face at z = 0 up to the output. A build_cad script:
scotty/models/actuator/__init__.py works out every size and hands it over as params (mm, degrees nowhere: radians).

Turned parts are stacks of rings, the gears are the tooth outlines size.py stressed (the fillet and the involute, each a
spline through points on it), a carrier is a drum with a pocket for each planet, and the motor's parts are drawn by the
motor model's own script and moved into place. No fillets, chamfers, seals, wires or encoder; the threads of the mounting
holes are not cut: each hole is its screw's size.
"""
from math import cos, pi, sin
from pathlib import Path

from build123d import *

p = params


def tube(ro, ri, h, z, x=0.0, y=0.0):
    s = Pos(x, y, z + h / 2) * Cylinder(ro, h)
    return s - Pos(x, y, z + h / 2) * Cylinder(ri, h) if ri > 0 else s


def rod(r, h, z, x, y, over=0.0):
    return Pos(x, y, z + h / 2) * Cylinder(r, h + 2 * over)


def turned(name, extra=()):
    x, y = p["at"].get(name, (0.0, 0.0))
    s = None
    for q in p["turned"].get(name, []):
        s = tube(*q, x, y) if s is None else s + tube(*q, x, y)
    for e in extra:
        s = e if s is None else s + e
    for r, h, z, hx, hy in p["holes"].get(name, []):
        s -= rod(r, h, z, hx, hy, 0.001)
    return s


def outline(g):
    """The gear's toothed outline as a face, its teeth from the two sides in params, turned into mesh."""
    z, inside, edges, first = g["z"], g.get("inside"), [], None
    runs = p["teeth"][g["teeth"]]                                    # the side's curves, root to tip (a ring's: tip to root)
    pt = lambda r, a: Vector(r * cos(a), r * sin(a))
    last = None
    for k in range(z):
        c = g["turn"] + 2 * pi * k / z
        up = [[pt(r, c - h) for r, h in run] for run in runs]
        down = [[pt(r, c + h) for r, h in run][::-1] for run in runs][::-1]
        r0, rt = runs[0][0][0], runs[-1][-1][0]
        if last is not None:                                          # the round between this tooth and the one before
            edges.append(ThreePointArc(last, pt(r0, c - pi / z), up[0][0]))
        first = first or up[0][0]
        edges += [Spline(*q) for q in up] + [ThreePointArc(up[-1][-1], pt(rt, c), down[0][0])] + [Spline(*q) for q in down]
        last = down[-1][-1]
    edges.append(ThreePointArc(last, pt(runs[0][0][0], g["turn"] - pi / z), first))
    return Face(Wire(edges))


def gear(g, solid=False):
    f, at = outline(g), Pos(g["x"], g["y"], g["z0"])
    if g.get("inside"):
        return at * (Pos(0, 0, g["b"] / 2) * Cylinder(g["bore"], g["b"]) - extrude(f, g["b"]))
    s = at * extrude(f, g["b"])
    return s if solid or g["bore"] <= 0 else s - rod(g["bore"], g["b"], g["z0"], g["x"], g["y"], 0.001)


gears = {g["id"]: g for g in p["gear"]}


def carrier(name):
    c = p["cages"][name]
    s = rod(c["r"], c["h"], c["z0"], 0, 0) - rod(c["bore"], c["zg"] + c["zh"] - c["z0"], c["z0"], 0, 0)
    for k in range(c["n"]):                                         # a pocket the planet goes into from outside
        a = 2 * pi * k / c["n"]
        s -= rod(c["pocket"], c["zh"], c["zg"], c["a"] * cos(a), c["a"] * sin(a))
        s -= Rot(0, 0, 360 * k / c["n"]) * Pos(c["a"] + c["r"], 0, c["zg"] + c["zh"] / 2) * Box(2 * c["r"], 2 * c["pocket"], c["zh"])
    for q, (x, y) in p["at"].items():
        if q.startswith(f"pin{name[7:]}_"):
            r, _, h, z = p["turned"][q][0]
            s -= rod(r, h, z, x, y)
    if "spline" in c:
        s -= gear(gears[c["spline"]], True)
    return turned(name, [s])


made = dict(params=p["motor"])                                      # the motor model draws its own parts
script = Path(__file__).parent.parent / "motor" / "build.py"
exec(compile(script.read_text(encoding="utf-8"), str(script), "exec"), made)

parts = {}
for name in p["order"]:
    if name in made["parts"] and name not in p["turned"]:
        parts[name] = Pos(0, 0, p["motor_z"]) * made["parts"][name]
    elif name in gears:
        parts[name] = gear(gears[name])
    elif name in p["cages"]:
        parts[name] = carrier(name)
    else:
        parts[name] = turned(name, [rod(r, h, z, x, y) for r, h, z, x, y in p["bosses"]] if name == "housing_back" else ())
