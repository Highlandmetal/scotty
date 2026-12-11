"""Runs inside Blender: build the design one part at a time, check what really touches, and render it in grey.

blender --background --factory-startup --python blender_assemble.py -- design.json out_dir [--no-render]

Parts are placed in the order they are listed, which is the build order. Each part needs "mesh" (an STL in assembly
coordinates, millimetres) or "box" ([x, y, z] size, for a stand-in), and may have "pos". Writes out_dir/assembly.json.
Faults are red in the pictures, stand-ins amber.
"""
import json
import sys
from pathlib import Path

import bmesh
import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

TOL = 0.15            # mm: closer than this is touching
CLASH_MM3 = 1.0       # shared volume below this is a touching face, not a clash
CLASH_MM = 0.3        # and one thinner than this, on average, is two meshes' chords across one curved face (slivers)
BOND_GAP = 0.5        # mm: a gap-filling paste bridges this (the speed jet's epoxy, EA 9394)
EDGE_STEP = 0.5       # mm between the points along an edge that gaps are measured from
THREAD_MM = 0.4      # a screw drawn without threads sits up to a thread's depth off its tapped hole (M2 0.22, M3 0.27, M4 0.38)
BONDS = ("bond", "glue", "epoxy")
LEAD_C = 105.0        # a lead's insulation rating unless it says (PVC hook-up wire; silicone is 150-200 C)
HOT_MM = 10.0         # a lead this close to a part hotter than its rating is cooked
END_MM = 3.0          # a lead's ends sit in their pads: no through-part check this near them
GREY, RED, AMBER, WIRE = (0.72, 0.72, 0.74, 1), (0.9, 0.12, 0.08, 1), (0.95, 0.6, 0.1, 1), (0.2, 0.45, 0.95, 1)


def finding(code, level, where, msg):
    return dict(code=code, level=level, where=where, msg=msg)


def add_part(p, base):
    if p.get("mesh"):
        before = set(bpy.data.objects)
        for f in [p["mesh"]] if isinstance(p["mesh"], str) else p["mesh"]:   # a list: one file per shell keeps each closed
            path = str((base / f).resolve())
            if hasattr(bpy.ops.wm, "stl_import"):
                bpy.ops.wm.stl_import(filepath=path)
            else:
                bpy.ops.import_mesh.stl(filepath=path)
        new = list(set(bpy.data.objects) - before)
        o = new[0]
        if len(new) > 1:
            with bpy.context.temp_override(active_object=o, selected_editable_objects=new):
                bpy.ops.object.join()
        bm = bmesh.new()                               # volumes and booleans need the faces to point outward
        bm.from_mesh(o.data)
        bm.verts.index_update()
        bm.faces.index_update()
        bodies = shells(bm)
        signed = [sum(f.verts[0].co.dot(f.verts[1].co.cross(f.verts[2].co)) for f in b) for b in bodies]   # as the file has it
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        if any(s < 0 for s in signed):                 # a cavity: a shell the file faces inward, in another shell's material
            co = [v.co.copy() for v in bm.verts]       # (the speed jet's aileron: its spar bar's bore read as solid). In
            trees = [BVHTree.FromPolygons(co, [[v.index for v in f.verts] for f in b]) if s > 0 else None   # its air, as a
                     for b, s in zip(bodies, signed)]  # magnet in a motor's bell, it is a body faced wrong
            for b, s in zip(bodies, signed):
                pt = b[0].verts[0].co
                if s < 0 and any(t and sum(_odd(t, pt, ax) for ax in RAYS) >= 2 for t in trees):
                    bmesh.ops.reverse_faces(bm, faces=b)
        for f in bm.faces:
            f.smooth = False
        bm.to_mesh(o.data)
        bm.free()
    elif p.get("box"):
        bm = bmesh.new()
        bmesh.ops.create_cube(bm, size=1.0)
        bmesh.ops.scale(bm, vec=Vector(p["box"]), verts=bm.verts)
        me = bpy.data.meshes.new(p["id"])
        bm.to_mesh(me)
        bm.free()
        o = bpy.data.objects.new(p["id"], me)
        bpy.context.scene.collection.objects.link(o)
    else:
        return None
    o.name = p["id"]
    o.location = Vector(p.get("pos", (0, 0, 0)))
    o.color = AMBER if p.get("placeholder") else GREY
    bpy.context.view_layer.update()
    return o


