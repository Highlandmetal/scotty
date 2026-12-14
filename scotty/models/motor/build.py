"""The motor as eight parts about the Z axis, the stack centred on z = 0, the base down. A build_cad script:
scotty/models/motor/__init__.py sizes the motor and hands every dimension over as params (mm).

Simplifications: the winding is one solid ring round the teeth (end turns included), not wire; the magnets are plain
arc bars; the bell is a flat cap with six vents and a boss, the prop mount; the base is a disc with a stator carrier, a
bearing tube and four bosses underneath for the frame's bolts. The two mounts are as deep as their tapped holes, which
are not drawn. No shaft stub, clip, leads or fillets. size.py's volumes() repeats these shapes.
"""
from build123d import *

p = params
L, n, poles = p["stack"], int(p["slots"]), int(p["poles"])


def ring(ro, ri, h, z0):
    """A tube from z0 up."""
    return Pos(0, 0, z0 + h / 2) * (Cylinder(ro, h) - Cylinder(ri, h + 1))


def spoke(r0, r1, width, h, z0, k, of):
    """A radial bar from r0 to r1 at the k-th of `of` places."""
    return Rot(0, 0, 360 * k / of) * Pos((r0 + r1) / 2, 0, z0 + h / 2) * Box(r1 - r0, width, h)


# the teeth start inside the yoke's rim and end inside the shoes, so the stack is one solid
root = (p["rb"] ** 2 - (p["wt"] / 2) ** 2) ** 0.5 - 0.05
stator = ring(p["rb"], p["ri"], L, -L / 2) + ring(p["ro"], p["ra"], L, -L / 2)
for k in range(n):
    stator += spoke(root, p["ra"] + 0.05, p["wt"], L, -L / 2, k, n)
    stator -= spoke(p["ra"] - 0.5, p["ro"] + 0.5, p["open"], L + 1, -L / 2 - 0.5, k + 0.5, n)

winding = ring(p["ra"], p["rb"], L + 2 * p["coil"], -L / 2 - p["coil"]) - stator

magnets = ring(p["rm"], p["rg"], L, -L / 2)
for k in range(poles):
    magnets -= spoke(p["rg"] - 0.5, p["rm"] + 0.5, p["gap_w"], L + 1, -L / 2 - 0.5, k + 0.5, poles)

flux_ring = ring(p["rbo"], p["rm"], p["ring_h"], -L / 2 - 1)

shaft_r = p["d_sh"] / 2
bell = ring(p["rbo"], shaft_r, p["cap"], p["zc"]) + ring(p["r_boss"], shaft_r, p["boss"], p["zc"] + p["cap"])
for k in range(6):
    bell -= Rot(0, 0, 60 * k) * Pos(p["vent_r"], 0, p["zc"] + p["cap"] / 2) * Cylinder(p["vent"] / 2, p["cap"] + 1)

bear_r, tube_h = p["bear_od"] / 2, L / 2 - p["zb"]
base = ring(p["ro"], bear_r, p["base"], p["zb"] - p["base"])
if p["ri"] - p["wall"] > bear_r + p["wall"]:             # a carrier under the stator and a tube round the bearings
    base += ring(p["ri"], p["ri"] - p["wall"], tube_h, p["zb"]) + ring(bear_r + p["wall"], bear_r, tube_h, p["zb"])
else:
    base += ring(p["ri"], bear_r, tube_h, p["zb"])

for k in range(4 if p["mount"] > 0 else 0):              # the mount bosses under the plate, tapped for the frame's bolts
    base += Rot(0, 0, 45 + 90 * k) * Pos(p["mount_r"], 0, p["zb"] - p["base"] - p["mount"] / 2) * Cylinder(1.25 * p["bolt"], p["mount"])
shaft = Pos(0, 0, p["zb"] - p["base"] - p["mount"] + p["length"] / 2) * Cylinder(shaft_r, p["length"])
bearings = ring(bear_r, shaft_r, p["bear_w"], p["zb"] - p["base"]) + ring(bear_r, shaft_r, p["bear_w"], L / 2 - p["bear_w"])

parts = {"stator": stator, "winding": winding, "magnets": magnets, "flux_ring": flux_ring, "bell": bell, "base": base,
         "shaft": shaft, "bearings": bearings}
