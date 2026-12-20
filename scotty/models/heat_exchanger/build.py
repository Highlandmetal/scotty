"""The heat exchanger as one printed block: a field part (scotty/fields.py). A build_cad script:
scotty/models/heat_exchanger/__init__.py sizes the core and hands it over as params.

The recipe, in the order it is built:
  1. the gyroid surface that keeps the two waters apart, and the cube it lives in
  2. each water: its side of the gyroid, a funnel on two opposite faces, a bore through each funnel
  3. each water kept a wall away from the other's funnels (this closes its channels on the faces it does not use),
     and any pocket of it that no port reaches filled in, so no powder is trapped
  4. the metal: everything within a skin of the water, plus a boss round each bore with a keel down to the build plate
  5. the water taken back out

Hot water runs along X, cold along Y, and the part prints Z up. Printing rules are drawn as shape, not left to the
printer's supports: the funnels are 45 degrees so their roofs carry themselves; above the core each channel ends in
a 45 degree tent over its own outline (no flat lid over a channel), and the lid is solid above that; each boss has a
keel down to the build plate; each bore has two 45 degree flats for a roof, inside the circle the drill clears; the
core is square at the plate, with no undercut.
"""
import math

import fields as F
import numpy as np
from scipy import ndimage

p = globals()["params"]                                  # cad.build puts params in the script's globals
half, t, skin, r = p["core_mm"] / 2, p["wall_mm"], p["skin_mm"], p["bore_mm"] / 2
mouth = half - max(1.5, skin)                            # half-width of a funnel where it meets the core
funnel = mouth - r / math.sqrt(2)                        # its length: 45 degrees down to a square inside the bore
reach = half + funnel + p["boss_len_mm"]                 # centre to port face
inner = half + min(funnel - 1, max(mouth - r, 0))        # where a bore starts: the funnel is still as wide, so no lip hangs
rise = p["rise_mm"]                                      # height over the core in which the channels' tents close
bottom, top = -half - skin, half + rise + skin
g = F.Grid((-reach, -reach, bottom), (reach, reach, top), p["voxel_mm"])


def along(axis, u, v, w=0.0):
    """A point or direction given along the flow (u), across it (v) and up (w), for flow along X (0) or Y (1)."""
    return (u, v, w) if axis == 0 else (v, u, w)


def ports(axis):
    """For the water flowing along this axis: (funnels, bores, bosses with their keels), both ends."""
    funnels, bores, metal = [], [], []
    for s in (1, -1):
        sides = [F.halfspace(g, along(axis, s * half, a * mouth, b * mouth), along(axis, s, a, b))
                 for a, b in ((1, 0), (-1, 0), (0, 1), (0, -1))]
        funnels.append(F.intersect(*sides, F.halfspace(g, along(axis, s * (half - g.h / 2), 0), along(axis, -s, 0)),   # (into the core:
                                   F.halfspace(g, along(axis, s * (half + funnel + 0.5), 0), along(axis, s, 0))))   # two that only touch leave a film)
        bores.append(F.intersect(F.cylinder(g, along(axis, s * inner, 0), along(axis, s * (reach + 2), 0), r),
                                 *(F.halfspace(g, along(axis, 0, 0, p["roof_mm"]), along(axis, 0, c, 1)) for c in (1, -1))))
        R, a, b = p["boss_mm"] / 2, along(axis, s * min(inner, half + funnel - 2), 0), along(axis, s * reach, 0)
        span = [F.halfspace(g, a, along(axis, -s, 0)), F.halfspace(g, b, along(axis, s, 0))]
        keel = F.intersect(*span, F.halfspace(g, (0, 0, -R / math.sqrt(2)), (0, 0, 1)),             # a teardrop's point
                           *(F.halfspace(g, along(axis, 0, c * R / math.sqrt(2), -R / math.sqrt(2)), along(axis, 0, c, -1))
                             for c in (1, -1)))
        web = F.intersect(*span, F.halfspace(g, (0, 0, 0), (0, 0, 1)),                              # and a web under it
                          *(F.halfspace(g, along(axis, 0, c * skin / 2), along(axis, 0, c)) for c in (1, -1)))
        metal += [F.cylinder(g, a, b, R), keel, web]
    return F.union(*funnels), F.union(*bores), F.union(*metal)


core = F.box(g, (-half, -half, -half), (half, half, half + rise), square=True)   # square: the skin has no undercut at the plate
between = F.gyroid(g, p["cell_mm"], band=t / 2 + 2 * g.h, lo=(-half - 1, -half - 1, -half - 1), hi=(half + 1, half + 1, top))
layer = between[:, :, int(round((half - g.lo[2]) / g.h))]                        # the pattern where the core stops
fine = ndimage.zoom(layer, [4 - 3 / n for n in layer.shape], order=1)           # (four times finer, for the distances)
inside = lambda s, fine=fine: ndimage.distance_transform_edt(s * fine > t / 2)[::4, ::4] * g.h / 4
flat = np.where(np.abs(layer) > t / 2, np.sign(layer) * (t / 2 + np.minimum(np.maximum(inside(1), inside(-1)), rise)), layer)
between = np.where(g.z > half, flat[:, :, None].astype(between.dtype), between)  # the distance to its outline there, carried up,
shut = np.maximum(g.z - half, 0)                                                 # losing its height in width: a tent
del layer, fine, flat
hot_funnels, hot_bores, hot_metal = ports(0)
cold_funnels, cold_bores, cold_metal = ports(1)
hot = F.union(F.intersect(t / 2 - between + shut, core), hot_funnels, hot_bores)     # one side of the gyroid, half a wall back
cold = F.union(F.intersect(t / 2 + between + shut, core), cold_funnels, cold_bores)  # the other side
del between
hot, cold = (F.subtract(hot, F.offset(F.union(cold_funnels, cold_bores), t)),
             F.subtract(cold, F.offset(F.union(hot_funnels, hot_bores), t)))