def shells(bm):
    """The mesh's separate bodies, as lists of faces (a bought motor: its bell and its magnets)."""
    seen, out = set(), []
    for f in bm.faces:
        if f.index in seen:
            continue
        seen.add(f.index)
        todo, body = [f], []
        while todo:
            g = todo.pop()
            body.append(g)
            for e in g.edges:
                for h in e.link_faces:
                    if h.index not in seen:
                        seen.add(h.index)
                        todo.append(h)
        out.append(body)
    return out


class Solid:
    def __init__(self, o):
        bm = bmesh.new()
        bm.from_mesh(o.data)
        bm.transform(o.matrix_world)
        bmesh.ops.triangulate(bm, faces=bm.faces)
        bm.verts.index_update()
        bm.faces.index_update()
        self.o = o
        self.tree = BVHTree.FromBMesh(bm)
        self.verts = [v.co.copy() for v in bm.verts]
        self.edges = np.array([[tuple(e.verts[0].co), tuple(e.verts[1].co)] for e in bm.edges]).reshape(-1, 2, 3)
        self.shells = [(BVHTree.FromPolygons(self.verts, [[v.index for v in f.verts] for f in body]),
                        sum(f.verts[0].co.dot(f.verts[1].co.cross(f.verts[2].co)) for f in body) > 0)   # False: a cavity
                       for body in shells(bm)]
        self.volume = abs(bm.calc_volume())
        self.closed = all(e.is_manifold for e in bm.edges)
        tets = [(a.dot(b.cross(c)) / 6, (a + b + c) / 4) for a, b, c in ((v.co for v in f.verts) for f in bm.faces)]
        bm.free()
        self.lo = Vector([min(v[i] for v in self.verts) for i in range(3)])
        self.hi = Vector([max(v[i] for v in self.verts) for i in range(3)])
        self.centre = (self.lo + self.hi) / 2
        vol = sum(v for v, _ in tets)                  # each face and the origin make a tetrahedron; their centroids, weighted
        self.centroid = sum((c * v for v, c in tets), Vector()) / vol if abs(vol) > 1e-9 else self.centre


def touches(a, b):
    return within(a, b, TOL)


RAYS = (Vector((0.577, 0.577, 0.577)), Vector((-0.267, 0.535, -0.802)), Vector((0.707, -0.707, 0.0)))


def _odd(tree, pt, ax):
    """True when a ray from pt crosses the shell an odd number of times."""
    hits, o = 0, pt.copy()
    while hits < 1000:
        loc = tree.ray_cast(o, ax)[0]
        if loc is None:
            break
        hits += 1
        o = loc + ax * 1e-4
    return hits % 2 == 1


def inside(s, pt):
    """Inside any of the part's shells, by counting crossings on three slanted rays (two of three decide). Face normals
    are not trusted: real STLs come with some of them flipped, which read open air as solid. A cavity shell (add_part
    keeps the ones the file faced inward) takes its space back out."""
    if not all(s.lo[i] <= pt[i] <= s.hi[i] for i in range(3)):
        return False
    hit = [(sum(_odd(t, pt, ax) for ax in RAYS) >= 2, solid) for t, solid in s.shells]
    return any(h and solid for h, solid in hit) and not any(h and not solid for h, solid in hit)


def depth(s, pt):
    """How far inside the solid pt is (mm), 0 when outside."""
    return s.tree.find_nearest(pt)[3] if inside(s, pt) else 0.0


def play(h):
    """The gap a held_by joint allows: its stated clearance, a bond's paste, or touching."""
    return h.get("clearance_mm", BOND_GAP if h.get("how") in BONDS else 0.0)


def samples(pts, step=1.0):
    """Points every step mm along a lead's route, with how far along each is."""
    out, run = [], 0.0
    for a, b in zip(pts, pts[1:]):
        a, b = Vector(a), Vector(b)
        n = max(1, int((b - a).length / step))
        out += [(a.lerp(b, k / n), run + (b - a).length * k / n) for k in range(n)]
        run += (b - a).length
    return out + [(Vector(pts[-1]), run)], run


