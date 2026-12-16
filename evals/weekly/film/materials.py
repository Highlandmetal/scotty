"""Real materials for the film, never mixed by eye: Poly Haven's photographed surfaces at their own measured size where there
is one, ambientCG's library surfaces for clean machined metal and plastic (nobody has photographed those), and measured
metal colours from physicallybased.info. All CC0. Fetched once into LIB.
"""
import io
import json
import re
import urllib.request
import zipfile
from pathlib import Path

import bpy
import numpy as np
import paint

LIB = Path.home() / "scotty-weekly-runs" / "materials"
STEEL, ALUMINIUM = (0.669, 0.639, 0.598), (0.916, 0.923, 0.924)     # measured: stainless steel, aluminium
# name: (asset, metres a tile, or None for the photograph's own size; a measured colour in place of the library's; edge radius in metres; a colour the paint is
# mixed to, its chips and scratches staying the library's)
REAL = {
    # the robot: what its design says each part is made of
    "black anodised": ("Metal046A", 0.4, None, 0.0004), "aluminium": ("Metal050C", 0.4, ALUMINIUM, 0.0003), "stainless": ("Metal054A", 0.3, STEEL, 0.0002),
    "nylon": ("Plastic018A", 0.15, None, 0.0005), "powder black": ("Metal028", 0.4, None, 0.0004), "black plastic": ("Plastic012A", 0.15, None, 0.0003),
    "battery sleeve": ("Plastic015A", 0.3, None, 0.0005), "rubber": ("Rubber004", 0.75, None, 0.0),
    "wire red": ("Plastic007", 0.1, None, 0.0), "wire black": ("Plastic012A", 0.1, None, 0.0), "wire yellow": ("Plastic016A", 0.1, None, 0.0), "wire green": ("Plastic017A", 0.1, None, 0.0),
    # its colours, the owner's, on what it is truly made of: worn paint over aluminium, paint with no metal under it on the plastic parts, and the bronze and
    # the gold are anodised aluminium, not those metals
    "blue": ("PaintedMetal002", 0.5, None, 0.0005, "blue"), "cream": ("PaintedMetal002", 0.5, None, 0.0005, "cream"), "red": ("PaintedMetal004", 0.5, None, 0.0005, "red"),
    "cream plastic": ("Plastic013B", 0.3, None, 0.0005, "cream"), "bronze": ("Metal050C", 0.4, paint.PAINT["bronze"][0], 0.0004), "brass": ("Metal050C", 0.4, paint.PAINT["brass"][0], 0.0003),
    # the magnet, the yard, the stage: photographs
    "yellow steel": ("rusty_metal_03", None, None, 0.004), "worn steel": ("metal_plate_02", None, None, 0.003), "rust": ("rust_coarse_01", None, None, 0.003),
    "scrap 1": ("rusty_metal_05", None, None, 0.0), "scrap 2": ("rusty_metal_04", None, None, 0.0), "scrap 3": ("rusty_metal_02", None, None, 0.0), "scrap 4": ("rusty_metal_sheet", None, None, 0.0),
    "scrap 5": ("metal_plate_02", None, None, 0.0), "scrap 6": ("rust_coarse_01", None, None, 0.0), "scrap 7": ("green_metal_rust", None, None, 0.0), "scrap 8": ("blue_metal_plate", None, None, 0.0),
    "debris": ("Ground110", 2.1, None, 0.0), "concrete": ("concrete_floor_worn_001", None, None, 0.0),
}


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "asset-fetch/1"}), timeout=120) as r:
        return r.read()


def files(asset):
    """Its pictures on this disk, by what they say, and the metres one covers if the maker measured it."""
    at = LIB / asset
    if not (at / "info.json").exists():
        at.mkdir(parents=True, exist_ok=True)
        info = {"size": None, "maps": {}}
        if asset[0].isupper():                                      # ambientCG
            z = zipfile.ZipFile(io.BytesIO(get(f"https://ambientcg.com/get?file={asset}_2K-JPG.zip")))
            for n in z.namelist():
                for k in ("Color", "Roughness", "Metalness", "Displacement"):
                    if n == f"{asset}_2K-JPG_{k}.jpg":
                        (at / f"{k}.jpg").write_bytes(z.read(n))
                        info["maps"][k] = f"{k}.jpg"
        else:
            got = json.loads(get(f"https://api.polyhaven.com/files/{asset}"))
            for k, n in (("Diffuse", "Color"), ("arm", "ARM"), ("Displacement", "Displacement")):
                (at / f"{n}.jpg").write_bytes(get(got[k]["2k"]["jpg"]["url"]))
                info["maps"][n] = f"{n}.jpg"
            info["size"] = json.loads(get(f"https://api.polyhaven.com/info/{asset}"))["dimensions"][0] / 1000
        (at / "info.json").write_text(json.dumps(info))
    info = json.loads((at / "info.json").read_text())
    return {k: at / v for k, v in info["maps"].items()}, info["size"]


