"""Crush and impact of one printed part in explicit FEA: OpenCourant (AGPL-3, the live fork of OpenRadioss), run
unmodified as a separate program. The upgrade from drop_study's contact spring for parts where the crush decides
(TPU feet, printed latches, a pack's cradle).

The part's mesh (its STL, turned so it moves along -z) is meshed by gmsh (GPL-2+) into 10-node tetrahedra of an
elastic-plastic material with failure (Johnson-Cook with no rate or heat terms: yield, a straight hardening line, and the
element deleted at a plastic strain). The design's mass rides on the part's back (its top 5 % along the impact, or 1 mm)
as one rigid body, guided straight at the wall like a drop tower's carriage; the wall is a rigid plane (flat) or a 2 mm
radius kerb (edge) across the part's long side. Out come the peak force, the crush, the energy taken and given back, the
worst plastic strain, the elements that broke, and the force against crush with the stiffness to give drop_study.

OpenCourant has builds for Linux (x86-64 and arm64) and Windows only: its closed input reader (hm_reader, Altair's,
"limited permission to use HMR solely in connection with OpenRadioss software") has no macOS build. Scotty runs it here on
x86-64 Linux (gmsh has no arm64 Linux wheel); anywhere else the run goes to a machine Highland rents. The first run
fetches OpenCourant's own linux64 release from its GitHub (84 MB, sha256 pinned) into ~/.cache/scotty/opencourant;
nothing of it is copied into Scotty, and it runs unmodified. start() writes the run and starts it in the background;
status() says how far it has got, then gives the result. `python -m scotty.crush setup` fetches it ahead.
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

PKGS = ["gmsh==4.15.2", "numpy"]
G = 9.81
ROOT = Path.home() / ".cache" / "scotty" / "crush"
OC_DIR = Path(os.environ.get("OPENCOURANT_PATH") or Path.home() / ".cache" / "scotty" / "opencourant")
OC_TAG = "latest-20261011"                    # OpenCourant's stable build of 11 Oct 2026, run as released
OC_SHA = "6cb419677ca36d73acb96218cc0cf5e4f7d50494d9c7812ba27935e3c0f8ec94"     # its OpenCourant_linux64.zip
EDGE_R = 2.0                                  # mm: the kerb's radius for onto="edge"
# Printed plastics along the layers: E MPa, Poisson's ratio, density kg/m3, yield MPa, tangent (hardening) MPa, plastic
# strain at failure, and where each number comes from. Across the layers a print breaks at a fraction of this (est).
MATERIALS = {
    "PLA": (2300, 0.36, 1240, 51, 50, 0.02, "E and yield: Prusament PLA TDS v1.1 (ISO 527, printed flat); tangent and "
            "failure strain est (PLA breaks at 2-6 % strain)"),
    "PETG": (1900, 0.38, 1270, 50, 30, 0.05, "E: CNC Kitchen's test of Prusament PETG; yield: PolyLite PETG TDS (50.8 "
             "MPa printed XY); tangent and failure strain est"),
    "ASA": (2170, 0.35, 1070, 49, 40, 0.15, "colorFabb ASA TDS (ASTM D638): E 2170 MPa, yield 49 MPa, 20 % at break; "
            "density and tangent est"),
    "TPU": (26, 0.45, 1220, 8.6, 5.8, 4.5, "Ultimaker TPU 95A TDS v3.005 (printed, ASTM D638): E 26 MPa, yield 8.6 MPa "
            "at 55 %, 39 MPa at 580 % (the tangent and failure strain follow from them); density PolyFlex TPU95; "
            "Poisson's ratio est. TPU is rubbery: as a plastic it rebounds too little"),
    "nylon": (1900, 0.39, 1120, 55, 100, 0.10, "est (conditioned PA6/PA12 prints; PolyMide CoPA reaches 78 MPa dry and "
              "annealed); density PolyMide CoPA"),
}
ALIASES = {"pla": "PLA", "petg": "PETG", "asa": "ASA", "abs": "ASA", "tpu": "TPU", "nylon": "nylon", "pa6": "nylon",
           "pa12": "nylon", "pa11": "nylon", "copa": "nylon", "pa": "nylon"}
SAFETY = ("battery", "pack", "lipo", "cell", "prop")


def material(name, over=None) -> dict | str:
    """The table's row for a material name ("PETG", "TPU 95A", "PA12-CF" match by their family), with overrides."""
    over = over or {}
    key = next((v for k, v in ALIASES.items() if re.search(rf"(^|[^a-z]){k}", str(name or "").lower())), None)
    if key is None and not {"E_MPa", "yield_MPa"} <= set(over):
        return f"no printed plastic in {name!r}: one of {', '.join(MATERIALS)}, or give material E_MPa, nu, density, " \
               "yield_MPa, tangent_MPa, fail_strain"
    m = dict(zip(("E_MPa", "nu", "density", "yield_MPa", "tangent_MPa", "fail_strain", "source"),
                 MATERIALS.get(key) or (None, 0.38, 1200, None, 0, 0.05, "given")), name=key or "given")
    bad = set(over) - set(m)
    if bad:
        return f"material: no {sorted(bad)}; give E_MPa, nu, density, yield_MPa, tangent_MPa, fail_strain"
    if over:
        m.update(over, source=m["source"] + f"; given: {', '.join(sorted(over))}")
    return m


