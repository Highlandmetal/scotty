"""Internal channel flow: steady OpenFOAM through a duct, cooling passage or heat-exchanger channel (simpleFoam, or
buoyantSimpleFoam when a wall heat load is given). Laminar under Re 2300 on the hydraulic diameter, k-omega SST above.
External airflow stays in cfd.py; this is the fluid inside the walls.

A straight duct is meshed with blockMesh alone. A fluid-volume STL is snapped with snappyHexMesh, locationInMesh
inside the channel. Each run is steady RANS; residuals, inlet-to-outlet mass balance and, when a heat load is given,
the energy balance must settle. Multi-fidelity: a coarse mesh first; if it already misses a hard limit (pressure
drop, temperature, mass imbalance) the fine mesh is not started. Mesh independence is a change under 1-2 %.

start() writes the case and runs in the background; status() says how far it has got. OpenFOAM is the user's own
install (GPL-3); it is not fetched here.
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import sys
import time
from pathlib import Path

from . import cfd, gates

ROOT = Path.home() / ".cache" / "scotty" / "channel"
FOAM_BAD = re.compile(r"[^A-Za-z0-9._+/-]")
LEVELS = {"coarse": 8, "normal": 16, "fine": 28}     # cells across the smaller section of a straight duct
NU_AIR, RHO_AIR, CP_AIR, K_AIR = 1.5e-5, 1.225, 1005.0, 0.0257
NU_WATER, RHO_WATER = 1.0e-6, 998.0
RE_LAM = 2300.0         # duct flow is laminar under this Reynolds number on the hydraulic diameter


def fluid_of(name):
    n = f"{name or 'air'}".lower()
    if "water" in n or "coolant" in n or "glycol" in n:
        return dict(name="water", nu=NU_WATER, rho=RHO_WATER, cp=4180.0, k=0.6, pr=7.0)
    return dict(name="air", nu=NU_AIR, rho=RHO_AIR, cp=CP_AIR, k=K_AIR, pr=0.71)


def parse_residuals(log_text):
    """Last initial residual of each solved field from a simpleFoam log."""
    last = {}
    for m in re.finditer(r"Solving for (\w+), Initial residual = ([0-9.eE+-]+)", log_text or ""):
        last[m.group(1)] = float(m.group(2))
    return last


def write_case(case, job):
    """Write a complete OpenFOAM case for one mesh level. Straight duct: blockMesh. STL fluid: snappyHexMesh."""
    case = Path(case)
    case.mkdir(parents=True, exist_ok=True)
    fluid = job["fluid"]
    U = job["speed_ms"]
    Dh = job["dh_m"]
    Re = U * Dh / fluid["nu"]
    turbulent = Re >= RE_LAM
    I = 0.16 * Re ** -0.125 if Re > 0 else 0.05
    k = 1.5 * (U * I) ** 2
    om = math.sqrt(k) / (0.09 ** 0.25 * 0.07 * max(Dh, 1e-6))
    n = LEVELS[job["mesh"]]
    L, W, H = job["length_m"], job["width_m"], job["height_m"]
    nx = max(n * 2, int(round(L / max(min(W, H) / n, 1e-6))))
    ny, nz = max(4, int(round(W / min(W, H) * n))), max(4, int(round(H / min(W, H) * n)))
    stl = job.get("stl")
    cfd.foam(case / "system/blockMeshDict", f"""scale 1;
vertices ((0 0 0) ({L:.6g} 0 0) ({L:.6g} {W:.6g} 0) (0 {W:.6g} 0)
          (0 0 {H:.6g}) ({L:.6g} 0 {H:.6g}) ({L:.6g} {W:.6g} {H:.6g}) (0 {W:.6g} {H:.6g}));
