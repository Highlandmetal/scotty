"""The weekly film: Blender 4.2 --background --python film.py -- ROBOT_DIR OUT_DIR ACT.npz [grey|real|bare] [FRAMES] [PERCENT]

A black stage, one spotlight and a concrete floor. The week's robot comes together in the air out of its own parts, drops,
shakes it off, finds the camera, is glad, sees the magnet, runs too late, and is hauled off and dropped in the yard. moves.py made ACT.npz. FRAMES is all, 10-90, or
10,50,90; PERCENT is of 1080 x 1920. Any version drops in: parts are placed by its own design.json and robot.xml, wear real materials
(materials.py: real is its painted colours, bare is what its design names), and carry its own wires and, from screws.json beside ACT.npz, its screws.
"""
import json
import math
import random
import sys
from pathlib import Path

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Quaternion, Vector

sys.path[:0] = [str(Path(__file__).resolve().parents[k]) for k in (0, 1)]
import materials as M  # noqa: E402
import paint as P  # noqa: E402
import render as R  # noqa: E402

ACT, LOOK, WHICH, PERCENT = [a or b for a, b in zip([*sys.argv[sys.argv.index("--") + 3:], "", "", "", ""], ("act.npz", "grey", "all", "50"))]
A = np.load(ACT)
FPS, MARK, BODIES = int(A["fps"]), json.loads(str(A["marks"])), [str(b) for b in A["bodies"]]
YARD = Vector(A["yard_at"])                                        # the heap, in the dark beside the stage
PARTS_FLY, SETTLED, HANG = 1.15, 0.1, 0.3                          # s each part takes to close in; s standing before it wakes; s hung apart first
APART = (1.7, 1.55, 1.20)                                          # how far apart it hangs: deep, wide, tall, times its size


def ease(t):
    t = min(max(t, 0.0), 1.0)
    return t * t * t * (10 - 15 * t + 6 * t * t)


def mat4(pos, quat):
    return Matrix.Translation(Vector(pos)) @ Quaternion(quat).to_matrix().to_4x4()


def bake(o, rows, start=0):
    """Keys an object's place and turn on every frame from rows of matrices; None leaves that frame out."""
    o.rotation_mode = "QUATERNION"
    o.animation_data_create().action = bpy.data.actions.new(o.name)
    got, last = [], None
    for i, m in enumerate(rows):
        q = m.to_quaternion()
        if last and q.dot(last) < 0:
            q.negate()
        got.append((i + start, *m.translation, *q))
        last = q
    got = np.array(got)
    for path, i, c in [("location", i, 1 + i) for i in range(3)] + [("rotation_quaternion", i, 4 + i) for i in range(4)]:
        curve(o, path, i, got[:, 0], got[:, c])


def curve(o, path, i, frames, values, kind="LINEAR"):
    f = o.animation_data.action.fcurves.new(path, index=i)
    f.keyframe_points.add(len(frames))
    f.keyframe_points.foreach_set("co", np.column_stack((frames, values)).ravel())
    kinds = {"CONSTANT": 0, "LINEAR": 1}
    f.keyframe_points.foreach_set("interpolation", [kinds[kind]] * len(frames))
    f.update()


def at_frame(f):
    """Where every body is on a frame, the yard's frames moved to the yard."""
    off = YARD if f >= MARK["yard"] else Vector()
    return [Matrix.Translation(off) @ mat4(p, q) for p, q in zip(A["pos"][f], A["rot"][f])]


