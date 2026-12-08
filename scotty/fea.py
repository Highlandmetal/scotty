"""Stress and vibration modes of one part: gmsh (GPL-2+) meshes its STEP into 10-node tetrahedra and CalculiX (GPL-2)
solves them.

Neither is copied into Scotty. run() starts this file under uv with gmsh and py-rattler (BSD-3, conda's installer as a
Python package); py-rattler fetches CalculiX from conda-forge into ~/.cache/scotty/calculix once (10-150 MB, seconds).
JSON in on stdin, JSON out (the last line of stdout: OpenCascade prints above it).

Limits: linear elastic, small deflection, one isotropic material, one part (no contact, no bolts). A fixed face is held
rigidly, which no real mount does.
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
# Typical data-sheet values: E GPa, Poisson's ratio, density kg/m3, yield MPa (tensile strength for the plastics).
MATERIALS = {
    "6061-T6": (68.9, 0.33, 2700, 276), "7075-T6": (71.7, 0.33, 2810, 503), "Ti-6Al-4V": (113.8, 0.34, 4430, 880),
    "304 stainless": (193, 0.29, 8000, 215), "PLA": (3.5, 0.36, 1240, 50), "PETG": (2.1, 0.38, 1270, 50),
}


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
        m = material(spec.get("material"))
        if isinstance(m, str):
            return {"error": m}
        spec = dict(spec, material=m)
        if (spec.get("loads") or spec.get("accel_g")) and not spec.get("fixed"):
            return {"error": "loads need a fixed face to push against: give fixed"}
        if any("mass_g" not in x for x in spec.get("masses") or []):
            return {"error": "each of masses needs its mass_g"}
    uv = shutil.which("uv")
    if not uv:
        return {"error": "uv is not installed: see https://docs.astral.sh/uv/ (it fetches gmsh and CalculiX)"}
    cmd = [uv, "run", "--no-project", "--quiet"] + [a for p in PKGS for a in ("--with", p)] + ["python", "-I", __file__]
    r = subprocess.run(cmd, input=json.dumps(spec), capture_output=True, text=True, timeout=3600)
    out = r.stdout.strip().splitlines()
    if r.returncode or not out or not out[-1].startswith("{"):
        return {"error": (r.stderr or r.stdout).strip()[-2000:]}
    return json.loads(out[-1])


def campbell(modes, hover_rpm, full_rpm, blades=2, pole_pairs=None, plot=None) -> dict:
    """Each natural frequency against the rotors' orders from 0 to full_rpm (a Campbell diagram): where they cross, and
    whether in the hover band (+-15 %) or at high throttle (80-100 % of full rpm), the bands Highland's Scout used."""
    hz = [float(m["hz"] if isinstance(m, dict) else m) for m in modes]
    names = {}
    for k, name in ((1, "1P"), (2, "2P"), (blades, "blade pass"), (2 * blades, "blade pass x2"), (pole_pairs, "motor electrical")):
        if k:
            names[k] = names[k] + " = " + name if k in names else name
    bands = {"hover": (0.85 * hover_rpm, 1.15 * hover_rpm), "high throttle": (0.8 * full_rpm, full_rpm)}
    crossings, findings = [], []
    for i, f in enumerate(hz, 1):
        for k, name in sorted(names.items()):
            rpm = 60 * f / k
            if rpm <= full_rpm:
                band = next((b for b, (lo, hi) in bands.items() if lo <= rpm <= hi), None)
                crossings.append(dict(mode=i, hz=round(f, 1), order=name, rpm=round(rpm), band=band))
                if band:
                    lo, hi = bands[band]
                    findings.append(dict(level="function" if band == "hover" else "improve", text=(
                        f"mode {i} ({f:.0f} Hz) meets {name} at {rpm:.0f} rpm, in the {band} band ({lo:.0f}-{hi:.0f} rpm)"
                        ": the part will ring there. Move the mode (stiffer, lighter, or held differently) or the rpm"
                        + (". If it flies long at high throttle (racing, speed runs), treat this as hover" if band != "hover" else ""))))
    out = dict(orders={v: k for k, v in names.items()}, bands={b: [round(x) for x in v] for b, v in bands.items()},
               crossings=crossings, findings=findings,
               hover_margin_pct=[round(min(abs(60 * f / k / hover_rpm - 1) for k in names) * 100, 1) for f in hz],
               notes=["the modes are taken as fixed with rpm: a rotor spinning on an arm's tip splits its bending modes "
                      "apart (gyroscopic), so keep margins wide near the band edges; run the modes with the part held "
                      "firmly and loosely, as a real mount lies between"])
    if plot:
        out["plot"] = campbell_svg(plot, hz, names, bands, hover_rpm, full_rpm, crossings)
    return out