def centre_of_mass(d, solids, parts):
    """The centre of mass (mm) of the drawn parts that have a mass, each at its solid's centroid; checked against
    requirements.cg_mm, e.g. {"x": [-5, 0]}. Parts with no shape (screws) are left out and their mass reported."""
    m = {i: parts[i]["mass_g"] * parts[i].get("qty", 1) for i in solids if parts[i].get("mass_g")}
    total = sum(m.values())
    out = dict(at=None, mass_g=round(total, 1),
               left_out_g=round(sum(p.get("mass_g", 0) * p.get("qty", 1) for p in parts.values()) - total, 1), findings=[])
    if not total:
        return out
    at = sum((solids[i].centroid * g for i, g in m.items()), Vector()) / total
    out["at"] = [round(x, 2) for x in at]
    for k, (lo, hi) in d.get("requirements", {}).get("cg_mm", {}).items():
        v = at["xyz".index(k)]
        if not lo <= v <= hi:
            out["findings"].append(finding("cg_out", "function", "cg", f"the centre of mass is at {k} {v:.1f} mm, "
                                           f"outside {lo:g} to {hi:g}"))
    return out


def lead_checks(d, solids, parts):
    """Each drawn lead against the parts: none hotter than its insulation within HOT_MM, none it is drawn through."""
    found, devices = [], d.get("devices", {})
    near = d.get("requirements", {}).get("hot_clear_mm", HOT_MM)
    for lead in d.get("leads", []):
        if len(lead.get("pts") or []) < 2:
            continue
        lid = lead.get("id") or f'{lead["from"]}>{lead["to"]}'
        pts, length = samples(lead["pts"])
        rated, r = lead.get("rated_c", LEAD_C), lead.get("r", 0.4)
        own = {devices.get(e.partition(".")[0], {}).get("part", e.partition(".")[0]) for e in (lead["from"], lead["to"])}
        for i, s in solids.items():
            hot = parts[i].get("hot_c")
            if hot is not None and hot > rated:
                gaps = [s.tree.find_nearest(pt, near)[3] for pt, _ in pts]
                gaps = [g for g in gaps if g is not None]
                if gaps:
                    found.append(finding("lead_near_hot", "safety", lid, f"{min(gaps):.1f} mm from {i} ({hot:.0f} C); "
                                         f"its insulation is rated {rated:.0f} C"))
            if i in own or i in lead.get("through", []):
                continue
            deep = max((depth(s, pt) for pt, at in pts if END_MM < at < length - END_MM), default=0.0)
            if deep > max(r, TOL):
                found.append(finding("lead_through_part", "function", lid,
                                     f"is drawn {deep:.1f} mm into {i}: it needs a hole, a slot or another route"))
                s.o.color = RED
    return found


def sampled_volume(a, b, n=14):
    """Shared volume (mm3) counted on a grid of points in the box where the bounds cross. Quick, but it misreads parts
    that sit face to face on curved surfaces, so it only screens; exact_volume measures."""
    lo = Vector([max(a.lo[i], b.lo[i]) for i in range(3)])
    size = Vector([min(a.hi[i], b.hi[i]) for i in range(3)]) - lo
    if min(size) <= 0:
        return 0.0
    hits = 0
    for x in range(n):
        for y in range(n):
            for z in range(n):
                pt = lo + Vector(((x + 0.5) / n * size.x, (y + 0.5) / n * size.y, (z + 0.5) / n * size.z))
                hits += inside(a, pt) and inside(b, pt)
    return hits / n ** 3 * size.x * size.y * size.z


def exact_volume(a, b):
    """(shared volume mm3, its mean thickness mm: 2 x volume / its surface) by an exact boolean on copies. A mesh with a
    few holes, as real STLs come (the speed jet's wing: 2 open edges in 16,346 faces), is cut hole-tolerant: the grid
    misread that wing as 3,625 mm3 into its aileron servo, which sits in its pocket."""
    c = a.o.copy()
    c.data = a.o.data.copy()
    bpy.context.scene.collection.objects.link(c)
    m = c.modifiers.new("both", "BOOLEAN")
    m.operation, m.object = "INTERSECT", b.o
    try:
        m.solver = "EXACT"
        m.use_self = True                              # a bought part is often several shells inside each other
        m.use_hole_tolerant = not (a.closed and b.closed)
    except (TypeError, AttributeError):
        pass
    ev = c.evaluated_get(bpy.context.evaluated_depsgraph_get())
    bm = bmesh.new()
    bm.from_mesh(ev.to_mesh())
    bm.transform(c.matrix_world)
    v = abs(bm.calc_volume()) if bm.faces else 0.0
    area = sum(f.calc_area() for f in bm.faces)
    bm.free()
    ev.to_mesh_clear()
    bpy.data.objects.remove(c)
    if v > min(a.volume, b.volume) + CLASH_MM3:        # the cut failed: more shared than the smaller part has (two on the
        return None                                    # speed jet). Open edges are no sign: slivers' coincident faces leave them
    return v, (2 * v / area if area else 0.0)


