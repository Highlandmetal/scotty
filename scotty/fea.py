"""Stress and vibration modes of a part or an assembly: gmsh (GPL-2+) meshes its STEP into 10-node tetrahedra and
CalculiX (GPL-2) solves them.

Neither is copied into Scotty. run() starts this file under uv with gmsh and py-rattler (BSD-3, conda's installer as a
Python package); py-rattler fetches CalculiX from conda-forge into ~/.cache/scotty/calculix once (10-150 MB, seconds).
JSON in on stdin, JSON out (the last line of stdout: OpenCascade prints above it).

An assembly's solids are tied where they touch (bonded), or in frictionless contact where a bolt clamps them. A bolt is
a spring and a pre-tension section between two linearised rigid rings under its head and nut; tightened in one step,
held at that length in the next while the loads go on. Limits: linear elastic materials, small deflection, no friction
(the bolts take the shear), isotropic materials. A fixed face is held rigidly, which no real mount does.
"""
from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import sys
from pathlib import Path

PKGS = ["gmsh==4.15.2", "py-rattler==0.29.0", "numpy"]
CCX_ENV = Path.home() / ".cache" / "scotty" / "calculix"
SKINS = Path.home() / ".cache" / "scotty" / "skins"     # each static run's skin, for the viewer
# The one materials table, with each value's source (read here by path: this file also runs as a script).
TABLE = json.loads(Path(__file__).with_name("materials.json").read_bytes())["materials"]
# E GPa, Poisson's ratio, density kg/m3, yield MPa (tensile strength for the plastics and composites).
MATERIALS = {k: (m["E_GPa"], m["nu"], m["density"], m["yield_MPa"]) for k, m in TABLE.items()}
SCREWS = {"M2": (2, 0.4), "M2.5": (2.5, 0.45), "M3": (3, 0.5), "M4": (4, 0.7), "M5": (5, 0.8), "M6": (6, 1.0),
          "M8": (8, 1.25), "M10": (10, 1.5)}                                   # ISO coarse thread: diameter, pitch (mm)
# Bolt grades: yield (0.2 % proof stress) MPa and E GPa. ISO 898-1 (to M16), ISO 3506, and Ti-6Al-4V's minimum.
GRADES = {"8.8": (640, 205), "10.9": (940, 205), "12.9": (1100, 205), "A2-70": (450, 193), "A4-70": (450, 193),
          "Ti-6Al-4V": (830, 114)}


def find(name) -> str | None:
    """The materials.json row a name means: its key or an alias, then one held inside the name ("Aluminum 6061 T6"),
    ignoring case, spaces and dashes."""
    norm = lambda x: "".join(c for c in str(x).lower() if c.isalnum())
    n = norm(name)
    keys = [(k, [norm(a) for a in [k] + m.get("aliases", [])]) for k, m in TABLE.items()]
    return (next((k for k, al in keys if n in al), None)
            or next((k for k, al in keys if n and any(len(a) > 2 and a in n for a in al)), None))


def material(m) -> dict | str:
    if isinstance(m, str):
        if m not in MATERIALS:
            return f"no material called {m!r}: name one of {', '.join(MATERIALS)}, or give E_GPa, nu, density, yield_MPa"
        return dict(zip(("E_GPa", "nu", "density", "yield_MPa"), MATERIALS[m]), name=m)
    need = {"E_GPa", "nu", "density", "yield_MPa"} - set(m)
    return f"the material needs {', '.join(sorted(need))}" if need else m


def run(spec: dict) -> dict:
    if not Path(spec["step"]).is_file():
        return {"error": f"no file at {spec['step']}"}
    if not spec.get("faces_only"):
        ms = spec.get("material")
        ms = [material(m) for m in (ms if isinstance(ms, list) else [ms])]
        if bad := next((m for m in ms if isinstance(m, str)), None):
            return {"error": bad}
        spec = dict(spec, material=ms)                                       # one, or one per solid
        if (spec.get("loads") or spec.get("accel_g") or spec.get("bolts")) and not spec.get("fixed"):
            return {"error": "loads and bolts need a fixed face to push against: give fixed"}
        for b in spec.get("bolts") or []:
            if b.get("size") not in SCREWS or b.get("grade", "8.8") not in GRADES:
                return {"error": f"bolt {b}: size is one of {', '.join(SCREWS)}; grade one of {', '.join(GRADES)}"}
            if not {"at", "axis"} <= set(b) or not ({"preload_N", "torque_Nm"} & set(b)):
                return {"error": f"bolt {b}: give at and axis, and preload_N or torque_Nm"}
        for j in spec.get("joints") or []:
            if len(j.get("solids") or []) != 2 or j.get("kind") not in ("bonded", "contact"):
                return {"error": f"joint {j}: give solids [a, b] and kind bonded or contact"}
        if any("mass_g" not in x or ("spin_axis" in x) != ("spin_ip_g_mm2" in x) for x in spec.get("masses") or []):
            return {"error": "each of masses needs its mass_g, and a spinning one both spin_axis and spin_ip_g_mm2"}
    uv = shutil.which("uv")
    if not uv:
        return {"error": "uv is not installed: see https://docs.astral.sh/uv/ (it fetches gmsh and CalculiX)"}
    from .cfd import uv_python
    skin = surface_file()
    res = uv_python(uv, __file__, PKGS, dict(spec, surface=str(skin)), 3600)
    if skin.is_file() and "error" not in res:
        res["surface_file"] = str(skin)                                     # the skin's von Mises and deflection (npz)
    if "error" not in res:
        judge_stress(res)
    return res


def judge_stress(out):
    """Fail when local peak stress exceeds yield, even if the bulk/average stress does not. Rigid holds stay out of
    the peak (they invent stress no real mount does); bolt-hole walls and other concentrations stay in."""
    findings = list(out.get("findings") or [])
    if "peak_MPa" not in out and "safety_factor" not in out:
        out["findings"] = findings
        return out
    mats = out.get("material")
    mats = mats if isinstance(mats, list) else [mats] if mats else []
    ys = None
    if mats and isinstance(mats[0], dict):
        ys = min(m.get("yield_MPa") or 0 for m in mats) or None
    local = None
    if out.get("peak_local_MPa"):
        local = out["peak_local_MPa"]["von_mises"] if isinstance(out["peak_local_MPa"], dict) else out["peak_local_MPa"]
    elif out.get("peak_away_MPa"):
        local = out["peak_away_MPa"]["von_mises"]
    mean = out.get("mean_away_MPa")
    sf = out.get("safety_factor")
    if ys and local is not None and local > ys:
        bulk = f"; the average away from the holds is {mean:g} MPa and would pass on its own" if mean is not None and mean <= ys else ""
        findings.append(dict(code="local_over_yield", level="function", where="stress_and_modes",
                             msg=(f"local peak von Mises {local:g} MPa exceeds the {ys:g} MPa allowable{bulk}. "
                                  "A hole, fillet or other concentration decides: thicken, round, or lower the load")))
    elif sf is not None and sf < 1:
        findings.append(dict(code="yielded", level="function", where="stress_and_modes",
                             msg=f"safety factor {sf:g} is under 1: the part yields at the local peak"))
    for b in out.get("bolts") or []:
        if (b.get("safety_factor") or 99) < 1:
            findings.append(dict(code="bolt_over_yield", level="function", where="stress_and_modes",
                                 msg=f"bolt {b.get('size')} at {b.get('at')} safety factor {b['safety_factor']:g} is under 1"))
    out["findings"] = findings
    out["passed"] = not any(f["level"] in ("safety", "function") for f in findings)
    return out


def surface_file() -> Path:
    """A new file for a run's skin (Scotty's viewer reads it), in a folder that keeps 30 days."""
    import time
    import uuid
    SKINS.mkdir(parents=True, exist_ok=True)
    for f in SKINS.glob("*.npz"):
        if f.stat().st_mtime < time.time() - 30 * 86400:
            f.unlink(missing_ok=True)
    return SKINS / f"{uuid.uuid4().hex}.npz"


