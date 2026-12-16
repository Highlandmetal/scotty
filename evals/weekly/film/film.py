"""The weekly film: Blender 4.2 --background --python film.py -- ROBOT_DIR OUT_DIR ACT.npz [grey|paint] [FRAMES] [PERCENT]

A black stage, one spotlight and a concrete floor. The week's robot comes together in the air out of its own parts, drops,
shakes it off, finds the camera, is glad, sees the magnet, runs too late, and is hauled off and dropped in the yard. moves.py made ACT.npz. FRAMES is all, 10-90, or
10,50,90; PERCENT is of 1080 x 1920. Any version drops in: parts are placed by its own design.json and robot.xml.
"""
import json
import math
import random
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Matrix, Quaternion, Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import paint as P  # noqa: E402
import render as R  # noqa: E402

ACT, LOOK, WHICH, PERCENT = [a or b for a, b in zip([*sys.argv[sys.argv.index("--") + 3:], "", "", "", ""], ("act.npz", "grey", "all", "50"))]
A = np.load(ACT)
FPS, MARK, BODIES = int(A["fps"]), json.loads(str(A["marks"])), [str(b) for b in A["bodies"]]
YARD = Vector((0, 80, 0))                                          # the yard is its own set, out of the stage's light
PARTS_FLY, SETTLED, HANG = 0.6, 0.15, 0.9                          # s each part takes to close in; s standing before it wakes; s hung apart first
APART = (2.6, 1.75, 1.22)                                          # how far apart it hangs: deep, wide, tall, times its size


def ease(t):
    t = min(max(t, 0.0), 1.0)
    return t * t * (3 - 2 * t)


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
    parts, lost = [], []
    for p in d["parts"]:
        if p.get("fastener"):
            continue
        made = R.part(p, mats)
        if LOOK == "paint":
            P.dress(p, made)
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

    # in what order: legs from the floor up, the middle, arms from the shoulder out, the head; inner parts before outer
    def order(x):
        i, _, c, size = x
        arm = abs(c.y) > 0.16 and c.z > 0.5 * top
        return (2 if c.z > 0.86 * top else 1 if arm else 0, -c.z if arm else c.z, size.length)

    top = max(c.z + s.z / 2 for _, _, c, s in parts)
    parts.sort(key=order)
    rng, n, still = random.Random(4), len(parts), poses[0]
    air = float(A["air"])
    last_start = MARK["land"] / FPS - SETTLED - PARTS_FLY
    for k, (_, made, c, size) in enumerate(parts):
        begin = HANG + (last_start - HANG) * (k / max(n - 1, 1)) ** 0.8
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
    return parts


