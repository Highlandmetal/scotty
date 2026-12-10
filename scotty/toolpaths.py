"""Tool paths for a 3-axis mill from a part's STEP: facing, adaptive roughing (the cut area grows ring by ring, so the
cutter never takes more than its radial engagement), rest roughing with the finishing tool, finishing walls and floors
(2.5D contours from the part's planar sections), drilling and peck cycles for the holes it finds, and 3D finishing
(parallel raster on the shallow freeform areas, waterline on the steep ones). Then posted for Grbl, LinuxCNC or a
Fanuc-style control (a Haas runs it), and the posted program is read back and cut in a z-map (scotty.cam_verify).

Speeds and feeds are Highland's (the site's cam-core.js: surface speed and chip load by ISO material group, from
Harvey Tool and Haas Tooling), with chip thinning for the light radial cuts of adaptive roughing and the spindle's power.

gmsh (GPL-2+) reads the STEP, shapely (BSD) offsets the sections and contourpy (BSD) traces levels; none is imported
here. run() starts this file under uv with them, JSON in on stdin, JSON out (the last line of stdout).
"""
from __future__ import annotations

import json
import math
import re
import shutil
import subprocess
import sys
from pathlib import Path

PKGS = ["gmsh==4.15.2", "shapely==2.1.2", "contourpy==1.3.3", "numpy"]
READS = (".step", ".stp", ".igs", ".iges")
CHORDS = 180                 # mesh points a full circle: a 10 mm radius is then off its circle by 1.5 um at most
SAG = 0.005                  # most a curved face's triangles may stand off it (mm): fillets along a long edge too

# The builders' published numbers and an assumed acceleration (none publish one): cam-core.js's MACHINES, plus a
# generic machine and a hobby router. power_kw is the spindle's rated power.
MACHINES = {
    "generic-vmc": dict(name="Generic 3-axis machining centre", max_rpm=10000, power_kw=11, rapid=25000, max_feed=10000,
                        accel=2450, jd=0.02, tool_change_s=4, spindle_ramp_s=2, travel=[760, 410, 510], post="fanuc",
                        src="est: a mid-size vertical machining centre"),
    "haas-vf2ss": dict(name="Haas VF-2SS", max_rpm=12000, power_kw=22.4, rapid=35560, max_feed=21160, accel=0.4 * 9810,
                       jd=0.02, tool_change_s=2.2, spindle_ramp_s=1.5, travel=[762, 406, 508], post="fanuc",
                       src="haas.co.uk VF-2SS page: 1,400 ipm rapids, 833 ipm cutting, 12,000 rpm, 30 hp"),
    "haas-vf2": dict(name="Haas VF-2", max_rpm=8100, power_kw=22.4, rapid=25400, max_feed=16510, accel=0.3 * 9810,
                     jd=0.02, tool_change_s=4.2, spindle_ramp_s=2, travel=[762, 406, 508], post="fanuc",
                     src="haas.co.uk VF-2 page: 1,000 ipm rapids, 650 ipm cutting, 8,100 rpm, 30 hp"),
    "grbl-router": dict(name="Hobby router on Grbl", max_rpm=24000, power_kw=1.25, rapid=5000, max_feed=5000, accel=500,
                        jd=0.01, tool_change_s=60, spindle_ramp_s=3, travel=[400, 400, 90], post="grbl",
                        src="est: a 1.25 kW router on a hobby gantry; the operator changes tools"),
}

# ---- materials: cam-core.js's ISO groups and starting values (vc m/min; fz mm a tooth at diameters; fn mm/rev per mm)
GROUPS = [
    (r"hardened|\b[4-6]\d\s*hrc\b", "H", "hardened steel"), (r"inconel|hastelloy|waspaloy|monel|superalloy|nimonic", "S-hrsa", "heat-resistant alloy"),
    (r"titanium|\bti[- ]?6|\bgr(ade)?\.? ?[25]\b|\bti\b", "S-ti", "titanium"),
    (r"stainless|\b30[34]l?\b|\b316l?\b|17-?4|15-?5|\b41[06]\b|\b420\b|\b440c?\b|duplex|\bss\b", "M", "stainless steel"),
    (r"cast iron|ductile|gr[ae]y iron|\bgg\d", "K", "cast iron"), (r"\b(d2|a2|h13|o1|s7|p20)\b|tool steel", "P-high", "tool steel, annealed"),
    (r"41[34]0|4340|8620|52100|alloy steel|chromoly", "P-alloy", "alloy steel"), (r"steel|\b10[1-9]\d\b|\ba36\b|12l14|1144|mild|carbon", "P-low", "carbon steel"),
    (r"brass|bronze|copper|\bc3[46]0\b|\bc110\b|\bc932\b|naval", "N-cu", "brass, bronze or copper"),
    (r"delrin|acetal|\bpom\b|nylon|uhmw|hdpe|\babs\b|pvc|peek|ultem|acrylic|pmma|polycarbonate|ptfe|teflon|g-?10|fr-?4|phenolic|garolite|plastic|polymer", "O", "plastic"),
    (r"\b[2567]\d{3}\b|alumin|mic.?6|tool plate|a356|\bal\b", "N-al", "aluminium"),
]
AL_FZ = [[3.175, 0.025], [6.35, 0.051], [9.525, 0.076], [12.7, 0.102], [19.05, 0.152], [25.4, 0.178]]
STARTING = {
    "N-al": dict(end=(300, AL_FZ), face=(600, 0.12), drill=(100, 0.025)),
    "N-cu": dict(end=(220, [[3.175, 0.025], [6.35, 0.051], [9.525, 0.064], [12.7, 0.076], [19.05, 0.102], [25.4, 0.127]]), face=(300, 0.1), drill=(80, 0.02)),
    "P-low": dict(end=(100, [[3.175, 0.013], [6.35, 0.038], [9.525, 0.051], [12.7, 0.076], [19.05, 0.127], [25.4, 0.152]]), face=(200, 0.12), drill=(70, 0.019)),
    "P-alloy": dict(end=(80, [[3.175, 0.013], [6.35, 0.025], [9.525, 0.025], [12.7, 0.038], [19.05, 0.051], [25.4, 0.1]]), face=(160, 0.1), drill=(60, 0.016)),
    "P-high": dict(end=(60, [[6.35, 0.01], [12.7, 0.033], [25.4, 0.06]]), face=(120, 0.08), drill=(40, 0.012)),
    "M": dict(end=(80, [[3.175, 0.01], [6.35, 0.018], [12.7, 0.056], [25.4, 0.1]]), face=(150, 0.1), drill=(30, 0.011)),
    "K": dict(end=(100, [[6.35, 0.02], [12.7, 0.058], [25.4, 0.1]]), face=(180, 0.15), drill=(70, 0.02)),
    "S-ti": dict(end=(45, [[6.35, 0.015], [12.7, 0.05], [25.4, 0.08]]), face=(50, 0.08), drill=(25, 0.0095)),
    "S-hrsa": dict(end=(25, [[6.35, 0.013], [12.7, 0.038], [25.4, 0.06]]), face=(30, 0.06), drill=(15, 0.008)),
    "H": dict(end=(40, [[6.35, 0.01], [12.7, 0.02], [25.4, 0.04]]), face=(60, 0.05), drill=(20, 0.008)),
    "O": dict(end=(150, [[3.175, 0.025], [6.35, 0.076], [9.525, 0.1], [12.7, 0.152], [19.05, 0.254], [25.4, 0.381]]), face=(300, 0.12), drill=(60, 0.03)),
}
SRC = "Highland cam-core.js starting values: Harvey Tool general machining guidelines and Haas Tooling (end mills, drills)"
# adaptive roughing: radial engagement (x D) and depth (x D) by group, est from Harvey's HEM guidelines; kc1 (N/mm2) and
# mc for the cutting force (kc = kc1 h^-mc), typical Sandvik values (est)
ADAPT = {"N-al": (0.2, 2.0), "N-cu": (0.15, 1.5), "O": (0.25, 2.0), "P-low": (0.12, 1.5), "P-alloy": (0.1, 1.5),
         "P-high": (0.08, 1.0), "M": (0.08, 1.0), "K": (0.12, 1.5), "S-ti": (0.08, 1.0), "S-hrsa": (0.06, 1.0), "H": (0.05, 0.5)}
