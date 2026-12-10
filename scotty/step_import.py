"""A STEP or IGES part or assembly (CATIA, NX, SolidWorks...) into a Scotty design folder: one closed STL per solid, in
mm and the assembly's coordinates, and a design.json listing them in the file's order.

gmsh (GPL-2+) reads and tessellates it with OpenCascade; it is never imported here. run() starts this file under uv
with gmsh, JSON in on stdin, JSON out (the last line of stdout). OpenCascade scales the file's own unit (metre, inch...)
to mm. Names come from the STEP's product names. An IGES of bare surfaces is sewn into solids.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

PKGS = ["gmsh==4.15.2", "numpy"]
CHORDS = 32                  # mesh elements a full circle: a cylinder's STL then holds 99.4 % of its volume
OFF = 0.03                   # an STL whose volume is off the solid's by more than this is reported as failed
SEW_MM = 1e-3                # faces this close are sewn into one shell (an IGES cylinder's needed 1e-4)
READS = (".step", ".stp", ".igs", ".iges")


def to_step(path: Path) -> Path | str:
    """The file as gmsh can read it: STEP or IGES as it is; Rhino, ACIS and Inventor through Highland's readers
    (scotty.cad_convert, a STEP beside it); else why not."""
    if path.suffix.lower() in READS:
        return path
    from . import cad_convert
    if path.suffix.lower() in cad_convert.KINDS:
        r = cad_convert.to_step(path)
        return Path(r["step"]) if "step" in r else f"{path.name}: {r['error']}"
    return f"{path.name}: Scotty reads STEP, IGES, Rhino .3dm, ACIS .sat/.smt and Inventor .ipt; convert it to STEP first (Save As or Export in its CAD program)"


def density(m) -> float | str:
    from .fea import MATERIALS
    if isinstance(m, (int, float)) and not isinstance(m, bool) and m > 0:
        return float(m)
    if m in MATERIALS:
        return MATERIALS[m][2]
    return f"material {m!r}: name one of {', '.join(MATERIALS)}, or give a density in kg/m3"


def run(step: str, out_dir: str = "", material=None) -> dict:
    step = Path(step).resolve()
    if not step.is_file():
        return {"error": f"no file at {step}"}
    src = to_step(step)
    if isinstance(src, str):
        return {"error": src}
    out = Path(out_dir).resolve() if out_dir else step.with_suffix("")
    if (out / "design.json").exists():                       # it holds the agent's masses, holds and leads by now
        return {"error": f"{out / 'design.json'} exists: give another out_dir, or delete it to import again"}
    mats = material if isinstance(material, dict) else {"*": material} if material not in (None, "") else {}
    if bad := next((d for d in map(density, mats.values()) if isinstance(d, str)), None):
        return {"error": bad}
    uv = shutil.which("uv")
    if not uv:
        return {"error": "uv is not installed: see https://docs.astral.sh/uv/ (it fetches gmsh)"}
    cmd = [uv, "run", "--no-project", "--quiet"] + [a for p in PKGS for a in ("--with", p)] + ["python", "-I", __file__]
    r = subprocess.run(cmd, input=json.dumps(dict(step=str(src), out=str(out))), capture_output=True, text=True,
                       timeout=3600)
    lines = r.stdout.strip().splitlines()
    if r.returncode or not lines or not lines[-1].startswith("{"):
        return {"error": (r.stderr or r.stdout).strip()[-2000:]}
    res = json.loads(lines[-1])
    if "error" in res:
        return res
    parts, notes, used = [], res.pop("notes"), set()
    for s in res["parts"]:
        p = dict(id=s["id"], name=s["step_name"] or s["id"], mesh=s["mesh"], volume_mm3=s["volume_mm3"])
        key = next((k for k in (s["id"], s["step_name"], "*") if k in mats), None)
        if key:
            used.add(key)
            p["mass_g"] = s["mass_g"] = round(s["volume_mm3"] * density(mats[key]) * 1e-6, 3)    # kg/m3 = 1e-6 g/mm3
            if isinstance(mats[key], str):
                p["material"] = mats[key]
        parts.append(p)
    if unused := sorted(set(mats) - used):
        notes.append(f"no part is called {', '.join(unused)}: those materials went unused")
    if bare := [p["id"] for p in parts if "mass_g" not in p]:
        more = "..." if len(bare) > 8 else ""
        notes.append(f"no mass on {len(bare)} of {len(parts)} parts ({', '.join(bare[:8])}{more}): a material "
                     "or density gives it from the volume; a bought part's mass is its data sheet's")
    (out / "design.json").write_text(json.dumps(dict(name=res["name"], parts=parts), indent=1))
    notes.append("next: fill in each part's mass_g, material and process (or maker, price and kind: bought), what "
                 "holds it (held_by), and the requirements; then check_design and assemble_in_blender")
    return dict(res, design=str(out / "design.json"), notes=notes)


# ---------------------------------------------------------------------------------------- below: run under uv only
def done(out):
    print(json.dumps(out))
    sys.exit(0)


def orient(faces, xyz):
    """One solid's triangles, outward: each face turned to agree with its neighbours across their shared edges, then
    each shell turned to hold volume, a void's inward. (gmsh's oriented boundary signs do not say which way it meshed a
    face: a box's face lying on another solid came out inward.)"""
    import numpy as np
    faces = [f for f in faces if len(f)]
    rims, near = {}, [[] for _ in faces]
    for k, t in enumerate(faces):
        e = np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]])
        _, inv, n = np.unique(np.sort(e, axis=1), axis=0, return_inverse=True, return_counts=True)
        for a, b in e[n[inv.ravel()] == 1]:                                    # the face's rim, as it runs
            rims.setdefault((min(a, b), max(a, b)), []).append((k, a < b))
    for side in rims.values():
        for (k, dk), (j, dj) in zip(side, side[1:]):
            near[k].append((j, dk == dj))                                      # running the same way: one must turn
            near[j].append((k, dk == dj))
    flip, shells = {}, []
    for s in range(len(faces)):
        if s in flip:
            continue
        flip[s], todo, shell = False, [s], [s]
        while todo:
            k = todo.pop()
            for j, turn in near[k]:
                if j not in flip:
                    flip[j] = flip[k] ^ turn
                    todo.append(j)
                    shell.append(j)
        shells.append(shell)
    tris = [[(faces[k][:, ::-1] if flip[k] else faces[k]) for k in sh] for sh in shells]
    p = [xyz[np.concatenate(t)] for t in tris]
    vol = [np.einsum("ij,ij->i", q[:, 0], np.cross(q[:, 1], q[:, 2])).sum() / 6 for q in p]
    outer = int(np.argmax(np.abs(vol)))
    return np.concatenate([q[:, ::-1] if (v < 0) == (i == outer) else q for i, (q, v) in enumerate(zip(p, vol))]) \
        if p else np.zeros((0, 3, 3))