def robot(mats):
    """Every part on the body it turns with, and how it hangs in the air and closes in."""
    d = json.loads((R.ROOT / "design.json").read_bytes())
    owner, joint, frames = json.loads(str(A["owner"])), json.loads(str(A["joint"])), MARK["end"]
    poses = [at_frame(f) for f in range(frames)]
    empties, drawn = [], [Matrix.Translation(Vector(p)) for p in A["drawn"]]
    for b, name in enumerate(BODIES):
        e = bpy.data.objects.new("body " + name, None)
        bpy.context.collection.objects.link(e)
        bake(e, [p[b] for p in poses])
        empties.append(e)
    parts, lost, screws, there = [], [], {}, {}
    if (f := Path(ACT).parent / "screws.json").exists():
        for x in json.loads(f.read_text()):
            screws.setdefault(x["part"], []).append(x)
    for p in d["parts"]:
        if p.get("fastener"):
            continue
        made = R.part(p, mats)
        for o in made:                                             # real size, so that a material's pictures are too
            o.data.transform(Matrix.Diagonal((*o.scale, 1)))
            o.scale = (1, 1, 1)
            if LOOK != "grey":
                o.data.materials.clear()
                o.data.materials.append(M.real((M.wears if LOOK == "bare" else M.painted)(p, o.name.split(".")[0].endswith("_output"))))
        bpy.context.view_layer.update()
        if made and p["id"] in screws and p["id"] != "camera":
            fasten(made[0], screws[p["id"]])
        if p["id"] == "camera":
            lens(made)
        if not made:
            continue
        bpy.context.view_layer.update()
        lo, hi = R.bounds(made)
        home = owner.get(p["id"])
        if home is None:
            lost.append(p["id"])
            home = 1
        j = joint.get(p["id"].removeprefix("act_")) if p["id"].startswith("act_") else None
        for o in made:
            turns = home
            if j and o.name.split(".")[0].endswith("_output"):
                turns = j[1] if home == j[0] else j[0]             # the flange goes with the other side of its joint
            c = (R.bounds([o])[0] + R.bounds([o])[1]) / 2
            o.data.transform(Matrix.Translation(-(o.matrix_world.inverted() @ c)))
            o.parent, o["c"], o["b"] = empties[turns], c, turns
            o.matrix_parent_inverse = drawn[turns].inverted()
            o.location = c
        parts.append((p["id"], made, (lo + hi) / 2, hi - lo))
    if lost:
        print("not in robot.xml, carried by the pelvis:", lost, flush=True)

    # from the middle out, both sides together, so that every part has something to join; the head last
    above = dict(joint.values())

    def depth(b):
        return 0 if b not in above else 1 + depth(above[b])

    deep = [depth(x[1][0]["b"]) for x in parts]
    far, big = max(deep), max(x[3].length for x in parts)
    heads = [x[2].z > 0.86 * max(y[2].z + y[3].z / 2 for y in parts) for x in parts]
    rng, still = random.Random(4), poses[0]
    air = float(A["air"])
    last_start = MARK["land"] / FPS - SETTLED - PARTS_FLY
    for k, (name, made, c, size) in enumerate(parts):
        when = 1.0 if heads[k] else 0.9 * min(1.0, 0.8 * deep[k] / far + 0.2 * (1 - size.length / big))
        begin = HANG + (last_start - HANG) * when
        there[name] = begin + PARTS_FLY
        goal = still[made[0]["b"]] @ drawn[made[0]["b"]].inverted()        # the standing pose, from the drawn one
        home, turned, flight = goal @ c, goal.to_quaternion(), []
        hung = Vector((home.x * APART[0], home.y * APART[1], air + 0.10 + (home.z - air) * APART[2])) + Vector([rng.uniform(-0.035, 0.035) for _ in range(3)])
        axis, tilt, phase = Vector([rng.uniform(-1, 1) for _ in range(3)]).normalized(), rng.uniform(0.08, 0.34), rng.random() * 6.3
        for f in range(int((begin + PARTS_FLY) * FPS) + 2):
            t = f / FPS
            s = 1 - ease((t - begin) / PARTS_FLY)                  # 1 hung apart, 0 home
            q = Quaternion(axis, s * (tilt + 0.22 * math.sin(0.9 * t + phase))) @ turned
            w = Matrix.Translation(home.lerp(hung, s) + Vector((0, 0, 0.025 * s * math.sin(1.3 * t + phase)))) @ q.to_matrix().to_4x4()
            flight.append(goal.inverted() @ w)
        for o in made:
            local = Vector(o["c"]) - c
            bake(o, [m @ Matrix.Translation(local) for m in flight])
    wires(d.get("leads") or [], empties, drawn, {i: made[0]["b"] for i, made, _, _ in parts}, above, there)
    return parts


def fasten(o, screws, heads={}):  # noqa: B006  one of each size a file
    """Socket head cap screws (ISO 4762) joined to the part whose clearance holes they go through."""
    for s in screws:
        if s["m"] not in heads:
            d, h, hexagon = {2: (3.8, 2, 1.5), 2.5: (4.5, 2.5, 2), 3: (5.5, 3, 2.5), 4: (7, 4, 3), 5: (8.5, 5, 4)}[s["m"]]
            b = bmesh.new()
            rings = [[b.verts.new((r * math.cos(a) / 1000, r * math.sin(a) / 1000, z / 1000)) for a in (2 * math.pi * k / 24 for k in range(24))]
                     for r, z in ((d / 2, 0), (d / 2, h * 0.92), (d / 2 - h * 0.08, h))]
            flat = lambda a: hexagon / 2 / math.cos((a + math.pi / 6) % (math.pi / 3) - math.pi / 6)           # the key's hexagon, 24 points round
            rings += [[b.verts.new((flat(a) * math.cos(a) / 1000, flat(a) * math.sin(a) / 1000, z / 1000)) for a in (2 * math.pi * k / 24 for k in range(24))] for z in (h, h / 2)]
            for u, v in zip(rings, rings[1:]):
                for k in range(24):
                    b.faces.new((u[k], u[(k + 1) % 24], v[(k + 1) % 24], v[k]))
            b.faces.new(rings[-1])
            heads[s["m"]] = bpy.data.meshes.new(f"M{s['m']}")
            b.to_mesh(heads[s["m"]])
    b, slot = bmesh.new(), len(o.data.materials)
    b.from_mesh(o.data)
    for s in screws:
        had = len(b.faces)
        new = heads[s["m"]].copy()
        new.transform(o.matrix_world.inverted() @ Matrix.Translation(Vector(s["at"]) * 0.001) @ Vector(s["out"]).to_track_quat("Z", "Y").to_matrix().to_4x4())
        b.from_mesh(new)
        b.faces.ensure_lookup_table()
        for f in b.faces[had:]:
            f.material_index = slot
        bpy.data.meshes.remove(new)
    b.to_mesh(o.data)
    b.free()
    o.data.materials.append(M.real("stainless") if LOOK != "grey" else o.data.materials[0])


