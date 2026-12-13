"""The battery pack as up to three parts. A build_cad script: scotty/models/pack/__init__.py sizes it and hands the
layout over as params.

Round cells (li-ion): cells stand along Z in a square grid, one series group to a row (along X), rows stepped along Y.
cells = every cell as a plain cylinder; holders = two slabs, one at each end, with a hole for each cell; strips = on
each end a strip along every row (the parallel join, left out for one cell a row) and, above it, one link strip a cell
between two neighbouring rows, on alternate ends row by row (the series join).
Pouch cells (lipo, lihv): cells = the pouches as plain slabs stacked along Z; nothing else is drawn.
Not drawn: tabs, leads, the balance harness, the BMS, insulation, wrap, the case.
"""
from build123d import *

p = params
if p["kind"] == "pouch":
    t = p["cell_t"]
    parts = {"cells": Compound([Pos(0, 0, (k + 0.5) * t) * Box(p["cell_x"], p["cell_y"], t) for k in range(int(p["cells"]))])}
else:
    S, P, d, L, pitch = int(p["series"]), int(p["parallel"]), p["cell_d"], p["cell_l"], p["pitch"]
    w, t, hh = p["strip_w"], p["strip_t"], p["holder_h"]
    xs = [(j - (P - 1) / 2) * pitch for j in range(P)]
    ys = [(k - (S - 1) / 2) * pitch for k in range(S)]
    cells = [Pos(x, y, L / 2) * Cylinder(d / 2, L) for y in ys for x in xs]
    plate = Rectangle(p["size_x"], p["size_y"]) - [Pos(x, y) * Circle(d / 2 + p["clearance"]) for y in ys for x in xs]
    holder = extrude(plate, hh)
    strips, up = [], t if P > 1 else 0                   # the links sit on the row strips, or on the cells when there are none
    for z, sign in ((L, 1), (0, -1)):                    # the top end, then the bottom
        if P > 1:
            strips += [Pos(0, y, z + sign * t / 2) * Box((P - 1) * pitch + w, w, t) for y in ys]
        for k in range(S - 1):
            if (k % 2 == 0) == (sign == 1):              # rows 0-1 join on top, 1-2 underneath, and so on
                strips += [Pos(x, (ys[k] + ys[k + 1]) / 2, z + sign * (up + t / 2)) * Box(w, pitch + w, t) for x in xs]
    parts = {"cells": Compound(cells), "holders": Compound([holder, Pos(0, 0, L - hh) * holder])}
    if strips:
        parts["strips"] = Compound(strips)