def full_throttle(kv, volts, rm_ohm, i0_a, hover_rpm, hover_shaft_W) -> tuple[float, float]:
    """The rpm and current where the motor's torque meets the prop's at full throttle: the prop's torque goes as rpm
    squared from its hover point; the motor's back EMF is rpm / KV and its torque Kt (I - I0) with Kt = 60 / (2 pi KV)."""
    kt = 60 / (2 * math.pi * kv)
    c = hover_shaft_W / (hover_rpm * math.pi / 30) ** 3                     # prop torque = c w^2
    b = kt * kt / rm_ohm
    w = (-b + math.sqrt(b * b + 4 * c * kt * (volts / rm_ohm - i0_a))) / (2 * c)
    return w * 30 / math.pi, (volts - kt * w) / rm_ohm


def campbell(modes, hover_rpm, full_rpm=None, blades=2, pole_pairs=None, rotors=None, motor=None, hover_shaft_W=None,
             plot=None) -> dict:
    """Each natural frequency against the rotors' orders from 0 to full rpm (a Campbell diagram): where they cross, and
    whether in the hover band (+-15 %) or at high throttle (80-100 % of full rpm), the bands Highland's Scout used.
    With rotors (spinning masses from stress_and_modes, each mode carrying their tilts), the modes follow the rpm: the
    rotors' gyroscopic moments couple the modes that tilt them, split into forward and backward whirl."""
    import numpy as np
    notes = []
    if not full_rpm:
        if not (motor and hover_shaft_W):
            return {"error": "give full_rpm, or motor {kv, volts, rm_ohm, i0_a} and hover_shaft_W (rotor_hover's)"}
        full_rpm, amps = full_throttle(motor["kv"], motor["volts"], motor["rm_ohm"], motor.get("i0_a", 0), hover_rpm,
                                       hover_shaft_W)
        notes.append(f"est: full throttle {full_rpm:.0f} rpm at {amps:.1f} A a motor, from the motor's KV, Rm and I0 and "
                     "the prop's torque scaled from hover; volts should be the pack's under load (about 3.5-3.7 V a cell, "
                     "est). rotor_hover's power is within 12 % on 68 % of 255 measured points (21 % on 90 %), which moves this a few %: measure it with a tachometer")
    hz = np.array([float(m["hz"] if isinstance(m, dict) else m) for m in modes])
    rpms = np.linspace(0, full_rpm, 241)
    spin = bool(rotors) and all(isinstance(m, dict) and "tilt" in m for m in modes)
    if spin:                                     # mass-normalised modes: q'' + W G q' + diag(w^2) q = 0
        tilt = np.array([m["tilt"] for m in modes], float)                  # mode x rotor x 3
        G = sum(r["ip_g_mm2"] * 1e-6 * np.einsum("k,ijk->ij", np.asarray(r["axis"], float),       # Ip s . (ti x tj)
                                                 np.cross(tilt[:, None, n], tilt[None, :, n])) for n, r in enumerate(rotors))
        n = len(hz)
        A0 = np.block([[np.zeros((n, n)), np.eye(n)], [-np.diag((2 * np.pi * hz) ** 2), np.zeros((n, n))]])
        F = []
        for rpm in rpms:
            A = A0.copy()
            A[n:, n:] = -rpm * np.pi / 30 * G
            im = np.linalg.eigvals(A).imag
            F.append(np.sort(im[im > 0])[:n] / (2 * np.pi))
        F = np.array(F)
    else:
        F = np.tile(hz, (len(rpms), 1))
        notes.append("the modes are taken as fixed with rpm: give the motors' spin (stress_and_modes masses) to follow "
                     "the gyroscopic split")
    names = {}
    for k, name in ((1, "1P"), (2, "2P"), (blades, "blade pass"), (2 * blades, "blade pass x2"), (pole_pairs, "motor electrical")):
        if k:
            names[k] = names[k] + " = " + name if k in names else name
    bands = {"hover": (0.85 * hover_rpm, 1.15 * hover_rpm), "high throttle": (0.8 * full_rpm, full_rpm)}
    crossings, findings = [], []
    for i in range(F.shape[1]):
        for k, name in sorted(names.items()):
            g = F[:, i] - k * rpms / 60
            for j in np.nonzero(np.sign(g[:-1]) != np.sign(g[1:]))[0]:
                rpm = float(rpms[j] - g[j] * (rpms[j + 1] - rpms[j]) / (g[j + 1] - g[j]))
                f = k * rpm / 60
                band = next((b for b, (lo, hi) in bands.items() if lo <= rpm <= hi), None)
                crossings.append(dict(mode=i + 1, hz=round(f, 1), order=name, rpm=round(rpm), band=band))
                if band:
                    lo, hi = bands[band]
                    findings.append(dict(level="function" if band == "hover" else "improve", text=(
                        f"mode {i + 1} ({f:.0f} Hz there) meets {name} at {rpm:.0f} rpm, in the {band} band ({lo:.0f}-"
                        f"{hi:.0f} rpm): the part will ring there. Move the mode (stiffer, lighter, or held differently) "
                        "or the rpm" + (". If it flies long at high throttle (racing, speed runs), treat this as hover"
                                        if band != "hover" else ""))))
    at_hover = [float(np.interp(hover_rpm, rpms, F[:, i])) for i in range(F.shape[1])]
    out = dict(orders={v: k for k, v in names.items()}, full_rpm=round(full_rpm),
               bands={b: [round(x) for x in v] for b, v in bands.items()}, crossings=crossings, findings=findings,
               hz_at_hover=[round(f, 1) for f in at_hover],
               hover_margin_pct=[round(min(abs(60 * f / k / hover_rpm - 1) for k in names) * 100, 1) for f in at_hover],
               notes=notes + ["run the modes with the part held firmly and loosely: a real mount lies between"])
    if plot:
        out["plot"] = campbell_svg(plot, rpms, F, names, bands, hover_rpm, crossings)
    return out


def campbell_svg(path, rpms, F, names, bands, hover_rpm, crossings) -> str:
    path = Path(path).expanduser()                      # plot= named any file and it was overwritten (authorized_keys, a script)
    if path.suffix.lower() != ".svg" or (path.exists() and path.read_bytes()[:4] != b"<svg"):
        raise ValueError(f"plot is an .svg file to write, a new one or one drawn before: not {path.name}")
    W, H, L, R, T, B = 760, 460, 64, 170, 34, 46
    xmax, ymax = rpms[-1] * 1.05, F.max() * 1.25
    X = lambda rpm: L + (W - L - R) * rpm / xmax
    Y = lambda f: H - B - (H - T - B) * f / ymax

    def ticks(top):
        step = 10 ** math.floor(math.log10(top / 5))
        step *= next(m for m in (1, 2, 5, 10) if top / (step * m) <= 6)
        return [step * i for i in range(int(top / step) + 1)]
    e = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" font-family="Helvetica, Arial, sans-serif" '
         'font-size="11"><rect width="100%" height="100%" fill="#fff"/>',
         f'<clipPath id="c"><rect x="{L}" y="{T}" width="{W - L - R}" height="{H - T - B}"/></clipPath>',
         f'<text x="{L}" y="20" font-size="13">Natural frequencies against the rotors\' orders (Campbell diagram)</text>']
    for (b, (lo, hi)), fill in zip(bands.items(), ("#fde2e2", "#fff1cc")):
        e.append(f'<rect x="{X(lo):.1f}" y="{T}" width="{X(hi) - X(lo):.1f}" height="{H - T - B}" fill="{fill}"/>'
                 f'<text x="{X(lo) + 3:.1f}" y="{H - B - 6}" fill="#666">{b}</text>')
    for k, name in sorted(names.items()):
        e.append(f'<line x1="{X(0)}" y1="{Y(0)}" x2="{X(xmax):.1f}" y2="{Y(k * xmax / 60):.1f}" stroke="#888" clip-path="url(#c)"/>')
        x, y = (X(xmax), Y(k * xmax / 60)) if k * xmax / 60 <= ymax else (X(60 * ymax / k), Y(ymax))
        e.append(f'<text x="{x + 4:.1f}" y="{max(y, T) + 4:.1f}" fill="#555">{name}</text>')
    for i in range(F.shape[1]):
        pts = " ".join(f"{X(r):.1f},{Y(f):.1f}" for r, f in zip(rpms, F[:, i]))
        e.append(f'<polyline points="{pts}" fill="none" stroke="#2457c5" stroke-width="1.4"/>'
                 f'<text x="{X(rpms[-1]) + 4:.1f}" y="{Y(F[-1, i]) + 4:.1f}" fill="#2457c5">mode {i + 1}: '
                 f'{F[0, i]:.0f} Hz at rest</text>')
    for c in crossings:
        e.append(f'<circle cx="{X(c["rpm"]):.1f}" cy="{Y(c["hz"]):.1f}" r="4" fill="{"#d22" if c["band"] else "#999"}"/>')
    e.append(f'<line x1="{X(hover_rpm):.1f}" y1="{T}" x2="{X(hover_rpm):.1f}" y2="{H - B}" stroke="#d22" stroke-width="0.8"/>')
    e.append(f'<path d="M{L} {T}V{H - B}H{X(xmax):.1f}" fill="none" stroke="#000"/>')
    e += [f'<text x="{X(v):.1f}" y="{H - B + 15}" text-anchor="middle">{v:g}</text>' for v in ticks(xmax)]
    e += [f'<text x="{L - 6}" y="{Y(v) + 4:.1f}" text-anchor="end">{v:g}</text>' for v in ticks(ymax)]
    e.append(f'<text x="{(L + W - R) / 2}" y="{H - 10}" text-anchor="middle">rotor speed, rpm (red line: hover)</text>'
             f'<text transform="translate(16 {(T + H - B) / 2}) rotate(-90)" text-anchor="middle">frequency, Hz</text></svg>')
    Path(path).write_text("\n".join(e))
    return str(path)