KC = {"N-al": (700, 0.25), "N-cu": (1000, 0.25), "O": (200, 0.25), "P-low": (1500, 0.25), "P-alloy": (1700, 0.25),
      "P-high": (1900, 0.25), "M": (2000, 0.21), "K": (1100, 0.28), "S-ti": (1400, 0.23), "S-hrsa": (2600, 0.25), "H": (3300, 0.25)}
RAMP_DEG = lambda g: 3 if g[0] in "NO" else 2 if g[0] in "PK" else 1.5      # cam-plan.js rampDeg
MILLS = [1, 1.5, 2, 3, 4, 5, 6, 8, 10, 12, 16, 20]                              # Highland's standard end mills
LCF = lambda d: d * 3 if d <= 3 else d * 2.5 if d <= 12 else d * 2              # cam-plan.js lcfOf
ALLOW, FLOOR_ALLOW = 0.25, 0.25          # what roughing leaves on walls and floors (cam-plan.js: 0.25)
DRILL_MAX = 13.0                         # holes up to this are drilled to size; bigger ones are milled
LIMITS = ["3-axis, one setup from +Z (the part as it lies in the file, or turned with `up`): no 4th or 5th axis, no "
          "undercuts, no lathe; the underside and the slab under the part are left for a second setup",
          "the vise, clamps and fixture are not modelled: check the holder clears them",
          "no threads or taps, no chamfers, no spot drill before the carbide drills",
          "lines only (no G2/G3 arcs): the control smooths them with its look-ahead",
          "always run it first on the machine with Z raised above the part (a dry run), then single block through the "
          "first move of every tool"]


def group_of(material):
    for rx, g, name in GROUPS:
        if re.search(rx, str(material or ""), re.I):
            return g, name, True
    return "N-al", "aluminium (assumed: the material wasn't recognised)", False


def interp(tab, d):
    if d <= tab[0][0]:
        return tab[0][1] * d / tab[0][0]
    for (a, fa), (b, fb) in zip(tab, tab[1:]):
        if d <= b:
            return fa + (fb - fa) * (d - a) / (b - a)
    return tab[-1][1]


def cutting(t, group, mc, ae=None, ap=None, adaptive=False):
    """Speed and feed (cam-core.js cutting()): rpm from the surface speed, capped at the spindle's top keeping the chip
    load; feed from the chip load, raised by chip thinning when an adaptive cut takes a light radial engagement, cut
    by half past 4.5 diameters of reach; then held under 80 % of the spindle's power."""
    row = STARTING[group]
    cls = "face" if t["kind"] == "face" else "drill" if t["kind"] == "drill" else "end"
    vc, k = row[cls]
    rpm0 = 1000 * vc / (math.pi * t["d"])
    s = max(100, round(min(rpm0, mc["max_rpm"]) / 10) * 10)
    out = dict(s=s, vc=round(math.pi * t["d"] * s / 1000, 1), capped=rpm0 > mc["max_rpm"], src=SRC)
    if cls == "drill":
        fn = min(0.35, k * t["d"])
        out.update(fn=round(fn, 4), f=round(min(s * fn, mc["max_feed"])))
        out["plunge"] = out["f"]
        return out
    fz = k if cls == "face" else interp(k, t["d"])
    if adaptive and ae and ae < t["d"] / 2:          # Harvey's radial chip thinning factor, held to 2x
        fz *= min(2.0, 1 / math.sqrt(1 - (1 - 2 * ae / t["d"]) ** 2))
    reach = (t["stick"] - 6) / t["d"] if t.get("stick") else 0
    f = s * fz * t["flutes"] * (0.5 if reach > 4.5 else 0.7 if reach > 3 else 1)
    out.update(fz=round(fz, 4), f=round(min(f, mc["max_feed"])))
    if ae and ap:
        kc1, m = KC[group]
        hm = max(1e-3, fz * math.sqrt(min(1, ae / t["d"])))
        kw = ae * ap * out["f"] * kc1 * hm ** -m / 6e7
        out["kw"] = round(kw, 2)
        if kw > 0.8 * mc["power_kw"]:
            out["f"] = round(out["f"] * 0.8 * mc["power_kw"] / kw)
            out["kw"], out["power_limited"] = round(0.8 * mc["power_kw"], 2), True
    out["plunge"] = max(1, round(out["f"] * 0.5))
    return out


def machine_of(m):
    if isinstance(m, dict):
        base = dict(MACHINES[m["base"]] if m.get("base") in MACHINES else MACHINES["generic-vmc"])
        base.update({k: v for k, v in m.items() if v is not None})
        return base
    m = m or "generic-vmc"
    if m not in MACHINES:
        raise ValueError(f"machine {m!r}: one of {', '.join(MACHINES)}, or a dict of max_rpm, power_kw, rapid, max_feed, accel, travel")
    return dict(MACHINES[m], key=m)


def run(step: str, out_dir: str = "", material: str = "Aluminum 6061 T6", stock: dict | None = None, machine=None,
        post: str = "", tools: list | None = None, resolution_mm: float = 0.1, tolerance_mm: float = 0.01,
        scallop_mm: float = 0.005, up: str = "+Z") -> dict:
    from . import gcode
    step = Path(step).resolve()
    if not step.is_file():
        return {"error": f"no file at {step}"}
    if step.suffix.lower() not in READS:
        return {"error": f"{step.name}: tool paths read STEP or IGES (a mesh has no holes or faces to find)"}
    try:
        mc = machine_of(machine)
    except ValueError as e:
        return {"error": str(e)}
    post = post or mc.get("post", "fanuc")
    if post not in gcode.ALIASES:
        return {"error": f"post {post!r}: one of grbl, linuxcnc, fanuc (haas is fanuc)"}
    if up not in UPS:
        return {"error": f"up {up!r}: one of {', '.join(UPS)}"}
    if not 0.01 <= resolution_mm <= 2 or not 0.001 <= tolerance_mm <= 1 or not 0.0005 <= scallop_mm <= 0.5:
        return {"error": "resolution_mm 0.01-2, tolerance_mm 0.001-1, scallop_mm 0.0005-0.5"}
    for t in tools or []:
        if t.get("use") not in ("rough", "finish", "ball", "face") or not t.get("d", 0) > 0:
            return {"error": f"tool {t}: give use (rough, finish, ball or face) and d (mm); flutes, lcf, stick, holder_d, shank_d if not the standard"}
    uv = shutil.which("uv")
    if not uv:
        return {"error": "uv is not installed: see https://docs.astral.sh/uv/ (it fetches gmsh, shapely and contourpy)"}
    out = Path(out_dir).resolve() if out_dir else step.parent / f"{step.stem}-toolpaths"
    out.mkdir(parents=True, exist_ok=True)
    spec = dict(step=str(step), out=str(out), material=material, stock=stock or {}, machine=mc, post=gcode.ALIASES[post],
                tools=tools or [], h=resolution_mm, tol=tolerance_mm, scallop=scallop_mm, up=up)
    cmd = [uv, "run", "--no-project", "--quiet"] + [a for p in PKGS for a in ("--with", p)] + ["python", "-I", __file__]
    r = subprocess.run(cmd, input=json.dumps(spec), capture_output=True, text=True, timeout=3600)
    lines = r.stdout.strip().splitlines()
    if r.returncode or not lines or not lines[-1].startswith("{"):
        return {"error": (r.stderr or r.stdout).strip()[-2000:]}
    return json.loads(lines[-1])


UPS = {"+Z": [[1, 0, 0], [0, 1, 0], [0, 0, 1]], "-Z": [[1, 0, 0], [0, -1, 0], [0, 0, -1]],
       "+X": [[0, 0, -1], [0, 1, 0], [1, 0, 0]], "-X": [[0, 0, 1], [0, 1, 0], [-1, 0, 0]],
       "+Y": [[1, 0, 0], [0, 0, -1], [0, 1, 0]], "-Y": [[1, 0, 0], [0, 0, 1], [0, -1, 0]]}


# ---------------------------------------------------------------------------------------- below: run under uv only
def done(out):
    print(json.dumps(out))
    sys.exit(0)


