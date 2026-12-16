"""Pictures of a version, in Blender: blender --background --python render.py -- ROBOT_DIR OUT_DIR

Every part as it was drawn, in the finish its material says, on a plain studio floor: the whole robot from the front and
the back, the torso, a hand, and the robot in parts. Nothing is added or hidden but the screws' stand-ins; a part drawn
as a plain box shows as one.
"""
import json
import math
import re
import sys
from pathlib import Path

import bpy
from mathutils import Vector

ROOT, OUT = map(Path, sys.argv[sys.argv.index("--") + 1:][:2])
MM = 0.001
# what a part's own material says it looks like, first match wins: (words, colour, metallic, roughness, grain)
LOOKS = dict(soft=(("rubber", "tpu", "silicone", "elastomer", "urethane"), (0.03, 0.03, 0.032), 0.0, 0.8, 0.15),
             carbon=(("carbon", "cfrp"), (0.022, 0.023, 0.026), 0.3, 0.32, 0.0),
             black=(("black",), (0.016, 0.016, 0.018), 0.2, 0.45, 0.2),
             titanium=(("titanium", "ti-6al", "ti6al"), (0.46, 0.44, 0.42), 1.0, 0.34, 0.0),
             copper=(("copper", "brass", "bronze"), (0.72, 0.42, 0.22), 1.0, 0.3, 0.0),
             steel=(("steel", "4140", "4340", "17-4", "304", "316"), (0.5, 0.51, 0.53), 1.0, 0.26, 0.0),
             aluminium=(("alumin", "6061", "7075", "2024", "5052", "6082"), (0.56, 0.57, 0.59), 1.0, 0.36, 0.1),
             other=((), (0.3, 0.31, 0.33), 0.0, 0.55, 0.15))     # plastic, or a maker's part that doesn't say


def finish(p):
    said = " ".join(str(p.get(k, "")) for k in ("finish", "material")).lower()
    return next((k for k, v in LOOKS.items() if any(re.search(r"(?<![a-z0-9])" + re.escape(w), said) for w in v[0])), "other")     # a word's start: "output" is not TPU