blocks (hex (0 1 2 3 4 5 6 7) ({nx} {ny} {nz}) simpleGrading (1 1 1));
boundary
(
    inlet {{ type patch; faces ((0 4 7 3)); }}
    outlet {{ type patch; faces ((1 2 6 5)); }}
    walls {{ type wall; faces ((0 1 5 4) (3 7 6 2) (0 3 2 1) (4 5 6 7)); }}
);
""")
    if stl:
        geom = Path(stl).name
        (case / "constant/triSurface").mkdir(parents=True, exist_ok=True)
        shutil.copy(stl, case / "constant/triSurface" / geom)
        loc = job.get("inside_m") or [L / 2, W / 2, H / 2]
        layers_on = "true" if turbulent else "false"
        n_layers = 3 if turbulent else 0
        cfd.foam(case / "system/snappyHexMeshDict", f"""castellatedMesh true;
snap true;
addLayers {layers_on};
geometry {{ "{geom}" {{ type triSurfaceMesh; name channel; }} }}
castellatedMeshControls
{{
    maxLocalCells 2000000; maxGlobalCells 8000000; minRefinementCells 10; maxLoadUnbalance 0.10;
    nCellsBetweenLevels 2;
    features ();
    refinementSurfaces {{ channel {{ level (1 2); patchInfo {{ type wall; }} }} }}
    resolveFeatureAngle 30;
    refinementRegions {{}}
    locationInMesh ({loc[0]:.6g} {loc[1]:.6g} {loc[2]:.6g});
    allowFreeStandingZoneFaces true;
}}
snapControls {{ nSmoothPatch 3; tolerance 2.0; nSolveIter 30; nRelaxIter 5; nFeatureSnapIter 10;
    implicitFeatureSnap false; explicitFeatureSnap true; multiRegionFeatureSnap false; }}
addLayersControls
{{
    relativeSizes true; layers {{ channel {{ nSurfaceLayers {n_layers}; }} }}
    expansionRatio 1.2; finalLayerThickness 0.4; minThickness 0.1; nGrow 0;
    featureAngle 60; slipFeatureAngle 30; nRelaxIter 3; nSmoothSurfaceNormals 1; nSmoothNormals 3;
    nSmoothThickness 10; maxFaceThicknessRatio 0.5; maxThicknessToMedialRatio 0.3; minMedialAxisAngle 90;
    nBufferCellsNoExtrude 0; nLayerIter 50;
}}
meshQualityControls
{{
    #includeEtc "caseDicts/meshQualityDict"
    minFaceWeight 0.02;
    nSmoothScale 4;
    errorReduction 0.75;
}}
mergeTolerance 1e-6;
""")
        wall_patch, inlet_patch, outlet_patch = "channel", "inlet", "outlet"
    else:
        wall_patch, inlet_patch, outlet_patch = "walls", "inlet", "outlet"
    heat = job.get("heat_W")
    application = "buoyantSimpleFoam" if heat else "simpleFoam"
    res_fields = "p U" + (" k omega" if turbulent else "") + (" h" if heat else "")
    heat_fns = ""
    if heat:
        heat_fns = f"""    inletT {{ type surfaceFieldValue; libs (fieldFunctionObjects); writeControl writeTime; writeInterval 1;
        log true; writeFields false; regionType patch; name {inlet_patch}; operation weightedAverage; weightField phi; fields (T); }}
    outletT {{ type surfaceFieldValue; libs (fieldFunctionObjects); writeControl writeTime; writeInterval 1;
        log true; writeFields false; regionType patch; name {outlet_patch}; operation weightedAverage; weightField phi; fields (T); }}
"""
    cfd.foam(case / "system/controlDict", f"""application {application};
