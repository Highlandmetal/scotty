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
from mathutils import Vector
from mathutils.bvhtree import BVHTree

TOL = 0.15            # mm: closer than this is touching
CLASH_MM3 = 1.0       # shared volume below this is a touching face, not a clash
GREY, RED, AMBER = (0.72, 0.72, 0.74, 1), (0.9, 0.12, 0.08, 1), (0.95, 0.6, 0.1, 1)


def finding(code, level, where, msg):
    return dict(code=code, level=level, where=where, msg=msg)


def add_part(p, base):
    if p.get("mesh"):
        before = set(bpy.data.objects)
        path = str((base / p["mesh"]).resolve())
        if hasattr(bpy.ops.wm, "stl_import"):
            bpy.ops.wm.stl_import(filepath=path)
        else:
            bpy.ops.import_mesh.stl(filepath=path)
        o = (set(bpy.data.objects) - before).pop()
        bm = bmesh.new()                               # volumes and booleans need the faces to point outward
        bm.from_mesh(o.data)
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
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


class Solid:
    def __init__(self, o):
        bm = bmesh.new()
        bm.from_mesh(o.data)
        bm.transform(o.matrix_world)
        bmesh.ops.triangulate(bm, faces=bm.faces)
        self.o = o
        self.tree = BVHTree.FromBMesh(bm)
        self.verts = [v.co.copy() for v in bm.verts]
        self.volume = abs(bm.calc_volume())
        bm.free()
        self.lo = Vector([min(v[i] for v in self.verts) for i in range(3)])
        self.hi = Vector([max(v[i] for v in self.verts) for i in range(3)])
        self.centre = (self.lo + self.hi) / 2


def near(a, b):
    return all(a.lo[i] - TOL <= b.hi[i] and b.lo[i] - TOL <= a.hi[i] for i in range(3))


def touches(a, b):
    if not near(a, b):
        return False
    if a.tree.overlap(b.tree):
        return True
    for s, t in ((a, b), (b, a)):
        step = max(1, len(s.verts) // 20000)
        if any(t.tree.find_nearest(v, TOL)[0] is not None for v in s.verts[::step]):
            return True
    return False


def inside(s, pt):
    p, n, _, _ = s.tree.find_nearest(pt)
    return p is not None and (pt - p).dot(n) < 0


def shared_volume(a, b, n=14):
    """Volume both solids occupy (mm3), counted on a grid of points in the box where their bounds cross."""
    # shortcut: a 14-step grid misses a sliver thinner than one cell that crosses the box at an angle; raise n if needed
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
    d = json.loads(design.read_text())
    bpy.ops.wm.read_factory_settings(use_empty=True)
    found, steps, solids = [], [], {}

    for p in d.get("parts", []):                       # one part at a time, in build order
        o = add_part(p, design.parent)
        if o is None:
            found.append(finding("not_drawn", "function", p["id"], "the part is listed but has no shape"))
            continue
        s = Solid(o)
        on = [i for i, t in solids.items() if touches(s, t)]
        steps.append(dict(part=p["id"], touches=on))
        if solids and not on and not p.get("fastener"):
            found.append(finding("nothing_to_mount_on", "improve", p["id"],
                                 "nothing it touches is in place yet at this step of the build"))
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
            ok = j in parts[i].get("overlap_ok", []) or i in parts[j].get("overlap_ok", [])
            if not ok and a.tree.overlap(b.tree):
                v = shared_volume(a, b)
                if v > max(CLASH_MM3, 0.002 * min(a.volume, b.volume)):
                    found.append(finding("passes_through", "function", f"{i}+{j}",
                                         f"{i} and {j} occupy the same {v:.0f} mm3"))
                    min(a, b, key=lambda s: s.volume).o.color = RED      # the smaller part shows the fault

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
                found.append(finding("bond_open", "function", i, f'held by {h["to"]} but does not touch it'))
                solids[i].o.color = RED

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
        view = (1.0, -1.4, 0.9)
        shoot(out / "outside.png", ss, view)
        images.append("outside.png")
        shells = {i for i in ids if parts[i].get("shell")}
        if shells and len(shells) < len(ids):
            shoot(out / "inside.png", ss, view, hide=shells)
            images.append("inside.png")
        centre = sum((s.centre for s in ss), Vector()) / len(ss)
        for s in ss:
            s.o.location += (s.centre - centre) * 0.9
        bpy.context.view_layer.update()
        shoot(out / "exploded.png", ss, view)
        images.append("exploded.png")

    (out / "assembly.json").write_text(json.dumps(dict(findings=found, steps=steps, images=images), indent=1))


main()
