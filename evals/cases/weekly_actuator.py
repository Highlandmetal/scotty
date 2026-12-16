"""A plain sound knee actuator for test_weekly.py: an outrunner motor, two planetary stages of 18/27/72 teeth (25:1),
every part a solid on one axis (z, mm). Tooth flanks are straight lines: it is for the grader, not for cutting."""
from build123d import *
from math import cos, pi, sin

D, STACK, SHAFT = (100.0, 20.0, 12.0)                     # test_weekly.py puts the motor model's own sizes here


def toothed(z, m, inside=False):
    ri, ro = (m * z / 2 - m, m * z / 2 + 1.25 * m) if inside else (m * z / 2 - 1.25 * m, m * z / 2 + m)
    pts = []
    for k in range(z):
        for r, a in ((ri, -.33), (ro, -.09), (ro, .09), (ri, .33)):
            t = 2 * pi * (k + a) / z
            pts.append((r * cos(t), r * sin(t)))
    return make_face(Polyline(*pts, close=True))


def tube(ro, ri, z0, z1, x=0.0, y=0.0):
    s = Pos(x, y, (z0 + z1) / 2) * Cylinder(ro, z1 - z0)
    return s - Pos(x, y, (z0 + z1) / 2) * Cylinder(ri, z1 - z0) if ri else s


def stage(n, z0, m, b, bore):
    """Sun, three planets, ring and the carrier above them."""
    out, r = {}, m * 45 / 2
    out[f"sun{n}"] = extrude(Pos(0, 0, z0) * toothed(18, m * 0.995), b) - Pos(0, 0, z0 + b / 2) * Cylinder(bore, b)
    for i in range(3):
        t = 2 * pi * i / 3
        out[f"planet{n}{i}"] = extrude(Pos(r * cos(t), r * sin(t), z0) * toothed(27, m * 0.995), b) - Pos(r * cos(t), r * sin(t), z0 + b / 2) * Cylinder(m * 5, b)
    out[f"ring{n}"] = tube(52, 0, z0, z0 + b) - extrude(Pos(0, 0, z0) * toothed(72, m, True), b)
    c = tube(r + m * 8, 0, z0 + b + 0.5, z0 + b + 5.5)
    for i in range(3):
        t = 2 * pi * i / 3
        c += tube(m * 5, 0, z0, z0 + b + 1, r * cos(t), r * sin(t))
    out[f"carrier{n}"] = c
    return out


z1 = STACK + 16                                                   # over the motor
parts = {"stator": tube(D / 2 - 6, 20, 8, 8 + STACK), "rotor": tube(D / 2, D / 2 - 5, 6, 10 + STACK) + tube(D / 2, SHAFT / 2, 10 + STACK, 12 + STACK),
         "shaft": tube(SHAFT / 2, 0, 2, z1 + 10)}
one = stage(1, z1, 0.9, 10, SHAFT / 2)
top = z1 + 46
two = stage(2, z1 + 17, 1.25, 15, 5)
two["carrier2"] += tube(22, 0, z1 + 37, z1 + 46)
one["carrier1"] += tube(5, 0, z1 + 15, z1 + 32)
parts.update(one, **two)
parts["bearing"] = tube(30, 22, z1 + 38.5, top)                   # carries the output; the two below carry the rotor
parts["bearing_back"] = tube(11, SHAFT / 2, 2, 8)
parts["bearing_front"] = tube(24, SHAFT / 2, STACK + 12, STACK + 15)
parts["output"] = tube(30, 0, top, top + 5)
parts["board"] = tube(30, 20, 2, 4)
parts["housing"] = (tube(56, 52, 0, top) + tube(52, SHAFT / 2 + 1, 0, 2) + tube(20, 11, 0, STACK + 8) + tube(52, 24, STACK + 12.5, STACK + 15)
                    + tube(52, 30, z1 + 38.5, top))