def read_part(step):
    """The part's triangles (n, 3, 3) and its cylinders [{axis, c, r, t0, t1, hole}] (t: along the axis from c)."""
    import gmsh
    import numpy as np
    gmsh.initialize(interruptible=False)
    gmsh.option.setNumber("General.Terminal", 0)
    if step.lower().endswith((".step", ".stp")):
        gmsh.option.setString("Geometry.OCCTargetUnit", "MM")
    occ = gmsh.model.occ
    occ.importShapes(step)
    occ.synchronize()
    vols = [t for _, t in gmsh.model.getEntities(3)]
    if not vols:
        done({"error": "the file holds no solid: export the part as a solid"})
    bb = gmsh.model.getBoundingBox(-1, -1)
    gmsh.option.setNumber("Mesh.MeshSizeMax", math.dist(bb[:3], bb[3:]) / 20)
    gmsh.option.setNumber("Mesh.MinimumCirclePoints", CHORDS)        # by the edges: a cylinder's long sides are exact
    # Away from its edges a curved face's triangles would grow to the size above and span it with one chord (a fillet
    # along a long edge became a chamfer): each curved face and its edges are sized by its tightest radius instead.
    size = {}
    for _, f in gmsh.model.getEntities(2):
        if gmsh.model.getType(2, f) == "Plane":
            continue
        lo, hi = gmsh.model.getParametrizationBounds(2, f)
        uv = np.stack(np.meshgrid(*[np.linspace(lo[k], hi[k], 7) for k in (0, 1)]), -1).reshape(-1)
        k = max(abs(np.array(gmsh.model.getCurvature(2, f, uv))).max(), 1e-9)
        lc = 2 * math.sqrt(2 * SAG / k)
        for d, t in [(2, f)] + gmsh.model.getBoundary([(2, f)], oriented=False):
            size[(d, abs(t))] = min(size.get((d, abs(t)), lc), lc)
    gmsh.option.setNumber("Mesh.MeshSizeExtendFromBoundary", 0)       # (a plane beside it needn't be as fine)
    gmsh.model.mesh.setSizeCallback(lambda dim, tag, x, y, z, lc: min(lc, size.get((dim, tag), lc)))
    gmsh.model.mesh.generate(2)
    gmsh.model.mesh.removeSizeCallback()                               # (held by gmsh, it hangs the exit)
    tags, xyz, _ = gmsh.model.mesh.getNodes()
    at = np.zeros(int(tags.max()) + 1, int)
    at[tags.astype(int)] = np.arange(len(tags))
    xyz = xyz.reshape(-1, 3)
    faces = sorted({abs(f) for v in vols for _, f in gmsh.model.getBoundary([(3, v)], oriented=False)})
    tris, kinds, axes, cyl = [], [], [], []
    for f in faces:
        t = xyz[at[gmsh.model.mesh.getElementsByType(2, f)[1].astype(int)].reshape(-1, 3)].reshape(-1, 3, 3)
        kind = {"Plane": 0, "Cylinder": 1}.get(gmsh.model.getType(2, f), 2)
        for _ in range(4 if kind == 2 else 0):     # the mesher still leaves some long ones (by a cone's point): split
            M = np.stack([(t[:, 0] + t[:, 1]) / 2, (t[:, 1] + t[:, 2]) / 2, (t[:, 2] + t[:, 0]) / 2, t.mean(1)], 1)
            P = np.array(gmsh.model.getClosestPoint(2, f, M.reshape(-1))[0]).reshape(M.shape)
            bad = np.linalg.norm(P - M, axis=2).max(1) > SAG
            if not bad.any():
                break
            (a, b, c), (ab, bc, ca) = t[bad].transpose(1, 0, 2), P[bad, :3].transpose(1, 0, 2)  # into 4, corners kept,
            t = np.concatenate([t[~bad]] + [np.stack(q, 1) for q in ((a, ab, ca), (ab, b, bc), (ca, bc, c), (ab, bc, ca))])  # midpoints on it
        tris.append(t)
        kinds.append(np.full(len(t), kind))
        if kind != 1:
            axes.append(np.zeros((len(t), 3)))
            continue
        _, c, uv = gmsh.model.mesh.getNodes(2, f, includeBoundary=True, returnParametricCoord=True)
        p = c.reshape(-1, 3)
        N = np.array(gmsh.model.getNormal(f, uv)).reshape(-1, 3)
        ax = np.linalg.eigh(N.T @ N)[1][:, 0]                      # the one direction every normal is square to
        e1 = np.cross(ax, [1, 0, 0] if abs(ax[0]) < 0.9 else [0, 1, 0])
        e1 /= np.linalg.norm(e1)
        e2 = np.cross(ax, e1)
        a, b = p @ e1, p @ e2
        D, E, F = np.linalg.lstsq(np.c_[a, b, np.ones_like(a)], -(a * a + b * b), rcond=None)[0]   # Kasa's circle fit
        ca, cb = -D / 2, -E / 2
        r = math.sqrt(max(ca * ca + cb * cb - F, 0))
        t = p @ ax
        c0 = ca * e1 + cb * e2
        mid = c0 + ax * (t.min() + t.max()) / 2
        inside = any(gmsh.model.isInside(3, v, list(mid)) for v in vols)
        ang = np.degrees(np.arctan2(b - cb, a - ca))
        cyl.append(dict(axis=ax.tolist(), c=c0.tolist(), r=r, t0=float(t.min()), t1=float(t.max()), hole=not inside,
                        ang=sorted(set(np.round(ang).astype(int).tolist()))))
        axes.append(np.tile(ax, (len(tris[-1]), 1)))
    gmsh.finalize()
    return np.concatenate(tris), np.concatenate(kinds), np.concatenate(axes), cyl


class Moves:
    """One operation's moves: [g (0 rapid, 1 feed), x, y, z, feed factor (1 the cut's feed, 0.5 the plunge's)]."""

    def __init__(self):
        self.m, self.pos = [], None

    def rapid(self, x, y, z):
        self.m.append([0, x, y, z, None])
        self.pos = (x, y, z)

    def feed(self, x, y, z, k=1.0):
        self.m.append([1, x, y, z, k])
        self.pos = (x, y, z)