# ---------------------------------------------------------------------------------------- below: run under uv only
def ccx_program() -> str:
    """CalculiX's ccx, fetched from conda-forge the first time."""
    def find():
        return next((str(p) for p in (CCX_ENV / "bin" / "ccx", CCX_ENV / "Library" / "bin" / "ccx.exe",
                                      CCX_ENV / "bin" / "ccx.exe") if p.is_file()), None)
    if not find() and os.environ.get("SCOTTY_OFFLINE", "") not in ("", "0"):
        done({"error": "CalculiX is not fetched and Scotty is offline (SCOTTY_OFFLINE): run `scotty prefetch` on a connected machine (docs/offline.md)"})
    if not find():
        import asyncio
        from rattler import VirtualPackage, install, solve

        async def fetch():
            recs = await solve(sources=["conda-forge"], specs=["calculix>=2.21", "libblas * *openblas"],
                               virtual_packages=VirtualPackage.detect())
            await install(recs, target_prefix=CCX_ENV, show_progress=False)
        asyncio.run(fetch())
    return find() or done({"error": f"CalculiX was fetched but no ccx program is in {CCX_ENV}"})


def done(out):
    print(json.dumps(out))
    sys.exit(0)


def face_info(gmsh, t):
    kind = gmsh.model.getType(2, t)
    r3 = lambda v: [round(float(x), 3) for x in v]
    f = dict(id=t, kind=kind.lower(), area_mm2=round(gmsh.model.occ.getMass(2, t), 2),
             centre=r3(gmsh.model.occ.getCenterOfMass(2, t)))
    lo, hi = gmsh.model.getParametrizationBounds(2, t)
    uv = [(a + b) / 2 for a, b in zip(lo, hi)]
    if kind == "Plane":
        f["normal"] = r3(gmsh.model.getNormal(t, uv))
    elif kind == "Cylinder":
        k1, k2, d1, d2 = gmsh.model.getPrincipalCurvatures(t, uv)
        (k, _), (_, axis) = sorted([(k1[0], d1), (k2[0], d2)], key=lambda x: -abs(x[0]))  # gmsh's signs: 1/r is either one
        f.update(radius_mm=round(1 / abs(k), 3), axis=r3(axis))
    return f


def read_frd(path):
    """Every result block in CalculiX's text .frd, in order: {name (DISP, STRESS): [{node: values}, ...]}."""
    out, cur = {}, None
    for line in open(path):
        if line.startswith(" -4"):
            cur = {}
            out.setdefault(line.split()[1], []).append(cur)
        elif line.startswith(" -3"):
            cur = None
        elif cur is not None and line.startswith(" -1"):
            v = line[13:].rstrip("\n")
            cur[int(line[3:13])] = [float(v[i:i + 12]) for i in range(0, len(v) - 11, 12)]
    return out


def touching_faces(gmsh, vols, own, vol, size):
    """Where two solids meet: {(v, w): [(face of v, face of w, common area mm2)]}, from OpenCascade's common of each
    pair of faces that come within a hair of each other. Stops on solids that overlap."""
    import itertools
    occ, tol = gmsh.model.occ, 1e-6 * size
    gmsh.option.setNumber("Geometry.ToleranceBoolean", tol)
    keep = set(gmsh.model.getEntities())
    box = gmsh.model.getBoundingBox
    near = lambda a, b: all(a[i] <= b[i + 3] + tol and b[i] <= a[i + 3] + tol for i in range(3))

    def common(dim, a, b):
        try:
            out, img = occ.intersect([(dim, a)], [(dim, b)], removeObject=False, removeTool=False)
        except Exception:                                                    # OpenCascade gives up on some pairs
            return 0.0
        out = list(dict.fromkeys(out + [x for x in img[0] if x in img[1]]))   # a common that is all of one face is only in the map
        m = sum(occ.getMass(d, t) for d, t in out if d == dim)
        occ.remove([x for x in out if x not in keep], recursive=True)
        return m

    pairs = {}
    for v, w in itertools.combinations(vols, 2):
        if not near(box(3, v), box(3, w)):
            continue
        if (o := common(3, v, w)) > 1e-6 * min(vol[v], vol[w]):
            done({"error": f"solids {v} and {w} overlap by {o:.3g} mm3: an assembly's parts may touch but not pass into "
                           "each other (take screws out of the file and give them as bolts)"})
        for f in own[v]:
            for g in own[w]:
                if near(box(2, f), box(2, g)) and occ.getDistance(2, f, 2, g)[0] <= tol and (a := common(2, f, g)) > tol * size:
                    pairs.setdefault((v, w), []).append((f, g, a))
    occ.synchronize()
    return pairs


def read_print(path, name):
    """The last forces CalculiX printed for a node set (*NODE PRINT RF) before any frequency step (the request carries
    into it): a node's [fx, fy, fz], or the set's total."""
    last, grab = None, False
    for line in open(path):
        if "E I G E N V A L U E" in line:
            break
        if "forces (fx" in line or "total force" in line:
            grab = f"for set {name} and" in line
        elif grab and line.split():
            last, grab = [float(x) for x in line.split()[-3:]], False
    return last


def spider(ring, ref, rot, at):
    """Ring nodes moving with a reference node as one rigid, linearised piece: u = u_ref + theta x r, theta held as the
    translations of a second node. *RIGID BODY does this exactly but turns on large deflection, which contact hates."""
    out = ["*EQUATION"]
    for n, r in ring:
        r = [float(x) for x in r - at]
        for d in range(3):
            a, b = (d + 1) % 3, (d + 2) % 3
            out += ["4", f"{n},{d + 1},1.,{ref},{d + 1},-1.,{rot},{a + 1},{-r[b]:.6e},{rot},{b + 1},{r[a]:.6e}"]
    return out


