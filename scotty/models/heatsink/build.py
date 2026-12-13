"""The heat sink as one solid: the comb-shaped section (base and fins) drawn once and pushed along the fins.
A build_cad script: scotty/models/heatsink/__init__.py picks the fins and hands them over as params.

The mounting face is z = 0, the fins stand along +Z, run along Y (the way the air flows) and are spaced across X, the
outer two flush with the base's edges. Simplifications: square corners, no fillet at the fin roots, no mounting holes.
"""
from build123d import *

p = params
W, L, tb, n, t, H = (p[k] for k in ("width_mm", "length_mm", "base_mm", "fins", "fin_mm", "fin_height_mm"))
gap = (W - n * t) / (n - 1)
pts = [(-W / 2, 0), (W / 2, 0)]                          # the section in X-Z, anticlockwise from the base's left corner
for i in reversed(range(n)):
    x = -W / 2 + i * (t + gap)
    pts += [(x + t, tb), (x + t, tb + H), (x, tb + H), (x, tb)]
pts = pts[:2] + pts[3:-1]                                # the outer fins' outside faces run straight on from the base's edges
parts = {"heatsink": Pos(0, L / 2, 0) * extrude(Plane.XZ * Polygon(*pts, align=None), L)}