def wires(leads, empties, drawn, on, above, there):
    """The design's own wires along its own routes: each runs out once both its ends are in place, bends with the joint it
    crosses, and where that joint is torn off only a stub stays."""
    def piece(b):                                                  # the torn-off piece a body is in
        while b in above and b not in torn:
            b = above[b]
        return b if b in torn else None

    torn, grey = [int(x) for x in A["torn"]], R.material("wire", (0.05, 0.05, 0.055), 0.0, 0.5, 0.0)
    for w in leads:
        a, b = (w[k].split(".")[0] for k in ("from", "to"))
        if a not in on or b not in on or len(w.get("pts") or []) < 2:
            continue
        ends, c = (on[a], on[b]), bpy.data.curves.new(w["id"], "CURVE")
        c.dimensions, c.bevel_depth, c.bevel_resolution, c.resolution_u, c.use_fill_caps = "3D", w["r"] / 1000, 2, 8, True
        s, n = c.splines.new("NURBS"), len(w["pts"])
        s.points.add(n - 1)
        for q, x in zip(s.points, w["pts"]):
            q.co = (*(v / 1000 for v in x), 1)
        s.use_endpoint_u, s.order_u = True, min(3, n)
        o = bpy.data.objects.new("wire " + w["id"], c)
        bpy.context.collection.objects.link(o)
        for body, pts in zip(ends, (range((n + 1) // 2), range((n + 1) // 2, n))):
            h = o.modifiers.new("end", "HOOK")
            h.object, h.matrix_inverse = empties[body], drawn[body].inverted()
            h.vertex_indices_set(list(pts))
        pin, kind = w["from"].split(".")[-1].upper(), w.get("wire", "").lower()
        colour = "black" if "usb" in kind or "cable" in kind else {"+": "red", "-": "black", "H": "yellow", "L": "green"}.get(pin[-1], "black")
        c.materials.append(M.real("wire " + colour) if LOOK != "grey" else grey)
        c.bevel_factor_mapping_end = "SPLINE"
        start = max(there[a], there[b])
        for f, v in ((0, 0.0), (int(start * FPS), 0.0), (int((start + 0.4) * FPS), 1.0), *(((MARK["broke"] - 1, 1.0), (MARK["broke"], 0.3)) if piece(ends[0]) != piece(ends[1]) else ())):
            c.bevel_factor_end = v
            c.keyframe_insert("bevel_factor_end", frame=f)


def lens(camera):
    """The camera's lenses: dark until it wakes, dark again in the yard."""
    if LOOK == "grey":
        for o in camera:
            o.data.materials.clear()
            o.data.materials.append(R.material("camera", (0.04, 0.04, 0.045), 0.0, 0.5, 0.0))
    P.lenses(camera)
    m = camera[0].data.materials[1]
    b = next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    b.inputs["Base Color"].default_value, socket = (0.004, 0.005, 0.007, 1), b.inputs["Emission Strength"]
    on, hit, clamp, blink, out = MARK["land"], MARK["hit"], MARK["clamp"], MARK["see"] + int(2.35 * FPS), MARK["broke"] + int(4.6 * FPS)
    for f, v in ((0, 0), (on, 6), (on + 2, 0), (on + 4, 9), (hit, 0), (hit + 3, 6), (hit + 5, 0), (hit + 9, 4), (hit + 11, 1), (hit + 14, 9), (blink, 0), (blink + 2, 9), (blink + 6, 0), (blink + 8, 9),
                 (clamp, 0), (clamp + 3, 12), (clamp + 5, 0), (clamp + 8, 5), (clamp + 11, 0), (clamp + 13, 9), (clamp + 26, 2), (clamp + 29, 9),       # squeezed
                 (MARK["broke"], 1), (MARK["broke"] + 5, 9), (out, 3), (out + 3, 8), (out + 9, 2), (out + 11, 6), (out + 20, 4), (out + 22, 1), (out + 27, 3.5), (out + 36, 2), (out + 44, 0.8), (out + 48, 1.6), (out + 56, 0)):
        socket.default_value = v
        socket.keyframe_insert("default_value", frame=f)
    for f in m.node_tree.animation_data.action.fcurves:
        for k in f.keyframe_points:
            k.interpolation = "CONSTANT"


def cylinder(name, r, h, z, mat, parent, bevel=0.0):
    bpy.ops.mesh.primitive_cylinder_add(vertices=96 if r > 0.05 else 16, radius=r, depth=h, location=(0, 0, z))
    o = bpy.context.object
    o.name, o.parent = name, parent
    o.data.materials.append(mat)
    bpy.ops.object.shade_smooth_by_angle(angle=math.radians(30))
    if bevel:
        b = o.modifiers.new("edge", "BEVEL")
        b.width, b.segments = bevel, 3
    return o


def magnet(grey):
    """A scrap yard's lifting magnet: ribbed drum, two iron poles with the coil between them, bolts, three chains to a ring on the
    crane's hook, the hook's block on four wire ropes, and the power: a terminal box on the lid, two leads tied up a chain and on up to the crane."""
    r, half = (float(x) for x in A["disc"])
    e = bpy.data.objects.new("magnet", None)
    bpy.context.collection.objects.link(e)
    if grey:
        shell = iron = chain = R.material("magnet", (0.25, 0.25, 0.26), 0.0, 0.5, 0.0)
        coil = rubber = R.material("coil", (0.06, 0.06, 0.065), 0.0, 0.6, 0.0)
    else:
        shell, iron, chain, coil, rubber = (M.real(k) for k in ("yellow steel", "rust", "worn steel", "worn steel", "rubber"))

    def again(o, name, at, turn=0.0):
        n = o.copy()                                               # the same mesh, somewhere else
        n.name, n.location, n.rotation_euler = name, at, (0, 0, turn)
        bpy.context.collection.objects.link(n)
        return n

    cylinder("drum", r * 0.93, half * 1.3, half * 0.2, shell, e, 0.03)
    cylinder("pole", r, half * 0.62, -half * 0.69, iron, e, 0.02)                        # its face is the physics' face
    cylinder("coil", r * 0.80, 0.016, -half, coil, e)
    cylinder("middle pole", r * 0.40, 0.04, -half + 0.01, iron, e, 0.01)
    cylinder("band", r * 0.96, half * 0.14, half * 0.45, iron, e, 0.01)
    cylinder("lid", r * 0.84, half * 0.16, half * 0.92, iron, e, 0.02)
    cylinder("hub", r * 0.30, half * 0.9, half * 1.2, shell, e, 0.04)
    bpy.ops.mesh.primitive_cube_add(size=1, location=(0, 0, 0))
    rib = bpy.context.object
    rib.name, rib.parent, rib.scale = "rib", e, (r * 0.54, 0.05, half * 0.55)
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    rib.data.materials.append(shell)
    for k in range(12):
        a = 2 * math.pi * k / 12
        o = again(rib, "rib", (0.55 * r * math.cos(a), 0.55 * r * math.sin(a), half * 1.2), a)
        o.parent = e
    bpy.data.objects.remove(rib)
    for count, at, z, size in ((24, 0.90, -half - 0.004, 0.028), (8, 0.28, -half - 0.018, 0.034), (24, 0.79, half * 1.02, 0.030)):
        bolt = cylinder("bolt", size, 0.04, 0, chain, e)
        for k in range(count):
            a = 2 * math.pi * (k + 0.5) / count
            again(bolt, "bolt", (at * r * math.cos(a), at * r * math.sin(a), z))
        bpy.data.objects.remove(bolt)
    peak = Vector((0, 0, half + 1.55 * r))
    bpy.ops.mesh.primitive_torus_add(major_radius=0.065, minor_radius=0.021, major_segments=20, minor_segments=8)
    link = bpy.context.object
    link.data.transform(Matrix.Diagonal((1.45, 1, 1, 1)))
    link.data.materials.append(chain)
    bpy.ops.object.shade_smooth()
    link.parent = e
    for k in range(3):
        a = 2 * math.pi * k / 3 + 0.5
        foot = Vector((0.74 * r * math.cos(a), 0.74 * r * math.sin(a), half))
        cylinder("lug", 0.11, 0.16, half + 0.06, iron, e, 0.02).location = foot + Vector((0, 0, 0.05))
        way, n = peak - foot, round((peak - foot).length / 0.145)
        for i in range(n + 1):
            o = again(link, "link", foot + way * (i / n))
            o.rotation_mode = "QUATERNION"
            o.rotation_quaternion = way.to_track_quat("X", "Z") @ Quaternion((1, 0, 0), math.pi / 2 * (i % 2))
    bpy.data.objects.remove(link)

    def tube(name, points, radius, mat):
        c = bpy.data.curves.new(name, "CURVE")
        c.dimensions, c.bevel_depth, c.bevel_resolution, c.resolution_u, c.use_fill_caps = "3D", radius, 4, 16, True
        s = c.splines.new("BEZIER")
        s.bezier_points.add(len(points) - 1)
        for b, p in zip(s.bezier_points, points):
            b.co, b.handle_left_type, b.handle_right_type = p, "AUTO", "AUTO"
        o = bpy.data.objects.new(name, c)
        bpy.context.collection.objects.link(o)
        o.parent = e
        c.materials.append(mat)

    def box(name, size, at, mat, turn=0.0):
        bpy.ops.mesh.primitive_cube_add(size=1, location=at, rotation=(0, 0, turn))
        o = bpy.context.object
        o.name, o.parent, o.scale = name, e, size
        o.data.materials.append(mat)
        bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
        b = o.modifiers.new("edge", "BEVEL")
        b.width, b.segments = 0.012, 2

    top = peak.z
    bpy.ops.mesh.primitive_torus_add(major_radius=0.17, minor_radius=0.036, location=(0, 0, top + 0.14), rotation=(math.pi / 2, 0, 0))
    ring = bpy.context.object
    ring.name, ring.parent = "ring", e
    ring.data.materials.append(chain)
    bpy.ops.object.shade_smooth()
    bowl = [(0, 0.12 * math.cos(math.radians(g)), top + 0.355 + 0.12 * math.sin(math.radians(g))) for g in (-195, -150, -110, -70, -30, 10, 40)]
    tube("hook", [*bowl, (0, 0.02, top + 0.54), (0, 0, top + 0.72)], 0.044, iron)
    box("crosshead", (0.30, 0.34, 0.16), (0, 0, top + 0.76), shell)
    for x, rad, thick, mat in ((-0.125, 0.31, 0.03, shell), (0.125, 0.31, 0.03, shell), (-0.05, 0.27, 0.06, iron), (0.05, 0.27, 0.06, iron), (0, 0.06, 0.32, chain)):      # cheeks, sheaves, pin
        o = cylinder("block", rad, thick, 0, mat, e, 0.008)
        o.location, o.rotation_euler = (x, 0, top + 1.06), (0, math.pi / 2, 0)
    for x in (-0.05, 0.05):
        for y in (-0.262, 0.262):
            cylinder("rope", 0.018, 16, 0, chain, e).location = (x, y, top + 9.06)
    a, tied = -math.pi / 4, 2 * math.pi * 2 / 3 + 0.5                      # rad round the lid: the box, and the chain its leads go up
    foot, out_ = Vector((0.74 * r * math.cos(tied), 0.74 * r * math.sin(tied), half)), Vector((math.cos(tied), math.sin(tied), 0))
    at = Vector((0.55 * r * math.cos(a), 0.55 * r * math.sin(a), half))
    box("terminal box", (0.46, 0.34, 0.34), at + Vector((0, 0, 0.17)), shell, a)
    box("box lid", (0.50, 0.38, 0.03), at + Vector((0, 0, 0.355)), iron, a)
    for k in (-1, 1):                                              # slack at both ends, so that nothing pulls on the box
        beside = Vector((math.sin(a), -math.cos(a), 0)) * 0.05 * k  # side by side all the way, so that they never cross
        plug = at + beside * 2 + Vector((0, 0, 0.40))
        cylinder("gland", 0.045, 0.12, 0, chain, e, 0.01).location = plug
        up = [foot.lerp(peak, u) + out_ * 0.10 + beside for u in (0.42, 0.62, 0.82)]
        tube("lead", [plug, plug + Vector((0.05, -0.06, 0.34)), at.lerp(foot.lerp(peak, 0.42), 0.5) + beside * 1.6 + Vector((0.26, -0.22, 0.34)), *up,
                      *(Vector(v) + beside for v in ((0.10, -0.62, top + 0.30), (0.08, -0.66, top + 0.75), (0, -0.40, top + 1.75), (0, -0.38, top + 4), (0, -0.38, top + 16)))], 0.030, rubber)
    way = (peak - foot).normalized()
    for u in (0.42, 0.62, 0.82):                                   # the ties
        o = cylinder("tie", 0.115, 0.03, 0, rubber, e, 0.01)
        o.location, o.rotation_mode = foot.lerp(peak, u) + out_ * 0.05, "QUATERNION"
        o.rotation_quaternion = way.to_track_quat("Z", "Y")
    off = [YARD if f >= MARK["yard"] else Vector() for f in range(MARK["end"])]
    rows = [Matrix.Translation(o) @ mat4(g[:3], g[3:]) for o, g in zip(off, A["magnet"])]
    bake(e, rows)


def last_look():
    """Its face at the very end, which way that points, and where the camera ends up."""
    head = BODIES.index("neck_pitch_link") if "neck_pitch_link" in BODIES else 1
    turned = Quaternion(A["rot"][-1, head])
    rest, faces = YARD + Vector(A["pos"][-1, head]) + turned @ Vector((0.04, 0, 0.07)), turned @ Vector((1, 0, 0))
    faces = Vector((faces.x, faces.y, 0)).normalized() if faces.xy.length > 0.3 else Vector((1, -0.3, 0)).normalized()
    return rest, faces, rest + faces * 0.95 + Vector((0, 0, 0.32))


def heap(parts, mats, grey):
    """The yard's scrap: copies of the robot's own parts, settled by the physics engine."""
    by = {i: made for i, made, _, _ in parts}
    rust = R.material("scrap", (0.2, 0.19, 0.18), 0.0, 0.6, 0.0) if grey else None
    dull = [] if grey else [M.real(f"scrap {k}") for k in range(1, 9)]
    for i, (name, c) in enumerate(json.loads(str(A["scrap"]))):
        rows = [Matrix.Translation(YARD) @ mat4(p[i], q[i]) for p, q in zip(A["scrap_pos"], A["scrap_rot"])]
        for o in by.get(name, []) if name != "head" else []:        # one face in the yard, its own
            n = bpy.data.objects.new(f"scrap {i}", o.data)
            bpy.context.collection.objects.link(n)
            n.scale = o.scale
            for k in n.material_slots:
                k.link, k.material = "OBJECT", rust or dull[i % len(dull)]
            bake(n, [m @ Matrix.Translation(Vector(o["c"]) - Vector(c)) for m in rows], MARK["yard"])
    rng, big, small = random.Random(9), *([x for x in parts if lo < x[3].length < hi and x[0] != "head"] for lo, hi in ((0.09, 0.5), (0.02, 0.10)))
    face, _, eye = last_look()
    for i in range(7400):                                           # more of it, half buried in the mound, out of the physics; the small stuff fills the gaps
        _, made, c, size = rng.choice(big if i < 2400 else small)
        a, r = rng.random() * 2 * math.pi, math.sqrt(rng.random())
        mx, my, mz = (float(x) for x in A["mound"])
        at = YARD + Vector((mx * r * math.cos(a), my * r * math.sin(a), mz * math.sqrt(1 - r * r) - 0.01))
        along = (eye - face).normalized()
        if (at - face - along * min(max((at - face).dot(along), 0), 1)).length < (0.16 if i < 2400 else 0.06) + size.length / 2:
            continue                                               # nothing between the last camera and its face
        q = Quaternion(Vector([rng.gauss(0, 1) for _ in range(3)]).normalized(), rng.random() * 6.3).to_matrix().to_4x4()
        for o in made:
            n = bpy.data.objects.new(f"buried {i}", o.data)
            bpy.context.collection.objects.link(n)
            for k in n.material_slots:
                k.link, k.material = "OBJECT", rust or dull[i % len(dull)]
            n.matrix_world = Matrix.Translation(at) @ q @ Matrix.Translation(Vector(o["c"]) - c) @ Matrix.Diagonal((*o.scale, 1))
    bpy.ops.mesh.primitive_uv_sphere_add(segments=64, ring_count=32, location=YARD)
    o = bpy.context.object
    o.scale = [x * 0.97 for x in A["mound"]]
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    bpy.ops.object.shade_smooth()
    o.data.materials.append(M.real("debris"))


def spot(name, at, aim, watts, angle, size, colour=(1, 0.95, 0.86), blend=0.18):
    d = bpy.data.lights.new(name, "SPOT")
    d.energy, d.spot_size, d.spot_blend, d.shadow_soft_size, d.color = watts, math.radians(angle), blend, size, colour
    o = bpy.data.objects.new(name, d)
    o.location = at
    o.rotation_euler = (Vector(aim) - Vector(at)).to_track_quat("-Z", "Y").to_euler()
    bpy.context.collection.objects.link(o)
    return o


def smooth(x, secs):
    w = np.exp(-0.5 * (np.arange(-3 * secs * FPS, 3 * secs * FPS + 1) / (secs * FPS)) ** 2)
    pad = len(w) // 2
    return np.convolve(np.pad(x, pad, mode="edge"), w / w.sum(), "valid")[:len(x)]


def stage_and_camera(sc):
    bpy.ops.mesh.primitive_plane_add(size=90, location=(0, YARD.y / 2, 0))
    bpy.context.object.data.materials.append(M.real("concrete"))
    sc.world = bpy.data.worlds.new("black")
    sc.world.use_nodes = True
    bg = next(n for n in sc.world.node_tree.nodes if n.type == "BACKGROUND")
    bg.inputs["Color"].default_value, bg.inputs["Strength"].default_value = (0, 0, 0, 1), 0.0
    if LOOK != "grey":
        M.studio(sc.world, 0.12)
    taken, yard, end = MARK["taken"], MARK["yard"], MARK["end"]
    walk = [smooth(np.concatenate((A["pos"][:taken, 1, i], A["magnet"][taken:yard, i], np.full(end - yard, A["magnet"][yard - 1, i]))), 0.35) for i in (0, 1)]
    for name, at, watts, angle, size, colour in (("key", (2.3, 1.3, 6.8), 2600, 34, 0.10, (1, 0.94, 0.84)), ("rim", (-3.4, -1.6, 4.2), 1500, 50, 0.25, (0.62, 0.78, 1.0)),
                                                 ("fill", (4.5, -2.4, 1.6), 50, 70, 0.8, (0.8, 0.88, 1.0)),
                                                 ("under", (4.4, -2.4, 0.5), 1100, 70, 0.5, (1.0, 0.80, 0.55))):           # lights it and the magnet's face from below
        o = spot(name, at, (0, 0, 2.6 if name == "under" else 0.7), watts, angle, size, colour)
        if name == "under":
            for f, w in ((0, 0), (MARK["doom"] - 4, 0), (MARK["doom"] + int(0.8 * FPS), 1.3 * watts), (taken, watts)):
                o.data.energy = w
                o.data.keyframe_insert("energy", frame=f)
        turn = o.rotation_euler.to_matrix().to_4x4()
        bake(o, [Matrix.Translation(Vector(at) + Vector((x, y, 0))) @ turn for x, y in zip(*walk)])

    cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
    bpy.context.collection.objects.link(cam)
    sc.camera, cam.data.lens = cam, 45
    T = {k: v / FPS for k, v in MARK.items()}
    # seconds: round it (0 is in front), metres away, lens height, height looked at
    shots = [(0.0, 26, 4.8, 1.2, 1.80), (T["land"] - 0.4, 30, 4.4, 1.2, 1.80), (T["hit"] - 0.2, 34, 4.3, 0.9, 1.45), (T["hit"] + 0.3, 36, 3.5, 0.75, 0.90), (T["hit"] + 1.0, 34, 3.3, 0.85, 1.0), (T["shake"] + 0.2, 14, 2.9, 1.2, 1.18),
             (T["shake"] + 1.5, 2, 2.6, 1.4, 1.30), (T["see"] + 0.8, 0, 2.2, 1.5, 1.42), (T["see"] + 2.6, 5, 1.7, 1.58, 1.50), (T["joy"] + 0.5, 8, 3.6, 0.9, 1.22), (T["joy"] + 2.0, 6, 3.6, 0.9, 1.18), (T["walk"] + 0.9, 8, 3.4, 1.0, 1.05),
             (T["wave"] + 0.6, 12, 3.1, 1.30, 1.18), (T["wave"] + 2.2, 12, 3.0, 1.30, 1.18), (T["heart"] + 1.0, -2, 2.5, 1.35, 1.24), (T["heart"] + 2.2, -4, 2.5, 1.35, 1.24),
             (T["waltz"] + 1.2, -6, 4.3, 0.65, 1.02), (T["waltz"] + 5.0, -22, 4.2, 0.65, 1.02), (T["proud"] + 0.9, 8, 3.2, 0.8, 1.14), (T["proud"] + 2.4, 10, 3.1, 0.8, 1.16),
             (T["doom"] + 1.0, 6, 5.2, 0.5, 1.85), (T["doom"] + 1.8, 4, 6.0, 0.5, 2.10), (T["taken"], -4, 6.4, 0.6, 2.15), (T["taken"] + 1.4, -8, 6.4, 0.6, 2.25),
             (T["taken"] + 3.4, -12, 7.0, 0.6, 2.35), (T["taken"] + 9, -12, 7.1, 0.6, 2.35)]
    ts, vals = np.array([s[0] for s in shots]), np.array([s[1:] for s in shots], float)
    grid = np.arange(end) / FPS
    stage = []
    each = [smooth(np.interp(grid, ts, v), 0.5) for v in vals.T]
    for f in range(end):
        az, d, h, look = (e[f] for e in each)
        eye = Vector((walk[0][f] + d * math.cos(math.radians(az)), walk[1][f] + d * math.sin(math.radians(az)), h))
        stage.append((eye, Vector((walk[0][f], walk[1][f], look))))
    rest, faces, last = last_look()
    broke, there = MARK["broke"], MARK["there"]
    over = [smooth(A["magnet"][:, i] + np.where(np.arange(end) < yard, 0, YARD[i]), 0.12) for i in (0, 1)]
    for name, at, aim, watts, angle, size, colour in (("yard key", (4.6, 3.6, 6.5), (0, 0, 0.6), 4200, 52, 0.12, (0.80, 0.88, 1.0)), ("yard rim", (-4.0, -2.0, 4.0), (0, 0, 0.7), 1300, 60, 0.15, (1.0, 0.66, 0.36)),
                                                     ("magnet", (6.5, -4.0, 2.2), (0, -0.6, 4.6), 4600, 66, 0.2, (1.0, 0.84, 0.62)), ("magnet rim", (-4.6, 4.0, 8.0), (0, -0.5, 4.9), 2000, 60, 0.2, (0.62, 0.78, 1.0))):
        o = spot(name, YARD + Vector(at), YARD + Vector(aim), watts, angle, size, colour, 0.6 if "magnet" in name else 0.5)
        goes = "magnet" in name                                    # two go along with the magnet, two wait at the heap
        for f, w in ((yard, 0), (yard + (there - yard) // 3, watts if goes else 0), (there - 20, watts)):
            o.data.energy = w
            o.data.keyframe_insert("energy", frame=f)
        if goes:
            m = o.rotation_euler.to_matrix().to_4x4()
            bake(o, [Matrix.Translation(Vector(at) + Vector((x, y, 0))) @ m for x, y in zip(*over)])
    hips = [smooth(A["pos"][yard:, 1, i], 0.12) for i in range(3)]
    rows = []
    for f, (eye, look) in enumerate(stage):                        # one shot: round it, then along with the magnet to the heap, in on the blow, then to its face
        t = (f - broke) / FPS
        if f >= yard:
            along, near, s = ease((f - yard) / (there - yard + 4)), ease((t + 1.7) / 1.8), ease((t - 2.4) / 2.8)
            body = YARD + Vector([h[f - yard] for h in hips])
            eye = eye.lerp(YARD + Vector((9.2, 1.2, 1.7)), along)
            look = Vector((over[0][f], look.y + over[1][f] - over[1][yard], look.z + (3.15 - look.z) * along + 2.0 * math.sin(math.pi * along)))
            look.y += (YARD.y - look.y) * along ** 4
            look.x = stage[f][1].x * (1 - along) + look.x * along
            look = look.lerp(body + Vector((0, 0, 0.1)), near)
            eye = eye.lerp(YARD + Vector((3.6, hips[1][broke - yard] + 0.5, 1.6)), near).lerp(last, s)
            look = look.lerp(rest, s)
        rows.append(Matrix.Translation(eye) @ (look - eye).to_track_quat("-Z", "Y").to_matrix().to_4x4())
    for hit, size, long in ((MARK["hit"], 0.035, 0.4), (MARK["clamp"], 0.09, 0.8), (MARK["broke"], 0.08, 1.0)):       # the blows shake the camera
        for i in range(int(long * FPS)):
            fade = size * (1 - i / (long * FPS)) ** 2
            rows[hit + i] = rows[hit + i] @ Matrix.Translation((fade * math.sin(2.9 * i + 1), fade * math.cos(2.3 * i), 0)) @ Matrix.Rotation(0.35 * fade * math.sin(2.1 * i), 4, "Z")
    bake(cam, rows)


def main():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc, grey = bpy.context.scene, LOOK == "grey"
    clay = R.material("clay", (0.42, 0.42, 0.43), 0.0, 0.5, 0.0)
    mats = {k: clay for k in R.LOOKS} if grey else {k: R.material(k, *v[1:]) for k, v in R.LOOKS.items()}
    stage_and_camera(sc)
    parts = robot(mats)
    magnet(grey)
    heap(parts, mats, grey)
    sc.render.fps, sc.frame_start, sc.frame_end = FPS, 0, MARK["end"] - 1
    sc.render.resolution_x, sc.render.resolution_y, sc.render.resolution_percentage = 1080, 1920, int(PERCENT)
    sc.view_settings.view_transform = "AgX"
    sc.render.use_persistent_data = True
    sc.render.use_motion_blur = True
    sc.render.motion_blur_shutter, sc.render.motion_blur_position = 0.4, "START"
    if grey:
        sc.render.engine = "BLENDER_EEVEE_NEXT"
        sc.eevee.taa_render_samples, sc.eevee.use_raytracing = 12, False
    else:
        sc.render.engine = "CYCLES"
        sc.cycles.samples, sc.cycles.use_denoising, sc.cycles.max_bounces = 48, True, 4
        pr = bpy.context.preferences.addons["cycles"].preferences
        pr.compute_device_type = "METAL"
        pr.get_devices()
        for dev in pr.devices:
            dev.use = True
        sc.cycles.device = "GPU"
    sc.render.image_settings.file_format = "PNG"
    if WHICH == "save":
        bpy.ops.wm.save_as_mainfile(filepath=str(R.OUT / "film.blend"))
        return
    a, _, b = WHICH.partition("-")
    frames = range(MARK["end"]) if WHICH == "all" else range(int(a), int(b) + 1) if b else [int(x) for x in WHICH.split(",")]
    for f in frames:
        sc.frame_set(f)
        sc.render.filepath = str(R.OUT / f"{f:04d}.png")
        if not Path(sc.render.filepath).exists():
            bpy.ops.render.render(write_still=True)


main()