def oc_arch():
    """linux64 where it runs here: Linux on x86-64 (OpenCourant's arm64 build is there, gmsh's arm64 Linux wheel isn't)."""
    return "linux64" if sys.platform.startswith("linux") and os.uname().machine.lower() in ("x86_64", "amd64") else None


def start(spec: dict) -> dict:
    import numpy as np

    from .cfd import place, send_out, write_stl
    from .drop_sim import read_stl, turn
    design = Path(spec["design"])
    if not design.is_file():
        return {"error": f"no design at {design}"}
    d = json.loads(design.read_text())
    parts = {p["id"]: p for p in d.get("parts", [])}
    p = parts.get(spec.get("part"))
    if not p:
        return {"error": f"part: one of {', '.join(map(str, parts))}"}
    files = [p["mesh"]] if isinstance(p.get("mesh"), str) else p.get("mesh") or []
    if not files or (miss := [f for f in files if not (design.parent / f).is_file()]):
        return {"error": f"{p['id']}: the crush needs the part's mesh (STL); missing {files and miss or 'part.mesh'}"}
    m = material(spec.get("material") or p.get("material"), spec.get("material_overrides"))
    if isinstance(m, str):
        return {"error": m}
    imp = dict(spec.get("impact") or {})
    req = d.get("requirements", {}).get("drop", {})
    v = imp.get("speed_ms") or (math.sqrt(2 * G * req["height_m"]) if req.get("height_m") else None)
    if not (v or 0) > 0:
        return {"error": "impact.speed_ms: the speed it hits at (or requirements.drop.height_m)"}
    onto = imp.get("onto") or "flat"
    if onto not in ("flat", "edge"):
        return {"error": "impact.onto: flat or edge"}
    down = np.array(imp.get("direction") or [0, 0, -1], float)
    if not np.linalg.norm(down):
        return {"error": "impact.direction: the way the part moves as it hits, [x, y, z]"}
    total = sum(q.get("mass_g", 0) * q.get("qty", 1) for q in parts.values()) / 1000
    mass = imp.get("mass_kg")
    mass, mass_from = (float(mass), "given") if mass is not None else (total, "the whole design (one part takes it all)")
    if mass < 0 or (mass == 0 and mass_from != "given"):
        return {"error": "impact.mass_kg: the mass behind the part (0 for the part alone), or parts with mass_g"}
    tris = np.concatenate([read_stl(design.parent / f) for f in files])
    tris = tris @ turn(down / np.linalg.norm(down), [0, 0, -1]).T
    pts = tris.reshape(-1, 3)
    xy = pts[:, :2]
    if np.ptp(xy[:, 1]) > np.ptp(xy[:, 0]):                              # the long side along x, the kerb's axis
        tris = tris[..., [1, 0, 2]] * [1, -1, 1]
    lo = tris.reshape(-1, 3).min(0)
    tris = tris - [(lo[0] + tris[..., 0].max()) / 2, (lo[1] + tris[..., 1].max()) / 2, lo[2]]  # wall at z = 0
    stem = re.sub(r"[^\w-]", "_", str(p["id"]))
    run = Path(spec.get("run_dir") or ROOT / f"{stem}-{time.strftime('%Y%m%d-%H%M%S')}")
    (run / "geometry").mkdir(parents=True, exist_ok=True)
    write_stl(run / "geometry" / "part.stl", tris)
    held = [q["id"] for q in parts.values() if any(h.get("to") == p["id"] for h in q.get("held_by", []))]
    limit = spec.get("crush_limit_mm") or p.get("drop", {}).get("crush_limit_mm")
    job = dict(design=str(design.resolve()), part=p["id"], material=m, speed_ms=float(v), onto=onto, mass_kg=mass,
               mass_from=mass_from, mesh_mm=spec.get("mesh_mm"), crush_limit_mm=limit, holds=held,
               safety=any(any(k in f"{i} {parts[i].get('kind', '')} {parts[i].get('name', '')}".lower() for k in SAFETY)
                          for i in held + [p["id"]]),
               size_mm=np.ptp(tris.reshape(-1, 3), 0).round(2).tolist(), started=time.time())
    if spec.get("where") == "local" and not oc_arch():
        return {"error": "crush_check runs here on x86-64 Linux only (OpenCourant's closed input reader has no macOS "
                         "build): leave where empty to send it to a rented machine, or run Scotty on Linux"}
    where, cores, why = ("rented", None, "OpenCourant runs on x86-64 Linux only") if not oc_arch() else place(spec, "crush")
    job["cores"] = int(cores or 0)
    (run / "job.json").write_text(json.dumps(job, indent=1))
    out = dict(run_dir=str(run), status="started", where=where, why=why, material=m["name"], speed_ms=round(v, 2),
               mass_kg=mass, next="crush_status with this run_dir: it says how far it has got, then gives the result")
    if where == "rented":
        r = send_out(run, job, "crush", f"{p['id']} crush at {v:.1f} m/s")
        return {**r, "run_dir": str(run)} if "error" in r else {**out, **r}
    with open(run / "worker.log", "w") as log:
        pid = subprocess.Popen([sys.executable, "-m", "scotty.crush", str(run)], stdout=log, stderr=subprocess.STDOUT,
                               start_new_session=True, cwd=Path(__file__).parent.parent,
                               preexec_fn=(lambda: os.nice(10)) if hasattr(os, "nice") else None).pid
    (run / "status.json").write_text(json.dumps(dict(stage="starting", pid=pid)))
    return {**out, "cores": int(cores)}


