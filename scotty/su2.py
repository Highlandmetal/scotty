"""Compressible airflow round a design: SU2 (LGPL-2.1, su2code.github.io) solving the Euler equations on a gmsh
tetrahedral mesh of its parts' surfaces in a far-field box, with each part's skin friction added from a flat plate.

Why Euler: a laptop meshes the parts as tetrahedra in minutes, but tetrahedra alone cannot resolve a boundary layer,
and RANS on them (wall functions included) reads the skin friction wrong. The Euler equations need no boundary layer
and still carry what changes with Mach: the pressure forces' rise (Prandtl-Glauert and beyond), supersonic pockets,
shocks and wave drag. Friction is then the turbulent flat plate on each part's wetted area (Raymer's eq. 12.27, with
its compressibility term), named as an estimate. What this misses: separated (bluff-body) pressure drag, which
`airflow` (OpenFOAM RANS) has; give its run to compare.

start() turns the parts as cfd.start does (cfd.frame) and writes their surfaces; the worker (python -m scotty.su2 run)
meshes them under uv with gmsh, fetches SU2's own release build into ~/.cache/scotty/su2 the first time and solves,
first on a mesh one level coarser as the check, like airflow. status() says how far it has got, then the result.
"""
from __future__ import annotations

import io
import json
import math
import os
import platform
import re
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

if __package__:                                         # not when gmsh's side runs this file on its own
    from . import cfd

VERSION = "8.6.0"
SHA = {"macos64": "8f3c0abb25de7d11107920935a258475746500808f22949b6c234d1f27833e8a",      # the release zips' sha256,
       "linux64-omp": "b306dcb7e76caec54e376542916aae14a32abd6c2f6fa8b871ec10ffe80b41ac",  # as Scotty was checked on
       "win64-omp": "4bc28b656def415b4d22c8274af2473dd719aa5ebfa6bc1c95c08b1bac26508c"}
HOME = Path.home() / ".cache" / "scotty" / "su2"
ROOT = Path.home() / ".cache" / "scotty" / "airflow_compressible"
GMSH = ["gmsh==4.15.2", "numpy"]
LEVELS = {"coarse": 40, "normal": 60, "fine": 90}       # the design's length over the surface cell size; also points round a circle
FAR = 15                                                # the far-field box: this many lengths each way
GROW = 0.25                                             # cell size grows by this much per metre from the skin


def build():
    """SU2's release zip for this machine, and the binary in it: (zip name, member) or None. The macOS build is
    x86-64 (Rosetta on Apple silicon) and serial; the Linux and Windows builds use OpenMP threads."""
    m = platform.machine().lower()
    if sys.platform == "darwin":
        return "macos64", "bin/SU2_CFD"
    if sys.platform.startswith("linux") and m in ("x86_64", "amd64"):
        return "linux64-omp", "bin/SU2_CFD"
    if sys.platform == "win32" and m in ("x86_64", "amd64"):
        return "win64-omp", "bin/SU2_CFD.exe"
    return None


def su2_cfd() -> tuple[str | None, str]:
    """SU2_CFD, fetched once from SU2's GitHub release (only the solver kept), and what was done: (path, note)."""
    b = build()
    if not b:
        return None, (f"SU2 {VERSION} has no release build for {sys.platform} {platform.machine()} (only Linux x86-64, "
                      "macOS and Windows x86-64): build it from github.com/su2code/SU2, or run this on Highland's computers (where: rented)")
    exe = HOME / VERSION / Path(b[1]).name
    note = f"SU2 {VERSION} ({b[0]}) at {exe}"
    if not exe.is_file() and os.environ.get("SCOTTY_OFFLINE", "") not in ("", "0"):
        return None, f"SU2 {VERSION} is not fetched and Scotty is offline (SCOTTY_OFFLINE): run `scotty prefetch` on a connected machine (docs/offline.md)"
    if not exe.is_file():
        from .highland import fetch
        url = f"https://github.com/su2code/SU2/releases/download/v{VERSION}/SU2_v{VERSION}_{b[0]}.zip"
        try:
            import hashlib
            data = fetch(url)
            if hashlib.sha256(data).hexdigest() != SHA[b[0]]:
                return None, f"{url} is not the release Scotty was checked on (its sha256 differs)"
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                exe.parent.mkdir(parents=True, exist_ok=True)
                exe.write_bytes(z.read(b[1]))
                (exe.parent / "LICENSE").write_text("SU2 is LGPL-2.1: https://github.com/su2code/SU2/blob/master/LICENSE.md\n")
        except Exception as e:
            return None, f"SU2 {VERSION} did not download from {url}: {e}"
        exe.chmod(0o755)
        note = f"fetched SU2 {VERSION} ({b[0]}, {exe.stat().st_size / 1e6:.0f} MB) from its GitHub release into {exe}"
    try:
        r = subprocess.run([str(exe), "--help"], capture_output=True, text=True, timeout=120)
        if "SU2" not in r.stdout + r.stderr:
            raise OSError((r.stdout + r.stderr)[-300:])
    except OSError as e:
        rosetta = " On Apple silicon it needs Rosetta: softwareupdate --install-rosetta" if sys.platform == "darwin" else ""
        return None, f"SU2 at {exe} does not run: {e}.{rosetta}"
    return str(exe), note