def sew(gmsh):
    """Bare faces (most IGES) into solids: sewn, then each set of faces joined edge to edge closed into a volume.
    shortcut: a void's shell becomes a solid of its own; nest shells by containment when a hollow surface model
    comes in."""
    occ = gmsh.model.occ
    occ.healShapes(tolerance=SEW_MM, sewFaces=True, makeSolids=False)
    occ.synchronize()
    faces = [t for _, t in gmsh.model.getEntities(2)]
    by_edge = {}
    for f in faces:
        for _, c in gmsh.model.getBoundary([(2, f)], oriented=False):
            by_edge.setdefault(abs(c), []).append(f)
    group = {}
    for f in faces:
        if f in group:
            continue
        group[f], todo = f, [f]
        while todo:
            for _, c in gmsh.model.getBoundary([(2, todo.pop())], oriented=False):
                for h in by_edge[abs(c)]:
                    if h not in group:
                        group[h] = f
                        todo.append(h)
    shells = {}
    for f, g in group.items():
        shells.setdefault(g, []).append(f)
    vols = []
    for fs in shells.values():
        try:
            vols.append(occ.addVolume([occ.addSurfaceLoop(fs, sewing=True)]))
        except Exception:                                # an open set of faces: left out, counted by the caller
            pass
    occ.synchronize()
    return [v for v in vols if occ.getMass(3, v) > 0]