def status(run_dir: str) -> dict:
    from .cfd import rented_status
    run = Path(run_dir)
    if (run / "result.json").is_file():
        return json.loads((run / "result.json").read_text())
    if (run / "rented.json").is_file():
        return rented_status(run)
    if not (run / "status.json").is_file():
        return {"error": f"no crush run at {run}"}
    st = json.loads((run / "status.json").read_text())
    if st.get("stage") == "failed":
        return {"error": st.get("error"), "run_dir": str(run)}
    try:
        from .cfd import running
        running(st["pid"])
    except (OSError, KeyError):
        log = (run / "worker.log").read_text(errors="ignore")[-1500:] if (run / "worker.log").is_file() else ""
        return {"error": f"the run stopped at '{st.get('stage')}' without a result", "log": log, "run_dir": str(run)}
    job = json.loads((run / "job.json").read_text())
    return dict(run_dir=str(run), stage=st.get("stage"), minutes=round((time.time() - job["started"]) / 60, 1))


# ------------------------------------------------------------------------------------------ the worker (Linux only)
def opencourant():
    """OpenCourant's exec folder (OPENCOURANT_PATH, else ~/.cache/scotty/opencourant), fetched from its own GitHub
    release the first time."""
    arch = oc_arch()
    if not arch:
        raise RuntimeError("OpenCourant runs here on x86-64 Linux only")
    ex = OC_DIR / "exec"
    if not (ex / f"starter_{arch}_gf").is_file() and os.environ.get("SCOTTY_OFFLINE", "") not in ("", "0"):
        raise RuntimeError("OpenCourant is not fetched and Scotty is offline (SCOTTY_OFFLINE): run `scotty prefetch` on a connected machine (docs/offline.md)")
    if not (ex / f"starter_{arch}_gf").is_file():
        import hashlib
        import io
        import urllib.request
        import zipfile
        url = f"https://github.com/OpenCourant/OpenCourant/releases/download/{OC_TAG}/OpenCourant_{arch}.zip"
        data = urllib.request.urlopen(url, timeout=600).read()
        if hashlib.sha256(data).hexdigest() != OC_SHA:
            raise RuntimeError(f"{url} is not the release Scotty was checked on (its sha256 differs)")
        tmp = OC_DIR.with_name(OC_DIR.name + ".part")
        shutil.rmtree(tmp, ignore_errors=True)
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for i in z.infolist():                                        # the zip's top folder dropped, modes kept
                to = tmp / Path(*Path(i.filename).parts[1:]) if len(Path(i.filename).parts) > 1 else None
                if to is None or i.is_dir() or not to.resolve().is_relative_to(tmp.resolve()):
                    continue
                to.parent.mkdir(parents=True, exist_ok=True)
                to.write_bytes(z.read(i))
                to.chmod((i.external_attr >> 16) & 0o777 or 0o644)
        for f in (tmp / "exec").iterdir():
            f.chmod(0o755)
        shutil.rmtree(OC_DIR, ignore_errors=True)
        tmp.rename(OC_DIR)
    return ex, arch


