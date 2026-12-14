"""A ducted rotor in hover: DuctAPE (BYU FLOW Lab, MIT), an axisymmetric panel method for the duct and the centre body
coupled to a blade-element rotor, on the same NeuralFoil polars as rotor.py.

DuctAPE is Julia. run() starts this file under uv with juliacall, which fetches Julia 1.10 into ~/.cache/scotty/julia
and DuctAPE into ~/.julia once (about 1 GB, 10-20 minutes the first time, mostly compiling). JSON in on stdin, JSON out.
The same blades are also run open (rotor.py) at the same thrust, so the answer says what the duct is worth.

Limits (DuctAPE's): no tip gap (the duct's wall meets the blade tips; a real gap gives back part of the gain), and the
bodies are inviscid (its boundary-layer drag returns NaN in hover). Solves need Julia 1.10: see JULIA.
"""
from __future__ import annotations

import json
import math
import os
import shutil
import sys
from pathlib import Path

JULIACALL = "juliacall==0.9.37"
DUCTAPE = ("DuctAPE", "ad8e49fd-fab7-444e-af4a-0daba3b8bf11", "0.8")
JULIA = "~1.10"    # DuctAPE's getproperty on vectors of blade sections breaks Julia 1.11's own arrays (an UndefRefError)
JULIA_ENV = Path.home() / ".cache" / "scotty" / "julia"   # Julia and its project, kept: uv's env is new each run


def run(spec: dict) -> dict:
    from .rotor import NEURALFOIL
    hub, z = spec["hub"], spec["rotor_z_mm"]
    seg = next(((a, b) for a, b in zip(hub, hub[1:]) if a[0] < z <= b[0]), None)
    if seg is None:
        return {"error": "rotor_z_mm must lie along the hub (centre body)"}
    (z0, r0), (z1, r1) = seg[0][:2], seg[1][:2]
    rhub = r0 + (r1 - r0) * (z - z0) / (z1 - z0)
    if spec["stations"][0][0] < rhub - 0.1:
        return {"error": f"the first station (r {spec['stations'][0][0]:.1f} mm) is inside the hub, which is {rhub:.1f} mm "
                         f"at the rotor: start the stations at the hub"}
    uv = shutil.which("uv")
    if not uv:
        return {"error": "uv is not installed: see https://docs.astral.sh/uv/ (it fetches Julia, DuctAPE and the airfoil model)"}
    from .cfd import uv_python                          # Julia may print above the answer: uv_python takes the last JSON line
    return uv_python(uv, __file__, [JULIACALL, NEURALFOIL], spec, 3600, env=dict(os.environ, PYTHON_JULIAPKG_PROJECT=str(JULIA_ENV)))


# ---------------------------------------------------------------------------------------- below: run under uv only
BUILD = """
(duct, cb, B, zrot, rR, Rhub, Rtip, chords, twists, alpha, Re, cl, cd, npan, dte) -> begin
    afs = [DuctAPE.c4b.AlphaReAF(collect(Float64, alpha), collect(Float64, Re), Matrix{Float64}(cl[i, :, :]),
                                 Matrix{Float64}(cd[i, :, :])) for i in axes(cl, 1)]
    rotor = DuctAPE.Rotor(B, zrot, collect(Float64, rR), Rhub, Rtip, collect(Float64, chords), collect(Float64, twists),
                          [0.0], [afs], [0.0])
    pc = DuctAPE.PanelingConstants(30, 30, collect(Int, npan), dte, 15, 1.0)
    DuctAPE.DuctedRotor(Matrix{Float64}(duct), Matrix{Float64}(cb), rotor, pc)
end
"""


