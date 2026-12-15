"""Runs inside Blender: a routed design drawn with its real wires, plugs and ties, for pictures people look at.

blender --background --factory-startup --python blender_harness.py -- design.json out_dir [options]
  --view 1,-1.4,0.9     the way the camera looks from (repeat it for more pictures)
  --focus lead_a,lead_b frame these leads (default: every lead)
  --hide a,b            parts not drawn (a trailing * matches); shells are never drawn
  --only-near 60        draw only parts within this many mm of the leads framed
  --plain               the leads as plain tubes: what the design had before
  --ghost 0.25          the parts this see-through (0: solid)
  --samples 64 --res 1600x1000 --blend out.blend

The harness comes from <design>-harness.json (harness.py writes it). Lengths in the files are mm, 1 unit here is 1 mm.
"""
import fnmatch
import json
import math
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Matrix, Vector

sys.path.append(str(Path(__file__).parent))
import harness3d as H3  # noqa: E402
from drop_sim import read_stl  # noqa: E402

RGB = dict(red=(0.52, 0.018, 0.014), black=(0.012, 0.012, 0.013), yellow=(0.78, 0.50, 0.02), white=(0.78, 0.78, 0.75), blue=(0.015, 0.09, 0.42),
           green=(0.02, 0.24, 0.06), orange=(0.80, 0.17, 0.012), grey=(0.24, 0.24, 0.25), gray=(0.24, 0.24, 0.25), brown=(0.12, 0.045, 0.018),
           violet=(0.17, 0.04, 0.34), purple=(0.17, 0.04, 0.34), clear=(0.75, 0.75, 0.72), pink=(0.75, 0.25, 0.30))
SKIN = dict(silicone=dict(rough=0.46, sheen=0.35, spec=0.35), ptfe=dict(rough=0.26, spec=0.5), etfe=dict(rough=0.20, spec=0.5),
            fep=dict(rough=0.16, spec=0.5), pfa=dict(rough=0.18, spec=0.5), pvc=dict(rough=0.34, spec=0.5), pe=dict(rough=0.3, spec=0.5))
PART = (("carbon", ((0.018, 0.018, 0.020), 0.34, 0.0)), ("twill", ((0.018, 0.018, 0.020), 0.34, 0.0)), ("7075", ((0.56, 0.57, 0.58), 0.34, 1.0)), ("6061", ((0.56, 0.57, 0.58), 0.34, 1.0)),
        ("al", ((0.56, 0.57, 0.58), 0.36, 1.0)), ("ti", ((0.42, 0.40, 0.38), 0.38, 1.0)), ("steel", ((0.50, 0.50, 0.51), 0.3, 1.0)),
        ("17-4", ((0.50, 0.50, 0.51), 0.3, 1.0)), ("304", ((0.50, 0.50, 0.51), 0.3, 1.0)), ("brass", ((0.70, 0.48, 0.17), 0.3, 1.0)),
        ("glass", ((0.30, 0.31, 0.28), 0.45, 0.0)), ("pc", ((0.5, 0.52, 0.55), 0.15, 0.0)))
MAT = {}


def material(name, colour, rough=0.4, metal=0.0, spec=0.5, sheen=0.0, alpha=1.0, bump=None):
    if name in MAT:
        return MAT[name]
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    b = next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED")

    def put(v, *names):
        for k in names:
            if k in b.inputs:
                b.inputs[k].default_value = v
                return
    put((*colour, 1.0), "Base Color")
    put(rough, "Roughness")
    put(metal, "Metallic")
    put(spec, "Specular IOR Level", "Specular")
    put(sheen, "Sheen Weight", "Sheen")
    put(alpha, "Alpha")
    if bump:
        bump(nt, b)
    m.diffuse_color = (*colour, alpha)
    MAT[name] = m
    return m