def mesh(stl, h):
    """10-node tetrahedra from a closed STL: nodes [n, 3] mm and elements [m, 10] (0-based, Radioss's order)."""
    import gmsh
    import numpy as np
    gmsh.initialize()
    gmsh.option.setNumber("General.Terminal", 0)
    try:
        gmsh.merge(str(stl))
        gmsh.model.mesh.classifySurfaces(40 * math.pi / 180, True, True, math.pi)
        gmsh.model.mesh.createGeometry()
        gmsh.model.geo.addVolume([gmsh.model.geo.addSurfaceLoop([t for _, t in gmsh.model.getEntities(2)])])
        gmsh.model.geo.synchronize()
        gmsh.option.setNumber("Mesh.MeshSizeMax", h)
        gmsh.option.setNumber("Mesh.MeshSizeMin", h / 3)
        gmsh.option.setNumber("Mesh.ElementOrder", 2)
        gmsh.option.setNumber("Mesh.HighOrderOptimize", 2)
        gmsh.model.mesh.generate(3)
        tags, xyz, _ = gmsh.model.mesh.getNodes()
        num = np.zeros(int(tags.max()) + 1, int)
        num[tags.astype(int)] = np.arange(len(tags))
        _, _, en = gmsh.model.mesh.getElements(3)
        if not len(en) or not len(en[0]):
            raise RuntimeError("gmsh made no volume: the STL must be one closed surface")
        tets = num[en[0].astype(int)].reshape(-1, 10)[:, [0, 1, 2, 3, 4, 5, 6, 7, 9, 8]]   # gmsh's order to Radioss's
        return xyz.reshape(-1, 3), tets
    finally:
        gmsh.finalize()