def campbell_svg(path, hz, names, bands, hover_rpm, full_rpm, crossings) -> str:
    W, H, L, R, T, B = 760, 460, 64, 170, 34, 46
    xmax, ymax = full_rpm * 1.05, max(hz) * 1.25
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
    for i, f in enumerate(hz, 1):
        e.append(f'<line x1="{L}" y1="{Y(f):.1f}" x2="{X(xmax):.1f}" y2="{Y(f):.1f}" stroke="#2457c5" stroke-dasharray="5 3"/>'
                 f'<text x="{X(xmax) + 4:.1f}" y="{Y(f) + 4:.1f}" fill="#2457c5">mode {i}: {f:.0f} Hz</text>')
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
    if not find():
        import asyncio
        from rattler import VirtualPackage, install, solve

        async def fetch():
            recs = await solve(sources=["conda-forge"], specs=["calculix>=2.21"], virtual_packages=VirtualPackage.detect())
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
        kmax, _, _, dmin = gmsh.model.getPrincipalCurvatures(t, uv)
        f.update(radius_mm=round(1 / abs(kmax[0]), 3), axis=r3(dmin))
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

    import gmsh
    import numpy as np

    s = json.load(sys.stdin)
    gmsh.initialize(interruptible=False)
    gmsh.option.setNumber("General.Terminal", 0)
    gmsh.option.setString("Geometry.OCCTargetUnit", "MM")
    gmsh.model.occ.importShapes(s["step"])
    gmsh.model.occ.synchronize()
    vols = gmsh.model.getEntities(3)
    if len(vols) != 1:
        done({"error": f"the file holds {len(vols)} solids: give one part (an assembly needs contact, which this has not)"})
    vol = vols[0][1]
    faces = {t: face_info(gmsh, t) for _, t in gmsh.model.getEntities(2)}
    bb = gmsh.model.getBoundingBox(3, vol)
    volume = gmsh.model.occ.getMass(3, vol)
    part = dict(box_mm=[round(bb[i + 3] - bb[i], 3) for i in range(3)], volume_mm3=round(volume, 1))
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

    m = s["material"]
    fixed = [(pick(f, "fixed"), f.get("dofs", "xyz")) for f in s.get("fixed") or []]
    loads = [(pick(ld, "load"), ld) for ld in s.get("loads") or []]
    masses = []
    for mm in s.get("masses") or []:                                         # carried at its centre, rigid on its faces
        ids = pick(mm, "mass")
        a = [faces[t]["area_mm2"] for t in ids]
        at = mm.get("at") or [sum(faces[t]["centre"][i] * w for t, w in zip(ids, a)) / sum(a) for i in range(3)]
        masses.append((ids, mm["mass_g"], at))
    accel = s.get("accel_g") or [0, 0, 0]
    nmodes = int(s.get("modes", 6))
    ccx = ccx_program()

    def solve(h):
        gmsh.model.mesh.clear()
        gmsh.option.setNumber("Mesh.MeshSizeMax", h)
        gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", 12)
        gmsh.option.setNumber("Mesh.ElementOrder", 2)
        gmsh.option.setNumber("Mesh.HighOrderOptimize", 2)                  # curved edges can turn an element inside out
        gmsh.model.mesh.generate(3)
        tags, xyz, _ = gmsh.model.mesh.getNodes()
        num = np.zeros(int(tags.max()) + 1, int)
        num[tags.astype(int)] = np.arange(1, len(tags) + 1)
        xyz = xyz.reshape(-1, 3)
        types, _, en = gmsh.model.mesh.getElements(3, vol)
        if list(types) != [11]:
            done({"error": f"gmsh made element types {list(types)}, not 10-node tetrahedra"})
        tets = num[en[0].astype(int)].reshape(-1, 10)[:, [0, 1, 2, 3, 4, 5, 6, 7, 9, 8]]   # gmsh's order to CalculiX's

        def tris(ids):
            return np.vstack([num[gmsh.model.mesh.getElements(2, t)[2][0].astype(int)].reshape(-1, 6) for t in ids])

        def nset(name, nodes):
            return [f"*NSET, NSET={name}"] + [",".join(map(str, nodes[i:i + 16])) for i in range(0, len(nodes), 16)]

        nn, ne = len(xyz), len(tets)
        lines = ["*NODE, NSET=NALL"] + [f"{i},{x:.6g},{y:.6g},{z:.6g}" for i, (x, y, z) in enumerate(xyz, 1)]
        lines += [f"{nn + k + 1},{at[0]:.6g},{at[1]:.6g},{at[2]:.6g}" for k, (_, _, at) in enumerate(masses)]
        lines += ["*ELEMENT, TYPE=C3D10, ELSET=EALL"] + [",".join(map(str, [i, *e])) for i, e in enumerate(tets, 1)]
        for k, (ids, grams, _) in enumerate(masses):
            lines += nset(f"MASS{k}", np.unique(tris(ids))) + [
                f"*RIGID BODY, NSET=MASS{k}, REF NODE={nn + k + 1}", f"*ELEMENT, TYPE=MASS, ELSET=EM{k}",
                f"{ne + k + 1},{nn + k + 1}", f"*MASS, ELSET=EM{k}", f"{grams * 1e-6:.6g}"]
        held = set()
        for k, (ids, dofs) in enumerate(fixed):
            nodes = np.unique(tris(ids))
            if len(dofs) > 1:                                                # a symmetry face (one direction) adds no false stress
                held.update(nodes.tolist())
            lines += nset(f"FIX{k}", nodes)
        lines += ["*MATERIAL, NAME=M", "*ELASTIC", f"{m['E_GPa'] * 1000:.6g},{m['nu']:.6g}", "*DENSITY", f"{m['density'] * 1e-12:.6g}",
                  "*SOLID SECTION, ELSET=EALL, MATERIAL=M", "*BOUNDARY"]
        lines += [f"FIX{k},{'xyz'.index(d) + 1},{'xyz'.index(d) + 1}" for k, (_, dofs) in enumerate(fixed) for d in dofs]
        force = np.zeros((nn + len(masses) + 1, 3))
        for k, (_, grams, _) in enumerate(masses):                         # the masses' share of accel_g
            force[nn + k + 1] = np.array(accel) * grams * 1e-6 * 9810
        for ids, ld in loads:
            tr = tris(ids)
            p = xyz[tr[:, :3] - 1]
            n = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]) / 2          # area vectors
            if "pressure_MPa" in ld:                                         # turn each outward, away from its tet
                inner = {tuple(sorted(e[[a, b, c]])): e[d] for e in tets[np.isin(tets[:, :4], tr[:, :3]).sum(1) >= 3]
                         for a, b, c, d in ((0, 1, 2, 3), (0, 1, 3, 2), (0, 2, 3, 1), (1, 2, 3, 0))}
                opp = xyz[[inner[tuple(sorted(t))] - 1 for t in tr[:, :3]]]
                n *= -np.sign(np.einsum("ij,ij->i", n, opp - p[:, 0]))[:, None]
                f = -ld["pressure_MPa"] * n
            else:
                a = np.linalg.norm(n, axis=1)
                f = np.outer(a / a.sum(), ld["force_N"])
            for c in (3, 4, 5):                                              # a 6-node triangle's load is all on its mid-sides
                np.add.at(force, tr[:, c], f / 3)
        static = bool(loads) or any(accel)
        if static:
            lines += ["*STEP", "*STATIC", "*CLOAD"]
            lines += [f"{i},{d + 1},{force[i, d]:.6g}" for i in np.nonzero(np.abs(force).sum(1))[0] for d in range(3)
                      if force[i, d]]
            if any(accel):
                g = math.sqrt(sum(a * a for a in accel))
                lines += ["*DLOAD", f"EALL,GRAV,{g * 9810:.6g},{accel[0] / g:.6g},{accel[1] / g:.6g},{accel[2] / g:.6g}"]
            lines += ["*NODE FILE", "U", "*EL FILE", "S", "*END STEP"]
        if nmodes:                                                           # a free part has 6 rigid-body modes first
            lines += ["*STEP", "*FREQUENCY", str(nmodes + (0 if fixed else 6)), "*NODE FILE", "U", "*END STEP"]
        d = tempfile.mkdtemp(prefix="scotty-fea-")
        Path(d, "job.inp").write_text("\n".join(lines) + "\n")
        r = subprocess.run([ccx, "-i", "job"], cwd=d, capture_output=True, text=True,
                           env=dict(os.environ, OMP_NUM_THREADS=str(os.cpu_count() or 1)))
        if r.returncode or "*ERROR" in r.stdout:
            done({"error": "CalculiX: " + "\n".join(x for x in r.stdout.splitlines() if "ERROR" in x)[-1500:]
                  or r.stdout[-1500:], "input": str(Path(d, "job.inp"))})
        at = lambda i: [round(float(x), 2) for x in xyz[i - 1]]
        out = dict(mesh_mm=round(h, 3), nodes=len(xyz), elements=len(tets))
        res = read_frd(Path(d, "job.frd")) if static or nmodes else {}
        if static:
            stress, disp = res["STRESS"][0], res["DISP"][0]
            ids = np.array([i for i in sorted(stress) if i <= nn])           # the masses' nodes are not the part's
            S = np.array([stress[i][:6] for i in ids])
            vm = np.sqrt(0.5 * ((S[:, 0] - S[:, 1]) ** 2 + (S[:, 1] - S[:, 2]) ** 2 + (S[:, 2] - S[:, 0]) ** 2)
                         + 3 * (S[:, 3:] ** 2).sum(1))
            near = np.unique(tets[np.isin(tets, list(held)).any(1)])         # nodes of elements touching a fixed face
            away = ~np.isin(ids, near)
            U = np.array([disp[i][:3] for i in ids])
            u = np.linalg.norm(U, axis=1)
            k, ka, ku = int(vm.argmax()), int(np.where(away, vm, -1).argmax()), int(u.argmax())
            out.update(peak_MPa=dict(von_mises=round(float(vm[k]), 2), at=at(ids[k]), on_a_fixed_face=not away[k]),
                       peak_away_MPa=dict(von_mises=round(float(vm[ka]), 2), at=at(ids[ka])),
                       max_deflection_mm=dict(value=round(float(u[ku]), 4), at=at(ids[ku]),
                                              xyz=[round(float(x), 4) for x in U[ku]]))
            if s.get("probes"):
                near_i = [int(np.linalg.norm(xyz[ids - 1] - q, axis=1).argmin()) for q in np.array(s["probes"], float)]
                out["probes"] = [dict(at=at(ids[i]), von_mises=round(float(vm[i]), 2),
                                      stress_MPa=dict(zip(("xx", "yy", "zz", "xy", "yz", "zx"), np.round(S[i], 2).tolist())),
                                      deflection_mm=np.round(U[i], 4).tolist()) for i in near_i]
        if nmodes:
            skip = 0 if fixed else 6                                         # a free part's rigid-body modes
            out["modes"] = []
            total = (volume * m["density"] * 1e-12 + sum(g for _, g, _ in masses) * 1e-6)
            for (hz, mf), sh in list(zip(read_modes(Path(d, "job.dat"), total), res["DISP"][int(static):]))[skip:]:
                U = np.array([sh[i][:3] for i in range(1, nn + 1)])
                k = int(np.linalg.norm(U, axis=1).argmax())                  # where it moves most, and which way
                mode = dict(hz=round(hz, 1), moves="xyz"[int(np.abs(U[k]).argmax())], most_at=at(k + 1))
                out["modes"].append(dict(mode, mass_pct=[round(100 * x) for x in mf]) if fixed else mode)
        shutil.rmtree(d, ignore_errors=True)
        return out

    h = s.get("mesh_mm") or math.dist(bb[:3], bb[3:]) / 30
    coarse = solve(h * 1.5) if s.get("mesh_check", True) else None
    out = solve(h)
    out.update(part, mass_g=round(volume * m["density"] * 1e-6, 2), material=m)
    if masses:
        out["masses_g"] = round(sum(g for _, g, _ in masses), 2)
    notes = ["est: linear elastic, small deflection, one material, one part; held faces are rigid. A prediction until a "
             "test agrees: a tap test for the first mode (a phone's microphone hears it), a load test for the stress"]
    if "peak_MPa" in out:
        out["safety_factor"] = round(m["yield_MPa"] / max(out["peak_away_MPa"]["von_mises"], 1e-9), 2)
        if out["peak_MPa"]["on_a_fixed_face"]:
            notes.append("the highest stress is where the part is held: a rigid hold makes stress no real mount does, so "
                         "safety_factor uses peak_away_MPa, the highest stress off the held faces")
        if m["yield_MPa"] <= 100:
            notes.append("a printed part is weaker across its layers, often by half: take the safety factor against that")
    if coarse:
        def change(key):
            a, b = key(coarse), key(out)
            return round(100 * (b - a) / a, 1) if a else None
        ch = {}
        if "peak_MPa" in out:
            ch.update(peak_away=change(lambda r: r["peak_away_MPa"]["von_mises"]),
                      deflection=change(lambda r: r["max_deflection_mm"]["value"]))
        if out.get("modes"):
            ch["first_mode"] = change(lambda r: r["modes"][0]["hz"])
        out["mesh_check"] = dict(coarse_mm=coarse["mesh_mm"], change_pct=ch)
        if abs(ch.get("peak_away") or 0) > 10:
            notes.append(f"the peak stress moved {ch['peak_away']} % on the finer mesh: it sits at a sharp inside corner or "
                         "on a small loaded face, where stress has no settled value. Model the real fillet, or read probes "
                         "a little away from it")
    out["notes"] = notes
    done(out)


if __name__ == "__main__":
    main()