def read_modes(path, total):
    """[(Hz, effective mass x, y, z as fractions of total, in tonnes)] from CalculiX's .dat."""
    rows, mass, sec = {}, {}, None
    for line in open(path):
        t = line.split()
        if "E I G E N V A L U E   O U T P U T" in line:
            sec = rows
        elif "E F F E C T I V E   M O D A L   M A S S" in line:
            sec = mass
        elif "P A R T I C I P" in line or "T O T A L" in line:
            sec = None
        elif sec is not None and t and t[0].isdigit():
            vals = [float(x) for x in t[1:]]
            sec[int(t[0])] = vals[2] if sec is rows else vals[:3]
    return [(hz, [x / total for x in mass.get(n, [0, 0, 0])]) for n, hz in sorted(rows.items())]


def main():
    import tempfile

    if sys.argv[1:] == ["fetch"]:                      # scotty prefetch
        done({"ccx": ccx_program()})

    import gmsh
    import numpy as np

    s = json.load(sys.stdin)
    gmsh.initialize(interruptible=False)
    gmsh.option.setNumber("General.Terminal", 0)
    gmsh.option.setString("Geometry.OCCTargetUnit", "MM")
    occ = gmsh.model.occ
    occ.importShapes(s["step"])
    occ.synchronize()
    vols = [t for _, t in gmsh.model.getEntities(3)]
    if not vols:
        done({"error": "the file holds no solid"})
    own = {v: [t for _, t in gmsh.model.getBoundary([(3, v)], oriented=False)] for v in vols}
    faces = {t: dict(face_info(gmsh, t), solid=v) for v in vols for t in own[v]}
    bb = gmsh.model.getBoundingBox(-1, -1)
    size = math.dist(bb[:3], bb[3:])
    vol = {v: occ.getMass(3, v) for v in vols}
    touching = touching_faces(gmsh, vols, own, vol, size) if len(vols) > 1 else {}
    part = dict(box_mm=[round(bb[i + 3] - bb[i], 3) for i in range(3)], volume_mm3=round(sum(vol.values()), 1))
    if len(vols) > 1:
        part["solids"] = [dict(id=v, volume_mm3=round(vol[v], 1), centre=[round(x, 3) for x in occ.getCenterOfMass(3, v)])
                          for v in vols]
        part["touching"] = [dict(solids=[v, w], faces=[[f, g] for f, g, _ in fs], area_mm2=round(sum(a for *_, a in fs), 2))
                            for (v, w), fs in touching.items()]
    if s.get("faces_only"):
        done(dict(part, faces=list(faces.values())))

    def pick(sel, what):
        if "faces" in sel:
            ids = [int(i) for i in sel["faces"]]
            if bad := [i for i in ids if i not in faces]:
                done({"error": f"{what}: no face {bad} in the part (part_faces lists them)"})
        else:
            lo, hi = sel["box"][:3], sel["box"][3:]
            ids = [t for t, f in faces.items() if all(a <= c <= b for a, c, b in zip(lo, f["centre"], hi))]
        return ids or done({"error": f"{what}: {sel} picks no face of the part"})

    mats = s["material"] * len(vols) if len(s["material"]) == 1 else s["material"]
    if len(mats) != len(vols):
        done({"error": f"the file holds {len(vols)} solids and material lists {len(mats)}: give one for all, or one a "
                       "solid in the order part_faces lists them"})
    mat = dict(zip(vols, mats))
    fixed = [(pick(f, "fixed"), f.get("dofs", "xyz")) for f in s.get("fixed") or []]
    held_solids = {faces[t]["solid"] for ids, _ in fixed for t in ids}
    loads = [(pick(ld, "load"), ld) for ld in s.get("loads") or []]
    masses = []
    for mm in s.get("masses") or []:                                         # carried at its centre, rigid on its faces
        ids = pick(mm, "mass")
        a = [faces[t]["area_mm2"] for t in ids]
        at = mm.get("at") or [sum(faces[t]["centre"][i] * w for t, w in zip(ids, a)) / sum(a) for i in range(3)]
        i = mm.get("inertia_g_mm2") or [0, 0, 0]
        j = [(i[1] + i[2] - i[0]) / 2, (i[0] + i[2] - i[1]) / 2, (i[0] + i[1] - i[2]) / 2]   # second moments along x, y, z
        if min(j) < -1e-6 * max(i):
            done({"error": f"mass {mm}: inertia_g_mm2 is not a real body's (each must be at most the sum of the others)"})
        sp = mm.get("spin_axis")
        sp = dict(ip_g_mm2=mm["spin_ip_g_mm2"], axis=[x / math.hypot(*sp) for x in sp]) if sp else None
        masses.append((ids, mm["mass_g"], at, [math.sqrt(3 * max(x, 0) / mm["mass_g"]) for x in j], sp))
    rotors = [sp for *_, sp in masses if sp]
    bolts = []
    for b in s.get("bolts") or []:
        d, pitch = SCREWS[b["size"]]
        grade = b.get("grade", "8.8")
        f0 = b.get("preload_N") or b["torque_Nm"] * 1000 / (0.2 * d)         # torque = K F d, K about 0.2 dry (est)
        bolts.append(dict(b, d=d, As=math.pi / 4 * (d - 0.9382 * pitch) ** 2, ys=GRADES[grade][0], E=GRADES[grade][1] * 1000,
                          a=np.array(b["axis"], float) / math.hypot(*b["axis"]), at=np.array(b["at"], float), F0=float(f0),
                          mu=b.get("friction", 0.2), grade=grade))
    kind = {}
    for j in s.get("joints") or []:
        vw = tuple(sorted(j["solids"]))
        if vw not in touching:
            done({"error": f"joint {j}: solids {vw[0]} and {vw[1]} do not touch (part_faces lists those that do)"})
        kind[vw] = j["kind"]
    tface = [f for fs in touching.values() for x in fs for f in x[:2]]
    accel = s.get("accel_g") or [0, 0, 0]
    nmodes = int(s.get("modes", 6))
    ccx = ccx_program()

    def solve(h):
        gmsh.model.mesh.clear()
        for f in gmsh.model.mesh.field.list():
            gmsh.model.mesh.field.remove(f)
        gmsh.option.setNumber("Mesh.MeshSizeMax", h)
        gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", max(6, round(12 * size / 30 / h)))   # 12 a circle at the default size, finer with h, so the check sees holes refine too
        gmsh.option.setNumber("Mesh.ElementOrder", 2)
        gmsh.option.setNumber("Mesh.HighOrderOptimize", 2)                  # curved edges can turn an element inside out
        if bolts:                                                            # finer at each bolt, for the seats under it
            cyl = []
            for b in bolts:
                f = gmsh.model.mesh.field.add("Cylinder")
                for k, x in zip(("XCenter", "YCenter", "ZCenter", "XAxis", "YAxis", "ZAxis", "Radius", "VIn", "VOut"),
                                [*b["at"], *(b["a"] * size), 1.5 * b["d"], min(h, b["d"] / 4 * h / h0), 1e22]):
                    gmsh.model.mesh.field.setNumber(f, k, float(x))
                cyl.append(f)
            f = gmsh.model.mesh.field.add("Min")
            gmsh.model.mesh.field.setNumbers(f, "FieldsList", cyl)
            gmsh.model.mesh.field.setAsBackgroundMesh(f)
        gmsh.model.mesh.generate(3)
        tags, xyz, _ = gmsh.model.mesh.getNodes()
        num = np.zeros(int(tags.max()) + 1, int)
        num[tags.astype(int)] = np.arange(1, len(tags) + 1)
        xyz = xyz.reshape(-1, 3)
        tet_of = {}
        for v in vols:
            types, _, en = gmsh.model.mesh.getElements(3, v)
            if list(types) != [11]:
                done({"error": f"gmsh made element types {list(types)}, not 10-node tetrahedra"})
            tet_of[v] = num[en[0].astype(int)].reshape(-1, 10)[:, [0, 1, 2, 3, 4, 5, 6, 7, 9, 8]]   # gmsh's order to CalculiX's
        tets = np.vstack([tet_of[v] for v in vols])
        T = {t: num[gmsh.model.mesh.getElements(2, t)[2][0].astype(int)].reshape(-1, 6) for t in faces}

        def tris(ids):
            return np.vstack([T[t] for t in ids])

        fmap = {}                                                            # a boundary triangle's tet, face label, far node
        for e in np.nonzero(np.isin(tets[:, :4], np.vstack(list(T.values()))[:, :3]).sum(1) >= 3)[0]:
            t = tets[e, :4].tolist()
            for opp, lab in ((3, "S1"), (2, "S2"), (0, "S3"), (1, "S4")):
                fmap[tuple(sorted(t[:opp] + t[opp + 1:]))] = (e + 1, lab, t[opp])

        def keys(tr):
            return [tuple(sorted(x)) for x in tr[:, :3].tolist()]

        def facial(name, tr):
            return [f"*SURFACE, NAME={name}, TYPE=ELEMENT"] + [f"{fmap[k][0]},{fmap[k][1]}" for k in keys(tr)]

        def area_out(tr):                                                    # area vectors, turned away from their tets
            p = xyz[tr[:, :3] - 1]
            n = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]) / 2
            far = xyz[[fmap[k][2] - 1 for k in keys(tr)]]
            return n * -np.sign(np.einsum("ij,ij->i", n, far - p[:, 0]))[:, None]

        def tilt(nodes, U):
            """The rotation of a rigid mount face from its nodes' motion: u = u0 + theta x r, least squares."""
            r = xyz[nodes - 1] - xyz[nodes - 1].mean(0)
            A = np.zeros((3 * len(r), 6))
            A[:, :3] = np.tile(np.eye(3), (len(r), 1))
            A[0::3, 4], A[0::3, 5] = r[:, 2], -r[:, 1]                          # theta x r, row by row
            A[1::3, 3], A[1::3, 5] = -r[:, 2], r[:, 0]
            A[2::3, 3], A[2::3, 4] = r[:, 1], -r[:, 0]
            return [float(f"{x:.6g}") for x in np.linalg.lstsq(A, U[nodes - 1].ravel(), rcond=None)[0][3:]]

        def nset(name, nodes):
            return [f"*NSET, NSET={name}"] + [",".join(map(str, nodes[i:i + 16])) for i in range(0, len(nodes), 16)]

        # Each bolt's seats: the free face (one no other solid touches) facing its head nearest `at`, and the first free
        # face beyond it facing the other way (the nut's), or a tapped hole's wall in the solid that face belongs to.
        seats = []
        if bolts:
            fid = np.concatenate([[t] * len(T[t]) for t in faces])
            sol = np.array([faces[t]["solid"] for t in fid])
            alltr = tris(list(faces))
            un = area_out(alltr)
            un /= np.linalg.norm(un, axis=1)[:, None]
            cen = xyz[alltr[:, :3] - 1].mean(1)
            free = ~np.isin(fid, tface)
        for k, b in enumerate(bolts):
            a, d, eps = b["a"], b["d"], 0.01 * h
            sa = (cen - b["at"]) @ a
            rad = np.linalg.norm(cen - b["at"] - np.outer(sa, a), axis=1)
            ring, dn = rad <= 0.9 * d, un @ a
            up = ring & free & (dn < -0.9)
            if not up.any():
                done({"error": f"bolt {k + 1}: no free face for its head within {0.9 * d:.2g} mm of its axis: is at on the axis?"})
            sh = sa[up][np.abs(sa[up]).argmin()]
            head = up & (np.abs(sa - sh) < eps)
            dw = ring & free & (dn > 0.9) & (sa > sh)
            if not dw.any():
                done({"error": f"bolt {k + 1}: no free face for its nut along its axis"})
            sn = sa[dw].min()
            nut = dw & (sa < sn + eps)
            clamped = set(sol[ring & (sa > sh - eps) & (sa < sn + eps)].tolist())
            if b.get("tapped"):
                nut = ring & (rad <= 0.6 * d) & (np.abs(dn) < 0.3) & (sol == sol[nut][0])
                if not nut.any():
                    done({"error": f"bolt {k + 1}: no hole wall within {0.6 * d:.2g} mm of its axis for its threads"})
                sn = float(sa[nut].mean())
            seats.append(dict(head=np.unique(alltr[head]), nut=np.unique(alltr[nut]), H=b["at"] + a * sh, N=b["at"] + a * sn,
                              grip=float(sn - sh), clamped=clamped))
        kinds = {vw: kind.get(vw) or ("contact" if any(set(vw) <= st["clamped"] for st in seats) else "bonded") for vw in touching}
        root = {v: v for v in vols}                                          # every solid must be joined to a held one

        def find(v):
            while root[v] != v:
                v = root[v]
            return v
        for group in [set(vw) for vw in kinds] + [st["clamped"] for st in seats]:
            g = [find(v) for v in group]
            for x in g[1:]:
                root[x] = g[0]
        heads = {find(v) for v in held_solids} if fixed else {find(vols[0])}
        if loose := [v for v in vols if find(v) not in heads]:
            done({"error": f"solids {loose} are not joined to {'anything held' if fixed else 'the rest'}: they touch nothing "
                           "and no bolt clamps them"})

        held, pinned, fixsets = set(), set(), []
        for k, (ids, dofs) in enumerate(fixed):
            nodes = np.unique(tris(ids))
            pinned.update(nodes.tolist())
            if len(dofs) > 1:                                                # a symmetry face (one direction) adds no false stress
                held.update(nodes.tolist())
            fixsets += nset(f"FIX{k}", nodes)
        nn, ne = len(xyz), len(tets)
        nb = nn + 14 * len(masses)                                           # the bolts' nodes come after the masses'
        lines = ["*NODE, NSET=NALL"] + [f"{i},{x:.6g},{y:.6g},{z:.6g}" for i, (x, y, z) in enumerate(xyz, 1)]
        # A carried mass: a reference node at its centre and a node for its rotation, rigid with its faces and six
        # massless points at +-k along each axis. Each point holds a sixth of the mass on stiff springs (about 100 kHz),
        # which gives the mass its inertia: CalculiX refuses a mass on a node a rigid body moves.
        pts = [[np.array(at) + s * kk * np.eye(3)[a] for a, kk in enumerate(ks) for s in (1, -1)] for _, _, at, ks, _ in masses]
        for k, (_, _, at, _, _) in enumerate(masses):
            b = nn + 14 * k
            lines += [f"{b + i},{x:.6g},{y:.6g},{z:.6g}" for i, (x, y, z) in enumerate([at, at] + pts[k] + pts[k], 1)]
        for k, st in enumerate(seats):                                       # head, its rotation, nut, its rotation, middle, pull
            mid = (st["H"] + st["N"]) / 2
            lines += [f"{nb + 6 * k + i},{x:.6g},{y:.6g},{z:.6g}" for i, (x, y, z) in
                      enumerate([st["H"], st["H"], st["N"], st["N"], mid, mid], 1)]
        lines += ["*ELEMENT, TYPE=C3D10, ELSET=EALL"] + [",".join(map(str, [i, *e])) for i, e in enumerate(tets, 1)]
        first = 1
        for v in vols:
            lines += [f"*ELSET, ELSET=S{v}, GENERATE", f"{first},{first + len(tet_of[v]) - 1},1"]
            first += len(tet_of[v])
        e_no, mount = ne + 1, [np.unique(tris(ids)) for ids, *_ in masses]
        for k, (ids, grams, at, _, _) in enumerate(masses):
            b, mu = nn + 14 * k, grams / 6 * 1e-6
            if not len(ring := mount[k][~np.isin(mount[k], list(pinned))]):
                done({"error": f"mass {k + 1} sits on held faces only: hold the part somewhere else"})
            lines += spider([(n, xyz[n - 1]) for n in ring] + [(b + 3 + i, p) for i, p in enumerate(pts[k])], b + 1, b + 2,
                            np.array(at, float))
            lines += [f"*ELEMENT, TYPE=MASS, ELSET=EM{k}"]
            lines += [f"{e_no + i},{b + 9 + i}" for i in range(6)] + [f"*MASS, ELSET=EM{k}", f"{mu:.6g}"]
            e_no += 6
            for d in (1, 2, 3):
                lines += [f"*ELEMENT, TYPE=SPRING2, ELSET=ES{k}_{d}"] + [f"{e_no + i},{b + 3 + i},{b + 9 + i}" for i in range(6)]
                lines += [f"*SPRING, ELSET=ES{k}_{d}", f"{d},{d}", f"{mu * (2 * math.pi * 1e5) ** 2:.6g}"]
                e_no += 6
        lines += fixsets
        carried = set(np.concatenate(mount).tolist()) if mount else set()
        rings, spiders = set(), []
        # A bolt: a spring (its stiffness) from the head to a middle node, then a pre-tension beam (CalculiX turns it into
        # a constraint that pulls with the preload, then holds that length) to the nut. Head and nut stay in line across
        # the axis (the bolt takes the joint's shear) and each pulls a rigid ring of the seat under it.
        for k, (b, st) in enumerate(zip(bolts, seats)):
            H, HR, N, NR, M, P = (nb + 6 * k + i for i in range(1, 7))
            a = b["a"]
            for tag, ring, ref, rot, at in (("H", st["head"], H, HR, st["H"]), ("N", st["nut"], N, NR, st["N"])):
                ring = ring[~np.isin(ring, list(pinned | carried))]          # a node can follow only one thing
                if not len(ring):
                    done({"error": f"bolt {k + 1}: its {'head' if tag == 'H' else 'nut'} sits on a held face: hold the part "
                                   "somewhere else"})
                lines += nset(f"BR{k}{tag}", ring) + spider([(n, xyz[n - 1]) for n in ring], ref, rot, at)
                rings.update(ring.tolist())
                spiders.append((ring, ref, rot, at))
            for dd in np.argsort(np.abs(a))[:2]:                             # (I - a a^T)(u_head - u_nut) = 0, two rows
                row = [(H, j + 1, (dd == j) - a[dd] * a[j]) for j in range(3)] + [(N, j + 1, a[dd] * a[j] - (dd == j)) for j in range(3)]
                row = sorted([t for t in row if abs(t[2]) > 1e-12], key=lambda t: (t[0] != H) or t[1] != dd + 1)
                lines += ["*EQUATION", str(len(row)), ",".join(f"{n},{j},{c:.9e}" for n, j, c in row)]
            kb = b["E"] * b["As"] / (st["grip"] + 0.8 * b["d"])              # head and nut add about 0.4 d each (est)
            e1 = np.cross(a, [1, 0, 0] if abs(a[0]) < 0.9 else [0, 1, 0])
            lines += [f"*ELEMENT, TYPE=SPRINGA, ELSET=BK{k}", f"{e_no},{H},{M}", f"*SPRING, ELSET=BK{k}", "", f"{kb:.6e}"]
            lines += [f"*ELEMENT, TYPE=B31, ELSET=BB{k}", f"{e_no + 1},{M},{N}",
                      f"*BEAM SECTION, ELSET=BB{k}, MATERIAL=BOLT, SECTION=CIRC", f"{b['d'] / 2:.6e}",
                      ",".join(f"{x:.6e}" for x in e1 / np.linalg.norm(e1))]
            for dd in (1, 2, 3):                                             # keeps the middle node from floating
                lines += [f"*ELEMENT, TYPE=SPRING2, ELSET=BW{k}_{dd}", f"{e_no + 1 + dd},{M},{N}",
                          f"*SPRING, ELSET=BW{k}_{dd}", f"{dd},{dd}", f"{kb * 1e-4:.6e}"]
            lines += [f"*PRE-TENSION SECTION, ELEMENT={e_no + 1}, NODE={P}", ",".join(f"{x:.6e}" for x in a)]
            lines += nset(f"BP{k}", [P])
            e_no += 5
        if bolts:
            lines += ["*MATERIAL, NAME=BOLT", "*ELASTIC", "205000.,0.3"]
        # Where solids touch: tied (bonded), or in contact with no friction. A tie's slave is the side with less area;
        # nodes already held, carried or under a bolt stay out of it (a node can follow only one thing).
        used = pinned | rings | set(np.concatenate(mount).tolist() if mount else [])
        in_contact = set()
        for i, ((v, w), fs) in enumerate(touching.items()):
            fa, fb = [x[0] for x in fs], [x[1] for x in fs]
            if sum(faces[f]["area_mm2"] for f in fa) > sum(faces[g]["area_mm2"] for g in fb):
                fa, fb = fb, fa
            if kinds[(v, w)] == "bonded":
                sl = [n for n in np.unique(tris(fa)).tolist() if n not in used]
                used.update(sl)
                if sl:
                    lines += [f"*SURFACE, NAME=TS{i}, TYPE=NODE"] + [str(n) for n in sl] + facial(f"TM{i}", tris(fb))
                    lines += [f"*TIE, NAME=T{i}, POSITION TOLERANCE={0.1 * h:.6e}", f"TS{i},TM{i}"]
            else:
                k_c = 10 * 1000 * min(mat[v]["E_GPa"], mat[w]["E_GPa"])     # N/mm3: 5-50 x E, CalculiX's manual
                lines += facial(f"CS{i}", tris(fa)) + facial(f"CM{i}", tris(fb))
                lines += [f"*SURFACE INTERACTION, NAME=CI{i}", "*SURFACE BEHAVIOR, PRESSURE-OVERCLOSURE=LINEAR", f"{k_c:.6e}",
                          f"*CONTACT PAIR, INTERACTION=CI{i}, TYPE=SURFACE TO SURFACE", f"CS{i},CM{i}"]
                in_contact |= {v, w}
        stab = []                                  # a part held only by contact floats until it touches: tiny springs
        for v in sorted(in_contact - held_solids):  # to the ground at six far nodes; their force is reported
            nv = np.unique(tet_of[v][:, :4])
            picks = sorted({int(nv[np.argmin(xyz[nv - 1] @ e)]) for e in np.vstack([np.eye(3), -np.eye(3)])})
            ks = 1e-6 * mat[v]["E_GPa"] * 1000 * size
            for dd in (1, 2, 3):
                lines += [f"*ELEMENT, TYPE=SPRING1, ELSET=ST{v}_{dd}"] + [f"{e_no + i},{n}" for i, n in enumerate(picks)]
                lines += [f"*SPRING, ELSET=ST{v}_{dd}", str(dd), f"{ks:.6e}"]
                e_no += len(picks)
            stab.append((picks, ks))
            rings.update(picks)
        for v in vols:
            m = mat[v]
            lines += [f"*MATERIAL, NAME=M{v}", "*ELASTIC", f"{m['E_GPa'] * 1000:.6g},{m['nu']:.6g}", "*DENSITY",
                      f"{m['density'] * 1e-12:.6g}", f"*SOLID SECTION, ELSET=S{v}, MATERIAL=M{v}"]
        lines += ["*BOUNDARY"] + [f"FIX{k},{'xyz'.index(d) + 1},{'xyz'.index(d) + 1}" for k, (_, dofs) in enumerate(fixed) for d in dofs]
        lines += [f"{nb + 6 * k + 6},2,3" for k in range(len(bolts))]
        force = np.zeros((nb + 6 * len(bolts) + 1, 3))
        for k, (_, grams, *_) in enumerate(masses):                         # the masses' share of accel_g
            force[nn + 14 * k + 1] = np.array(accel) * grams * 1e-6 * 9810
        for ids, ld in loads:
            tr = tris(ids)
            n = area_out(tr)
            if "pressure_MPa" in ld:
                f = -ld["pressure_MPa"] * n
            else:
                a = np.linalg.norm(n, axis=1)
                f = np.outer(a / a.sum(), ld["force_N"])
            for c in (3, 4, 5):                                              # a 6-node triangle's load is all on its mid-sides
                np.add.at(force, tr[:, c], f / 3)
        for ring, ref, rot, at in spiders:                                   # load under a head acts on the bolt: CalculiX
            f = force[ring]                                                  # drops loads on nodes a constraint moves
            force[ref] += f.sum(0)
            force[rot] += np.cross(xyz[ring - 1] - at, f).sum(0)            # its moment, on the rotation node
            force[ring] = 0
        nonlinear = bool(bolts) or "contact" in kinds.values()
        step = ["*STEP, INC=300", "*STATIC", "1.,1.,1e-5,1."] if nonlinear else ["*STEP", "*STATIC"]
        static = bool(loads) or any(accel) or bool(bolts)
        if bolts:                                                            # tighten, then hold each bolt's length
            lines += step + ["*CLOAD"] + [f"{nb + 6 * k + 6},1,{b['F0']:.6e}" for k, b in enumerate(bolts)] + ["*END STEP"]
        if static:
            lines += step + (["*BOUNDARY, FIXED"] + [f"{nb + 6 * k + 6},1,1" for k in range(len(bolts))] if bolts else [])
            cl = [f"{i},{d + 1},{force[i, d]:.6g}" for i in np.nonzero(np.abs(force).sum(1))[0] for d in range(3) if force[i, d]]
            lines += ["*CLOAD, OP=NEW" if bolts else "*CLOAD"] + (cl or ([f"{nb + 5},1,0."] if bolts else []))
            if any(accel):
                g = math.sqrt(sum(a * a for a in accel))
                lines += ["*DLOAD", f"EALL,GRAV,{g * 9810:.6g},{accel[0] / g:.6g},{accel[1] / g:.6g},{accel[2] / g:.6g}"]
            lines += ["*NODE FILE", "U", "*EL FILE", "S"]
            lines += [x for k in range(len(bolts)) for x in (f"*NODE PRINT, NSET=BR{k}H, TOTALS=ONLY", "RF", f"*NODE PRINT, "
                      f"NSET=BP{k}", "RF")] + ["*END STEP"]
        if nmodes:                                                           # a free part has 6 rigid-body modes first
            lines += ["*STEP" + (", PERTURBATION" if nonlinear else ""), "*FREQUENCY", str(nmodes + (0 if fixed else 6) + 6 * len(stab)),
                      "*NODE FILE", "U", "*END STEP"]
        d = tempfile.mkdtemp(prefix="scotty-fea-")
        Path(d, "job.inp").write_text("\n".join(lines) + "\n")
        r = subprocess.run([ccx, "-i", "job"], cwd=d, capture_output=True, text=True,
                           env=dict(os.environ, OMP_NUM_THREADS=os.environ.get("SCOTTY_CORES") or str(os.cpu_count() or 1),   # Windows: ccx's DLLs
                                    PATH=os.pathsep.join([str(CCX_ENV / sub) for sub in ("Library/bin", "Library/mingw-w64/bin", ".")]
                                                        + [os.environ["PATH"]])))
        if r.returncode or "*ERROR" in r.stdout:
            said = "\n".join(x for x in r.stdout.splitlines() if "ERROR" in x) or (r.stdout + r.stderr).strip()
            done({"error": f"CalculiX stopped (exit {r.returncode}): {said[-1500:] or 'no output: a missing DLL?'}",
                  "input": str(Path(d, "job.inp"))})
        at = lambda i: [round(float(x), 2) for x in xyz[i - 1]]
        out = dict(mesh_mm=round(h, 3), nodes=len(xyz), elements=len(tets))
        res = read_frd(Path(d, "job.frd")) if static or nmodes else {}
        total = sum(vol[v] * mat[v]["density"] for v in vols) * 1e-12 + sum(g for _, g, *_ in masses) * 1e-6
        found = read_modes(Path(d, "job.dat"), total) if nmodes else []
        shapes = res["DISP"][len(res["DISP"]) - len(found):] if found else []
        if static:
            last = len(res["DISP"]) - len(found) - 1                         # the static step's last increment (the
            stress, disp = res["STRESS"][last], res["DISP"][last]           # frequency step writes stress too)
            ids = np.array([i for i in sorted(stress) if i <= nn])           # the masses' nodes are not the part's
            S = np.array([stress[i][:6] for i in ids])
            vm = np.sqrt(0.5 * ((S[:, 0] - S[:, 1]) ** 2 + (S[:, 1] - S[:, 2]) ** 2 + (S[:, 2] - S[:, 0]) ** 2)
                         + 3 * (S[:, 3:] ** 2).sum(1))
            near = np.unique(tets[np.isin(tets, list(held)).any(1)])         # nodes of elements touching a fixed face
            away = ~np.isin(ids, near) & ~np.isin(ids, np.unique(tets[np.isin(tets, list(rings)).any(1)]))
            U = np.array([disp[i][:3] for i in ids])
            u = np.linalg.norm(U, axis=1)
            k, ka, ku = int(vm.argmax()), int(np.where(away, vm, -1).argmax()), int(u.argmax())
            if s.get("surface"):                                             # the skin and its stress, for the viewer
                tr = tris(list(faces))[:, :3]
                used = np.unique(tr)
                on = np.zeros((2, nn + 1))
                on[:, ids] = vm, u
                np.savez(s["surface"], pos=xyz[used - 1], tris=np.searchsorted(used, tr), von_mises=on[0, used], deflection=on[1, used])
            mean_away = float(vm[away].mean()) if away.any() else float(vm.mean())
            hole = np.zeros(len(ids), bool)
            ring_nodes = np.unique(tets[np.isin(tets, list(rings)).any(1)]) if rings else np.array([], int)
            for b in bolts:
                rel = xyz[ids - 1] - b["at"]
                along = rel @ b["a"]
                rad = np.linalg.norm(rel - along[:, None] * b["a"], axis=1)
                hole |= (rad >= 0.35 * b["d"]) & (rad <= 1.6 * b["d"])
            hole &= ~np.isin(ids, near) & ~np.isin(ids, ring_nodes)
            peak_hole = float(vm[hole].max()) if hole.any() else None
            peak_local = max(float(vm[ka]), peak_hole or 0.0)
            out.update(peak_MPa=dict(von_mises=round(float(vm[k]), 2), at=at(ids[k]), on_a_fixed_face=not away[k]),
                       peak_away_MPa=dict(von_mises=round(float(vm[ka]), 2), at=at(ids[ka])),
                       mean_away_MPa=round(mean_away, 2),
                       peak_local_MPa=dict(von_mises=round(peak_local, 2),
                                           at=at(ids[int(np.where(hole, vm, -1).argmax())] if peak_hole and peak_hole >= float(vm[ka])
                                                 else ids[ka])),
                       max_deflection_mm=dict(value=round(float(u[ku]), 4), at=at(ids[ku]),
                                              xyz=[round(float(x), 4) for x in U[ku]]))
            if peak_hole is not None:
                kh = int(np.where(hole, vm, -1).argmax())
                out["peak_hole_MPa"] = dict(von_mises=round(peak_hole, 2), at=at(ids[kh]))
            if len(vols) > 1:
                sid = np.zeros(nn + 1, int)
                for v in vols:
                    sid[tet_of[v].ravel()] = v
                out["solids"] = []
                for v in vols:
                    w = np.where(sid[ids] == v, vm, -1)
                    wa = np.where((sid[ids] == v) & away, vm, -1)
                    peak = float(wa.max()) if wa.max() >= 0 else float(w.max())
                    local = peak
                    if hole.any():
                        wh = np.where((sid[ids] == v) & hole, vm, -1)
                        if wh.max() >= 0:
                            local = max(local, float(wh.max()))
                    out["solids"].append(dict(id=v, material=mat[v].get("name", "given"), mass_g=round(vol[v] * mat[v]["density"] * 1e-6, 2),
                                              peak_MPa=round(float(w.max()), 2), peak_away_MPa=dict(von_mises=round(peak, 2), at=at(ids[int(wa.argmax())])),
                                              peak_local_MPa=round(local, 2),
                                              mean_away_MPa=round(float(vm[(sid[ids] == v) & away].mean()) if ((sid[ids] == v) & away).any() else float(w.max()), 2),
                                              safety_factor=round(mat[v]["yield_MPa"] / max(local, 1e-9), 2)))
            if s.get("probes"):
                near_i = [int(np.linalg.norm(xyz[ids - 1] - q, axis=1).argmin()) for q in np.array(s["probes"], float)]
                out["probes"] = [dict(at=at(ids[i]), von_mises=round(float(vm[i]), 2),
                                      stress_MPa=dict(zip(("xx", "yy", "zz", "xy", "yz", "zx"), np.round(S[i], 2).tolist())),
                                      deflection_mm=np.round(U[i], 4).tolist()) for i in near_i]
            if bolts:
                out["bolts"] = []
                for k, (b, st) in enumerate(zip(bolts, seats)):
                    f = np.array(read_print(Path(d, "job.dat"), f"BR{k}H") or [0.0, 0.0, 0.0])
                    ax = (read_print(Path(d, "job.dat"), f"BP{k}") or [0.0])[0]   # the pre-tension's pull: the bolt's
                    sh = float(np.linalg.norm(f - (f @ b["a"]) * b["a"]))    # tension; the head ring's sideways push
                    sig = math.sqrt((ax / b["As"]) ** 2 + 3 * (sh / b["As"]) ** 2)
                    out["bolts"].append(dict(at=[round(float(x), 2) for x in st["H"]], size=b["size"], grade=b["grade"],
                                             grip_mm=round(st["grip"], 2), clamps=sorted(st["clamped"]),
                                             preload_N=round(b["F0"], 1), force_N=round(ax, 1), shear_N=round(sh, 1),
                                             stress_MPa=round(sig, 1), safety_factor=round(b["ys"] / max(sig, 1e-9), 2),
                                             friction_holds=bool(sh <= b["mu"] * max(ax, 0)) if in_contact else None))
            if stab:
                held_by = sum(ks * float(np.linalg.norm(disp[n][:3])) for picks, ks in stab for n in picks)
                out["stabilisers_N"] = round(held_by, 3)
                out["_load_N"] = float(np.abs(force).sum() + sum(b["F0"] for b in bolts) + total * 9810 * math.hypot(*accel))
        if nmodes:
            skip = 0 if fixed else 6                                         # a free part's rigid-body modes
            out["modes"], loose = [], 0
            for (hz, mf), sh in list(zip(found, shapes))[skip:]:
                if stab and sum(ks * sum(x * x for x in sh[n][:3]) for picks, ks in stab for n in picks) > 0.5 * (2 * math.pi * hz) ** 2:
                    loose += 1                                               # its strain energy is in the steadying springs:
                    continue                                                 # a part turning where only friction would hold it
                U = np.array([sh[i][:3] for i in range(1, nn + 1)])
                k = int(np.linalg.norm(U, axis=1).argmax())                  # where it moves most, and which way
                mode = dict(hz=round(hz, 1), moves="xyz"[int(np.abs(U[k]).argmax())], most_at=at(k + 1))
                if rotors:                                                   # each spinning mass's tilt, for vibration_check
                    mode["tilt"] = [tilt(mount[n], U) for n, (*_, sp) in enumerate(masses) if sp]
                out["modes"].append(dict(mode, mass_pct=[round(100 * x) for x in mf]) if fixed else mode)
            out["modes"] = out["modes"][:nmodes]
            if loose:
                out["loose_modes"] = loose
        out["joints"] = [dict(solids=list(vw), kind=kinds[vw]) for vw in touching]
        shutil.rmtree(d, ignore_errors=True)
        return out

    h0 = h = s.get("mesh_mm") or size / 30
    coarse = solve(h * 1.5) if s.get("mesh_check", True) else None
    out = solve(h)
    out.update({k: v for k, v in part.items() if k not in out}, mass_g=round(sum(vol[v] * mat[v]["density"] for v in vols) * 1e-6, 2),
               material=mats[0] if len(vols) == 1 else mats)
    if not touching:
        out.pop("joints")
    if masses:
        out["masses_g"] = round(sum(g for _, g, *_ in masses), 2)
    if rotors and out.get("modes"):
        out["rotors"] = rotors
    notes = ["est: linear elastic, small deflection; held faces are rigid. A prediction until a test agrees: a tap test for "
             "the first mode (a phone's microphone hears it), a load test for the stress"]
    if "peak_MPa" in out:
        local = (max(x.get("peak_local_MPa", x["peak_away_MPa"]["von_mises"]) for x in out["solids"]) if "solids" in out
                 else (out.get("peak_local_MPa") or out["peak_away_MPa"])["von_mises"])
        out["safety_factor"] = (min(x["safety_factor"] for x in out["solids"]) if "solids" in out else
                                round(mats[0]["yield_MPa"] / max(local, 1e-9), 2))
        out["safety_factor_mean"] = round(mats[0]["yield_MPa"] / max(out.get("mean_away_MPa") or local, 1e-9), 2)
        if out["peak_MPa"]["on_a_fixed_face"]:
            notes.append("the highest stress is where the part is held or a bolt's ring pulls: a rigid hold makes stress no "
                         "real mount does, so safety_factor uses the local peak away from them (peak_local_MPa), including "
                         "bolt-hole walls and other concentrations; mean_away_MPa is the bulk average and is not the gate")
        if min(m["yield_MPa"] for m in mats) <= 100:
            notes.append("a printed part is weaker across its layers, often by half: take the safety factor against that")
    if touching:
        notes.append("solids are joined where they touch: bonded (glued: no slip, no opening) unless a bolt clamps them or "
                     "joints says contact")
    if bolts:
        notes.append("each bolt is a spring (E As over its grip + 0.8 d, est) pulling a rigid ring 0.9 d around it under its "
                     "head and nut; stress at the rings is left out of peak_away. Contact has no friction, so the bolts "
                     "carry all the shear; friction_holds says whether the clamp alone would (mu 0.2 dry, est). Preload "
                     "from torque_Nm uses K = 0.2 (est): it scatters +-25 % in practice")
    if out.get("stabilisers_N", 0) > 0.01 * out.pop("_load_N", 1):
        notes.append(f"the springs that steady parts held only by contact carry {out['stabilisers_N']} N: a part is loose "
                     "(add a bolt, a bonded face or a hold)")
    out.pop("_load_N", None)
    if out.get("loose_modes"):
        notes.append(f"{out['loose_modes']} mode(s) left out: a part turning or sliding where only friction would hold it "
                     "(contact here has none), as a part on a single bolt turns about it")
    if coarse:
        ch, gci = {}, {}

        def change(k, key):
            a, b = key(coarse), key(out)
            if a:                                                            # Richardson: sizes 1.5 apart, order 2 assumed (10-node tets);
                ch[k] = round(100 * (b - a) / a, 1)                          # Roache's grid convergence index, safety factor 3 for two meshes
                gci[k] = dict(extrapolated=round(b + (b - a) / (1.5 ** 2 - 1), 4),
                              band_pct=round(300 * abs((b - a) / b) / (1.5 ** 2 - 1), 1) if b else None)
        if "peak_MPa" in out:
            change("peak_away", lambda r: r["peak_away_MPa"]["von_mises"])
            change("deflection", lambda r: r["max_deflection_mm"]["value"])
        if out.get("bolts"):
            change("bolt_force", lambda r: max(b["force_N"] for b in r["bolts"]))
        if out.get("modes"):
            change("first_mode", lambda r: r["modes"][0]["hz"])
        out["mesh_check"] = dict(coarse_mm=coarse["mesh_mm"], change_pct=ch, extrapolated=gci)
        if abs(ch.get("peak_away") or 0) > 10:
            notes.append(f"the peak stress moved {ch['peak_away']} % on the finer mesh: it sits at a sharp inside corner or "
                         "on a small loaded face, where stress has no settled value. Model the real fillet, or read probes "
                         "a little away from it")
    out["notes"] = notes
    done(out)


if __name__ == "__main__":
    main()