def deck(job, xyz, tets, name="crush"):
    """The Starter deck: mm, s, tonne (so N, MPa, mJ)."""
    import numpy as np
    m = job["material"]
    v = job["speed_ms"] * 1000
    E, nu, rho = m["E_MPa"], m["nu"], m["density"] * 1e-12
    n = len(xyz)
    f = lambda *x: "".join(f"{a:20.10g}" for a in x)
    L = ["#RADIOSS STARTER", "/BEGIN", name, "      2026         0", f"{'Mg':>20}{'mm':>20}{'s':>20}", f"{'Mg':>20}{'mm':>20}{'s':>20}",
         "/NODE"] + [f"{i + 1:10d}{x:20.10g}{y:20.10g}{z:20.10g}" for i, (x, y, z) in enumerate(xyz)]
    H = np.ptp(xyz[:, 2])
    mount = np.nonzero(xyz[:, 2] >= xyz[:, 2].max() - max(1.0, 0.05 * H))[0] + 1
    if job["mass_kg"] > 0:
        c = xyz[mount - 1].mean(0)
        L += [f"{n + 1:10d}{c[0]:20.10g}{c[1]:20.10g}{c[2]:20.10g}"]
    L += ["/PART/1", "part", f"{1:10d}{1:10d}", "/MAT/PLAS_JOHNS/1", "plastic", f(rho), f(E, nu) + f"{0:10d}{0:10d}" + f(0),
          f(m["yield_MPa"], m["tangent_MPa"] * E / max(E - m["tangent_MPa"], 1e-9), 1, 0, 0),
          f(0, 0) + f"{0:10d}{0:10d}" + f(0, 0), f(1, 0, 0, 0, 0),
          # fails at fail_strain in uniaxial tension (triaxiality 1/3), 2.7 x later in shear, 7.4 x in uniaxial
          # compression (est): a print cracks open in tension, squashed it flows a while first
          "/FAIL/JOHNSON/1", f(0, m["fail_strain"] * math.e, -3, 0, 0), f(1) + f"{0:10d}{1:10d}" + f(0, 0),
          f"{0:10d}",
          "/PROP/SOLID/1", "tet10", f"{0:10d}{0:10d}{0:10d}{0:10d}{2:10d}{0:10d}{0:10d}{0:10d}" + f(0), f(0, 0, 0, 0, 0),
          f(0, 0, 0, 0, 0), f"{0:10d}{0:10d}{0:10d}",
          "/TETRA10/1"] + [x for i, e in enumerate(tets) for x in (f"{i + 1:10d}", "".join(f"{a + 1:10d}" for a in e))]
    nall = n + (job["mass_kg"] > 0)
    L += ["/GRNOD/GENE/1", "all", f"{1:10d}{nall:10d}{1:10d}", "/INIVEL/TRA/1", "speed", f(0, 0, -v) + f"{1:10d}{0:10d}", f(0) + f"{0:10d}"]
    if job["mass_kg"] > 0:
        L += ["/GRNOD/NODE/2", "mount"] + ["".join(f"{a:10d}" for a in mount[i:i + 10]) for i in range(0, len(mount), 10)]
        L += ["/RBODY/1", "mount and the design's mass",
              f"{n + 1:10d}{0:10d}{0:10d}{0:10d}" + f(job["mass_kg"] / 1000) + f"{2:10d}{1:10d}{1:10d}{0:10d}",
              f(0, 0, 0), f(0, 0, 0), f"{0:10d}{0:10d}{0:10d}",
              "/BCS/1", "guided along z", f"   110 111{0:10d}{3:10d}", "/GRNOD/NODE/3", "main", f"{n + 1:10d}"]
    if job["onto"] == "edge":
        L += ["/RWALL/CYL/1", "kerb", f"{0:10d}{0:10d}{0:10d}{0:10d}", f(H) + " " * 20 + f(2 * EDGE_R),
              f(-1, 0, -EDGE_R), f(1, 0, -EDGE_R)]
    else:
        L += ["/RWALL/PLANE/1", "floor", f"{0:10d}{0:10d}{0:10d}{0:10d}{0:10d}", f(H) + " " * 20 + f(0),
              f(0, 0, 0), f(0, 0, 1)]
    L += ["/TH/RWALL/1", "wall", "DEF", f"{1:10d}"]
    if job["mass_kg"] > 0:
        L += ["/TH/NODE/2", "mount", "DEF", f"{n + 1:10d}{0:10d}"]
    return "\n".join(L + ["/END"]) + "\n"


def engine(k, t_end, dt_min, name="crush"):
    """Engine deck k, running on to t_end (s): time history every 1/2000 of the first part, one picture at the end;
    an element squashed below dt_min is taken out rather than stall the run."""
    f = lambda *x: "".join(f"{a:20.10g}" for a in x)
    return "\n".join([f"/RUN/{name}/{k}", f(t_end), "/TFILE/4", f(t_end / k / 2000), "/ANIM/DT", f(t_end, t_end),
                      "/ANIM/ELEM/EPSP", "/DT/BRICK/DEL", f"{0.9:<20g} {dt_min:<20g}", "/PRINT/-1000", "/VERS/2026",
                      "/END"]) + "\n"