def isa(alt_m):
    """Standard air at alt_m (to 20 km): K, Pa, kg/m3, m/s, Pa s."""
    T = 288.15 - 0.0065 * min(alt_m, 11000)
    p = 101325 * (T / 288.15) ** 5.2559 * (math.exp(-(alt_m - 11000) / 6341.6) if alt_m > 11000 else 1)
    return T, p, p / (287.05 * T), math.sqrt(1.4 * 287.05 * T), 1.458e-6 * T ** 1.5 / (T + 110.4)


def start(spec: dict) -> dict:
    import numpy as np
    from .drop_sim import box_tris, read_stl
    design = Path(spec["design"])
    if not design.is_file():
        return {"error": f"no design at {design}"}
    mach = spec.get("mach") or 0
    if not 0.1 <= mach <= 2:
        return {"error": "mach: 0.1 to 2 (below about 0.3 airflow, the incompressible run, is the better tool)"}
    if not 0 <= (spec.get("alt_m") or 0) <= 20000:
        return {"error": "alt_m: 0 to 20000"}
    level = spec.get("mesh") or "normal"
    if level not in LEVELS:
        return {"error": f"mesh: one of {', '.join(LEVELS)}"}
    fwd, up = spec.get("forward") or [1, 0, 0], spec.get("up") or [0, 0, 1]
    if not cfd.unit(fwd) or not cfd.unit(up) or abs(sum(a * b for a, b in zip(cfd.unit(fwd), cfd.unit(up)))) > 0.99:
        return {"error": "forward and up: two directions in the design's axes, not along each other"}
    if not shutil.which("uv"):
        return {"error": "uv is not installed: see https://docs.astral.sh/uv/ (it fetches gmsh)"}
    ref = None
    if spec.get("airflow_run"):
        f = Path(spec["airflow_run"]) / "result.json"
        if not f.is_file():
            return {"error": f"airflow_run: no finished airflow run at {spec['airflow_run']}"}
        ref = json.loads(f.read_text())
    d = json.loads(design.read_text())
    base = design.parent
    leave = set(spec.get("leave_out") or [])
    if bad := leave - {p["id"] for p in d.get("parts", [])}:
        return {"error": f"leave_out: no part {sorted(bad)}"}
    parts = [p for p in d.get("parts", []) if (p.get("mesh") or p.get("box")) and p["id"] not in leave]
    if not parts:
        return {"error": "no part with a mesh or a box"}
    M, f, u, r = cfd.frame(fwd, up, spec.get("alpha_deg", 0), spec.get("beta_deg", 0))
    shapes = {}
    for p in parts:
        pos = np.array(p.get("pos", (0, 0, 0)), float)
        if p.get("mesh"):
            files = [p["mesh"]] if isinstance(p["mesh"], str) else p["mesh"]
            if miss := [x for x in files if not (base / x).is_file()]:
                return {"error": f"{p['id']}: no mesh {miss}"}
            tris = np.concatenate([read_stl(base / x) for x in files]) + pos
        else:
            tris = box_tris(pos - np.array(p["box"]) / 2, pos + np.array(p["box"]) / 2)
        name = "p_" + re.sub(r"\W", "_", str(p["id"]))
        while name in shapes:
            name += "_"
        shapes[name] = (p["id"], tris)
    allp = np.concatenate([t.reshape(-1, 3) for _, t in shapes.values()])
    asm = Path(spec.get("assembly_dir") or base / "assembly") / "assembly.json"
    cg = (json.loads(asm.read_text()).get("cg") or {}).get("at") if asm.is_file() else None
    about = spec.get("moment_about_mm") or cg or ((allp.min(0) + allp.max(0)) / 2).tolist()
    case_tris = {n: (t - np.array(about, float)) @ M.T / 1000 for n, (_, t) in shapes.items()}   # metres, case axes
    boxes = {n: (t.reshape(-1, 3).min(0), t.reshape(-1, 3).max(0)) for n, t in case_tris.items()}
    # a part inside another's closed skin never meets the air: out of the mesh (gmsh wants separate skins)
    sealed = [n for n, (a, b) in boxes.items() if any(
        m != n and (boxes[m][0] <= a).all() and (b <= boxes[m][1]).all() and cfd.winding((a + b) / 2, case_tris[m]) > 0.5
        for m in boxes)]
    stem = re.sub(r"[^\w-]", "_", str(d.get("name") or design.stem))
    run = Path(spec.get("run_dir") or ROOT / f"{stem}-M{mach:g}-{time.strftime('%Y%m%d-%H%M%S')}")
    (run / "geometry").mkdir(parents=True, exist_ok=True)
    for n, t in case_tris.items():
        if n not in sealed:
            cfd.write_stl(run / "geometry" / f"{n}.stl", t)
    lo = np.min([boxes[n][0] for n in boxes if n not in sealed], 0)
    hi = np.max([boxes[n][1] for n in boxes if n not in sealed], 0)
    where, cores, why = cfd.place(spec, "airflow_compressible")
    job = dict(spec, design=str(design.resolve()), mach=mach, alt_m=spec.get("alt_m") or 0, mesh=level, cores=cores,
               parts={n: pid for n, (pid, _) in shapes.items() if n not in sealed},
               sealed=[shapes[n][0] for n in sealed], axes=M.tolist(), lo=lo.tolist(), hi=hi.tolist(),
               boxes={shapes[n][0]: [a.tolist(), b.tolist()] for n, (a, b) in boxes.items()},
               forward=f.tolist(), up=u.tolist(), right=r.tolist(), airflow=ref,
               moment_about_mm=[round(float(x), 2) for x in about],
               moment_about=("given" if spec.get("moment_about_mm") else "centre of mass" if cg else "middle of the parts"),
               iterations=int(spec.get("iterations") or 1000), started=time.time())
    (run / "job.json").write_text(json.dumps(job, indent=1))
    V = mach * isa(job["alt_m"])[3]
    out = dict(run_dir=str(run), status="started", where=where, why=why, parts=len(job["parts"]),
               speed_ms=round(V, 1), length_m=round(float((hi - lo).max()), 3),
               next="airflow_compressible_status with this run_dir: it says how far it has got, then gives the result")
    if where == "rented":
        sent = cfd.send_out(run, job, "airflow_compressible", f"{design.parent.name} Mach {mach:g}")
        return {**sent, "run_dir": str(run)} if "error" in sent else {**out, **sent}
    exe, note = su2_cfd()                                                # fetched here, so a failure shows at once
    if not exe:
        return {"error": note}
    with open(run / "worker.log", "w") as log:                           # niced: the user's own work comes first
        pid = subprocess.Popen([sys.executable, "-m", "scotty.su2", str(run)], stdout=log, stderr=subprocess.STDOUT,
                               start_new_session=True, cwd=Path(__file__).parent.parent,
                               preexec_fn=(lambda: os.nice(10)) if hasattr(os, "nice") else None).pid
    (run / "status.json").write_text(json.dumps(dict(stage="starting", pid=pid)))
    return {**out, "cores": int(cores), "su2": note}