def real(name, made={}):  # noqa: B006  each is made once a file
    if name in made:
        return made[name]
    asset, size, colour, edge, tint = (*REAL[name], None)[:5]
    maps, measured = files(asset)
    m = made[name] = bpy.data.materials.new(name)
    m.use_nodes = True
    t = m.node_tree
    new, link = t.nodes.new, t.links.new
    b = next(n for n in t.nodes if n.type == "BSDF_PRINCIPLED")
    co, who, off, scale = new("ShaderNodeTexCoord"), new("ShaderNodeObjectInfo"), new("ShaderNodeVectorMath"), new("ShaderNodeVectorMath")
    off.operation, scale.operation = "ADD", "SCALE"                 # no two parts wear the same patch
    by = new("ShaderNodeVectorMath")
    by.operation, by.inputs[1].default_value = "MULTIPLY", (7.3, 3.1, 5.7)
    link(who.outputs["Random"], by.inputs[0])
    link(co.outputs["Object"], off.inputs[0])
    link(by.outputs[0], off.inputs[1])
    link(off.outputs[0], scale.inputs[0])
    scale.inputs["Scale"].default_value = 1 / (size or measured)

    def picture(k):
        i = new("ShaderNodeTexImage")
        i.image = bpy.data.images.load(str(maps[k]), check_existing=True)
        i.image.colorspace_settings.name = "sRGB" if k == "Color" else "Non-Color"
        i.projection, i.projection_blend = "BOX", 0.25
        link(scale.outputs[0], i.inputs["Vector"])
        return i.outputs["Color"]

    if tint:
        even, vary, chip = new("ShaderNodeRGBToBW"), new("ShaderNodeVectorMath"), new("ShaderNodeMix")
        own = picture("Color")
        px = np.empty(len(own.node.image.pixels), np.float32)
        own.node.image.pixels.foreach_get(px)
        c = np.clip(px.reshape(-1, 4)[::97, :3], 0, 1)
        usual = float(np.median(np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4) @ (0.2126, 0.7152, 0.0722)))
        vary.operation, chip.data_type = "SCALE", "RGBA"
        vary.inputs[0].default_value = [x / usual for x in paint.PAINT[tint][0]]          # as uneven as the library's, in this colour
        link(own, even.inputs[0])
        link(even.outputs[0], vary.inputs["Scale"])
        link(vary.outputs[0], chip.inputs[6])
        chip.inputs[7].default_value = (*ALUMINIUM, 1)             # where it is chipped, its own metal shows
        if "Metalness" in maps:
            link(picture("Metalness"), chip.inputs[0])
        else:
            chip.inputs[0].default_value = 0.0
        link(chip.outputs[2], b.inputs["Base Color"])
    elif colour:
        b.inputs["Base Color"].default_value = (*colour, 1)
    else:
        link(picture("Color"), b.inputs["Base Color"])
    if "ARM" in maps:
        s = new("ShaderNodeSeparateColor")
        link(picture("ARM"), s.inputs[0])
        link(s.outputs[1], b.inputs["Roughness"])
        link(s.outputs[2], b.inputs["Metallic"])
    else:
        link(picture("Roughness"), b.inputs["Roughness"])
        if "Metalness" in maps:
            link(picture("Metalness"), b.inputs["Metallic"])
    if name in ("debris", "concrete"):                             # dry ground: without this it mirrors the studio out to the horizon
        b.inputs["Specular IOR Level"].default_value = 0.0
    bump = new("ShaderNodeBump")
    bump.inputs["Strength"].default_value, bump.inputs["Distance"].default_value = 0.6, (size or measured) * (0.0006 if size else 0.004)
    link(picture("Displacement"), bump.inputs["Height"])
    if edge:                                                       # every real edge is broken a little, and catches the light
        r = new("ShaderNodeBevel")
        r.samples, r.inputs["Radius"].default_value = 4, edge
        link(r.outputs[0], bump.inputs["Normal"])
    link(bump.outputs[0], b.inputs["Normal"])
    return m


def wears(p, output=False):
    """A part's material by its own design."""
    said = " ".join(str(p.get(k) or "") for k in ("material", "process", "finish", "name")).lower()
    if output:
        return "aluminium"                                         # its design: turned and milled, not anodised
    if p["id"].startswith("act_"):
        return "black anodised"
    for words, name in ((("anodis", "anodiz"), "black anodised"), (("17-4", "steel", "4140", "4340", "316", "304"), "stainless"), (("pa12", "nylon", "pa6"), "nylon"),
                        (("rubber", "tpu", "silicone", "urethane"), "rubber"), (("6061", "7075", "alumin"), "aluminium"), (("li-ion", "inr21700", "battery", "molicel"), "battery sleeve"), (("jetson", "computer"), "powder black")):
        if any(w in said for w in words):
            return name
    return "black plastic"                                         # boards, adapters, cameras. shortcut: carbon fibre too, until a version has some


def painted(p, output=False):
    """Its part in the owner's colours: paint.py says which, this says what they are put on."""
    if output:
        return "brass"
    wear = next((c for want, c in paint.WEARS if re.search(want, p["id"])), "steel")
    said = str(p.get("material"))
    aluminium = p["id"].startswith("act_") or "7075" in said or "6061" in said
    if wear == "cream" and not aluminium:
        return "cream plastic"
    if wear in ("steel", "brass"):                                 # bare: whatever it truly is
        return wears(p) if not aluminium else "aluminium" if wear == "steel" else "brass"
    return {"dark": "powder black"}.get(wear, wear)


def studio(world, strength):
    """A photographed photo studio, seen only in reflections and as a breath of fill; the camera sees black."""
    at = LIB / "studio_small_09.hdr"
    if not at.exists():
        at.parent.mkdir(parents=True, exist_ok=True)
        at.write_bytes(get(json.loads(get("https://api.polyhaven.com/files/studio_small_09"))["hdri"]["2k"]["hdr"]["url"]))
    t = world.node_tree
    bg = next(n for n in t.nodes if n.type == "BACKGROUND")
    sky, ray, k = t.nodes.new("ShaderNodeTexEnvironment"), t.nodes.new("ShaderNodeLightPath"), t.nodes.new("ShaderNodeMath")
    sky.image = bpy.data.images.load(str(at))
    k.operation, k.inputs[1].default_value = "MULTIPLY", strength
    t.links.new(ray.outputs["Is Glossy Ray"], k.inputs[0])
    t.links.new(sky.outputs[0], bg.inputs["Color"])
    t.links.new(k.outputs[0], bg.inputs["Strength"])