def shared_volume(a, b):
    """(volume mm3, mean thickness mm, exact?) the two share: screened on a grid, then cut exactly. When the cut fails
    the grid's count stands, its thickness unknown (taken as thick)."""
    v = sampled_volume(a, b)
    if v <= CLASH_MM3:
        return v, 0.0, True
    cut = exact_volume(a, b)
    return (*cut, True) if cut else (v, float("inf"), False)


def swallowed(a, b):
    """One wholly inside the other: no faces cross or come near, so only a point inside tells (the speed jet's lead clips,
    set 2.5 mm deep in its wing's core, read as 2.5 mm off the wing and loose)."""
    return inside(b, a.verts[0]) or inside(a, b.verts[0])


def within(a, b, d):
    """True when the two solids come within d mm of each other. Measured from points along each one's edges, not only
    its corners: two faces can meet where neither has a corner (the speed jet's bus conduit 0.07 mm from frame F4)."""
    if not all(a.lo[i] - d <= b.hi[i] and b.lo[i] - d <= a.hi[i] for i in range(3)):
        return False
    if a.tree.overlap(b.tree) or swallowed(a, b):
        return True
    for s, t in ((a, b), (b, a)):
        lo, hi = np.array(t.lo) - d, np.array(t.hi) + d
        E = s.edges[np.all((s.edges.min(axis=1) <= hi) & (s.edges.max(axis=1) >= lo), axis=1)]   # edges that reach t's box
        for p, q in E:
            n = max(1, int(np.ceil(np.linalg.norm(q - p) / EDGE_STEP)))
            pts = p + (q - p) * (np.arange(n + 1)[:, None] / n)
            pts = pts[np.all((pts >= lo) & (pts <= hi), axis=1)]
            if any(t.tree.find_nearest(Vector(x), d)[0] is not None for x in pts):
                return True
    return False


GRAZE_MM = 0.5        # a ray that meets a face this close only grazes the face the part sits against