def braid(nt, b):
    """Expandable braid: yarns crossing at 45 degrees round the sleeve, from the tube's own coordinates (mm)."""
    uv = nt.nodes.new("ShaderNodeUVMap")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(uv.outputs[0], sep.inputs[0])

    def M(op, x, y):
        n = nt.nodes.new("ShaderNodeMath")
        n.operation = op
        for k, v in enumerate((x, y)):
            if hasattr(v, "node"):
                nt.links.new(v, n.inputs[k])
            elif v is not None:
                n.inputs[k].default_value = v
        return n.outputs[0]
    k = 2 * math.pi / 1.3
    p = M("SINE", M("MULTIPLY", M("ADD", sep.outputs[0], sep.outputs[1]), k), None)
    q = M("SINE", M("MULTIPLY", M("SUBTRACT", sep.outputs[0], sep.outputs[1]), k), None)
    h = M("MAXIMUM", p, q)
    bp = nt.nodes.new("ShaderNodeBump")
    bp.inputs["Distance"].default_value = 0.16
    bp.inputs["Strength"].default_value = 0.9
    nt.links.new(h, bp.inputs["Height"])
    nt.links.new(bp.outputs[0], b.inputs["Normal"])
    r = nt.nodes.new("ShaderNodeMapRange")
    r.inputs["From Min"].default_value = -1
    r.inputs["To Min"].default_value, r.inputs["To Max"].default_value = 0.004, 0.030
    nt.links.new(h, r.inputs["Value"])
    c = nt.nodes.new("ShaderNodeCombineColor")
    for i in range(3):
        nt.links.new(r.outputs[0], c.inputs[i])
    nt.links.new(c.outputs[0], b.inputs["Base Color"])


def mesh(name, v, f, mat, uv=None, smooth=True, coll=None):
    me = bpy.data.meshes.new(name)
    me.from_pydata(np.asarray(v, float).tolist(), [], [list(map(int, q)) for q in f])
    if uv is not None:
        lay = me.uv_layers.new(name="UVMap")
        lay.data.foreach_set("uv", np.asarray(uv, np.float32).ravel())
    if smooth:
        me.polygons.foreach_set("use_smooth", np.ones(len(me.polygons), bool))
    me.materials.append(mat)
    o = bpy.data.objects.new(name, me)
    (coll or bpy.context.scene.collection).objects.link(o)
    return o


def tube(name, pts, r, mat, sides=14, ends=True):
    """A round wire swept along its points, with coordinates along and round it in mm."""
    p = np.asarray(pts, float)
    if len(p) < 2:
        return None
    _, u, w = H3.frames(p)
    a = np.linspace(0, 2 * math.pi, sides, endpoint=False)
    ring = np.cos(a)[None, :, None] * u[:, None] + np.sin(a)[None, :, None] * w[:, None]
    v = (p[:, None] + r * ring).reshape(-1, 3)
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
    n = len(p)
    i, k = (x.ravel() for x in np.meshgrid(np.arange(n - 1), np.arange(sides), indexing="ij"))
    k2 = (k + 1) % sides
    f = np.stack([i * sides + k, i * sides + k2, (i + 1) * sides + k2, (i + 1) * sides + k], 1)
    c = 2 * math.pi * r / sides
    uv = np.stack([np.stack([s[i], k * c], 1), np.stack([s[i], (k + 1) * c], 1), np.stack([s[i + 1], (k + 1) * c], 1), np.stack([s[i + 1], k * c], 1)], 1)
    f = f.tolist()
    uv = uv.reshape(-1, 2).tolist()
    if ends:
        f += [list(range(sides))[::-1], list(range((n - 1) * sides, n * sides))]
        uv += [[0, 0]] * (2 * sides)
    return mesh(name, v, f, mat, uv)