# ------------------------------------------------------------------------------------------------ the SU2 case
def config(case, walls, mach, T, p, iterations, far="farfield"):
    """SU2's settings: Euler, Roe second order without a limiter (JST read a sphere's stagnation pressure 10 % past
    the isentropic limit on tetrahedra; a limiter stalled the NACA 0012 at 4 orders), implicit with multigrid, the air
    along +x (AOA 0: the geometry is turned instead), forces as coefficients on 1 m2 so CFx is the drag over q,
    moments about the origin. Stops when the density residual is down 6 orders."""
    w = ", ".join(walls)
    Path(case, "su2.cfg").write_text(f"""SOLVER= EULER
MATH_PROBLEM= DIRECT
MACH_NUMBER= {mach}
AOA= 0
SIDESLIP_ANGLE= 0
FREESTREAM_PRESSURE= {p:.6g}
FREESTREAM_TEMPERATURE= {T:.6g}
REF_DIMENSIONALIZATION= DIMENSIONAL
REF_ORIGIN_MOMENT_X= 0
REF_ORIGIN_MOMENT_Y= 0
REF_ORIGIN_MOMENT_Z= 0
REF_LENGTH= 1
REF_AREA= 1
MARKER_EULER= ( {w} )
MARKER_FAR= ( {far} )
MARKER_PLOTTING= ( {w} )
MARKER_MONITORING= ( {w} )
NUM_METHOD_GRAD= WEIGHTED_LEAST_SQUARES
CFL_NUMBER= 4
CFL_ADAPT= YES
CFL_ADAPT_PARAM= ( 0.5, 1.2, 1.0, 50.0 )
ITER= {iterations}
LINEAR_SOLVER= FGMRES
LINEAR_SOLVER_PREC= ILU
LINEAR_SOLVER_ERROR= 1E-4
LINEAR_SOLVER_ITER= 10
MGLEVEL= 2
MGCYCLE= W_CYCLE
MG_PRE_SMOOTH= ( 1, 2, 3 )
MG_POST_SMOOTH= ( 0, 0, 0 )
MG_CORRECTION_SMOOTH= ( 0, 0, 0 )
MG_DAMP_RESTRICTION= 0.75
MG_DAMP_PROLONGATION= 0.75
CONV_NUM_METHOD_FLOW= ROE
MUSCL_FLOW= YES
SLOPE_LIMITER_FLOW= NONE
TIME_DISCRE_FLOW= EULER_IMPLICIT
CONV_FIELD= REL_RMS_DENSITY
CONV_RESIDUAL_MINVAL= -6
MESH_FILENAME= mesh.su2
MESH_FORMAT= SU2
OUTPUT_FILES= ( SURFACE_CSV, SURFACE_PARAVIEW )
SURFACE_FILENAME= surface
CONV_FILENAME= history
TABULAR_FORMAT= CSV
SCREEN_OUTPUT= ( INNER_ITER, RMS_DENSITY, DRAG, LIFT )
HISTORY_OUTPUT= ( ITER, RMS_RES, REL_RMS_RES, AERO_COEFF, AERO_COEFF_SURF )
OUTPUT_WRT_FREQ= {iterations}
""")