startFrom startTime; startTime 0; stopAt endTime; endTime {job['iterations']};
deltaT 1; writeControl timeStep; writeInterval {job['iterations']}; purgeWrite 0;
writeFormat ascii; writePrecision 8; writeCompression off; timeFormat general; timePrecision 6;
runTimeModifiable true;
functions
{{
    inletFlux {{ type surfaceFieldValue; libs (fieldFunctionObjects); writeControl timeStep; writeInterval 1;
        log true; writeFields false; regionType patch; name {inlet_patch}; operation sum; fields (phi); }}
    outletFlux {{ type surfaceFieldValue; libs (fieldFunctionObjects); writeControl timeStep; writeInterval 1;
        log true; writeFields false; regionType patch; name {outlet_patch}; operation sum; fields (phi); }}
    inletP {{ type surfaceFieldValue; libs (fieldFunctionObjects); writeControl writeTime; writeInterval 1;
        log true; writeFields false; regionType patch; name {inlet_patch}; operation areaAverage; fields (p); }}
    outletP {{ type surfaceFieldValue; libs (fieldFunctionObjects); writeControl writeTime; writeInterval 1;
        log true; writeFields false; regionType patch; name {outlet_patch}; operation areaAverage; fields (p); }}
{heat_fns}    residuals {{ type residuals; libs (utilityFunctionObjects); writeControl timeStep; writeInterval 1;
        fields ({res_fields}); }}
}}
""")
    cfd.foam(case / "system/fvSchemes", """ddtSchemes { default steadyState; }
gradSchemes { default Gauss linear; }
divSchemes
{
    default none;
    div(phi,U) bounded Gauss linearUpwind grad(U);
    div(phi,k) bounded Gauss upwind;
    div(phi,omega) bounded Gauss upwind;
    div(phi,h) bounded Gauss upwind;
    div(phi,K) bounded Gauss linear;
    div(((rho*nuEff)*dev2(T(grad(U))))) Gauss linear;
    div((nuEff*dev2(T(grad(U))))) Gauss linear;
}
laplacianSchemes { default Gauss linear corrected; }
interpolationSchemes { default linear; }
snGradSchemes { default corrected; }
wallDist { method meshWave; }
""")
    cfd.foam(case / "system/fvSolution", """solvers
{
    p { solver GAMG; smoother GaussSeidel; tolerance 1e-7; relTol 0.01; }
    p_rgh { solver GAMG; smoother GaussSeidel; tolerance 1e-7; relTol 0.01; }
    rho { solver PCG; preconditioner DIC; tolerance 1e-7; relTol 0.01; }
    "(U|k|omega|h)" { solver smoothSolver; smoother GaussSeidel; tolerance 1e-8; relTol 0.1; nSweeps 1; }
}
SIMPLE { nNonOrthogonalCorrectors 1; residualControl { p 1e-4; U 1e-4; "(k|omega|h)" 1e-4; } }
relaxationFactors { equations { U 0.7; h 0.5; "(k|omega)" 0.5; } fields { p 0.3; p_rgh 0.3; rho 0.05; } }
""")
    if turbulent:
        cfd.foam(case / "constant/turbulenceProperties",
                 "simulationType RAS;\nRAS { RASModel kOmegaSST; turbulence on; printCoeffs on; }\n")
    else:
        cfd.foam(case / "constant/turbulenceProperties", "simulationType laminar;\n")
    cfd.foam(case / "constant/transportProperties", f"transportModel Newtonian;\nnu {fluid['nu']};\n")
    if heat:
        cfd.foam(case / "constant/thermophysicalProperties", f"""thermoType
{{
    type heRhoThermo; mixture pureMixture; transport const; thermo hConst;
    equationOfState rhoConst; specie specie; energy sensibleEnthalpy;
}}
mixture
{{
    specie {{ molWeight 28.9; }}
    equationOfState {{ rho {fluid['rho']}; }}
    thermodynamics {{ Cp {fluid['cp']}; Hf 0; }}
    transport {{ mu {fluid['nu'] * fluid['rho']}; Pr {fluid['pr']}; }}
}}
""")
        cfd.foam(case / "constant/g", "dimensions [0 1 -2 0 0 0 0];\nvalue (0 0 0);\n", cls="uniformDimensionedVectorField")
    cfd.foam(case / "system/decomposeParDict", f"numberOfSubdomains {job['cores']};\nmethod scotch;\n")
    wall_u = "noSlip"
    fields = {
        "U": ("volVectorField", "[0 1 -1 0 0 0 0]", f"uniform ({U} 0 0)",
              f"fixedValue; value uniform ({U} 0 0)", "zeroGradient", wall_u),
        "p": ("volScalarField", "[0 2 -2 0 0 0 0]", "uniform 0", "zeroGradient", "fixedValue; value uniform 0", "zeroGradient"),
    }
    if turbulent:
        fields.update({
            "k": ("volScalarField", "[0 2 -2 0 0 0 0]", f"uniform {k:.4g}",
                  f"fixedValue; value uniform {k:.4g}", "zeroGradient", "kqRWallFunction; value $internalField"),
            "omega": ("volScalarField", "[0 0 -1 0 0 0 0]", f"uniform {om:.4g}",
                      f"fixedValue; value uniform {om:.4g}", "zeroGradient", "omegaWallFunction; value $internalField"),
            "nut": ("volScalarField", "[0 2 -1 0 0 0 0]", "uniform 0",
                    "calculated; value uniform 0", "calculated; value uniform 0",
                    "nutkWallFunction; value uniform 0"),
        })
    if heat:
        Tin = job.get("t_in_K", 293.15)
        area = float(job.get("wall_area_m2") or (2 * (W + H) * L))
        q = float(heat) / max(area, 1e-12)                               # W/m2 into the fluid
        fields["p"] = ("volScalarField", "[1 -1 -2 0 0 0 0]", "uniform 1e5",
                       "calculated; value uniform 1e5", "calculated; value uniform 1e5", "calculated; value uniform 1e5")
        fields["p_rgh"] = ("volScalarField", "[1 -1 -2 0 0 0 0]", "uniform 1e5",
                           "zeroGradient", "fixedValue; value uniform 1e5", "zeroGradient")
        fields["T"] = ("volScalarField", "[0 0 0 1 0 0 0]", f"uniform {Tin}",
                       f"fixedValue; value uniform {Tin}", "zeroGradient",
                       f"externalWallHeatFluxTemperature; mode flux; q uniform {q:.6g}; kappaMethod fluidThermo; value uniform {Tin}")
        if turbulent:
            fields["alphat"] = ("volScalarField", "[1 -1 -1 0 0 0 0]", "uniform 0",
                                "calculated; value uniform 0", "calculated; value uniform 0",
                                "compressible::alphatWallFunction; Prt 0.85; value uniform 0")
    for name, (cls, dim, init, inlet, outlet, wall) in fields.items():
        cfd.foam(case / "0" / name, f"""dimensions {dim};
