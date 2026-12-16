"""The same pictures with the robot painted, for showing off: blender --background --python paint.py -- ROBOT_DIR OUT_DIR

Worn sky blue, cream, brass and dark bronze, and its camera's lenses lit. Paint and light are the picture's only: neither
is in the design, its mass or its score. Part ids are the spec book's, so any version can wear it.
"""
import re
import sys
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).parent))
import render as R  # noqa: E402

# (colour, metallic, roughness, how worn); first match on the part's id wins, an actuator's output is always brass
PAINT = dict(blue=((0.085, 0.27, 0.40), 0.0, 0.36, 1.0), cream=((0.72, 0.66, 0.50), 0.0, 0.4, 0.8), red=((0.42, 0.035, 0.02), 0.0, 0.38, 0.8),
             bronze=((0.085, 0.05, 0.036), 0.75, 0.4, 0.7), brass=((0.60, 0.37, 0.11), 1.0, 0.3, 0.0), steel=((0.50, 0.49, 0.52), 1.0, 0.3, 0.0),
             dark=((0.03, 0.032, 0.036), 0.3, 0.45, 0.3))
WEARS = ((r"^head$|_knee$|_hip_yaw$|_wrist_roll$|^battery$|proximal|[a-z]_middle_middle$|_(index|ring|little)_middle$|distal", "cream"), (r"^act_neck_pitch|^battery_strap|^pdb$", "red"),
         (r"^frame_(torso|pelvis)|thigh$|foot$|shoulder_pitch$|hip_roll$|hip_pitch$|waist_yaw$|ankle_pitch$", "blue"),
         (r"upper_arm$|forearm$|shoulder_(roll|yaw)$|elbow$|ankle_roll$|^act_neck_yaw|^act_._(thumb|index|middle|ring|little)", "bronze"),
         (r"link$|yoke$|seat$|knuckle|pin\d?$|pinion$|thumb_base$|tray$", "brass"), (r"shin$|palm$", "steel"), (r"^camera$|^computer$|^can_|^pdb", "dark"))


def coat(name, colour, metal, rough, worn):
    """Paint with its colour a little uneven, rubbed to bare metal along the edges and chipped here and there."""
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    t = m.node_tree
    new, link = t.nodes.new, t.links.new
    b = next(n for n in t.nodes if n.type == "BSDF_PRINCIPLED")
    b.inputs["Metallic"].default_value, b.inputs["Roughness"].default_value, b.inputs["Base Color"].default_value = metal, rough, (*colour, 1)
    if not worn:
        return m
    if not metal:
        b.inputs["Coat Weight"].default_value, b.inputs["Coat Roughness"].default_value = 0.35, 0.25
    co = new("ShaderNodeTexCoord")

    def noise(scale, lo, hi, detail=6.0):
        n, k = new("ShaderNodeTexNoise"), new("ShaderNodeMapRange")
        n.inputs["Scale"].default_value, n.inputs["Detail"].default_value = scale, detail
        k.inputs["From Min"].default_value, k.inputs["From Max"].default_value = lo, hi
        link(co.outputs["Object"], n.inputs["Vector"])
        link(n.outputs[0], k.inputs["Value"])
        return k.outputs[0]

    def maths(op, a, c, clamp=False):
        n = new("ShaderNodeMath")
        n.operation, n.use_clamp = op, clamp
        for i, v in enumerate((a, c)):
            if isinstance(v, (int, float)):
                n.inputs[i].default_value = v
            else:
                link(v, n.inputs[i])
        return n.outputs[0]

    def mix(f, a, c):
        n = new("ShaderNodeMix")
        n.data_type = "RGBA"
        link(f, n.inputs[0])
        for i, v in ((6, a), (7, c)):
            if isinstance(v, tuple):
                n.inputs[i].default_value = (*v, 1)
            else:
                link(v, n.inputs[i])
        return n.outputs[2]

    bevel, geo, dot = new("ShaderNodeBevel"), new("ShaderNodeNewGeometry"), new("ShaderNodeVectorMath")
    bevel.samples, bevel.inputs["Radius"].default_value, dot.operation = 8, 0.003, "DOT_PRODUCT"
    link(bevel.outputs[0], dot.inputs[0])
    link(geo.outputs["Normal"], dot.inputs[1])
    edge = maths("MULTIPLY", maths("SUBTRACT", 0.995, dot.outputs["Value"], True), 14.0, True)
    rub = maths("MULTIPLY", edge, noise(140, 0.38, 0.52), True)
    chips = maths("MULTIPLY", noise(110, 0.585, 0.605), noise(16, 0.46, 0.56), True)
    bare = maths("MULTIPLY", maths("MAXIMUM", rub, chips), worn, True)
    uneven = mix(noise(9, 0.3, 0.7), tuple(c * 0.5 for c in colour), tuple(min(1, c * 1.2) for c in colour))
    link(mix(bare, uneven, (0.36, 0.33, 0.30)), b.inputs["Base Color"])
    link(maths("MAXIMUM", bare, metal), b.inputs["Metallic"])
    link(maths("ADD", rough - 0.06, maths("MULTIPLY", noise(40, 0.3, 0.7), 0.14)), b.inputs["Roughness"])
    return m


def glow(colour, power):
    m = bpy.data.materials.new("glow")
    m.use_nodes = True
    b = next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    b.inputs["Base Color"].default_value = b.inputs["Emission Color"].default_value = (*colour, 1)
    b.inputs["Emission Strength"].default_value = power
    return m


def lenses(camera):
    """The floors of the camera's round recesses glow: its own faces, nothing added."""
    for o in camera:
        o.data.materials.append(glow((0.01, 0.30, 1.0), 6.0))
        front, lit = max(v.co.x for v in o.data.vertices), 0
        for f in o.data.polygons:
            if f.normal.x > 0.999 and 0.0005 < (front - f.center.x) * o.scale.x < 0.008:      # metres
                f.material_index, lit = 1, lit + 1
        print("lit faces", lit, flush=True)


def dress(p, made, coats={}):  # noqa: B006  the coats are made once a file
    if not coats:
        coats.update({k: coat(k, *v) for k, v in PAINT.items()})
    wear = next((c for want, c in WEARS if re.search(want, p["id"])), "steel")
    for o in made:
        o.data.materials.clear()
        o.data.materials.append(coats["brass" if o.name.split(".")[0].endswith("_output") else wear])


def main():
    def part(p, mats):
        made = plainly(p, mats)
        dress(p, made)
        if p["id"] == "camera":
            lenses(made)
        if p["id"] == "head":
            face.extend(made)
        return made

    def backdrop(sc, _):
        laid(sc, (0.022, 0.03, 0.04, 1))
        t = sc.node_tree
        end = next(n for n in t.nodes if n.type == "COMPOSITE")
        g = t.nodes.new("CompositorNodeGlare")
        g.glare_type, g.quality, g.threshold, g.size, g.mix = "FOG_GLOW", "HIGH", 1.6, 8, -0.2
        t.links.new(end.inputs["Image"].links[0].from_socket, g.inputs["Image"])
        t.links.new(g.outputs["Image"], end.inputs["Image"])

    face = []
    plainly, laid, R.part, R.plain = R.part, R.plain, part, backdrop
    shoot = R.shoot

    def more(name, objs, *a, **k):
        shoot(name, objs, *a, **k)
        if name == "front.png" and face:
            shoot("face.png", face + [o for o in objs if o.get("part") in ("camera", "act_neck_pitch")], (1, 0.38, 0.02), (1600, 1600), room=1.25)

    R.shoot = more
    R.main()


if __name__ == "__main__":
    main()