hot, filled_hot = F.joined(hot, hot_bores, g.h)
cold, filled_cold = F.joined(cold, cold_bores, g.h)
del hot_funnels, hot_bores, cold_funnels, cold_bores
water = F.union(hot, cold)
block = F.box(g, (-reach, -reach, bottom), (reach, reach, top))
body = F.box(g, (-half - skin, -half - skin, bottom), (half + skin, half + skin, top), square=True)
shell = F.intersect(F.union(F.offset(water, skin), body, hot_metal, cold_metal), block)   # the block with nothing hollowed
metal = F.subtract(shell, water)
metal[np.abs(metal) < 0.01 * g.h] = -0.01 * g.h          # a surface exactly on a grid point would leave empty pockets
air, filled = F.joined(-metal, -shell, g.h)              # and any space with no way out, where powder would stay, is filled
metal = -air
del hot_metal, cold_metal


def outside():
    """The block's outside as plain solids, for a STEP file a drawing or an assembly can use: the body, and at each
    port a funnel, a boss with its keel and web, and the bore. Sharp where the print is rounded by its skin, and solid
    where the lattice and the water are. Returned without and with the bores, the first to check against the field."""
    import build123d as bd
    R, a, x1 = p["boss_mm"] / 2, min(inner, half + funnel - 2), half + funnel + 0.5 + skin
    m0 = mouth + skin * math.sqrt(2)                     # a funnel's skin, half-width where it leaves the core's face
    low = bd.Align.MIN
    port = [bd.loft([bd.Plane.YZ.offset(half) * bd.Rectangle(2 * m0, 2 * m0),
                     bd.Plane.YZ.offset(x1) * bd.Rectangle(2 * (m0 - x1 + half), 2 * (m0 - x1 + half))]),
            bd.Pos(a, 0, 0) * bd.Rot(0, 90, 0) * bd.Cylinder(max(R, r + skin), reach - a, align=(bd.Align.CENTER, bd.Align.CENTER, low)),
            bd.extrude(bd.Plane.YZ.offset(a) * bd.Polygon((-R / math.sqrt(2), -R / math.sqrt(2)), (0, -R * math.sqrt(2)),
                                                          (R / math.sqrt(2), -R / math.sqrt(2)), align=None), reach - a, dir=(1, 0, 0)),
            bd.Pos(a, 0, bottom) * bd.Box(reach - a, skin, -bottom, align=(low, bd.Align.CENTER, low))]
    bore = bd.Pos(inner, 0, 0) * bd.Rot(0, 90, 0) * bd.Cylinder(r, reach - inner,
                                                                             align=(bd.Align.CENTER, bd.Align.CENTER, low))
    solid = bd.Pos(0, 0, bottom) * bd.Box(2 * (half + skin), 2 * (half + skin), top - bottom,
                                           align=(bd.Align.CENTER, bd.Align.CENTER, low))
    for turn in (0, 90, 180, 270):
        solid = solid + [bd.Rot(0, 0, turn) * s for s in port]
    solid = solid & bd.Pos(0, 0, bottom) * bd.Box(2 * reach, 2 * reach, top - bottom, align=(bd.Align.CENTER, bd.Align.CENTER, low))
    return solid, solid - [bd.Rot(0, 0, turn) * bore for turn in (0, 90, 180, 270)]


part = F.mesh(g, metal)
air = np.asarray(metal) >= 0
off_axis = np.minimum(np.hypot(g.y, g.z) + 0 * g.x, np.hypot(g.x, g.z) + 0 * g.y)
air[(off_axis < r + g.h) & (np.maximum(np.abs(g.x), np.abs(g.y)) > reach - 1)] = False    # the ports stopped, to count hollows
lab, _ = ndimage.label(air)
hollows = F.pieces(air & (lab != lab[0, 0, 0]), g.h)     # every space in the metal that is not the room round the block
del air, off_axis, lab
solid = F.pieces(np.asarray(metal) < 0, g.h)
hangs = F.unsupported(np.asarray(metal) < 0, g.h)        # metal that starts in mid-air
patches = F.pieces(hangs, g.h)                           # (each a layer thick: volume / h is its area)
full = len(part.tris)
part = F.lighter(g, metal, part, within=0.06 * t)       # the print file: fewer triangles, each face within 6 % of a wall
facts = dict(closed=part.closed(), triangles=len(part.tris), triangles_meshed=full, thinned_moved_mm=round(part.moved, 4),
             voxel_mm=g.h, grid_points=g.points,
             metal_pieces=len(solid), hollows=len(hollows), hollow_cm3=[round(v / 1000, 2) for v in hollows[:4]],
             pockets_filled_mm3=round(filled_hot + filled_cold + filled, 2), wall_min_mm=round(F.gap(hot, cold), 3),
             unsupported_mm2=round(float(hangs.sum()) * g.h ** 2, 1), unsupported_patch_mm2=round(max(patches, default=0) / g.h, 2))
plain, part.outside = outside()
corners, _ = plain.tessellate(0.2)
facts.update(outside_off_mm=round(float(np.abs(F.reads(g, shell, [tuple(v) for v in corners])).max()), 2),
             outside_volume=round(plain.volume / (float(np.clip(0.5 - shell / g.h, 0, 1).sum(dtype=float)) * g.h ** 3), 4))
parts = {"heat_exchanger": part}