internalField {init};
boundaryField
{{
    {inlet_patch} {{ type {inlet}; }}
    {outlet_patch} {{ type {outlet}; }}
    {wall_patch} {{ type {wall}; }}
}}
""", cls)
    (case / "job_level.json").write_text(json.dumps(dict(nx=nx, ny=ny, nz=nz, Re=Re, application=application,
                                                         turbulent=turbulent), indent=1))
    return dict(nx=nx, ny=ny, nz=nz, Re=round(Re), application=application, cells_est=nx * ny * nz,
                turbulent=turbulent, model="kOmegaSST" if turbulent else "laminar")


def _flux(case, name):
    p = Path(case) / "postProcessing" / name
    files = sorted(p.glob("*/surfaceFieldValue.dat")) if p.is_dir() else []
    if not files:
        files = sorted(p.glob("*/*.dat")) if p.is_dir() else []
    if not files:
        return None
    rows = [ln.split() for ln in files[-1].read_text().splitlines() if ln.strip() and ln[0] != "#"]
    return float(rows[-1][-1]) if rows else None


def read_level(case, job):
    log = (Path(case) / "log.simpleFoam")
    if not log.is_file():
        log = Path(case) / f"log.{job.get('application', 'simpleFoam')}"
    text = log.read_text(errors="ignore") if log.is_file() else ""
    residuals = parse_residuals(text)
    pin, pout = _flux(case, "inletP"), _flux(case, "outletP")
    fin, fout = _flux(case, "inletFlux"), _flux(case, "outletFlux")
    rho = job["fluid"]["rho"]
    # simpleFoam phi is volumetric; buoyant is mass flux
    if fin is not None and job.get("heat_W"):
        mass_in, mass_out = fin, fout
    elif fin is not None:
        mass_in, mass_out = fin * rho, (fout or 0) * rho
    else:
        mass_in = mass_out = None
    ok_m, mass_err = gates.conservation_ok(mass_in, mass_out) if mass_in is not None else (False, None)
    dp = None
    if pin is not None and pout is not None:
        dp = (pin - pout) * (rho if not job.get("heat_W") else 1.0)   # simpleFoam p is kinematic
        if not job.get("heat_W"):
            dp = (pin - pout) * rho
        else:
            dp = pin - pout
    ok_r, _ = gates.residuals_ok({k: residuals[k] for k in residuals if k in ("p", "Ux", "Uy", "Uz", "U", "p_rgh")})
    heat_out = None
    tin = tout = None
    if job.get("heat_W"):
        tin, tout = _flux(case, "inletT"), _flux(case, "outletT")
        mdot = abs(mass_in) if mass_in is not None else None
        if mdot and tin is not None and tout is not None:
            heat_out = mdot * job["fluid"]["cp"] * (tout - tin)
    return dict(residuals=residuals, residual_ok=ok_r, mass_in=mass_in, mass_out=mass_out, mass_err_pct=mass_err,
                mass_ok=ok_m, pressure_drop_Pa=None if dp is None else round(dp, 3),
                inlet_p=pin, outlet_p=pout, inlet_T=tin, outlet_T=tout, heat_out_W=heat_out,
                log=str(log) if log.is_file() else None)


def report(job, fine, coarse, screened=None):
    model = "k-omega SST" if (job.get("Re") or 0) >= RE_LAM else "laminar"
    findings, notes = [], [
        f"est: steady {model} internal channel; a prediction until a bench measurement of pressure drop "
        "and, if heated, outlet temperature agrees"]
    change = None
    if fine.get("pressure_drop_Pa") and coarse.get("pressure_drop_Pa"):
        _, change = gates.mesh_independent(fine["pressure_drop_Pa"], coarse["pressure_drop_Pa"])
        if change is not None and change > gates.MESH_PCT:
            if job.get("mesh") == "fine":
                msg = (f"even mesh=fine moved the pressure drop {change:.1f} % from the coarser mesh: "
                       "needs finer resolution, boundary-layer refinement, or a mesh inspection")
            else:
                msg = f"the pressure drop moved {change:.1f} % from the coarser mesh: run mesh=fine"
            findings.append(gates.finding("mesh_unsettled", "function", "channel_flow", msg))
    if not fine.get("residual_ok"):
        findings.append(gates.finding("not_settled", "function", "channel_flow",
                                      f"residuals did not reach {gates.RESIDUAL:g}: {fine.get('residuals')}"))
    if fine.get("mass_err_pct") is not None and fine["mass_err_pct"] > gates.MASS_PCT:
        findings.append(gates.finding("mass_imbalance", "function", "channel_flow",
                                      f"inlet and outlet mass flow differ by {fine['mass_err_pct']:.1f} %"))
    heat_err = None
    if job.get("heat_W"):
        if fine.get("heat_out_W") is None:
            heat_err = 100.0
            findings.append(gates.finding("energy_imbalance", "function", "channel_flow",
                                          "the heated run wrote no inlet/outlet temperature or mass flux, so the energy balance cannot be checked"))
        else:
            ok_e, heat_err = gates.energy_ok(job["heat_W"], fine["heat_out_W"])
            if not ok_e:
                findings.append(gates.finding("energy_imbalance", "function", "channel_flow",
                                              f"heat out differs from heat in by {heat_err:.1f} %"))
    stop = gates.iteration_stop(mesh_change=change, residuals=fine.get("residuals"),
                                mass_err_pct=fine.get("mass_err_pct"), energy_err_pct=heat_err)
    out = dict(pressure_drop_Pa=fine.get("pressure_drop_Pa"), speed_ms=job["speed_ms"], fluid=job["fluid"]["name"],
               Re=job.get("Re"), mesh=job["mesh"], mesh_check=dict(change_pct=None if change is None else round(change, 2),
                                                                   coarse_Pa=coarse.get("pressure_drop_Pa")),
               residuals=fine.get("residuals"), mass_err_pct=fine.get("mass_err_pct"),
               settled=stop, findings=findings, notes=notes, run_dir=job.get("run"),
               screened=screened)
    if job.get("heat_W"):
        out["heat_W"] = job["heat_W"]
        out["heat_out_W"] = fine.get("heat_out_W")
        out["energy_err_pct"] = heat_err
        out["inlet_T"] = fine.get("inlet_T")
        out["outlet_T"] = fine.get("outlet_T")
    out["turbulence"] = job.get("turbulence") or model.replace("k-omega SST", "kOmegaSST")
    return out


def start(spec: dict) -> dict:
    """Start an internal-channel run. spec: speed_ms, and either a duct (length_mm, width_mm, height_mm) or stl
    (fluid volume) with those sizes as the bounding box. Optional heat_W, fluid, mesh, screen, limits."""
    if not (spec.get("speed_ms") or 0) > 0:
        return {"error": "speed_ms: the inlet speed, above 0"}
    level = spec.get("mesh") or "normal"
    if level not in LEVELS:
        return {"error": f"mesh: one of {', '.join(LEVELS)}"}
    L = spec.get("length_mm")
    W = spec.get("width_mm")
    H = spec.get("height_mm")
    stl = spec.get("stl")
    if stl and not Path(stl).is_file():
        return {"error": f"no fluid STL at {stl}"}
    if not stl and not (L and W and H):
        return {"error": "give length_mm, width_mm and height_mm of the duct, or a fluid-volume stl with those as its box"}
    if stl and not (L and W and H):
        from .drop_sim import read_stl
        import numpy as np
        t = read_stl(stl)
        lo, hi = t.reshape(-1, 3).min(0), t.reshape(-1, 3).max(0)
        L, W, H = (hi - lo).tolist()
    of = cfd.openfoam()
    where, cores, why = cfd.place(spec, kind="airflow")
    if not of and where != "rented":
        return {"error": cfd.INSTALL}
    fluid = fluid_of(spec.get("fluid"))
    Dh = 2 * (W / 1000) * (H / 1000) / max((W + H) / 1000, 1e-9)
    stem = re.sub(r"[^\w-]", "_", str(spec.get("name") or "channel"))
    asked = Path(spec.get("run_dir") or ROOT / f"{stem}-{time.strftime('%Y%m%d-%H%M%S')}")
    asked.mkdir(parents=True, exist_ok=True)
    work = stage_run(asked, stem)
    job = dict(spec, mesh=level, openfoam=of or "openfoam", cores=int(cores or 1), fluid=fluid,
               length_m=L / 1000, width_m=W / 1000, height_m=H / 1000, dh_m=Dh,
               iterations=int(spec.get("iterations") or 400), started=time.time(), run=str(work),
               asked_run=str(asked), screen=bool(spec.get("screen", True)), limits=spec.get("limits") or {})
    (work / "job.json").write_text(json.dumps(job, indent=1))
    if work.resolve() != asked.resolve():
        (asked / "job.json").write_text(json.dumps(job, indent=1))
    out = dict(run_dir=str(asked), status="started", where=where, why=why,
               next="channel_flow_status with this run_dir")
    if where == "rented":
        return {**out, "error": "internal channel flow runs on this computer: OpenFOAM is the user's own install"}
    cfd.launch(work, [sys.executable, "-m", "scotty.channel", str(work)], cwd=Path(__file__).parent.parent)
    return {**out, "cores": int(cores or 1)}


def foam_safe(path):
    """OpenFOAM rejects spaces and most punctuation in case paths (fileName::stripInvalid)."""
    return not FOAM_BAD.search(str(Path(path).resolve()))


def stage_run(asked, stem="channel"):
    """The directory OpenFOAM will run in: the requested path when it is safe, else a spaceless cache folder."""
    asked = Path(asked)
    if foam_safe(asked):
        return asked
    ROOT.mkdir(parents=True, exist_ok=True)
    work = ROOT / f"{stem}-{time.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}"
    work.mkdir(parents=True, exist_ok=True)
    return work


def sync_asked(work):
    """Copy status, result and logs from the OpenFOAM work folder back to the caller's run_dir."""
    work = Path(work)
    job_f = work / "job.json"
    if not job_f.is_file():
        return
    asked = Path(json.loads(job_f.read_bytes()).get("asked_run") or work)
    if asked.resolve() == work.resolve():
        return
    asked.mkdir(parents=True, exist_ok=True)
    for name in ("status.json", "result.json", "worker.log", "job.json"):
        src = work / name
        if src.is_file():
            shutil.copy2(src, asked / name)