def lens(camera):
    """The camera's lenses: dark until it wakes, dark again in the yard."""
    if LOOK != "paint":
        for o in camera:
            o.data.materials.clear()
            o.data.materials.append(R.material("camera", (0.04, 0.04, 0.045), 0.0, 0.5, 0.0))
    P.lenses(camera)
    m = camera[0].data.materials[1]
    socket = next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED").inputs["Emission Strength"]
    on, hit, blink, out = MARK["land"], MARK["hit"], MARK["see"] + int(2.35 * FPS), MARK["broke"] + int(4.6 * FPS)
    for f, v in ((0, 0), (on, 6), (on + 2, 0), (on + 4, 9), (hit, 0), (hit + 3, 6), (hit + 5, 0), (hit + 9, 4), (hit + 11, 1), (hit + 14, 9), (blink, 0), (blink + 2, 9), (blink + 6, 0), (blink + 8, 9),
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
    """A scrap crane's lifting magnet on three chains."""
    r, half = (float(x) for x in A["disc"])
    e = bpy.data.objects.new("magnet", None)
    bpy.context.collection.objects.link(e)
    if grey:
        shell = iron = chain = R.material("magnet", (0.25, 0.25, 0.26), 0.0, 0.5, 0.0)
    else:
        shell, iron, chain = P.coat("crane yellow", (0.55, 0.27, 0.02), 0.0, 0.45, 1.0), P.coat("magnet iron", (0.09, 0.08, 0.075), 0.8, 0.5, 0.6), P.coat("chain", (0.05, 0.045, 0.04), 0.8, 0.5, 0.0)
    cylinder("shell", r, half * 1.5, half * 0.25, shell, e, 0.02)
    cylinder("rim", r * 1.03, half * 0.5, -half * 0.74, iron, e, 0.01)
    cylinder("core", r * 0.42, 0.012, -half * 0.995, iron, e)
    cylinder("cap", r * 0.45, half * 1.1, half * 1.4, shell, e, 0.03)
    for k in range(3):
        a = 2 * math.pi * k / 3 + 0.5
        foot, peak = Vector((0.8 * r * math.cos(a), 0.8 * r * math.sin(a), half)), Vector((0, 0, 1.15))
        o = cylinder("chain", 0.016, (peak - foot).length, 0, chain, e)
        o.location, o.rotation_mode = (foot + peak) / 2, "QUATERNION"
        o.rotation_quaternion = (peak - foot).to_track_quat("Z", "Y")
    cylinder("hook", 0.07, 0.2, 1.2, iron, e, 0.02)
    cylinder("cable", 0.018, 14, 8.2, chain, e)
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
    dull = [] if grey else [P.coat(f"scrap {k}", c, m, 0.6, 1.0) for k, (c, m) in enumerate((((0.10, 0.045, 0.02), 0.2), ((0.12, 0.11, 0.10), 0.7), ((0.05, 0.10, 0.13), 0.0), ((0.22, 0.19, 0.13), 0.0)))]
    for i, (name, c) in enumerate(json.loads(str(A["scrap"]))):
        rows = [Matrix.Translation(YARD) @ mat4(p[i], q[i]) for p, q in zip(A["scrap_pos"], A["scrap_rot"])]
        for o in by.get(name, []):
            n = bpy.data.objects.new(f"scrap {i}", o.data)
            bpy.context.collection.objects.link(n)
            n.scale = o.scale
            for k in n.material_slots:
                k.link, k.material = "OBJECT", rust or dull[i % len(dull)]
            bake(n, [m @ Matrix.Translation(Vector(o["c"]) - Vector(c)) for m in rows], MARK["yard"])
    rng, big = random.Random(9), [x for x in parts if 0.09 < x[3].length < 0.5]
    face, _, eye = last_look()
    for i in range(1300):                                           # more of it, half buried in the mound, out of the physics
        _, made, c, size = rng.choice(big)
        a, r = rng.random() * 2 * math.pi, math.sqrt(rng.random())
        mx, my, mz = (float(x) for x in A["mound"])
        at = YARD + Vector((mx * r * math.cos(a), my * r * math.sin(a), mz * math.sqrt(1 - r * r) - 0.01))
        along = (eye - face).normalized()
        if (at - face - along * min(max((at - face).dot(along), 0), 1)).length < 0.16 + size.length / 2:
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
    o.data.materials.append(R.material("mound", (0.02, 0.018, 0.016), 0.2, 0.9, 0.3, 40))


def concrete():
    """Dark power-floated concrete: cloudy, pitted, worn a little shiny in places."""
    m = bpy.data.materials.new("concrete")
    m.use_nodes = True
    t = m.node_tree
    b = next(n for n in t.nodes if n.type == "BSDF_PRINCIPLED")
    co = t.nodes.new("ShaderNodeTexCoord")

    def noise(scale, detail, lo, hi, a, c):
        n, k = t.nodes.new("ShaderNodeTexNoise"), t.nodes.new("ShaderNodeMapRange")
        n.inputs["Scale"].default_value, n.inputs["Detail"].default_value = scale, detail
        for s, v in zip(("From Min", "From Max", "To Min", "To Max"), (lo, hi, a, c)):
            k.inputs[s].default_value = v
        t.links.new(co.outputs["Object"], n.inputs["Vector"])
        t.links.new(n.outputs[0], k.inputs["Value"])
        return k.outputs[0]

    def mix(f, a, c):
        n = t.nodes.new("ShaderNodeMix")
        n.data_type = "RGBA"
        t.links.new(f, n.inputs[0])
        for i, v in ((6, a), (7, c)):
            if isinstance(v, tuple):
                n.inputs[i].default_value = (*v, 1)
            else:
                t.links.new(v, n.inputs[i])
        return n.outputs[2]

    cloud = mix(noise(0.9, 8, 0.3, 0.7, 0, 1), (0.075, 0.073, 0.070), (0.16, 0.155, 0.148))
    t.links.new(mix(noise(45, 6, 0.55, 0.75, 0, 0.6), cloud, (0.04, 0.038, 0.036)), b.inputs["Base Color"])
    t.links.new(noise(1.7, 6, 0.3, 0.7, 0.38, 0.72), b.inputs["Roughness"])
    bump = t.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value, bump.inputs["Distance"].default_value = 0.35, 0.002
    t.links.new(noise(120, 8, 0.3, 0.7, 0, 1), bump.inputs["Height"])
    t.links.new(bump.outputs["Normal"], b.inputs["Normal"])
    return m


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
    for at, size in ((Vector(), 60), (YARD, 60)):
        bpy.ops.mesh.primitive_plane_add(size=size, location=at)
        bpy.context.object.data.materials.append(concrete())
    sc.world = bpy.data.worlds.new("black")
    sc.world.use_nodes = True
    bg = next(n for n in sc.world.node_tree.nodes if n.type == "BACKGROUND")
    bg.inputs["Color"].default_value, bg.inputs["Strength"].default_value = (0, 0, 0, 1), 0.0
    taken, yard, end = MARK["taken"], MARK["yard"], MARK["end"]
    walk = [smooth(A["pos"][:yard, 1, i], 0.35) for i in (0, 1)]
    for name, at, watts, angle, size, colour in (("key", (2.3, 1.3, 6.8), 2600, 34, 0.10, (1, 0.94, 0.84)), ("rim", (-3.4, -1.6, 4.2), 700, 50, 0.25, (0.62, 0.78, 1.0)),
                                                 ("fill", (4.5, -2.4, 1.6), 50, 70, 0.8, (0.8, 0.88, 1.0)),
                                                 ("under", (3.2, -1.8, 0.5), 260, 60, 0.4, (1.0, 0.80, 0.55))):           # lights it and the magnet's face from below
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
    M = {k: v / FPS for k, v in MARK.items()}
    # seconds: round it (0 is in front), metres away, lens height, height looked at
    shots = [(0.0, 30, 4.9, 1.2, 1.80), (M["land"] - 0.3, 8, 4.5, 1.2, 1.80), (M["hit"] - 0.15, 4, 4.3, 0.9, 1.5), (M["hit"] + 0.25, 2, 3.7, 0.7, 0.95), (M["shake"], -4, 2.9, 1.2, 1.15), (M["shake"] + 1.4, -6, 2.6, 1.4, 1.28),
             (M["see"] + 0.5, 0, 2.1, 1.5, 1.42), (M["see"] + 2.4, 5, 1.6, 1.58, 1.50), (M["joy"] + 0.2, 5, 3.6, 0.9, 1.22), (M["joy"] + 1.6, 3, 3.6, 0.9, 1.18), (M["walk"] + 0.9, 2, 3.6, 0.95, 1.0),
             (M["wave"] + 0.4, 12, 3.1, 1.30, 1.18), (M["wave"] + 2.0, 12, 3.0, 1.30, 1.18), (M["heart"] + 0.9, -4, 2.5, 1.35, 1.24), (M["heart"] + 2.0, -4, 2.5, 1.35, 1.24),
             (M["waltz"] + 1.0, -6, 4.3, 0.65, 1.02), (M["waltz"] + 5.0, -28, 4.2, 0.65, 1.02), (M["proud"] + 0.7, 14, 3.2, 0.8, 1.14), (M["proud"] + 2.2, 12, 3.0, 0.8, 1.16),
             (M["doom"] + 0.8, 6, 3.9, 0.45, 1.55), (M["doom"] + 1.5, 4, 4.4, 0.5, 1.75), (M["flee"] + 0.5, -2, 4.8, 0.7, 1.65), (M["taken"], -6, 4.6, 0.7, 1.70), (M["taken"] + 1.2, -10, 4.4, 0.7, 1.90),
             (M["taken"] + 3.2, -12, 5.6, 0.6, 2.05), (M["taken"] + 9, -12, 5.8, 0.6, 2.05)]
    ts, vals = np.array([s[0] for s in shots]), np.array([s[1:] for s in shots], float)
    grid = np.arange(yard) / FPS
    rows = []
    each = [smooth(np.interp(grid, ts, v), 0.42) for v in vals.T]
    for f in range(yard):
        az, d, h, look = (e[f] for e in each)
        eye = Vector((walk[0][f] + d * math.cos(math.radians(az)), walk[1][f] + d * math.sin(math.radians(az)), h))
        rows.append(Matrix.Translation(eye) @ (Vector((walk[0][f], walk[1][f], look)) - eye).to_track_quat("-Z", "Y").to_matrix().to_4x4())
    rest, faces, last = last_look()
    spot("yard key", YARD + Vector((2.6, 3.0, 6.5)), YARD + Vector((-0.2, 0, 0.5)), 2400, 46, 0.12, (0.80, 0.88, 1.0), 0.5)
    spot("yard rim", YARD + Vector((-4.0, -2.0, 4.0)), YARD + Vector((0, 0, 0.7)), 1300, 60, 0.15, (1.0, 0.66, 0.36), 0.5)
    spot("yard magnet", YARD + Vector((5.0, -3.2, 2.2)), YARD + Vector((0, -0.6, 4.4)), 1500, 62, 0.2, (1.0, 0.84, 0.62), 0.6)
    spot("yard magnet rim", YARD + Vector((-3.6, 3.0, 6.0)), YARD + Vector((0, -0.5, 4.5)), 900, 60, 0.2, (0.62, 0.78, 1.0), 0.6)
    broke, n = MARK["broke"], end - yard
    hips = [smooth(A["pos"][yard:, 1, i], 0.12) for i in range(3)]
    for f in range(yard, end):
        t = (f - broke) / FPS
        near, s = ease((t + 0.75) / 0.8), ease((t - 2.4) / 2.8)    # wide on the magnet over the heap, in on the blow, then to its face
        body = YARD + Vector([h[f - yard] for h in hips])
        look = (YARD + Vector((0, 0, 2.75))).lerp(body + Vector((0, 0, 0.1)), near)
        eye = (YARD + Vector((6.8, 1.0, 1.5))).lerp(YARD + Vector((3.1, hips[1][broke - yard] + 0.5, 1.25)), near).lerp(last, s)
        rows.append(Matrix.Translation(eye) @ (look.lerp(rest, s) - eye).to_track_quat("-Z", "Y").to_matrix().to_4x4())
    for hit, size, long in ((MARK["hit"], 0.035, 0.4), (taken + int(0.7 * FPS), 0.03, 0.5), (MARK["broke"], 0.08, 1.0)):       # the blows shake the camera
        for i in range(int(long * FPS)):
            fade = size * (1 - i / (long * FPS)) ** 2
            rows[hit + i] = rows[hit + i] @ Matrix.Translation((fade * math.sin(2.9 * i + 1), fade * math.cos(2.3 * i), 0)) @ Matrix.Rotation(0.35 * fade * math.sin(2.1 * i), 4, "Z")
    bake(cam, rows)


def main():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc, grey = bpy.context.scene, LOOK != "paint"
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