class Plan:
    def __init__(self, s, tris, kinds, axes, cyl):
        import numpy as np
        import shapely
        import cam_verify as cv
        self.s, self.np, self.shapely, self.cv = s, np, shapely, cv
        self.notes, self.findings, self.ops = [], [], []
        Rm = np.array(UPS[s["up"]], float)
        tris, axes = tris @ Rm.T, axes @ Rm.T
        lo, hi = tris.reshape(-1, 3).min(0), tris.reshape(-1, 3).max(0)
        st = s["stock"]
        if st.get("box"):
            b = [float(v) for v in st["box"]]
            if any(b[i] > lo[i] + 1e-6 for i in range(3)) or any(b[i + 3] < hi[i] - 1e-6 for i in range(3)):
                done({"error": f"stock box {b} does not hold the part ({[round(v, 3) for v in lo]} to {[round(v, 3) for v in hi]})"})
        else:
            m, top, below = st.get("margin_mm", 3.0), st.get("top_mm", 1.0), st.get("below_mm", 5.0)
            b = [lo[0] - m, lo[1] - m, lo[2] - below, hi[0] + m, hi[1] + m, hi[2] + top]
        self.origin = [b[0], b[1], b[5]]               # program X0 Y0 at the stock's front left corner, Z0 on its top
        self.tris = tris - np.array(self.origin)
        self.L, self.W, self.T = b[3] - b[0], b[4] - b[1], b[5] - b[2]
        self.zpt, self.zpb = hi[2] - b[5], lo[2] - b[5]    # the part's top and bottom in the program's Z
        self.zcut = self.zpb - 0.5                     # the outside is cut 0.5 into the slab under the part (cam-plan.js)
        self.clear = 5.0
        self.group, self.gname, known = group_of(s["material"])
        if not known:
            self.find("material_unknown", "improve", "material", f"{s['material']!r} was not recognised: cut as aluminium. Name it (6061, 304 stainless, 4140...).")
        self.mc = s["machine"]
        tr = self.mc.get("travel")
        if tr and (self.L > tr[0] or self.W > tr[1]):
            self.find("over_travel", "function", "stock", f"the stock ({self.L:.0f} x {self.W:.0f} mm) is bigger than the machine's travel ({tr[0]} x {tr[1]} mm)")
        n = np.cross(self.tris[:, 1] - self.tris[:, 0], self.tris[:, 2] - self.tris[:, 0])
        a = np.linalg.norm(n, axis=1)
        # A wall (a plane or cylinder along Z) is seen edge on from above: its triangles, chords across a hole's
        # cylinder, would fill the hole if projected, so they are left out of the part's z-maps and sections.
        nz = n[:, 2] / np.maximum(a, 1e-300)
        wall = ((kinds == 0) & (np.abs(nz) < 1e-6)) | ((kinds == 1) & (np.abs(axes[:, 2]) > 0.9998))
        keep = (a > 1e-12) & ~wall
        self.tris, n, a, kinds = self.tris[keep], n[keep] / a[keep, None], a[keep], kinds[keep]
        self.nz = n[:, 2]
        self.flat = self.tris
        self.zmax, self.zmin = self.flat[:, :, 2].max(1), self.flat[:, :, 2].min(1)
        up = self.nz > 0.99985
        zs = np.round(self.tris[up, 0, 2], 3)
        areas = {}
        for z, ar in zip(zs, a[up] / 2):
            areas[z] = areas.get(z, 0) + ar
        self.floors = sorted({float(z) for z, ar in areas.items() if ar > 0.5 and z < self.zpt - 0.01} | {self.zcut}, reverse=True)
        self.ff = (self.nz > 1e-6) & ~((kinds == 0) & (self.nz > 0.99985))   # facing up, not a flat floor: curved or sloped
        self.g = cv.Grid(0, 0, self.L, self.W, s["h"])
        self.H = cv.heightmap(self.tris, self.g)
        self.sim = cv.Stock(self.g, 0.0, -self.T)
        self.box = shapely.box(0, 0, self.L, self.W)
        self._shadow = {}
        self.holes = self.find_holes(cyl, Rm)
        c = self.tris.mean(1)
        for h in self.holes:                       # a drilled hole's own point is the drill's, not a 3D surface
            self.ff &= ~((np.hypot(c[:, 0] - h["x"], c[:, 1] - h["y"]) < h["d"] / 2 + 0.05) & (c[:, 2] < h["top"] + 1e-6))

    def find(self, code, level, where, msg, **kw):
        self.findings.append(dict(code=code, level=level, where=where, msg=msg, **kw))

    # ------------------------------------------------------------------------------------------------ geometry
    def find_holes(self, cyl, Rm):
        np = self.np
        out, side = [], 0
        for c in cyl:
            ax = Rm @ np.array(c["axis"])
            if not c["hole"]:
                continue
            if abs(ax[2]) < 0.9998:
                side += 1
                continue
            p0 = Rm @ np.array(c["c"]) - np.array(self.origin)
            z0, z1 = sorted([p0[2] + ax[2] * c["t0"], p0[2] + ax[2] * c["t1"]])
            ang = c["ang"] if ax[2] > 0 else sorted(-x for x in c["ang"])   # (the plane turns with its axis: the gaps don't)
            out.append(dict(x=float(p0[0]), y=float(p0[1]), d=round(2 * c["r"], 3), top=float(z1), bottom=float(z0), ang=set(ang)))
        merged = []
        for h in sorted(out, key=lambda h: -h["top"]):                 # a split cylinder is one hole
            m = next((q for q in merged if math.hypot(q["x"] - h["x"], q["y"] - h["y"]) < 0.01 and abs(q["d"] - h["d"]) < 0.01), None)
            if m:
                m["top"], m["bottom"] = max(m["top"], h["top"]), min(m["bottom"], h["bottom"])
                m["ang"] |= h["ang"]
            else:
                merged.append(dict(h))
        for h in merged:                                                # a whole circle, not a corner's round
            a = sorted(h.pop("ang"))
            h["full"] = len(a) > 2 and max(np.diff(a + [a[0] + 360])) < 45
        merged = [h for h in merged if h["full"]]
        drill = []
        for h in merged:                                                # of a counterbore, only the smallest is drilled
            if h["d"] > DRILL_MAX or any(math.hypot(q["x"] - h["x"], q["y"] - h["y"]) < 0.01 and q["d"] < h["d"] for q in merged):
                continue
            i, j = int((h["x"] - self.g.x0) / self.g.h + 0.5), int((h["y"] - self.g.y0) / self.g.h + 0.5)
            below = self.H[min(max(j, 0), self.g.ny - 1), min(max(i, 0), self.g.nx - 1)]
            h["through"] = bool(below < h["bottom"] - 0.01 - h["d"])   # nothing under it (a drawn drill point is under by less)
            v = self.tris.reshape(-1, 3)                               # a drawn point's tip is a vertex: the cell centre
            v = v[(np.hypot(v[:, 0] - h["x"], v[:, 1] - h["y"]) < h["d"] / 2) & (np.abs(v[:, 2] - h["bottom"] + h["d"] / 2) < h["d"] / 2)]  # is up its cone
            h["floor"] = float(h["bottom"] if h["through"] or below >= h["bottom"] else min(below, v[:, 2].min(initial=below)))
            drill.append(h)
        if side:
            self.find("side_holes", "improve", "holes", f"{side} hole(s) not along Z: not cut in this setup")
        return drill

    def shadow(self, z):
        """The part above z (and the drilled holes' cores) seen from above: where a tool at z may not go."""
        key = round(z, 4)
        if key in self._shadow:
            return self._shadow[key]
        np, sh = self.np, self.shapely
        t, lim = self.flat, z + 1e-3
        full = t[self.zmin > lim]
        polys = list(sh.polygons(np.concatenate([full[:, :, :2], full[:, :1, :2]], axis=1))) if len(full) else []
        for tri in t[(self.zmax > lim) & (self.zmin <= lim)]:
            pts = []
            for k in range(3):
                p, q = tri[k], tri[(k + 1) % 3]
                if p[2] > lim:
                    pts.append(p[:2])
                if (p[2] > lim) != (q[2] > lim):
                    pts.append(p[:2] + (lim - p[2]) / (q[2] - p[2]) * (q[:2] - p[:2]))
            if len(pts) >= 3:
                polys.append(sh.Polygon(pts))
        for h in self.holes:
            if h["top"] > z + 1e-3:
                polys.append(sh.Point(h["x"], h["y"]).buffer(h["d"] / 2 + 0.01, quad_segs=32))
        u = sh.union_all([p for p in polys if p.area > 1e-10]) if polys else sh.Polygon()
        u = u.buffer(1e-4, quad_segs=2).buffer(-1e-4, quad_segs=2)        # closes the hairline cracks between triangles
        self._shadow[key] = u
        return u

    def material(self, z):
        """The stock standing above z now (the planner's own z-map), a little wide (a cell)."""
        from contourpy import FillType, contour_generator
        sh, g = self.shapely, self.g
        S = self.sim.S
        if not (S > z + 1e-3).any():
            return sh.Polygon()
        cg = contour_generator(x=g.xs, y=g.ys, z=S, fill_type=FillType.OuterOffset)
        polys = []
        for pts, offs in zip(*cg.filled(z + 1e-3, 1e9)):
            rings = [pts[a:b] for a, b in zip(offs[:-1], offs[1:])]
            polys.append(sh.Polygon(rings[0], rings[1:]))
        return sh.union_all(polys).buffer(g.h, quad_segs=4)

    def parts(self, geom):
        return [p for p in self.shapely.get_parts(geom) if not p.is_empty]

    # ------------------------------------------------------------------------------------------------ moving
    def highest(self, x, y, r):
        return self.sim.highest(x, y, r)

    def go_to(self, P, t, x, y, z, stay=None):
        """To (x, y) at z: along the floor if `stay` holds the straight line there, else up over the stock as it stands
        (+1 mm), across, down fast to 1 mm over what's under the tool, then at the plunge feed."""
        sh, R = self.shapely, t["d"] / 2
        if P.pos is None:
            P.rapid(x, y, self.clear)
        else:
            px, py, pz = P.pos
            if abs(pz - z) < 1e-6 and stay is not None and math.hypot(x - px, y - py) > 1e-6 and \
                    stay.covers(sh.LineString([(px, py), (x, y)])):
                P.feed(x, y, z)
                return
            n = max(2, int(math.hypot(x - px, y - py) / max(R, 1)) + 2)
            top = max(self.highest(px + (x - px) * k / n, py + (y - py) * k / n, R + 1) for k in range(n + 1))
            zu = min(self.clear, max(pz, z, top + 1.0))
            if pz < zu:
                P.rapid(px, py, zu)
            P.rapid(x, y, zu)
        zd = min(P.pos[2], max(z, self.highest(x, y, R + 0.5) + 1.0))
        if P.pos[2] > zd + 1e-6:
            P.rapid(x, y, zd)
        if zd > z + 1e-6:
            P.feed(x, y, z, 0.5)

    def helix(self, P, t, cx, cy, r, z):
        R = t["d"] / 2
        z0 = max(z, self.highest(cx, cy, r + R + 0.5)) + 0.5
        if r < 0.1 * R:
            self.go_to(P, t, cx, cy, z0)
            P.feed(cx, cy, z, 0.5)
            return True
        self.go_to(P, t, cx + r, cy, z0)
        drop = 2 * math.pi * r * math.tan(math.radians(RAMP_DEG(self.group)))
        turns = (z0 - z) / drop
        n = max(8, int(math.ceil(turns * 36)))
        for k in range(1, n + 1):
            a = 2 * math.pi * turns * k / n
            P.feed(cx + r * math.cos(a), cy + r * math.sin(a), z0 - (z0 - z) * k / n, 0.5)
        a0 = 2 * math.pi * turns
        for k in range(1, 37):
            P.feed(cx + r * math.cos(a0 + k * math.pi / 18), cy + r * math.sin(a0 + k * math.pi / 18), z, 0.5)
        return False

    def lines(self, geom):
        """A boundary's pieces as point lists, each in its own direction."""
        sh = self.shapely
        out = []
        ls = [p for p in self.parts(geom) if p.geom_type == "LineString"]
        for ln in self.parts(sh.line_merge(sh.MultiLineString(ls), directed=True)) if ls else []:
            c = list(ln.coords)
            if len(c) >= 2:
                out.append(c)
        return out

    def cut_lines(self, P, t, z, lines, stay, enter=None):
        """Each line in turn, nearest first, at z."""
        self.tour(P, t, [[(x, y, z) for x, y in c] for c in lines], stay, close=True, enter=enter)

    def tour(self, P, t, lines, stay, close=False, flip=True, enter=None):
        """Lines of (x, y, z), the nearest next, each from whichever end is nearer (a closed ring from its nearest
        point when close), joined by go_to."""
        while lines:
            px, py = (P.pos or (0, 0, 0))[:2]
            d = lambda q: math.hypot(q[0] - px, q[1] - py)
            k = min(range(len(lines)), key=lambda i: min(d(lines[i][0]), d(lines[i][-1]) if flip and not close else 1e18))
            c = lines.pop(k)
            if close and c[0] == c[-1] and len(c) > 3:
                j = min(range(len(c) - 1), key=lambda i: d(c[i]))
                c = c[j:-1] + c[:j + 1]
            elif flip and not close and d(c[-1]) < d(c[0]):
                c = c[::-1]
            st = stay(c) if callable(stay) else stay
            q = enter(c[0]) if enter else None
            if q is not None and not (P.pos and abs(P.pos[2] - c[0][2]) < 1e-6 and st is not None and
                                      st.covers(self.shapely.LineString([P.pos[:2], c[0][:2]]))):
                self.go_to(P, t, q[0], q[1], c[0][2], st)               # down where it's cut already, then in
                P.feed(*c[0])
            else:
                self.go_to(P, t, c[0][0], c[0][1], c[0][2], st)
            for x, y, z in c[1:]:
                P.feed(x, y, z)

    # ------------------------------------------------------------------------------------------------ clearing
    def clear_level(self, P, t, z, a_xy, a_z, ae, eps=0.002):
        """Clear what stands above z at this level, leaving a_xy on the walls (a_z on floors comes from z itself):
        the region the tool's centre has swept grows by ae a ring, from the air or a helix, so no cut is wider."""
        sh = self.shapely
        R = t["d"] / 2
        blk = self.shadow(z - a_z)
        A = self.box.buffer(R + 2, join_style="mitre").difference(blk.buffer(R + a_xy + eps, quad_segs=32))
        if A.is_empty:
            return 0
        M = self.material(z).difference(blk.buffer(a_xy, quad_segs=32))
        Mrem = M.intersection(A.buffer(R - 1e-3, quad_segs=16))
        if Mrem.area < 0.01:
            return 0
        C = A.difference(Mrem.buffer(R + 0.01, quad_segs=16))
        plunges, rings, seeds, lead = 0, 0, 0, 0.5 * R
        for _ in range(4000):
            if Mrem.area < 0.01:
                break
            F = C.buffer(ae, quad_segs=8).intersection(A) if not C.is_empty else C
            if C.is_empty or F.area - C.area < 0.01:
                cand = (A if C.is_empty else A.difference(C.buffer(0.05))).intersection(Mrem.buffer(R, quad_segs=8))
                cand = cand.buffer(-0.02, quad_segs=4).buffer(0.02, quad_segs=4)      # no slivers along the walls
                if cand.area < 0.01 or seeds > 200:
                    break
                seeds += 1
                from shapely.ops import polylabel
                comp = max(self.parts(cand), key=lambda p: p.area)
                pole = polylabel(comp, tolerance=0.02)
                room = A.boundary.distance(pole)
                r = max(0.0, min(0.5 * R, room - 0.02))
                plunges += self.helix(P, t, pole.x, pole.y, r, z)
                disk = pole.buffer(max(r, 0.01), quad_segs=16)
                C = disk if C.is_empty else C.union(disk)
                Mrem = Mrem.difference(pole.buffer(r + R - 1e-3, quad_segs=16))
                continue
            from shapely.geometry.polygon import orient
            F = sh.MultiPolygon([orient(p, 1.0) for p in self.parts(F) if p.geom_type == "Polygon"])
            ring = F.boundary.intersection(Mrem.buffer(R + lead, quad_segs=8))
            near, done = Mrem.buffer(R - 0.01, quad_segs=8), C

            def enter(p0):                                # a line that starts in the stock goes in from the cut side
                if not near.contains(sh.Point(p0[:2])):
                    return None
                from shapely.ops import nearest_points
                q = nearest_points(done, sh.Point(p0[:2]))[0]
                return (q.x, q.y)
            Mrem = Mrem.difference(F.buffer(R - 1e-3, quad_segs=16))
            self.cut_lines(P, t, z, self.lines(ring), F.buffer(1e-3), enter)
            C = F
            rings += 1
        return plunges

    def levels(self, top, bottom, ap, fine=None):
        """From under top down to bottom, ap at a time, plus each floor (with its allowance), plus `fine` steps over
        the freeform's heights."""
        zs = set()
        z = top - ap
        while z > bottom + 1e-6:
            zs.add(round(z, 4))
            z -= ap
        zs.add(round(bottom, 4))
        zs |= {round(f + FLOOR_ALLOW, 4) for f in self.floors if bottom - 1e-6 <= f + FLOOR_ALLOW < top}
        if fine:
            lo, hi, step = fine
            z = min(hi, top) - step
            while z > lo:
                zs.add(round(z, 4))
                z -= step
        out = []
        for z in sorted(zs, reverse=True):
            if not out or out[-1] - z > 0.05:
                out.append(z)
        return out

    def run_op(self, name, kind, t, ae, ap, body, adaptive=False):
        P = Moves()
        extra = body(P) or {}
        if not P.m:
            return None
        P.rapid(P.pos[0], P.pos[1], self.clear)
        op = dict(name=name, kind=kind, tool=t, ae=round(ae, 3), ap=round(ap, 3), moves=P.m, adaptive=adaptive, **extra)
        self.ops.append(op)
        self.flush(P, t)
        return op

    def flush(self, P, t):
        """Cut the moves made since the last flush into the planner's z-map, so the next level sees the stock as it is."""
        n = getattr(P, "n", 0)
        run = []                                         # level runs of a flat tool: one buffered polygon, filled at once
        for a, b in zip(P.m[max(0, n - 1):], P.m[max(1, n):]):
            if b[0] == 1 and t["kind"] in ("flat", "face") and abs(a[3] - b[3]) < 1e-9:
                if not run:
                    run = [a[1:4]]
                run.append(b[1:4])
                continue
            self.fill(t, run)
            run = []
            if b[0] == 1:
                self.sim.cut(t, a[1:4], b[1:4])
        self.fill(t, run)
        P.n = len(P.m)

    def fill(self, t, run):
        """A flat tool along a level polyline: every cell within its radius comes down to its z (the planner's own
        bookkeeping; the verification sweeps each move exactly)."""
        if len(run) < 2:
            return
        np, g, sh = self.np, self.g, self.shapely
        poly = sh.LineString([p[:2] for p in run]).buffer(t["d"] / 2, quad_segs=8)
        x0, y0, x1, y1 = poly.bounds
        j0, j1, i0, i1 = g.window(x0, y0, x1, y1)
        if j0 >= j1 or i0 >= i1:
            return
        X, Y = np.meshgrid(g.xs[i0:i1], g.ys[j0:j1])
        S = self.sim.S[j0:j1, i0:i1]
        m = sh.contains_xy(poly, X, Y) & (S > run[0][2])
        if m.any():
            S[m] = run[0][2]
            self.sim._repool(j0, j1, i0, i1)

    # ------------------------------------------------------------------------------------------------ the operations
    def face(self, t):
        if self.zpt > -0.01:
            return
        ae, ap = 0.7 * t["d"], 2.0

        zs, z = [], -ap
        while z > self.zpt + 1e-6:
            zs.append(z)
            z -= ap

        def body(P):
            for z in zs + [self.zpt]:
                self.clear_level(P, t, z, 0.0, 0.0, ae)
                self.flush(P, t)
        self.run_op("Face the top", "face", t, ae, ap, body)

    def rough(self, t, name, kind):
        ae_f, ap_f = ADAPT[self.group]
        ae, ap = ae_f * t["d"], min(t["lcf"] - 1, ap_f * t["d"])
        fine = None
        if self.ff.any():
            zf = self.tris[self.ff][:, :, 2]
            fine = (float(zf.min()), float(zf.max()), min(ap, 0.5))
        plunges = [0]

        def body(P):
            for z in self.levels(self.zpt, self.zcut + FLOOR_ALLOW, ap, fine):
                plunges[0] += self.clear_level(P, t, z, ALLOW, FLOOR_ALLOW, ae)
                self.flush(P, t)
        op = self.run_op(name, kind, t, ae, ap, body, adaptive=True)
        if op and plunges[0]:
            self.find("straight_plunge", "improve", name, f"{plunges[0]} straight plunge(s): no room to ramp in with the D{t['d']:g}; it must cut at its centre")

    def walls(self, t):
        sh = self.shapely
        from shapely.geometry.polygon import orient
        R, ap = t["d"] / 2, t["lcf"] - 1
        zs, z = [], self.zpt - ap
        while z > self.zcut + 1e-6:
            if all(abs(z - f) > 0.5 for f in self.floors):
                zs.append(z)
            z -= ap

        def body(P):
            for z in zs:
                blk = self.shadow(z)
                if blk.is_empty:
                    continue
                path = blk.buffer(R + 0.002, quad_segs=32)
                out = blk.buffer(R + ALLOW + 0.5 * R, quad_segs=16).boundary
                for p in self.parts(path):
                    p = orient(p, -1.0)                  # the part on the right going round: climb with M3
                    for ring in [p.exterior, *p.interiors]:
                        c = list(ring.coords)[:-1]
                        k = max(range(len(c)), key=lambda i: math.dist(c[i], c[(i + 1) % len(c)]))
                        mid = ((c[k][0] + c[(k + 1) % len(c)][0]) / 2, (c[k][1] + c[(k + 1) % len(c)][1]) / 2)
                        c = [mid] + c[k + 1:] + c[:k + 1] + [mid]
                        from shapely.ops import nearest_points
                        lp = nearest_points(out, sh.Point(mid))[0]
                        self.go_to(P, t, lp.x, lp.y, z)
                        for x, y in c:
                            P.feed(x, y, z)
                        P.feed(lp.x, lp.y, z)
                self.flush(P, t)
        self.run_op(f"Finish walls D{t['d']:g}", "walls", t, ALLOW, ap, body)

    def floors_op(self, t):
        ae = 0.5 * t["d"]

        def body(P):
            for z in self.floors:
                self.clear_level(P, t, z, 0.0, 0.0, ae)
                self.flush(P, t)
        self.run_op(f"Finish floors D{t['d']:g}", "floors", t, ae, FLOOR_ALLOW, body)

    def surface(self, t):
        """Ball end mill over the freeform: the tool's lowest point at each cell (a drop cutter on the part's z-map),
        rows of it where it is shallow and its levels (waterline) where it is steeper than 45 deg."""
        np, g = self.np, self.g
        if not self.ff.any():
            return
        R, h = t["d"] / 2, g.h
        Hf = self.cv.heightmap(self.tris[self.ff], g)
        Fm = np.isfinite(Hf) & (Hf >= self.H - 1e-4)
        if Fm.sum() * h * h < 0.5:
            return
        r = int(R / h) + 1
        js, is_ = np.nonzero(Fm)
        j0, j1 = max(0, js.min() - r - 2), min(g.ny, js.max() + r + 3)
        i0, i1 = max(0, is_.min() - r - 2), min(g.nx, is_.max() + r + 3)
        Hp = np.full((j1 - j0 + 2 * r, i1 - i0 + 2 * r), -np.inf)
        Fp = np.zeros(Hp.shape, bool)
        a0, a1, b0, b1 = max(0, j0 - r), min(g.ny, j1 + r), max(0, i0 - r), min(g.nx, i1 + r)
        Hd = self.H.copy()                          # the drilled holes are drilled after: the ball rides over them
        X, Y = np.meshgrid(g.xs, g.ys)
        for q in self.holes:
            m = np.hypot(X - q["x"], Y - q["y"]) < q["d"] / 2 + h
            Hd[m] = np.fmax(Hd[m], q["top"])
        Hp[a0 - (j0 - r):a1 - (j0 - r), b0 - (i0 - r):b1 - (i0 - r)] = Hd[a0:a1, b0:b1]
        Fp[a0 - (j0 - r):a1 - (j0 - r), b0 - (i0 - r):b1 - (i0 - r)] = Fm[a0:a1, b0:b1]
        ny, nx = j1 - j0, i1 - i0
        # Where the part steps (a wall), the cells beside it take the step's top: the ball then keeps a cell off a wall
        # it can only find to the cell, rather than reaching into it (smooth slopes up to 80 deg are left exact)
        Hf_ = np.where(np.isfinite(Hp), Hp, self.zcut)
        Hm = Hf_.copy()
        for dj in (-1, 0, 1):
            for di in (-1, 0, 1):
                Hm[1:-1, 1:-1] = np.maximum(Hm[1:-1, 1:-1], Hf_[1 + dj:Hf_.shape[0] - 1 + dj, 1 + di:Hf_.shape[1] - 1 + di])
        Hp = np.where(Hm - Hf_ > 6 * h, Hm, Hf_)
        CL = np.full((ny, nx), -np.inf)
        zone = np.zeros((ny, nx), bool)
        for dj in range(-r, r + 1):
            for di in range(-r, r + 1):
                d = h * math.hypot(di, dj)
                if d > R:
                    continue
                sl = (slice(r + dj, r + dj + ny), slice(r + di, r + di + nx))
                CL = np.maximum(CL, Hp[sl] - (R - math.sqrt(R * R - d * d)))
                zone |= Fp[sl]
        zf = self.tris[self.ff][:, :, 2]
        lo = float(zf.min()) - R
        CL = np.maximum(CL, self.zcut)
        zone &= CL >= lo - 1e-6
        gy, gx = np.gradient(CL, h)
        steep = np.hypot(gx, gy) > 1.0
        xs, ys = g.xs[i0:i1], g.ys[j0:j1]
        s = 2 * math.sqrt(max(2 * R * self.s["scallop"] - self.s["scallop"] ** 2, 1e-9))
        sh = self.shapely
        flatz = zone & ~steep

        def raster(P):
            step, runs = max(1, int(round(s / h))), []
            for j in range(0, ny, step):
                idx = np.nonzero(flatz[j])[0]
                for run in np.split(idx, np.nonzero(np.diff(idx) > 1)[0] + 1) if len(idx) else []:
                    if len(run) >= 2:
                        runs.append([(x, ys[j], z) for x, z in sh.LineString(np.c_[xs[run], CL[j, run]]).simplify(0.001).coords])
            self.tour(P, t, runs, lambda c: None)
            self.flush(P, t)

        def waterline(P):
            from contourpy import LineType, contour_generator
            cg = contour_generator(x=xs, y=ys, z=CL, line_type=LineType.Separate)
            hi = float(CL[zone & steep].max()) if (zone & steep).any() else lo
            z = hi - 1e-3
            while z > lo + 1e-3:
                pieces = []
                for c in cg.lines(z):
                    ii = np.clip(np.round((c[:, 0] - xs[0]) / h).astype(int), 0, nx - 1)
                    jj = np.clip(np.round((c[:, 1] - ys[0]) / h).astype(int), 0, ny - 1)
                    keep = (zone & steep)[jj, ii]
                    for run in np.split(np.arange(len(c)), np.nonzero(np.diff(keep.astype(int)))[0] + 1):
                        if keep[run[0]] and len(run) >= 2:
                            pieces.append([(x, y, z) for x, y in sh.LineString(c[run]).simplify(0.001).coords])
                self.tour(P, t, pieces, None)
                self.flush(P, t)
                z -= s / math.sqrt(2)
        self.run_op(f"3D raster D{t['d']:g} ball", "raster", t, s, 0, raster)
        self.run_op(f"3D waterline D{t['d']:g} ball", "waterline", t, s, 0, waterline)

    def drill(self):
        groups = {}
        hard = self.group[0] in "MSH" or self.group in ("P-alloy", "P-high")
        for h in self.holes:
            groups.setdefault(h["d"], []).append(h)
        for d, hs in sorted(groups.items()):
            tip = (d / 2) / math.tan(math.radians(70))
            depth = max(h["top"] - h["floor"] + (tip + 0.5 if h["through"] else 0) for h in hs)
            k = next((k for k in (3, 5, 8, 12, 20) if k * d >= depth + d), 30)          # the drill series that reaches
            t = self.tool(dict(kind="drill", d=d, flutes=2, angle=140, lcf=round(k * d, 1), desc=f"D{d:g} {k}xD carbide drill, 140 deg"))
            by = {}
            for h in hs:
                z = max(h["floor"] - tip - 0.5 if h["through"] else h["floor"], -self.T + 0.8)
                r = max(h["top"], self.highest(h["x"], h["y"], d / 2 + 1)) + 2
                deep = (r - 2 - z) / d
                g, q = (83, d * (0.5 if hard else 1)) if deep > 4 else (73, d) if deep > 3 and hard else (81, None)
                by.setdefault((round(z, 3), g), []).append((h, r, q))
                if not h["through"] and h["floor"] >= h["bottom"]:
                    self.find("flat_bottom_hole", "improve", f"hole Ø{d:g} at ({h['x']:.2f}, {h['y']:.2f})",
                              "a flat-bottomed blind hole: drilled to its floor with the point, which leaves a ring of stock in its corner; finish it with an end mill or draw it with a 140° point")
            for (z, g), lst in sorted(by.items(), key=lambda kv: kv[0][1]):
                pts, left = [], [(h["x"], h["y"]) for h, _, _ in lst]
                at = (0.0, 0.0)
                while left:                                              # nearest next
                    k = min(range(len(left)), key=lambda i: math.dist(left[i], at))
                    at = left.pop(k)
                    pts.append([round(at[0], 4), round(at[1], 4)])
                r, q = max(x[1] for x in lst), lst[0][2]
                name = {81: "Drill", 83: "Peck drill", 73: "Chip-break drill"}[g] + f" D{d:g} (G{g})"
                op = dict(name=name, kind="drill", tool=t, ae=0, ap=0, adaptive=False, cycle=dict(g=g, pts=pts, r=round(r, 3), z=z, q=q and round(q, 3)))
                self.ops.append(op)
                P = Moves()
                for x, y in pts:
                    P.rapid(x, y, self.clear)
                    P.rapid(x, y, r)
                    P.feed(x, y, z)
                    P.rapid(x, y, self.clear)
                self.flush(P, t)

    # ------------------------------------------------------------------------------------------------ tools
    def tool(self, t):
        t = dict(t)
        t.setdefault("holder_d", 50 if t["kind"] == "face" else 40)
        t.setdefault("shank_d", t["d"] if t["d"] >= 3 else 3.0)
        return t

    def end_mill(self, d, kind="flat"):
        fl = (2 if d <= 2 else 3) if self.group[0] in "NO" else 4
        name = "ball" if kind == "ball" else "end mill"
        return self.tool(dict(kind=kind, d=d, flutes=fl, lcf=round(LCF(d), 1), desc=f"D{d:g} {fl}-flute carbide {name}"))

    def pick_tools(self):
        """The roughing end mill: the largest standard one that's no more than 0.6 of the narrowest closed pocket.
        The finishing one: the largest no bigger that still fits every inside corner (the region it can't reach,
        opened by its radius, moves less than 0.02 mm). Then the user's own, for any use they gave."""
        sh = self.shapely
        regions, pockets = [], []
        for z in self.floors:
            blk = self.shadow(z)
            regions.append(self.box.buffer(25).difference(blk))
            for p in self.parts(blk):
                for ring in p.interiors:
                    poly = sh.Polygon(ring)
                    from shapely.ops import polylabel
                    pockets.append(2 * poly.exterior.distance(polylabel(poly, tolerance=0.05)))
        narrow = min(pockets) if pockets else 1e9
        rough = max([d for d in MILLS if d <= min(20, 0.6 * narrow, min(self.L, self.W) / 3)] or [MILLS[0]])
        fin = None
        for d in sorted([x for x in MILLS if x <= rough], reverse=True):
            R = d / 2
            if all(reg.hausdorff_distance(reg.buffer(-1.1 * R, quad_segs=16).buffer(1.1 * R, quad_segs=16)) < 0.02
                   for reg in regions):
                fin = d
                break
        if fin is None:
            fin = MILLS[0]
            self.find("corners_too_tight", "function", "inside corners",
                      f"inside corners tighter than a Ø{fin:g} end mill's radius: they keep stock (EDM, or a radius in the model)")
        tools = dict(rough=self.end_mill(rough), finish=self.end_mill(fin), ball=self.end_mill(min(fin, 10), "ball"))
        if min(self.L, self.W) >= 25:
            tools["face"] = self.tool(dict(kind="face", d=50, flutes=5, lcf=6, stick=40, desc="D50 45 deg face mill, 5 inserts"))
        else:
            tools["face"] = tools["rough"]
        for u in self.s["tools"]:
            base = tools[u["use"]] if tools[u["use"]]["d"] == u["d"] else (self.end_mill(u["d"], "ball" if u["use"] == "ball" else "flat")
                                                                         if u["use"] != "face" else dict(tools["face"], d=u["d"]))
            tools[u["use"]] = self.tool({**base, **{k: v for k, v in u.items() if k != "use"}, "given": True})
        return tools