def solve(exe, case, cores):
    """SU2_CFD in the case folder, its output to log.SU2_CFD."""
    with open(Path(case) / "log.SU2_CFD", "w") as log:
        r = subprocess.run([exe, "-t", str(cores), "su2.cfg"], cwd=case, stdout=log, stderr=subprocess.STDOUT)
    if r.returncode:
        raise RuntimeError(f"SU2 failed ({Path(case) / 'log.SU2_CFD'}):\n" + Path(case, "log.SU2_CFD").read_text(errors="ignore")[-1500:])


def csv_rows(path):
    """A CSV of SU2's as rows of floats keyed by its (unquoted) column names."""
    import csv
    with open(path) as fh:
        rows = list(csv.reader(fh))
    head = [h.strip().strip('"') for h in rows[0]]
    return [dict(zip(head, map(float, r))) for r in rows[1:] if len(r) == len(head) and all(x.strip() for x in r)]


def history(case):
    return csv_rows(Path(case) / "history.csv") if Path(case, "history.csv").is_file() else []


def read(case):
    """Forces and moments (coefficients on 1 m2: N per Pa of q), per part, convergence and the surface's top Mach."""
    import numpy as np
    H = history(case)
    if not H:
        raise RuntimeError(f"no history written: see {Path(case) / 'log.SU2_CFD'}")
    tail = H[-max(len(H) // 5, 1):]                                      # the last fifth
    mean = lambda k: float(np.mean([h[k] for h in tail]))
    cd = [h["CD"] for h in tail]
    S = csv_rows(Path(case) / "surface.csv") if Path(case, "surface.csv").is_file() else []
    for s in S:                                                          # its columns are the conserved ones
        m2 = s["Momentum_x"] ** 2 + s["Momentum_y"] ** 2 + s.get("Momentum_z", 0) ** 2
        s["Mach"] = math.sqrt(m2 / s["Density"] / (1.4 * 0.4 * (s["Energy"] - 0.5 * m2 / s["Density"])))
    top = max(S, key=lambda s: s["Mach"]) if S else None
    mesh = json.loads(Path(case, "mesh.json").read_text()) if Path(case, "mesh.json").is_file() else {}
    parts = {k[3:-1]: (mean(k), mean(f"CL({k[3:-1]})")) for k in H[-1] if k.startswith("CD(")}
    return dict(force=[mean("CFx"), mean("CFy"), mean("CFz")], moment=[mean("CMx"), mean("CMy"), mean("CMz")],
                spread_pct=float(np.ptp(cd) / max(abs(np.mean(cd)), 1e-9) * 100),
                iterations=int(H[-1]["Inner_Iter"]) + 1, rms_drop=round(H[-1]["relrms[Rho]"], 2),
                parts=parts, top_mach=round(top["Mach"], 3) if top else None,
                top_at=[top["x"], top["y"], top.get("z", 0)] if top else None,
                cells=mesh.get("cells"), wet_m2=mesh.get("wet_m2", {}))


def mesh(job, case, n):
    """gmsh (under uv) meshes the parts' surfaces at L/n (and n round a curve) and the air round them out to the far-field box."""
    lo, hi = job["lo"], job["hi"]
    L = max(h - l for l, h in zip(lo, hi))
    spec = dict(geometry=str(Path(job["run"]) / "geometry"), parts=list(job["parts"]), out=str(case), h=L / n, n=round(n),
                H=2 * L, grow=GROW, a=[l - FAR * L for l in lo], b=[h + FAR * L for h in hi], cores=job["cores"])
    cmd = [shutil.which("uv") or "uv", "run", "--no-project", "--quiet", "--python", "3.12"] + \
          [a for p in GMSH for a in ("--with", p)] + ["python", "-I", __file__, "mesh"]
    r = subprocess.run(cmd, input=json.dumps(spec), capture_output=True, text=True, timeout=7200)
    Path(case, "log.gmsh").write_text(r.stdout + r.stderr)
    if r.returncode or not Path(case, "mesh.su2").is_file():
        tail = (r.stderr or r.stdout).strip()[-1500:]
        hint = (" The parts' skins may cross or touch each other: gmsh needs each part's skin closed and apart from "
                "the others (leave_out the inner or overlapping ones, or give one closed outer skin).") if "ntersect" in tail else ""
        raise RuntimeError(f"gmsh did not mesh the air ({Path(case) / 'log.gmsh'}):{hint}\n{tail}")


def friction(job, run):
    """Turbulent flat-plate skin friction on each part's wetted area from the nose (Raymer eq. 12.27): N per part."""
    T, p, rho, a, mu = isa(job["alt_m"])
    V = job["mach"] * a
    q = 0.5 * rho * V * V
    out = {}
    for n, pid in job["parts"].items():
        S = run["wet_m2"].get(n, 0)
        lo, hi = job["boxes"][pid]
        Re = rho * V * max(hi[0] - lo[0], 1e-4) / mu
        cf = 0.455 / (math.log10(Re) ** 2.58 * (1 + 0.144 * job["mach"] ** 2) ** 0.65)
        out[pid] = q * cf * S
    return out


def report(job, fine, rough):
    import numpy as np
    T, p, rho, a, mu = isa(job["alt_m"])
    mach = job["mach"]
    V = mach * a
    q = 0.5 * rho * V * V
    M = np.array(job["axes"])
    f, u, r = (np.array(job[k]) for k in ("forward", "up", "right"))
    force, moment = np.array(fine["force"]) * q, np.array(fine["moment"]) * q
    fr = friction(job, fine)
    pressure = float(force[0])
    drag = pressure + sum(fr.values())
    body_f, body_m = M.T @ force, M.T @ moment
    rough_d = rough["force"][0] * q + sum(friction(job, rough).values())
    change = {"drag": round((drag - rough_d) / max(abs(drag), 1e-9) * 100, 1),
              "pressure_drag": round((fine["force"][0] - rough["force"][0]) * q / max(abs(pressure), 0.1 * abs(drag), 1e-9) * 100, 1),
              "lift": round((fine["force"][2] - rough["force"][2]) * q / max(abs(force[2]), 0.1 * abs(drag), 1e-9) * 100, 1)}
    names = {n: pid for n, pid in job["parts"].items()}
    parts = [dict(part=names[n], pressure_drag_N=round(cd * q, 3), friction_N=round(fr[names[n]], 3),
                  drag_N=round(cd * q + fr[names[n]], 3), pct=round((cd * q + fr[names[n]]) / drag * 100, 1) if drag else None,
                  lift_N=round(cl * q, 3), wetted_m2=round(fine["wet_m2"].get(n, 0), 5))
             for n, (cd, cl) in fine["parts"].items() if n in names]
    out = dict(
        mach=mach, alt_m=job["alt_m"], speed_ms=round(V, 2), alpha_deg=job.get("alpha_deg", 0), beta_deg=job.get("beta_deg", 0),
        air=dict(T_K=round(T, 2), p_Pa=round(p, 1), rho_kgm3=round(rho, 4), q_Pa=round(q, 1)),
        cells=fine["cells"], drag_N=round(drag, 3), pressure_drag_N=round(pressure, 3), friction_N=round(drag - pressure, 3),
        lift_N=round(float(force[2]), 3), side_N=round(float(force[1]), 3),
        cda_m2=round(drag / q, 6), cla_m2=round(float(force[2]) / q, 6),
        force_design_axes_N=[round(float(x), 3) for x in body_f],
        moment_about_mm=job["moment_about_mm"], moment_about=job["moment_about"],
        moment_design_axes_Nm=[round(float(x), 4) for x in body_m],
        pitch_up_Nm=round(float(body_m @ r), 4), yaw_left_Nm=round(float(body_m @ u), 4), roll_right_Nm=round(float(body_m @ f), 4),
        parts=sorted(parts, key=lambda x: -abs(x["drag_N"])),
        top_surface_mach=fine["top_mach"],
        settled=dict(iterations=fine["iterations"], of=job["iterations"], density_residual_drop=fine["rms_drop"],
                     drag_spread_pct=round(fine["spread_pct"], 2)),
        mesh_check=dict(coarse_cells=rough["cells"], change_pct=change),
        minutes=round((time.time() - job["started"]) / 60, 1), run_dir=job["run"], findings=[], notes=[
            "est: SU2 Euler (inviscid, compressible) for the pressure forces, plus turbulent flat-plate friction on each "
            "part's wetted area (Raymer 12.27, no form factor): right in its trend with Mach (compressibility, "
            "shocks, wave drag), blind to separated flow behind blunt parts, which airflow (OpenFOAM RANS) sees. "
            "Standard air at alt_m. A prediction until a tunnel or a flight log agrees"])
    if job.get("sealed"):
        out["notes"].append(f"inside another part's skin, so out of the air: {', '.join(job['sealed'])}")
    if (fine["top_mach"] or 0) > 1:
        at = np.array(fine["top_at"])
        near = [pid for pid, (lo, hi) in job["boxes"].items() if pid in names.values()
                and (np.array(lo) - 1e-3 <= at).all() and (at <= np.array(hi) + 1e-3).all()]
        out["findings"].append(dict(code="shock", level="function", where=", ".join(near) or "airflow_compressible", msg=(
            f"the air reaches Mach {fine['top_mach']:.2f} on the surface" + (f" (on {', '.join(near)})" if near else "")
            + ": a supersonic pocket ends in a shock, with wave drag and maybe separation behind it. Round or thin "
            "what speeds the air up there (a sharp corner reads high in an inviscid run)")))
    if abs(fine["spread_pct"]) > 2 or fine["iterations"] >= job["iterations"]:
        out["findings"].append(dict(code="not_settled", level="improve", where="airflow_compressible", msg=(
            f"the drag still swings {fine['spread_pct']:.1f} % over the last fifth of {fine['iterations']} iterations "
            f"(density residual down {-fine['rms_drop']:.1f} orders): read it as the mean, +- half that; more "
            "iterations, or the flow behind a blunt part is unsteady")))
    if abs(change["pressure_drag"]) > 5 or abs(change["drag"]) > 5:
        out["findings"].append(dict(code="mesh_unsettled", level="improve", where="airflow_compressible", msg=(
            f"the drag moved {change['drag']:+.1f} % (pressure drag {change['pressure_drag']:+.1f} %) from the coarser "
            "mesh: run mesh=fine before trusting it")))
    if mach > 0.95:
        out["notes"].append("supersonic: not checked against published numbers here (the checks reach Mach 0.8)")
    if ref := job.get("airflow"):
        cda0 = ref.get("cda_m2")
        out["vs_airflow"] = dict(
            airflow_mach=ref.get("mach"), airflow_cda_m2=cda0, cda_m2=out["cda_m2"],
            ratio=round(out["cda_m2"] / cda0, 3) if cda0 else None,
            note=("airflow is incompressible RANS (friction and separation, no compressibility); this is Euler plus a "
                  "flat-plate friction estimate. For a streamlined shape the ratio is the compressibility rise "
                  "(Prandtl-Glauert would give about x%.3f on the pressure part); for a blunt one airflow's separation "
                  "drag is the missing piece here" % (1 / math.sqrt(1 - min(mach, 0.95) ** 2))))
    return out


def work(run):
    run = Path(run)
    job = json.loads((run / "job.json").read_text())
    job["run"] = str(run)
    job["cores"] = int(os.environ.get("SCOTTY_CORES") or job["cores"] or cfd.default_cores())
    T, p = isa(job["alt_m"])[:2]
    asked = LEVELS[job["mesh"]]

    def say(stage, **kw):
        (run / "status.json").write_text(json.dumps(dict(stage=stage, pid=os.getpid(), **kw)))

    try:
        say("fetching SU2")
        exe, note = su2_cfd()
        if not exe:
            raise RuntimeError(note)
        got = {}
        for tag, n in (("check", asked / 1.5), ("asked", asked)):
            case = run / tag
            shutil.rmtree(case, ignore_errors=True)
            case.mkdir()
            pre = "coarser mesh, " if tag == "check" else ""
            say(pre + "meshing (gmsh)", case=str(case))
            mesh(job, case, n)
            config(case, list(job["parts"]), job["mach"], T, p, job["iterations"])
            say(pre + "solving (SU2 Euler)", case=str(case))
            solve(exe, case, job["cores"])
            got[tag] = read(case)
        res = report(job, got["asked"], got["check"])
        res["su2"] = note
        (run / "result.json").write_text(json.dumps(res, indent=1))
        say("done")
    except Exception as e:                                               # the worker's only reader is status()
        say("failed", error=str(e)[-2500:])


def status(run_dir: str) -> dict:
    run = Path(run_dir)
    if (run / "result.json").is_file():
        return json.loads((run / "result.json").read_text())
    if (run / "rented.json").is_file():
        return cfd.rented_status(run)
    if not (run / "status.json").is_file():
        return {"error": f"no airflow_compressible run at {run}"}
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
    out = dict(run_dir=str(run), stage=st.get("stage"), minutes=round((time.time() - job["started"]) / 60, 1))
    if st.get("case") and (H := history(st["case"])):
        out.update(iteration=int(H[-1]["Inner_Iter"]) + 1, of=job["iterations"], cd_now=round(H[-1]["CD"], 5))
    return out


# ------------------------------------------------------------------------------------- below: gmsh, under uv only
def gmsh_mesh(s):
    """The parts' STL skins remeshed at h (finer where they curve), a box round them, tetrahedra between growing by
    grow per metre to H; markers p_<part> and farfield; written as SU2 with each part's wetted area."""
    import gmsh
    import numpy as np
    gmsh.initialize(interruptible=False)
    gmsh.option.setNumber("General.Terminal", 1)
    gmsh.option.setNumber("General.NumThreads", max(1, int(s["cores"])))
    own = {}                                                             # each part's STL points, to name its patches
    for n in s["parts"]:
        gmsh.merge(str(Path(s["geometry"]) / f"{n}.stl"))
    for n in s["parts"]:
        b = Path(s["geometry"], f"{n}.stl").read_bytes()
        own[n] = np.frombuffer(b, dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")],
                               count=int.from_bytes(b[80:84], "little"), offset=84)["v"].reshape(-1, 3)
    gmsh.model.mesh.removeDuplicateNodes()
    gmsh.model.mesh.classifySurfaces(math.radians(40), True, True, math.pi)
    gmsh.model.mesh.createGeometry()
    body = [t for _, t in gmsh.model.getEntities(2)]
    geo = gmsh.model.geo
    a, b, H = s["a"], s["b"], s["H"]
    pts = [geo.addPoint(x, y, z, H) for z in (a[2], b[2]) for y in (a[1], b[1]) for x in (a[0], b[0])]
    edge = {}

    def line(i, j):
        if (j, i) in edge:
            return -edge[(j, i)]
        edge[(i, j)] = geo.addLine(pts[i], pts[j])
        return edge[(i, j)]
    faces = [(0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5)]
    far = [geo.addPlaneSurface([geo.addCurveLoop([line(q[k], q[(k + 1) % 4]) for k in range(4)])]) for q in faces]
    vol = geo.addVolume([geo.addSurfaceLoop(far), geo.addSurfaceLoop(body)])
    geo.synchronize()
    field = gmsh.model.mesh.field
    dist = field.add("Distance")
    field.setNumbers(dist, "SurfacesList", body)
    field.setNumber(dist, "Sampling", 60)
    th = field.add("MathEval")
    field.setString(th, "F", f"Min({s['h']} + {s['grow']}*F{dist}, {H})")
    field.setAsBackgroundMesh(th)
    gmsh.option.setNumber("Mesh.MeshSizeExtendFromBoundary", 0)
    gmsh.option.setNumber("Mesh.MeshSizeFromPoints", 0)
    gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", s["n"])         # points round a full circle
    gmsh.option.setNumber("Mesh.MeshSizeMin", s["h"] / 6)
    gmsh.option.setNumber("Mesh.Algorithm3D", 10)                        # HXT: parallel
    gmsh.option.setNumber("Mesh.Optimize", 1)
    # each patch to the part whose STL points it sits on
    who = {}
    for t in body:                                                       # a point of the patch's STL triangles
        c = np.array(gmsh.model.mesh.getNodes(2, t, includeBoundary=True)[1][:3])
        who[t] = min(own, key=lambda n: np.min(np.linalg.norm(own[n] - c, axis=1)))
    for n in s["parts"]:
        mine = [t for t in body if who[t] == n]
        if mine:
            gmsh.model.addPhysicalGroup(2, mine, name=n)
    gmsh.model.addPhysicalGroup(2, far, name="farfield")
    gmsh.model.addPhysicalGroup(3, [vol], name="air")
    gmsh.model.mesh.generate(3)
    wet = {}
    for n in s["parts"]:
        for t in [t for t in body if who[t] == n]:
            tags, xyz, _ = gmsh.model.mesh.getNodes(2, t, includeBoundary=True)
            at = dict(zip(tags, np.array(xyz).reshape(-1, 3)))
            tri = gmsh.model.mesh.getElements(2, t)[2][0].reshape(-1, 3)
            P = np.array([[at[k] for k in row] for row in tri])
            wet[n] = wet.get(n, 0) + float(np.linalg.norm(np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0]), axis=1).sum() / 2)
    cells = sum(len(e) for e in gmsh.model.mesh.getElements(3)[1])
    gmsh.write(str(Path(s["out"]) / "mesh.su2"))
    Path(s["out"], "mesh.json").write_text(json.dumps(dict(cells=int(cells), wet_m2=wet, h=s["h"])))
    gmsh.finalize()


if __name__ == "__main__":
    if sys.argv[1:] == ["mesh"]:
        gmsh_mesh(json.loads(sys.stdin.read()))
    else:
        work(sys.argv[1])