def history(run, k, ex, arch, env):
    """The time history of runs 1..k as {column: array}: energies, the wall's impulse, the mount's motion."""
    import numpy as np
    blocks = []
    for i in range(1, k + 1):
        th = run / f"crushT{i:02d}"
        subprocess.run([str(ex / f"th_to_csv_{arch}_gf"), th.name], cwd=run, env=env, capture_output=True, timeout=600)
        rows = (run / f"{th.name}.csv").read_text().splitlines()
        head = [" ".join(h.strip('"').split()) for h in rows[0].split(",")]
        blocks.append(np.array([[float(x) for x in r.split(",")] for r in rows[1:] if r.strip()]))
    d = np.vstack(blocks)
    return {h if head.index(h) == j else f"{h} #{j}": d[:, j] for j, h in enumerate(head)}


def picture(path):
    """The last picture's per-element plastic strain and erosion (1 alive, 0 gone) from anim_to_vtk's text VTK."""
    import numpy as np
    L, out, cell, i = Path(path).read_text().split("\n"), {}, False, 0
    while i < len(L):
        w = L[i].split()
        cell = cell or (w[:1] == ["CELL_DATA"])
        if cell and w[:1] == ["SCALARS"]:
            j = i + 2
            while j < len(L) and L[j].strip() and not L[j].lstrip()[0].isalpha():
                j += 1
            out[w[1]] = np.array(L[i + 2:j], float)
            i = j
            continue
        i += 1
    return out