def main():
    import numpy as np
    sys.path.append(str(Path(__file__).parent))          # gcode.py, cam_verify.py: -I leaves this file's folder off the path
    import cam_verify as cv
    import gcode

    s = json.load(sys.stdin)
    tris, kinds, axes, cyl = read_part(s["step"])
    p = Plan(s, tris, kinds, axes, cyl)
    tools = p.pick_tools()
    p.face(tools["face"])
    p.rough(tools["rough"], f"Adaptive rough D{tools['rough']['d']:g}", "rough")
    if tools["finish"]["d"] < tools["rough"]["d"]:
        p.rough(tools["finish"], f"Rest rough D{tools['finish']['d']:g}", "rest")
    p.walls(tools["finish"])
    p.floors_op(tools["finish"])
    p.surface(tools["ball"])
    p.drill()

    # number the tools in the order they're used; stick-outs to reach the deepest cut (+5 mm), never less than the flutes + 6
    used, mc = [], s["machine"]
    for op in p.ops:
        if all(op["tool"] is not u for u in used):
            used.append(op["tool"])
    for n, t in enumerate(used, 1):
        t["n"] = n
        zmin = min([m[3] for op in p.ops if op["tool"] is t for m in op.get("moves", [])] or [0])
        zmin = min([zmin] + [op["cycle"]["z"] for op in p.ops if op["tool"] is t and "cycle" in op])
        if "stick" not in t:
            t["stick"] = round(max(t["lcf"] + 6, -zmin + 5), 1)
        reach = t["stick"] / t["d"]
        if t["kind"] == "drill":
            pass                                   # a drill's length is its series' (3xD to 20xD), chosen to reach
        elif t["kind"] != "face" and reach > 8:
            p.find("long_stick_out", "function", f"T{n}", f"the D{t['d']:g} sticks out {t['stick']:g} mm ({reach:.1f} x its diameter): it will chatter and bend; a shorter holder, a stub length or a bigger tool")
        elif t["kind"] not in ("face", "drill") and reach > 4.5:
            p.find("long_stick_out", "improve", f"T{n}", f"the D{t['d']:g} sticks out {t['stick']:g} mm ({reach:.1f} x its diameter): feeds are halved; keep it shorter if the holder clears")
        if t["kind"] != "face" and -zmin > t["stick"] - 1:
            p.find("stick_out_short", "safety", f"T{n}", f"the D{t['d']:g} cuts {-zmin:.1f} mm under the stock top but sticks out {t['stick']:g} mm: the holder goes into the stock")
    progops = []
    for op in p.ops:
        t = op["tool"]
        cd = cutting(t, p.group, mc, ae=op["ae"] or None, ap=op["ap"] or None, adaptive=op["adaptive"])
        if cd.get("power_limited"):
            p.find("power_limited", "improve", op["name"], f"feed cut to {cd['f']} mm/min to stay under 80 % of the spindle's {mc['power_kw']} kW")
        t.update(s=cd["s"], f=max(t.get("f", 0), cd["f"]) if t.get("f") else cd["f"], vc=cd["vc"])
        if cd["capped"] and not any(f["code"] == "rpm_capped" and f["where"] == f"T{t['n']}" for f in p.findings):
            p.find("rpm_capped", "improve", f"T{t['n']}", f"the D{t['d']:g} wants more rpm than the spindle's {mc['max_rpm']}: run at the top with the chip load kept, so slower")
        coolant = "off" if p.group == "K" else "mist" if p.group == "O" else "flood"
        o = dict(name=op["name"], tool=t["n"], s=cd["s"], coolant=coolant, f=cd["f"])
        if "cycle" in op:
            o["cycle"] = dict(op["cycle"], f=cd["f"])
        else:
            o["moves"] = [[g, round(x, 4), round(y, 4), round(z, 4), None if k is None else max(1, round(cd["f"] * k))] for g, x, y, z, k in op["moves"]]
        progops.append(o)
    ptools = [dict(n=t["n"], kind=t["kind"], d=t["d"], flutes=t["flutes"], lcf=t["lcf"], stick=t["stick"], holder_d=t["holder_d"],
                   shank_d=t["shank_d"], angle=t.get("angle", 140), desc=t["desc"], s=t["s"], f=t["f"], vc=t["vc"],
                   **({"given": True} if t.get("given") else {})) for t in used]
    stem = Path(s["step"]).stem
    o = p.origin
    prog = dict(name=f"{stem} by Scotty", number=1000, clear=p.clear, tools=ptools, ops=progops, header=[
        f"material: {s['material']} ({p.gname})", f"stock {p.L:.2f} x {p.W:.2f} x {p.T:.2f} mm",
        f"X0 Y0 = the stock's front left corner, Z0 = the stock's top (model {o[0]:.3f}, {o[1]:.3f}, {o[2]:.3f})",
        f"machine: {mc['name']}", "verify with a dry run above the part first"])
    text = gcode.emit(prog, s["post"])
    out = Path(s["out"])
    gfile = out / f"{stem}{gcode.EXT[s['post']]}"
    gfile.write_text(text)

    # ---- read the posted program back and cut it in a z-map offset half a cell from the planner's
    moves = gcode.parse(text, home_z=p.clear + 50)
    op_of_line, k, lines = {}, -1, text.splitlines()
    names = [op["name"] for op in progops]
    for i, ln in enumerate(lines, 1):
        if k + 1 < len(names) and ln.strip().upper() == f"({re.sub(r'[()]', '', names[k + 1])})".upper():
            k += 1
        op_of_line[i] = max(k, 0)
    h = p.g.h
    vg = cv.Grid(-h / 2, -h / 2, p.L + h / 2, p.W + h / 2, h)
    Hv = cv.heightmap(p.tris, vg)
    st = cv.Stock(vg, 0.0, -p.T, part_top=Hv, tol=s["tol"])
    cv.run(st, moves, ptools, op_of_line)
    gg = cv.gouges(st)
    rem, left = cv.remaining(st, p.zpb, ALLOW)
    time_all = cv.timing(moves, mc)
    per_op = []
    for i, op in enumerate(progops):
        tm = cv.timing([m for m in moves if op_of_line.get(m["line"]) == i], mc)
        per_op.append(dict(name=op["name"], tool=op["tool"], s=op["s"], f=op["f"], minutes=tm["minutes"]))
    pv = cv.preview(out / f"{stem}-preview.png", st, left, ALLOW, p.zpb, moves, op_of_line)

    level = dict(rapid_through_stock="safety", holder_hits_stock="safety", shank_hits_stock="safety",
                 below_stock="function", flutes_too_short="function")
    why = dict(rapid_through_stock="a rapid goes through stock", holder_hits_stock="the holder hits the stock",
               shank_hits_stock="the shank rubs the stock", below_stock="the tool goes below the stock (into the vise or table)",
               flutes_too_short="the cut is deeper than the flutes")
    seen = {}
    for e in st.events:
        key = (e["code"], e["op"])
        if key not in seen:
            seen[key] = dict(e, count=0)
        seen[key]["count"] += 1
        seen[key]["by_mm"] = max(seen[key]["by_mm"], e["by_mm"])
    for (code, i), e in seen.items():
        nm = progops[i]["name"] if i >= 0 else "?"
        p.find(code, level[code], nm, f"{why[code]}: {e['count']} move(s), by up to {e['by_mm']} mm, first at line {e['line']} "
               f"(X{e['at'][0]} Y{e['at'][1]} Z{e['at'][2]}, T{e['tool']})", line=e["line"])
    if gg["cells"]:
        p.find("gouge", "function", progops[gg["op"]]["name"] if gg.get("op", -1) >= 0 else "?",
               f"the tool cuts into the part: {gg['area_mm2']} mm2 deeper than {s['tol']} mm, up to {gg['max_mm']} mm at {gg['worst_at']}")
    if rem["over_allowance_mm2"] > 0:
        p.find("stock_left", "improve", "part", f"{rem['over_allowance_mm2']} mm2 of the part keeps more than {ALLOW} mm "
               f"(up to {rem['max_mm']} mm, at {rem.get('worst_at')}): corners or holes these tools don't reach")
    report = dict(
        gcode=str(gfile), post=s["post"], preview=pv["png"], legend=pv["legend"], machine=mc["name"],
        material=dict(name=s["material"], group=p.group, as_=p.gname),
        stock=dict(size_mm=[round(p.L, 3), round(p.W, 3), round(p.T, 3)], zero="X0 Y0 the stock's front left corner, Z0 its top",
                   model_origin=[round(v, 3) for v in o], part_top=round(p.zpt, 3), part_bottom=round(p.zpb, 3)),
        tools=ptools, ops=per_op, holes=[dict(x=round(q["x"], 3), y=round(q["y"], 3), d=q["d"], through=q["through"]) for q in p.holes],
        cycle=time_all,
        verification=dict(resolution_mm=round(st.g.h, 4), tolerance_mm=s["tol"], cells=st.g.nx * st.g.ny, gouges=gg, stock_left=rem,
                          method="the posted G-code read back and cut in a z-map (cell centres half a cell off the planner's)"),
        findings=sorted(p.findings, key=lambda f: ["safety", "function", "improve"].index(f["level"])),
        limits=LIMITS, speeds_src=SRC)
    (out / f"{stem}-toolpaths.json").write_text(json.dumps(report, indent=1))
    report["report"] = str(out / f"{stem}-toolpaths.json")
    done(report)


if __name__ == "__main__":
    main()