def material(name, colour, metal, rough, grain, scale=900.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    t = m.node_tree
    b = next(n for n in t.nodes if n.type == "BSDF_PRINCIPLED")
    b.inputs["Base Color"].default_value = (*colour, 1)
    b.inputs["Metallic"].default_value, b.inputs["Roughness"].default_value = metal, rough
    if grain:
        noise, bump, co = t.nodes.new("ShaderNodeTexNoise"), t.nodes.new("ShaderNodeBump"), t.nodes.new("ShaderNodeTexCoord")
        noise.inputs["Scale"].default_value = scale
        bump.inputs["Strength"].default_value, bump.inputs["Distance"].default_value = grain, 0.0004
        t.links.new(co.outputs["Object"], noise.inputs["Vector"])
        t.links.new(noise.outputs[0], bump.inputs["Height"])
        t.links.new(bump.outputs["Normal"], b.inputs["Normal"])
    return m


def part(p, mats):
    made = []
    for f in [p["mesh"]] if isinstance(p.get("mesh"), str) else p.get("mesh") or []:
        f = (ROOT / f).resolve()
        if f.is_relative_to(ROOT.resolve()) and f.is_file():
            had = set(bpy.data.objects)
            bpy.ops.wm.stl_import(filepath=str(f), global_scale=MM)
            made += set(bpy.data.objects) - had
    if not made and p.get("box"):
        bpy.ops.mesh.primitive_cube_add(size=1)
        o = bpy.context.object
        o.scale = [max(x, 0.1) * MM for x in p["box"]]
        bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
        made = [o]
    for o in made:
        o.location = [x * MM for x in p.get("pos") or (0, 0, 0)]
        o["part"] = p["id"]
        o.data.materials.clear()
        o.data.materials.append(mats[finish(p)])
        bpy.ops.object.select_all(action="DESELECT")
        o.select_set(True)
        bpy.context.view_layer.objects.active = o
        bpy.ops.object.shade_smooth_by_angle(angle=math.radians(30))
    return made


def bounds(objs):
    pts = [o.matrix_world @ Vector(c) for o in objs for c in o.bound_box]
    return Vector([min(p[i] for p in pts) for i in range(3)]), Vector([max(p[i] for p in pts) for i in range(3)])


def light(name, at, aim, size, watts):
    d = bpy.data.lights.new(name, "AREA")
    d.shape, d.size, d.size_y, d.energy = "RECTANGLE", *size, watts
    o = bpy.data.objects.new(name, d)
    o.location = at
    o.rotation_euler = (Vector(aim) - Vector(at)).to_track_quat("-Z", "Y").to_euler()
    bpy.context.collection.objects.link(o)


def plain(sc, grey):
    """The picture laid over one flat colour."""
    sc.use_nodes = True
    t = sc.node_tree
    t.nodes.clear()
    got, over, out = (t.nodes.new(k) for k in ("CompositorNodeRLayers", "CompositorNodeAlphaOver", "CompositorNodeComposite"))
    over.inputs[1].default_value = grey
    t.links.new(got.outputs["Image"], over.inputs[2])
    t.links.new(over.outputs["Image"], out.inputs["Image"])


def shoot(name, objs, view, size, lens=85, room=1.08):
    sc = bpy.context.scene
    lo, hi = bounds(objs)
    c, v = (lo + hi) / 2, Vector(view).normalized()
    sc.render.resolution_x, sc.render.resolution_y = size
    cam = sc.camera
    cam.data.lens, cam.data.sensor_fit = lens, "AUTO"
    q = (-v).to_track_quat("-Z", "Y")
    cam.rotation_euler = q.to_euler()
    wide = cam.data.sensor_width / 2 / lens                        # half the picture's long side, per metre away
    tx, ty = (wide * min(1, size[0] / size[1]), wide * min(1, size[1] / size[0]))
    inv, away = q.inverted(), 0.0
    for p in (o.matrix_world @ Vector(k) for o in objs for k in o.bound_box):
        r = inv @ (p - c)
        away = max(away, abs(r.x) * room / tx + r.z, abs(r.y) * room / ty + r.z)
    cam.location = c + v * away
    cam.data.clip_end = 100
    sc.render.filepath = str(OUT / name)
    bpy.ops.render.render(write_still=True)
    print("picture", name, flush=True)


def main():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    d = json.loads((ROOT / "design.json").read_bytes())
    mats = {k: material(k, *v[1:]) for k, v in LOOKS.items()}
    by = {p["id"]: part(p, mats) for p in d.get("parts", []) if not p.get("fastener")}
    every = [o for v in by.values() for o in v]
    if not every:
        raise SystemExit("nothing was drawn")
    bpy.context.view_layer.update()
    lo, hi = bounds(every)
    mid, tall = (lo + hi) / 2, max((hi - lo).z, 0.1)
    bpy.ops.mesh.primitive_plane_add(size=200, location=(mid.x, mid.y, lo.z - 0.0005))
    floor = bpy.context.object
    floor.is_shadow_catcher = True                                 # only the shadow shows, on one plain grey
    sc.render.film_transparent = True
    plain(sc, (0.11, 0.112, 0.115, 1))
    sc.world = bpy.data.worlds.new("studio")
    sc.world.use_nodes = True
    bg = next(n for n in sc.world.node_tree.nodes if n.type == "BACKGROUND")
    bg.inputs["Color"].default_value, bg.inputs["Strength"].default_value = (0.18, 0.18, 0.18, 1), 1.0
    k = tall / 1.75
    at = lambda x, y, z: (mid.x + x * k, mid.y + y * k, lo.z + z * k)
    for s in (1, -1):                                              # the front is +x; the same again behind for the back
        light(f"key{s}", at(2.6 * s, 2.2, 2.9), at(0, 0, 1.0), (1.2 * k, 2.2 * k), 60 * k * k)
        light(f"rim{s}", at(1.2 * s, -2.8, 1.8), at(0, 0, 1.0), (0.5 * k, 2.6 * k), 70 * k * k)
        light(f"fill{s}", at(3.4 * s, -1.4, 1.0), at(0, 0, 0.9), (2.0 * k, 2.0 * k), 14 * k * k)
    cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
    bpy.context.collection.objects.link(cam)
    sc.camera = cam
    sc.render.engine = "CYCLES"
    sc.cycles.samples, sc.cycles.use_denoising, sc.cycles.max_bounces = 160, True, 6
    sc.view_settings.view_transform = "AgX"
    try:
        pr = bpy.context.preferences.addons["cycles"].preferences
        pr.compute_device_type = "METAL"
        pr.get_devices()
        for dev in pr.devices:
            dev.use = True
        sc.cycles.device = "GPU"
    except (TypeError, KeyError, AttributeError):
        pass                                                       # no graphics card it knows: the processor draws it
    sc.render.image_settings.file_format = "PNG"

    shoot("front.png", every, (1, 0.45, 0.08), (1600, 2000))
    shoot("back.png", every, (-1, -0.5, 0.12), (1600, 2000))
    near = lambda a, b: [o for o in every if a <= (lambda q: ((q[0] + q[1]) / 2).z - lo.z)(bounds([o])) <= b]
    torso = [o for o in near(0.52 * tall, 0.84 * tall) if abs(sum((bounds([o])[i].y for i in (0, 1))) / 2 - mid.y) < 0.16 * k]
    if torso:
        shoot("torso.png", torso, (1, 0.35, 0.05), (1600, 1600))
    fingers = [o for j in ("thumb_turn", "thumb", "index", "middle", "ring", "little") for o in by.get(f"act_l_{j}", [])]
    if fingers:
        a, b = bounds(fingers)
        grow = Vector((0.06, 0.06, 0.08)) * k
        hand = [o for o in every if all(a[i] - grow[i] <= (bounds([o])[0][i] + bounds([o])[1][i]) / 2 <= b[i] + grow[i] for i in range(3))]
        shoot("hand.png", hand, (0.35, 1, 0.15), (1600, 1600))
    for o in every:                                                # pushed apart from the middle, more across than up
        a, b = bounds([o])
        away = (a + b) / 2 - mid
        o.location += Vector((away.x * 1.6, away.y * 1.1, away.z * 0.45))
    bpy.context.view_layer.update()
    floor.location.z = bounds(every)[0].z - 0.001
    shoot("parts.png", every, (1, 0.55, 0.12), (1600, 2000))


if __name__ == "__main__":
    main()
