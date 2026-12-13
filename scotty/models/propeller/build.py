"""The propeller as one solid: each blade lofted through its airfoil sections, fused to a hub, the bore cut through.
A build_cad script: scotty/models/propeller/__init__.py sizes the blade and hands the sections over as params.

The rotor turns counter-clockwise seen from above and pushes air down (thrust along +Z). Blade one runs along +X with
its leading edge toward +Y. Simplifications: a straight stacking axis (no sweep, no rake), a square tip, no fillet where
the blade meets the hub, and the root section carried unchanged from the hub's surface inward to root_mm.
"""
import math

from build123d import *

p = params


def outline(r, pitch_deg, pts):
    """A section's closed wire in the plane x = r: chord toward -Y, pitched nose-up about the stacking axis."""
    c, s = math.cos(math.radians(pitch_deg)), math.sin(math.radians(pitch_deg))
    at = [(r, -x * c - y * s, -x * s + y * c) for x, y in pts]
    return Face(Wire([Spline(*at), Line(at[-1], at[0])]))


stations, sections = p["stations"], p["sections"]
faces = [outline(p["root_mm"], stations[0][2], sections[0])]
faces += [outline(st[0], st[2], pts) for st, pts in zip(stations, sections)]
blade = loft(faces)
h = p["hub_height_mm"]
prop = Pos(0, 0, p["hub_z_mm"]) * Cylinder(p["hub_diameter_mm"] / 2, h)
for k in range(int(p["blades"])):
    prop += blade.rotate(Axis.Z, 360 * k / p["blades"])
prop -= Pos(0, 0, p["hub_z_mm"]) * Cylinder(p["bore_mm"] / 2, h + 2)
parts = {"propeller": prop}