def main():
    import juliapkg
    import numpy as np
    sys.path.append(str(Path(__file__).parent))
    import rotor as rt
    juliapkg.require_julia(JULIA)
    juliapkg.add(*DUCTAPE[:2], version=DUCTAPE[2])
    juliapkg.resolve()
    from juliacall import Main as jl
    jl.seval("using DuctAPE")
    if sys.argv[1:] == ["fetch"]:                      # scotty prefetch
        print("{}")
        return

    s = json.load(sys.stdin)
    R, B = s["diameter_mm"] / 2000, int(s.get("blades", 2))
    duct = np.array(s["duct"], float) / 1000             # [z, r], from the inner trailing edge forward, round the lip, back along the outside
    cb = np.array(s["hub"], float) / 1000                # [z, r], nose to tail
    zrot = s["rotor_z_mm"] / 1000
    Rhub = float(np.interp(zrot, cb[:, 0], cb[:, 1]))
    st = [row + [None] * (4 - len(row)) for row in s["stations"]]
    own = None
    if any(x[3] is None for x in st):
        import aerosandbox as asb
        own = float(asb.Airfoil(s.get("airfoil", "sd7037")).max_thickness())
    geo = np.array([[r / 1000, c / 1000, math.radians(p), own if t is None else t] for r, c, p, t in st])
    tcs = sorted({round(t, 3) for t in geo[:, 3]})
    tcs = tcs if len(tcs) > 1 else [tcs[0] - 0.005, tcs[0] + 0.005]
    pol = rt.polars(s.get("airfoil", "sd7037"), tcs, s.get("transition", "rotor"))
    cl_f, cd_f, _, (_, AL, LRE) = pol
    A, L = np.meshgrid(AL, LRE, indexing="ij")
    grid = lambda t: np.column_stack([np.full(A.size, t), A.ravel(), L.ravel()])
    # The same blades as the open rotor it is compared with (rotor.section): each station's lift with rotation's stall
    # delay at its own c/r and r/R, the profile drag x CD_FACTOR. Prandtl-Glauert is left to the open rotor (about 1 %
    # at these tip speeds).
    cl_tab = np.array([rt.stall_delay(cl_f, grid(t), c / r, r / R).reshape(A.shape) for r, c, _, t in geo])
    cd_tab = np.array([rt.CD_FACTOR * cd_f(grid(t)).reshape(A.shape) for *_, t in geo])
    dz = duct[0, 0] - cb[-1, 0]                          # inner trailing edges: duct's minus the hub's
    dte = 0.0 if abs(dz) < 1e-9 else math.copysign(1.0, dz)
    npan = [30, max(1, round(abs(dz) / (abs(min(duct[0, 0], cb[-1, 0]) - zrot) / 30))), 30] if dte else [30, 30]
    # Solved at a 1 m tip radius with the viscosity scaled to keep each section's Reynolds number and the rpm scaled to keep
    # its speed (and Mach), then the forces scaled back: the same flow. DuctAPE's wake-grid tolerance is absolute, so a
    # drone-sized duct never meets it at its own size.
    k = 1 / R
    ducted = jl.seval(BUILD)(duct * k, cb * k, B, zrot * k, geo[:, 0] / R, Rhub * k, 1.0, geo[:, 1] * k, geo[:, 2],
                             np.radians(AL), np.exp(LRE), cl_tab, cd_tab, npan, dte)
    solve = jl.seval("""(d, ws, rho, mu, c) -> begin
        ops = [DuctAPE.OperatingPoint(0.0, w, rho, mu, c) for w in ws]
        DuctAPE.analyze(d, ops, DuctAPE.ReferenceParameters([10.0], [1.0]), DuctAPE.set_options(ops))
    end""")

    def sweep(rpms):
        """Every rpm in one DuctAPE call, so the wake grid is solved once: [(row, rpm, thrust N, power W)]. Each point
        starts from the one before; started cold, a loaded rotor often does not converge, so climb from a low rpm."""
        res = solve(ducted, [x * math.pi / 30 / k for x in rpms], rt.RHO, rt.MU * k, rt.C0)
        if len(res) != 2:                                # DuctAPE's hard fail: no wake grid or no panel solution
            raise SystemExit(print(json.dumps({"error": "DuctAPE could not grid the flow through the duct: check the duct's "
                                                        "and the hub's points (order, no crossings, the rotor inside)"})))
        outs, ok = res
        rows = []
        for o, c, rpm in zip(outs, jl.vec(ok), rpms):
            T, P = float(o.totals.thrust[0]) / k ** 2, float(o.totals.power[0]) / k ** 2
            g = lambda f: round(float(f) / k ** 2 / rt.G * 1000, 1)
            rows.append((dict(rpm=round(rpm), thrust_g=round(T / rt.G * 1000, 1), shaft_W=round(P, 2),
                              rotor_g=g(o.rotors.thrust[0]), duct_g=g(o.bodies.thrust_comp[0]),
                              hub_g=g(o.bodies.thrust_comp[1]), converged=bool(c) and math.isfinite(T)), rpm, T, P))
        return rows

    out, notes, area = {}, [], math.pi * R * R
    if s.get("rpm"):
        out["curve"] = [x[0] for x in sweep(sorted(float(r) for r in s["rpm"]))]
    if s.get("thrust_g"):
        want, open_rpm = s["thrust_g"] * rt.G / 1000, 5000.0
        for _ in range(60):                                # the same blades in the open, at the same thrust
            To, Qo, _ = rt.bemt(geo, R, B, open_rpm, pol)
            if To <= 0 or abs(To / want - 1) < 1e-4:
                break
            open_rpm *= math.sqrt(want / To)
        if To <= 0:
            return print(json.dumps({"error": "the blades make no thrust in the open: check the pitch angles"}))
        Po = Qo * open_rpm * math.pi / 30
        rows = [x for x in sweep([open_rpm * f for f in (0.3, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0, 1.15, 1.3)]) if x[0]["converged"]]
        pair = next(((a, b) for a, b in zip(rows, rows[1:]) if 0 < a[2] <= want <= b[2]), None)
        if not pair:
            return print(json.dumps({"error": "DuctAPE found no converged rpm between 0.3 and 1.3 times the open rotor's "
                                              "that gives this thrust", "sweep": [x[0] for x in rows]}))
        (_, ra, Ta, _), (_, rb, Tb, _) = pair
        rpm = ra * (rb / ra) ** (math.log(want / Ta) / math.log(Tb / Ta))   # thrust goes as about rpm squared
        for _ in range(3):                                 # climbing the converged rpms below it
            row, rpm, T, P = sweep([x[1] for x in rows if x[1] < rpm] + [rpm])[-1]
            if not row["converged"] or abs(T / want - 1) < 1e-3:
                break
            rpm *= math.sqrt(want / T)
        row["fm"] = round(T ** 1.5 / math.sqrt(2 * rt.RHO * area) / P, 3)   # on the rotor's disc, as for the open rotor
        out["hover"] = dict(row, open_rotor=dict(rpm=round(open_rpm), shaft_W=round(Po, 2)), power_vs_open=round(P / Po, 3))
        if not row["converged"]:
            notes.append("DuctAPE did not converge at the hover point: treat the numbers as unreliable")
    notes.append("est: DuctAPE (axisymmetric panel method + blade elements) with no tip gap and no friction on the duct "
                 "or the hub, so this is the most the duct can give: a real gap gives back part of the gain, which fades "
                 "by a gap of about 1 % of the duct's diameter and is gone by about 2 % (Pereira 2008), and the duct's "
                 "skin friction and any flow leaving its lip or its walls are not counted (DuctAPE's boundary layer does "
                 "not run in hover). A RANS CFD or a bench test says how much is left. The open rotor is rotor.py's "
                 "blade-element model on the same polars")
    if s.get("thrust_g"):
        notes.append("fm is the open rotor's formula on the disc's area, so a duct can take it past 1")
    out["notes"] = notes
    print(json.dumps(out))


if __name__ == "__main__":
    main()