def way_in(p, s, solids, parts):
    """The first part already in place that p runs into coming in along its `approach` (the way it comes from) from
    outside everything placed so far: (id, mm before its place) or None. Each point of p is followed out along its path
    and each point of the parts in its way back along it, so a thin pin can't slip between a face's corners. What it
    already overlaps where it sits (a pin in its bore, a screw in its hole) is its seat: it slides along that."""
    a = Vector(p.get("approach") or (0, 0, 0))
    if a.length < 1e-9 or not solids:
        return None
    a.normalize()
    corners = lambda t: (Vector((x, y, z)) for x in (t.lo.x, t.hi.x) for y in (t.lo.y, t.hi.y) for z in (t.lo.z, t.hi.z))
    far = max(c.dot(a) for t in solids.values() for c in corners(t))      # out past everything placed so far
    L = far - min(v.dot(a) for v in s.verts) + 1.0
    lo = Vector([min(s.lo[k], s.lo[k] + a[k] * L) for k in range(3)])
    hi = Vector([max(s.hi[k], s.hi[k] + a[k] * L) for k in range(3)])
    seat = set(p.get("overlap_ok", [])) | set(p.get("into", []))
    best = None
    for i, t in solids.items():
        if i in seat or p["id"] in parts.get(i, {}).get("overlap_ok", []) or p["id"] in parts.get(i, {}).get("into", []):
            continue
        if p.get("step") is not None and parts.get(i, {}).get("step") == p["step"]:
            continue                                   # one step's parts go in together, as a sub-assembly
        if not all(lo[k] <= t.hi[k] and t.lo[k] <= hi[k] for k in range(3)) or s.tree.overlap(t.tree):
            continue
        hits = []
        for v in s.verts[::max(1, len(s.verts) // 4000)]:
            loc, _, _, dist = t.tree.ray_cast(v + a * TOL, a, L)
            if loc is not None and dist + TOL > GRAZE_MM:
                hits.append(dist + TOL)
        near = [w for w in t.verts if all(lo[k] <= w[k] <= hi[k] for k in range(3))]
        for w in near[::max(1, len(near) // 4000)]:
            loc, _, _, dist = s.tree.ray_cast(w - a * TOL, -a, L)
            if loc is not None and dist + TOL > GRAZE_MM:
                hits.append(dist + TOL)
        if len(hits) >= 2 and (best is None or min(hits) < best[1]):   # (one ray alone may graze an edge)
            best = (i, min(hits))
    return best


def draw_lead(lead):
    """A lead as a tube along its route, in the renders only (the checks never see it)."""
    cu = bpy.data.curves.new(lead.get("id", "lead"), "CURVE")
    cu.dimensions, cu.bevel_depth, cu.bevel_resolution = "3D", lead.get("r", 0.4), 2
    sp = cu.splines.new("POLY")
    sp.points.add(len(lead["pts"]) - 1)
    for pt, xyz in zip(sp.points, lead["pts"]):
        pt.co = (*xyz, 1.0)
    o = bpy.data.objects.new(cu.name, cu)
    o.color = WIRE
    bpy.context.scene.collection.objects.link(o)
    return o


def shoot(path, solids, direction, hide=()):
    scene = bpy.context.scene
    lo = Vector([min((s.o.matrix_world @ Vector(c))[i] for s in solids for c in s.o.bound_box) for i in range(3)])
    hi = Vector([max((s.o.matrix_world @ Vector(c))[i] for s in solids for c in s.o.bound_box) for i in range(3)])
    centre, radius = (lo + hi) / 2, max((hi - lo).length / 2, 1.0)
    cam = scene.camera
    d = Vector(direction).normalized()
    cam.location = centre + d * radius * 4
    cam.rotation_euler = (-d).to_track_quat("-Z", "Y").to_euler()
    cam.data.ortho_scale = radius * 2.3
    cam.data.clip_start, cam.data.clip_end = radius * 0.01, radius * 10
    for s in solids:
        s.o.hide_render = s.o.name in hide
    scene.render.filepath = str(path)
    bpy.ops.render.render(write_still=True)


def main():
    argv = sys.argv[sys.argv.index("--") + 1:]
    design, out = Path(argv[0]), Path(argv[1])
    out.mkdir(parents=True, exist_ok=True)
    d = json.loads(design.read_bytes())
    bpy.ops.wm.read_factory_settings(use_empty=True)
    found, steps, solids = [], [], {}

    for p in d.get("parts", []):                       # one part at a time, in build order
        o = add_part(p, design.parent)
        if o is None:
            if not p.get("fastener"):                  # screws are counted, not drawn
                found.append(finding("not_drawn", "function", p["id"], "the part is listed but has no shape"))
            continue
        s = Solid(o)
        gap = {h["to"]: play(h) for h in p.get("held_by", [])}
        on = [i for i, t in solids.items() if within(s, t, gap.get(i, 0.0) + TOL)]
        steps.append(dict(part=p["id"], touches=on))
        if solids and not on and not p.get("fastener"):
            found.append(finding("nothing_to_mount_on", "improve", p["id"],
                                 "nothing it touches is in place yet at this step of the build"))
        stop = way_in(p, s, solids, {q["id"]: q for q in d.get("parts", [])})
        if stop:
            ax = ", ".join(f"{c:g}" for c in p["approach"])
            found.append(finding("blocked_path", "function", p["id"],
                                 f"coming in from ({ax}) it meets {stop[0]} {stop[1]:.0f} mm before its place"))
            s.o.color = RED
            steps[-1]["blocked_by"] = stop[0]
        solids[p["id"]] = s

    parts = {p["id"]: p for p in d.get("parts", [])}
    ids = list(solids)
    link = {i: set() for i in ids}
    for n, i in enumerate(ids):
        for j in ids[n + 1:]:
            a, b = solids[i], solids[j]
            if not touches(a, b):
                continue
            link[i].add(j)
            link[j].add(i)
            ok = any(y in parts[x].get(k, []) for x, y in ((i, j), (j, i)) for k in ("overlap_ok", "into"))   # a screw cuts its thread
            if not ok and (a.tree.overlap(b.tree) or swallowed(a, b)):
                v, thick, exact = shared_volume(a, b)
                if v > max(CLASH_MM3, 0.002 * min(a.volume, b.volume)) and thick > CLASH_MM:
                    found.append(finding("passes_through", "function", f"{i}+{j}",
                                         f"{i} and {j} occupy the same {v:.0f} mm3" if exact else
                                         f"{i} and {j} occupy about {v:.0f} mm3 (counted on a grid: the exact cut failed on their meshes)"))
                    min(a, b, key=lambda s: s.volume).o.color = RED      # the smaller part shows the fault

    for i in ids:                                      # a fit with play, or a bond's paste, links its parts within it
        for h in parts[i].get("held_by", []):
            j, gap = h["to"], play(h)
            if gap and j in solids and j not in link[i] and within(solids[i], solids[j], gap + TOL):
                link[i].add(j)
                link[j].add(i)
        for j in parts[i].get("into", []):             # a screw drawn as a plain rod: within a thread's depth is home
            if j in solids and j not in link[i] and within(solids[i], solids[j], THREAD_MM):
                link[i].add(j)
                link[j].add(i)
    if ids:                                            # floating: no chain of touching parts back to the root
        root = next((i for i in ids if parts[i].get("root")), ids[0])
        seen, todo = {root}, [root]
        while todo:
            for j in link[todo.pop()] - seen:
                seen.add(j)
                todo.append(j)
        for i in ids:
            if i not in seen:
                found.append(finding("floating", "function", i, f"touches nothing that leads back to {root}"))
                solids[i].o.color = RED
    for i in ids:                                      # a bond that does not meet its surface holds nothing
        for h in parts[i].get("held_by", []):
            if h["to"] in solids and h["to"] not in link[i]:
                found.append(finding("bond_open", "function", i, f'held by {h["to"]} but more than {play(h):g} mm from it'
                                     if play(h) else f'held by {h["to"]} but does not touch it'))
                solids[i].o.color = RED
        for j in parts[i].get("into", []):             # a drawn screw must reach what it holds
            if j in solids and j not in link[i]:
                found.append(finding("fastener_misses", "function", i, f"is meant to go into {j} but does not reach it"))
                solids[i].o.color = RED
    found += lead_checks(d, solids, parts)
    cg = centre_of_mass(d, solids, parts)
    found += cg.pop("findings")

    images = []
    if "--no-render" not in argv and solids:
        scene = bpy.context.scene
        try:
            scene.render.engine = "BLENDER_WORKBENCH"
        except TypeError:
            pass                                       # keep the default engine
        scene.display.shading.light = "STUDIO"
        scene.display.shading.color_type = "OBJECT"
        scene.display.shading.show_cavity = True
        scene.world = bpy.data.worlds.new("stage")
        scene.world.color = (0.03, 0.03, 0.035)
        scene.render.resolution_x, scene.render.resolution_y = 1400, 1050
        cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
        cam.data.type = "ORTHO"
        scene.collection.objects.link(cam)
        scene.camera = cam
        ss = list(solids.values())
        wires = [draw_lead(l) for l in d.get("leads", []) if len(l.get("pts") or []) >= 2]
        view = (1.0, -1.4, 0.9)
        shoot(out / "outside.png", ss, view)
        images.append("outside.png")
        shells = {i for i in ids if parts[i].get("shell")}
        if shells and len(shells) < len(ids):
            shoot(out / "inside.png", ss, view, hide=shells)
            images.append("inside.png")
        centre = sum((s.centre for s in ss), Vector()) / len(ss)
        for wo in wires:                               # leads don't explode with the parts
            wo.hide_render = True
        for s in ss:
            s.o.location += (s.centre - centre) * 0.9
        bpy.context.view_layer.update()
        shoot(out / "exploded.png", ss, view)
        images.append("exploded.png")

    where = {i: dict(at=[round(x, 3) for x in s.centroid], lo=[round(x, 3) for x in s.lo], hi=[round(x, 3) for x in s.hi])
             for i, s in solids.items()}                # for the drop estimate (scotty.drop)
    (out / "assembly.json").write_text(json.dumps(dict(findings=found, steps=steps, cg=cg, parts=where, images=images),
                                                  indent=1))


main()
