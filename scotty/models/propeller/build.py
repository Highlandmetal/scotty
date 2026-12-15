"""The propeller as one solid: each blade lofted through its airfoil sections, fused to a hub, the bore cut through.
A build_cad script: scotty/models/propeller/__init__.py sizes the blade and hands the sections over as params.

The rotor turns counter-clockwise seen from above and pushes air down (thrust along +Z). Blade one runs along +X with
its leading edge toward +Y. Simplifications: a straight stacking axis (no sweep, no rake), a square tip, no fillet where
the blade meets the hub, and the root section carried unchanged from the hub's surface inward to root_mm.
"""
import math

from build123d import *

p = params


def outline(r, pitch_deg, pts, turn):
    """A section's closed wire in the plane x = r, turned about Z by turn (radians) to its blade's place: chord toward
    -Y, pitched nose-up about the stacking axis."""
    c, s = math.cos(math.radians(pitch_deg)), math.sin(math.radians(pitch_deg))
    ct, st = math.cos(turn), math.sin(turn)
    at = [(r * ct - y1 * st, r * st + y1 * ct, z1) for y1, z1 in ((-x * c - y * s, -x * s + y * c) for x, y in pts)]
    return Face(Wire([Spline(*at), Line(at[-1], at[0])]))


def blade(turn):
    """One blade lofted where it sits. A blade lofted once and turned as a solid left the tip of every blade at 120
    degrees open in the mesh (some 350 unshared edges on any 3-blade propeller: 2 and 4 blades turn exactly)."""
    faces = [outline(p["root_mm"], stations[0][2], sections[0], turn)]
    return loft(faces + [outline(st[0], st[2], pts, turn) for st, pts in zip(stations, sections)])


stations, sections = p["stations"], p["sections"]
h = p["hub_height_mm"]
prop = Pos(0, 0, p["hub_z_mm"]) * Cylinder(p["hub_diameter_mm"] / 2, h)
for k in range(int(p["blades"])):
    prop += blade(2 * math.pi * k / p["blades"])
prop -= Pos(0, 0, p["hub_z_mm"]) * Cylinder(p["bore_mm"] / 2, h + 2)
parts = {"propeller": prop}