def work(run):
    run = Path(run)
    job = json.loads((run / "job.json").read_bytes())
    job["run"] = str(run)
    if not Path(job["openfoam"]).exists():
        job["openfoam"] = cfd.openfoam()
    try:
        asked = job["mesh"]
        order = ["coarse"] if job.get("screen") and asked != "coarse" else []
        if asked != "coarse":
            order.append(asked if asked != "fine" else "normal")
        if asked == "fine":
            order.append("fine")
        if asked == "coarse":
            order = ["coarse"]
        # unique, keep order
        seen, levels = set(), []
        for lv in order:
            if lv not in seen:
                seen.add(lv)
                levels.append(lv)
        got, screened = {}, None
        for lv in levels:
            case = run / lv
            shutil.rmtree(case, ignore_errors=True)
            meta = write_case(case, dict(job, mesh=lv))
            job["Re"] = meta["Re"]
            job["application"] = meta["application"]
            job["turbulence"] = meta["model"]
            cfd.say(run, f"meshing ({lv})")
            sync_asked(run)
            n = job["cores"]
            mp = f"mpirun -np {n} --oversubscribe" if n > 1 else ""
            par = " -parallel" if n > 1 else ""
            cfd.of_run(job, case, "blockMesh", "log.blockMesh")
            if job.get("stl"):
                cfd.of_run(job, case, f"{mp} snappyHexMesh{par} -overwrite", "log.snappyHexMesh")
            cfd.say(run, f"solving ({lv}, {meta['application']})")
            sync_asked(run)
            cfd.of_run(job, case, f"{mp} {meta['application']}{par}", f"log.{meta['application']}")
            got[lv] = read_level(case, job)
            if lv == "coarse" and job.get("screen") and job.get("limits"):
                fail, why = gates.screen_fail(got[lv], job["limits"])
                if fail:
                    screened = dict(stopped=True, why=why, coarse=got[lv])
                    break
        if screened:
            fine = coarse = got.get("coarse") or next(iter(got.values()))
        else:
            fine = got.get(asked) or got.get("normal") or got.get("coarse")
            coarse = got.get("coarse") or got.get("normal") or fine
        from .flight_sim import put
        put(run / "result.json", json.dumps(report(job, fine, coarse, screened), indent=1))
        cfd.say(run, "done")
        sync_asked(run)
    except Exception as e:
        cfd.say(run, "failed", error=str(e)[-2500:])
        sync_asked(run)


def status(run_dir: str) -> dict:
    asked = Path(run_dir)
    job_f = asked / "job.json"
    job = json.loads(job_f.read_bytes()) if job_f.is_file() else {}
    run = Path(job.get("run") or asked)
    sync_asked(run)
    said, st = cfd.worker_status(run, "channel")
    if said is not None:
        said = dict(said, run_dir=str(asked))
        return said
    out = dict(run_dir=str(asked), stage=st.get("stage"))
    if not job and (run / "job.json").is_file():
        job = json.loads((run / "job.json").read_bytes())
    if job.get("started"):
        out["minutes"] = round((time.time() - job["started"]) / 60, 1)
    return out


if __name__ == "__main__":
    work(sys.argv[1])