def report(job, run, th, t, F, mc, xyz, tets, h, ex, arch, env, notes, secs):
    import numpy as np
    m, v = job["material"], job["speed_ms"]
    M = float(th["MASS"][0])                                              # tonnes: the part and the mass on it
    ke_in = 0.5 * M * (v * 1e3) ** 2 / 1e3                                # J
    i_pk = int(F.argmax())
    hit = np.nonzero(F > 0.02 * F[i_pk])[0]
    t0, t1 = (t[hit[0]], t[hit[-1]]) if len(hit) else (0, 0)
    impulse = float(np.linalg.norm(np.stack([th[c] for c in th if c.startswith("wall")][:3], 1)[-1]))
    ke_end, ie_end, plastic = (float(th[c][-1]) / 1e3 for c in ("KINETIC ENERGY", "INTERNAL ENERGY", "PLASTIC WORK"))
    if mc:
        crush = -th[mc[2]]
        rebound = 0.5 * job["mass_kg"] * (th[mc[5]][-1] / 1e3) ** 2 * (th[mc[5]][-1] > 0)
    else:
        crush, rebound = None, ke_end
    out = dict(part=job["part"], material=m["name"], speed_ms=round(v, 2), mass_kg=job["mass_kg"], mass_from=job["mass_from"],
               onto=job["onto"], peak_force_n=round(float(F[i_pk])), contact_ms=round((t1 - t0) * 1e3, 3),
               mean_force_n=round(impulse / max(t1 - t0, 1e-12)), energy_in_j=round(ke_in, 4),
               plastic_j=round(plastic, 4), rebound_j=round(float(rebound), 4), absorbed_j=round(ke_in - float(rebound), 4),
               energy_error_pct=round((ke_end + ie_end - ke_in) / ke_in * 100, 2))
    if crush is not None:
        upto = slice(0, hit[-1] + 1 if len(hit) else 1)
        dmax = float(crush[upto].max())
        out.update(crush_mm=round(dmax, 3), crush_at_peak_mm=round(float(crush[i_pk]), 3),
                   k_secant_n_mm=round(float(F[i_pk]) / max(dmax, 1e-9), 1))
        pick = np.linspace(0, upto.stop - 1, 41).astype(int)
        out["force_vs_crush"] = [[round(float(crush[j]), 4), round(float(F[j]), 1)] for j in pick]
    # the linear contact spring that gives drop_study the same peak at this speed: F = v sqrt(k m)
    out["k_n_mm"] = round(float(F[i_pk]) ** 2 / (M * 1e3 * v * v) / 1e3, 1)
    with open(run / "last.vtk", "w") as fh:
        subprocess.run([str(ex / f"anim_to_vtk_{arch}_gf"), "crushA001"], cwd=run, env=env, timeout=600, stdout=fh,
                       stderr=subprocess.DEVNULL)
    pic = picture(run / "last.vtk")
    ids = pic["ELEMENT_ID"].astype(int) - 1
    H = np.ptp(xyz[:, 2])
    mount = xyz[:, 2] >= xyz[:, 2].max() - max(1.0, 0.05 * H)
    rigid = mount[tets].all(1) if mc else np.zeros(len(tets), bool)      # elements inside the mount ride with it
    gone = (pic["EROSION_STATUS"] == 0) & ~rigid[ids]
    eps = pic["3DELEM_Plastic_Strain"][~rigid[ids]]
    out.update(max_plastic_strain=round(float(eps.max()), 4), elements=len(tets), elements_broken=int(gone.sum()),
               cracked=bool(gone.sum() >= 3), mesh_mm=round(h, 3), run_s=round(secs))
    found = []
    if 0 < gone.sum() < 3:
        notes.append(f"{int(gone.sum())} element(s) broke on their own: local damage (under the contact, most "
                     "likely), not a crack through; a finer mesh_mm says whether it grows")
    if gone.sum() >= 3:
        found.append(dict(code="part_cracks", level="safety" if job["safety"] else "function", where=job["part"], msg=(
            f"{job['part']} cracks: {int(gone.sum())} of {len(tets)} elements broke at {v:.1f} m/s with "
            f"{job['mass_kg']:g} kg behind it (plastic strain past {m['fail_strain']:g} in tension)"
            + (f"; it holds {', '.join(job['holds'])}" if job["holds"] else "")
            + ". Thicken it where it broke, round the corner, or print it in a tougher plastic (PETG, nylon, TPU)")))
    lim = job.get("crush_limit_mm")
    if lim and crush is not None and out["crush_mm"] > lim:
        found.append(dict(code="crushes_too_far", level="improve", where=job["part"],
                          msg=f"{job['part']} crushes {out['crush_mm']:.2f} mm against the {lim:g} mm allowed"))
    if abs(out["energy_error_pct"]) > 5:
        notes.append(f"the energy balance is {out['energy_error_pct']} % off: " + (
            "the broken elements took their energy with them" if gone.sum() >= 3 else "rerun with a finer mesh_mm"))
    out.update(findings=found, notes=notes + [
        f"material ({m['name']}): {m['source']}",
        f"the mass: {job['mass_from']}, guided straight at the {'kerb' if job['onto'] == 'edge' else 'floor'} on the "
        "part's back like a drop tower's carriage: no tumbling (drop_study gives the turning)",
        "k_n_mm is the linear spring with this peak at this speed (F = v sqrt(k m)): give it to drop_study as the "
        "part's drop.k_n_mm; k_secant_n_mm is peak force over crush",
        "est: an isotropic print along its layers, no rate effect; across layers it cracks sooner. A prediction until "
        "a drop on the bench agrees"])
    return out