def block(name, c, z, w, size, mat, bevel=0.3, taper=0.0):
    """A bevelled box: its near face centred on c, size (along z, along w, across)."""
    z, w = H3.unit(z), H3.unit(w)
    h = np.cross(z, w)
    L, W, H = size
    q = [(-1, -1), (1, -1), (1, 1), (-1, 1)]
    v = [np.asarray(c, float) + w * a * W / 2 + h * b * H / 2 for a, b in q] + \
        [np.asarray(c, float) + z * L + (w * a * W / 2 + h * b * H / 2) * (1 - taper) for a, b in q]
    f = [(3, 2, 1, 0), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
    o = mesh(name, v, f, mat, smooth=False)
    if bevel:
        m = o.modifiers.new("bevel", "BEVEL")
        m.width, m.segments, m.limit_method = min(bevel, 0.2 * min(size)), 2, "ANGLE"
    return o


def rod(name, a, b, r, mat, sides=20):
    a, b = np.asarray(a, float), np.asarray(b, float)
    return tube(name, [a, (a + b) / 2, b], r, mat, sides)


def prism(name, c, z, w, outline, L, mat):
    z, w = H3.unit(z), H3.unit(w)
    h = np.cross(z, w)
    n = len(outline)
    v = [np.asarray(c, float) + w * a + h * b + z * t for t in (0, L) for a, b in outline]
    f = [list(range(n))[::-1], list(range(n, 2 * n))] + [(k, (k + 1) % n, n + (k + 1) % n, n + k) for k in range(n)]
    o = mesh(name, v, f, mat, smooth=False)
    m = o.modifiers.new("bevel", "BEVEL")
    m.width, m.segments, m.limit_method = 0.3, 2, "ANGLE"
    return o


def plug(q, conns):
    """A plug at its maker's size: its housing, a hole and a seal of shadow for each wire, its latch or its cups."""
    c, z, w = conns[q["type"]], np.array(q["dir"]), np.array(q["wide"])
    h = np.cross(z, w)
    L, W, H = q["size"]
    back, n, t = np.array(q["back"]), q["n"], q["type"]
    body = dict(white=((0.74, 0.72, 0.66), 0.42), black=((0.015, 0.015, 0.016), 0.42), yellow=((0.80, 0.50, 0.015), 0.38), grey=((0.16, 0.16, 0.17), 0.45),
                gold=((0.83, 0.58, 0.22), 0.22), silver=((0.75, 0.75, 0.74), 0.22)).get(c.get("colour") or "silver", ((0.7, 0.55, 0.3), 0.25))
    metal = float(c.get("colour") in ("gold", "silver", None))
    m = material(f"plug {c.get('colour')}", *body, metal=metal)
    dark = material("inside a plug", (0.003, 0.003, 0.003), 0.8)
    gold = material("gold contact", (0.83, 0.58, 0.22), 0.22, metal=1.0)
    front = back - z * L
    x = lambda k: w * (k - (n - 1) / 2) * (q["pitch"] or 0)
    if t.startswith(("xt", "mt", "mr")):                         # AMASS: two corners cut off, its solder cups behind
        k = 0.28 * H
        out = [(-W / 2, -H / 2), (W / 2 - k, -H / 2), (W / 2, -H / 2 + k), (W / 2, H / 2 - k), (W / 2 - k, H / 2), (-W / 2, H / 2)]
        prism(q["id"], front, z, w, out, L, m)
        for j in range(n):
            e = back + x(j)
            od = min(0.42 * H, 0.45 * (q["pitch"] or H))
            rod(f"{q['id']} cup {j}", e - z * 1.0, e + z * 2.2, od, gold)
            rod(f"{q['id']} shrink {j}", e + z * 1.4, e + z * 8.0, od * 1.06, material("heat shrink", (0.02, 0.02, 0.022), 0.5))
    elif t.startswith("bullet"):
        rod(q["id"], front, back, W / 2, m)
    elif t.startswith(("sma", "mcx", "ufl")):                    # coax: its nut or snap ring, a neck, the crimp and its shrink
        a = np.arange(6) * math.pi / 3
        if t.startswith("sma"):
            prism(f"{q['id']} nut", front, z, w, [(W / 2 * math.cos(k), W / 2 * math.sin(k)) for k in a], 0.42 * L, m)
        else:
            rod(f"{q['id']} ring", front, front + z * 0.42 * L, W / 2, m, 32)
        rod(f"{q['id']} neck", front + z * 0.40 * L, front + z * 0.62 * L, 0.36 * W, m, 32)
        rod(f"{q['id']} crimp", front + z * 0.60 * L, back, 0.27 * W, m, 32)
        rod(f"{q['id']} shrink", back - z * 0.18 * L, back + z * 5, 0.30 * W, material("heat shrink", (0.02, 0.02, 0.022), 0.5), 24)
    else:                                                        # a crimp housing: a hole a wire, a latch on top
        block(q["id"], front, z, w, (L, W, H), m, 0.25)
        for j in range(n):
            rod(f"{q['id']} hole {j}", back + x(j) - z * 0.6, back + x(j) + z * 0.04, min(0.40 * (q["pitch"] or W), 0.36 * H), dark)
        block(f"{q['id']} latch", front + h * (H / 2 + 0.2) + z * 0.15 * L, z, w, (0.7 * L, 0.45 * W, 0.5), m, 0.12)


def tie(t):
    """A cable tie round its leads, its head, and the mount it is laced through, its foot on the part."""
    nylon = material("nylon, black", (0.014, 0.014, 0.015), 0.4)
    z = np.array(t["dir"], float)
    c0 = np.mean([q["at"] for q in t["round"]], axis=0)
    foot = np.array(t["foot"], float)
    up = H3.unit((c0 - foot) - z * ((c0 - foot) @ z))
    side = np.cross(z, up)
    at = [((np.array(q["at"]) - c0) @ side, (np.array(q["at"]) - c0) @ up, q["r"]) for q in t["round"]]
    a = np.linspace(0, 2 * math.pi, 48, endpoint=False)
    n = np.stack([np.cos(a), np.sin(a)], 1)
    best = np.array([[c[0] * e[0] + c[1] * e[1] + c[2] for c in at] for e in n]).argmax(1)
    inner = np.array([[at[b][0] + at[b][2] * e[0], at[b][1] + at[b][2] * e[1]] for b, e in zip(best, n)])
    rim = min(2 * max(q["r"] for q in t["round"]), 2.5)          # a thin loom takes a 1.8-2.5 mm tie
    wide, thick = max(1.8, rim), 0.9 if rim > 2 else 0.7
    rings = [inner + n * 0.03, inner + n * thick]
    v = [c0 + side * p[0] + up * p[1] + z * s * wide / 2 for s in (-1, 1) for r in rings for p in r]
    k = len(a)
    f = []
    for j in range(k):
        j2 = (j + 1) % k
        f += [(k + j, k + j2, 3 * k + j2, 3 * k + j), (j2, j, 2 * k + j, 2 * k + j2), (j, j2, k + j2, k + j), (2 * k + j2, 2 * k + j, 3 * k + j, 3 * k + j2)]
    mesh(t["id"], v, f, nylon)
    s = max(p[0] + p[2] for p in at)
    block(f"{t['id']} head", c0 + side * (s + 0.2) - z * 0, side, z, (thick + 1.8, wide + 1.2, wide + 0.9), nylon, 0.25)
    low = min(p[1] - p[2] for p in at)                           # the mount, from its foot to under the band
    gap = float(-(foot - c0) @ up) + low - thick
    base = material("tie mount, nylon", (0.03, 0.03, 0.032), 0.5)
    tall = min(1.4, max(0.5, gap))
    block(f"{t['id']} foot", foot, up, z, (tall, 5.0, 5.0), base, 0.25)
    if gap > tall + 0.2:
        block(f"{t['id']} post", foot + up * (tall - 0.1), up, z, (gap - tall + 0.3, 2.6, 2.6), base, 0.2)


def solid(p, base, alpha):
    if p.get("mesh"):
        files = [p["mesh"]] if isinstance(p["mesh"], str) else p["mesh"]
        t = np.concatenate([read_stl(base / f) for f in files]) + np.array(p.get("pos", (0, 0, 0)), float)
    elif p.get("box"):
        from drop_sim import box_tris
        b, at = np.array(p["box"], float) / 2, np.array(p.get("pos", (0, 0, 0)), float)
        t = box_tris(at - b, at + b)
    else:
        return None
    v, i = np.unique(np.round(t.reshape(-1, 3), 4), axis=0, return_inverse=True)
    f = i.reshape(-1, 3)
    f = f[(f[:, 0] != f[:, 1]) & (f[:, 1] != f[:, 2]) & (f[:, 0] != f[:, 2])]
    m = str(p.get("material") or "").lower()
    col = next((c for k, c in PART if m.startswith(k) or f" {k}" in m), ((0.10, 0.10, 0.11), 0.5, 0.0) if p.get("kind") == "bought" else ((0.20, 0.20, 0.21), 0.5, 0.0))
    o = mesh(p["id"], v, f, material(f"part {col} {alpha}", col[0], col[1], metal=col[2], alpha=alpha), smooth=False)
    try:                                                         # (4.1 on: by angle as a flag on the edges)
        o.data.set_sharp_from_angle(angle=math.radians(32))
        o.data.polygons.foreach_set("use_smooth", np.ones(len(o.data.polygons), bool))
    except AttributeError:
        o.data.polygons.foreach_set("use_smooth", np.ones(len(o.data.polygons), bool))
        o.data.use_auto_smooth, o.data.auto_smooth_angle = True, math.radians(32)
    return o


def stage(lo, hi, view, res, samples):
    sc = bpy.context.scene
    try:
        sc.render.engine = "CYCLES"
        pref = bpy.context.preferences.addons["cycles"].preferences
        for kind in ("METAL", "OPTIX", "CUDA", "HIP"):
            try:
                pref.compute_device_type = kind
            except TypeError:
                continue
            pref.get_devices()
            if any(x.type == kind for x in pref.devices):
                for x in pref.devices:
                    x.use = True
                sc.cycles.device = "GPU"
                break
    except (TypeError, KeyError):
        pass
    sc.cycles.samples, sc.cycles.use_denoising, sc.cycles.transparent_max_bounces = samples, True, 24
    sc.render.resolution_x, sc.render.resolution_y = res
    sc.view_settings.look = next((x for x in ("AgX - Medium High Contrast", "Medium High Contrast") if x in _looks(sc)), sc.view_settings.look)
    w = bpy.data.worlds.new("stage")
    w.use_nodes = True
    bg = next(n for n in w.node_tree.nodes if n.type == "BACKGROUND")
    bg.inputs[0].default_value, bg.inputs[1].default_value = (0.30, 0.31, 0.33, 1), 1.0
    sc.world = w
    c, R = (lo + hi) / 2, max(float(np.linalg.norm(hi - lo)) / 2, 5.0)
    d = H3.unit(view)
    side = H3.unit(np.cross(d, (0, 0, 1)) if abs(d[2]) < 0.95 else (1, 0, 0))
    up = np.cross(side, d) * (1 if np.cross(side, d)[2] >= 0 else -1)
    for at, size, power in (((d * 0.8 + up * 1.6 + side * 1.2), 1.8, 26), ((d * 0.9 - side * 1.9 + up * 0.5), 1.4, 11), ((-d * 1.4 + up * 1.5 - side * 0.6), 1.6, 22)):
        l = bpy.data.lights.new("softbox", "AREA")
        l.size, l.energy = size * R, 14 * power * R * R
        o = bpy.data.objects.new("softbox", l)
        o.location = Vector(c + at * R * 1.8)
        o.rotation_euler = Vector(c - np.array(o.location)).to_track_quat("-Z", "Y").to_euler()
        sc.collection.objects.link(o)
    cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
    sc.collection.objects.link(cam)
    sc.camera = cam
    cam.data.lens, cam.data.sensor_width = 85, 36
    k = np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]) - c
    hx, hy = np.abs(k @ side).max(), np.abs(k @ up).max()
    need = max(hx / (18 / 85), hy / (18 / 85 * res[1] / res[0])) * 1.06 + np.abs(k @ d).max()
    cam.location = Vector(c + d * need)
    cam.rotation_euler = Matrix([side * (1 if np.linalg.det([side, up, d]) > 0 else -1), up, d]).transposed().to_euler()
    cam.data.clip_start, cam.data.clip_end = need * 0.01, need * 10