def main():
    import gmsh
    import numpy as np
    sys.path.append(str(Path(__file__).parent))          # cfd.py: -I leaves this file's folder off the path
    from cfd import write_stl

    s = json.load(sys.stdin)
    out = Path(s["out"])
    gmsh.initialize(interruptible=False)
    gmsh.option.setNumber("General.Terminal", 0)
    if s["step"].lower().endswith((".step", ".stp")):   # (OpenCascade's IGES reader is in mm already, and refuses it)
        gmsh.option.setString("Geometry.OCCTargetUnit", "MM")
    occ = gmsh.model.occ
    occ.importShapes(s["step"])
    occ.synchronize()
    vols = [t for _, t in gmsh.model.getEntities(3)]
    notes = []
    if not vols and gmsh.model.getEntities(2):
        vols = sew(gmsh)
        notes.append(f"the file holds surfaces, not solids: sewn into {len(vols)} solid(s) where they close (check the "
                     "count; a void comes out as a solid of its own)")
    if not vols:
        done({"error": "the file holds no solid (or no surface closes): export solids from the CAD"})
    bb = gmsh.model.getBoundingBox(-1, -1)
    size = float(np.linalg.norm(np.subtract(bb[3:], bb[:3])))
    bound = {abs(f) for _, f in gmsh.model.getBoundary([(3, v) for v in vols], combined=False)}
    loose = {t for _, t in gmsh.model.getEntities(2)} - bound
    if loose:
        notes.append(f"{len(loose)} surfaces belong to no solid (sheet bodies): left out")
    gmsh.option.setNumber("Mesh.MeshSizeMax", size / 50)
    gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", CHORDS)
    try:
        gmsh.model.mesh.generate(2)
    except Exception as e:                               # a bad face fails its solid, not the file: checked one by one
        notes.append(f"gmsh: {str(e)[:300]}")
    tags, xyz, _ = gmsh.model.mesh.getNodes()
    at = np.zeros(int(tags.max()) + 1 if len(tags) else 1, int)
    at[tags.astype(int)] = np.arange(len(tags))
    xyz = xyz.reshape(-1, 3)
    (out / "stl").mkdir(parents=True, exist_ok=True)
    parts, failed, taken = [], [], set()
    for n, v in enumerate(vols, 1):
        name = gmsh.model.getEntityName(3, v).rsplit("/", 1)[-1].strip()      # "Shapes/assembly/3/product"
        base = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or f"solid_{n}"
        pid = base
        k = 1
        while pid in taken:
            k += 1
            pid = f"{base}_{k}"
        taken.add(pid)
        faces = [gmsh.model.mesh.getElementsByType(2, abs(f))[1].reshape(-1, 3).astype(int)    # 3-node triangles
                 for _, f in gmsh.model.getBoundary([(3, v)], oriented=False)]
        tri = np.concatenate(faces) if faces else np.zeros((0, 3), int)
        vol = occ.getMass(3, v)
        why = None
        if not len(tri):
            why = "no triangles"
        else:
            _, count = np.unique(np.sort(np.concatenate([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]]), axis=1),
                                 axis=0, return_counts=True)
            p = orient(faces, xyz[at])
            mv = np.einsum("ij,ij->i", p[:, 0], np.cross(p[:, 1], p[:, 2])).sum() / 6
            if (count != 2).any():
                why = f"its mesh is not closed ({(count != 2).sum()} open edges)"
            elif abs(mv - vol) > OFF * vol:
                why = f"its mesh holds {mv:.1f} mm3 against the solid's {vol:.1f} mm3"
        if why:
            failed.append(dict(id=pid, step_name=name, volume_mm3=round(vol, 3), why=why))
            continue
        write_stl(out / "stl" / f"{pid}.stl", p)
        b = gmsh.model.getBoundingBox(3, v)
        parts.append(dict(id=pid, step_name=name, mesh=f"stl/{pid}.stl", volume_mm3=round(vol, 3), triangles=len(p),
                          box_mm=[[round(x, 3) for x in b[:3]], [round(x, 3) for x in b[3:]]]))
    if not parts:
        done({"error": "no solid could be tessellated", "failed": failed})
    root = gmsh.model.getEntityName(3, vols[0]).split("/")
    done(dict(name=root[1] if len(vols) > 1 and len(root) > 2 else Path(s["step"]).stem, parts=parts, failed=failed,
              box_mm=[[round(x, 3) for x in bb[:3]], [round(x, 3) for x in bb[3:]]],
              volume_mm3=round(sum(p["volume_mm3"] for p in parts), 3), notes=notes))


if __name__ == "__main__":
    main()