def work(run):
    import numpy as np
    run = Path(run).resolve()
    job = json.loads((run / "job.json").read_text())

    def say(stage, **kw):
        (run / "status.json").write_text(json.dumps(dict(stage=stage, pid=os.getpid(), **kw)))

    try:
        t0 = time.time()
        say("fetching OpenCourant" if not (OC_DIR / "exec").is_dir() else "meshing")
        ex, arch = opencourant()
        say("meshing")
        m, sz = job["material"], job["size_mm"]
        h = float(job.get("mesh_mm") or max(0.5, min(min(sz) / 4, max(sz) / 20)))
        xyz, tets = mesh(run / "geometry" / "part.stl", h)
        (run / "crush_0000.rad").write_text(deck(job, xyz, tets))
        env = dict(os.environ, RAD_CFG_PATH=str(OC_DIR / "hm_cfg_files"), OMP_STACKSIZE="400m",
                   OMP_NUM_THREADS=str(int(os.environ.get("SCOTTY_CORES") or job.get("cores") or os.cpu_count() or 1)),
                   LD_LIBRARY_PATH=f"{OC_DIR}/extlib/hm_reader/{arch}:{OC_DIR}/extlib/h3d/lib/{arch}:"
                                   + os.environ.get("LD_LIBRARY_PATH", ""))

        def oc(prog, deck_):
            r = subprocess.run([str(ex / f"{prog}_{arch}_gf"), "-i", deck_] + (["-np", "1"] if prog == "starter" else []),
                               cwd=run, env=env, capture_output=True, text=True, timeout=6 * 3600)
            out = (run / deck_.replace(".rad", ".out"))
            text = out.read_text(errors="ignore") if out.is_file() else r.stdout
            if r.returncode or "ERROR TERMINATION" in text:
                errs = re.findall(r"ERROR ID.*?\n(?:.*\n){1,6}", text)
                raise RuntimeError(f"OpenCourant's {prog} stopped: " + ("".join(errs[:3]) or text[-1500:]))
            return text
        say("checking the model (Starter)", elements=len(tets), nodes=len(xyz))
        oc("starter", "crush_0000.rad")
        # how long the hit lasts, roughly: the part as a column under the mass (elastic), or squashed flat at its yield
        c = math.sqrt(m["E_MPa"] * 1e6 / m["density"])
        H, area = sz[2], max(sz[0] * sz[1] * 0.5, 1e-6)
        M = job["mass_kg"] + m["density"] * sz[0] * sz[1] * sz[2] * 0.5e-9
        v = job["speed_ms"]
        t_el = math.pi * math.sqrt(M / (m["E_MPa"] * 1e6 * area * 1e-6 / (H * 1e-3)))
        t_pl = 2 * (0.5 * M * v * v) / (m["yield_MPa"] * 1e6 * area * 1e-6) / v
        seg = 1.5 * max(t_el, min(t_pl, 3 * t_el), 2 * H * 1e-3 / c, 1e-4)
        dt_min = 0.002 * h * 1e-3 / c                                     # 1/20 of the first time step or so
        notes, done_ = [], False
        for k in range(1, 9):
            say(f"running part {k} (to {k * seg * 1e3:.2f} ms)", elements=len(tets))
            (run / f"crush_{k:04d}.rad").write_text(engine(k, k * seg, dt_min))
            oc("engine", f"crush_{k:04d}.rad")
            th = history(run, k, ex, arch, env)
            t = th["time"]
            imp = np.stack([th[c] for c in th if c.startswith("wall")][:3], 1)
            F = np.r_[0, np.linalg.norm(np.diff(imp, axis=0), axis=1) / np.maximum(np.diff(t), 1e-30)]
            mc = [c for c in th if c.startswith("mount")]                # DX DY DZ VX VY VZ of the mass
            last = t > t[-1] - 0.25 * seg
            if F[last].max() < 0.02 * F.max() and (not mc or th[mc[5]][-1] > -0.02 * v * 1e3):
                done_ = True
                break
        if not done_:
            notes.append(f"the hit had not ended at {t[-1] * 1e3:.2f} ms: the numbers are up to then")
        say("reading the result")
        (run / "result.json").write_text(json.dumps(report(job, run, th, t, F, mc, xyz, tets, h, ex, arch, env, notes,
                                                           time.time() - t0), indent=1))
        say("done")
    except Exception:
        import traceback
        say("failed", error=traceback.format_exc()[-2500:])


if __name__ == "__main__":
    arg = sys.argv[1] if len(sys.argv) > 1 else ""
    if arg == "setup":                                                    # a rented machine's image, or a Linux user
        print(opencourant()[0])
        sys.exit(0)
    try:
        import gmsh  # noqa: F401
    except ImportError:                                                   # the worker runs with gmsh, under uv
        uv = shutil.which("uv")
        if not uv:
            sys.exit("uv is not installed: see https://docs.astral.sh/uv/ (it fetches gmsh)")
        os.execv(uv, [uv, "run", "--no-project", "--quiet", "--python", "3.12"] + [a for p in PKGS for a in ("--with", p)]
                 + ["python", "-I", str(Path(__file__).resolve()), arg])
    work(arg)