def _looks(sc):
    try:
        sc.view_settings.look = "\0"
    except TypeError as e:
        import re
        return re.findall(r"'([^']+)'", str(e))
    return []


def main():
    argv = sys.argv[sys.argv.index("--") + 1:]
    opt = lambda k, v=None: argv[argv.index(k) + 1] if k in argv else v
    design, out = Path(argv[0]), Path(argv[1])
    out.mkdir(parents=True, exist_ok=True)
    d = json.loads(design.read_bytes())
    base = Path(opt("--meshes")) if "--meshes" in argv else design.parent
    table = json.loads(Path(__file__).with_name("wires.json").read_bytes())
    bpy.ops.wm.read_factory_settings(use_empty=True)
    if "--plain" in argv or not d.get("harness", {}).get("model"):
        h = H3.describe({k: v for k, v in d.items() if k != "harness"}, table["wires"])
        for l in h["leads"]:
            l["conductors"], l["sleeve"] = [], None
        h["ties"] = []
    else:
        h = json.loads((design.parent / d["harness"]["model"]).read_bytes())
    focus = [x for x in opt("--focus", "").split(",") if x]
    pick = lambda i, pats: any(fnmatch.fnmatch(i, q) for q in pats)
    framed = [l for l in h["leads"] if not focus or pick(l["id"], focus)]
    pts = np.concatenate([np.array(l["pts"]) for l in framed])
    if "--box" in argv:
        b = np.array([float(x) for x in opt("--box").split(",")]).reshape(2, 3)
        lo, hi = b
    else:
        pad = max(6.0, 0.03 * float(np.ptp(pts, axis=0).max()))
        lo, hi = pts.min(0) - pad, pts.max(0) + pad
    hide, near = [x for x in opt("--hide", "").split(",") if x], float(opt("--only-near", 0))
    alpha = 1 - float(opt("--ghost", 0))
    for p in d["parts"]:
        if p.get("shell") or pick(p["id"], hide):
            continue
        o = solid(p, base, alpha)
        if o and near:
            c = np.array([tuple(v) for v in o.bound_box])
            if (c.min(0) > hi + near).any() or (c.max(0) < lo - near).any():
                bpy.data.objects.remove(o)
    tones = [(0.20, 0.45, 0.95), (0.52, 0.018, 0.014), (0.78, 0.78, 0.75), (0.78, 0.5, 0.02), (0.02, 0.24, 0.06)]
    for k, l in enumerate(h["leads"]):
        if not l["conductors"]:
            tube(l["id"], l["pts"], l["r"], material("a lead nobody specified", (0.62, 0.62, 0.60), 0.45) if "--plain" in argv else material(f"lead {k % 5}", tones[k % 5], 0.45))
            continue
        for j, c in enumerate(l["conductors"]):
            s = SKIN.get(c["insulation"], SKIN["pvc"])
            tube(f"{l['id']} {j}", c["pts"], c["od"] / 2, material(f"{c['insulation']} {c['colour']}", RGB.get(c["colour"], RGB["grey"]), **s), 12)
        if l.get("sleeve") == "braid" and len(l.get("sleeve_pts", [])) > 2:
            tube(f"{l['id']} braid", l["sleeve_pts"], l["r"], material("PET braid, black", (0.012, 0.012, 0.013), 0.55, sheen=0.5, bump=braid), 32, ends=False)
    for q in h["plugs"]:
        plug(q, table["connectors"])
    for t in h["ties"]:
        tie(t)
    res = tuple(int(x) for x in opt("--res", "1600x1000").split("x"))
    views = [argv[k + 1] for k, a in enumerate(argv) if a == "--view"] or ["1,-1.4,0.9"]
    for k, v in enumerate(views):
        for o in [o for o in bpy.data.objects if o.type in ("LIGHT", "CAMERA")]:
            bpy.data.objects.remove(o)
        stage(lo, hi, [float(x) for x in v.split(",")], res, int(opt("--samples", 64)))
        bpy.context.scene.render.filepath = str(out / f"{opt('--name', 'harness')}{'' if len(views) == 1 else f'-{k + 1}'}.png")
        if "--no-render" not in argv:
            bpy.ops.render.render(write_still=True)
    if "--blend" in argv:
        bpy.ops.wm.save_as_mainfile(filepath=str(Path(opt("--blend")).resolve()))


if __name__ == "__main__":
    main()
