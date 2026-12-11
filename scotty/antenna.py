"""Antennas in and around a design: openEMS (FDTD), the method Highland used for the Scout's radios (its
scripts/scout/sims11/rf), cut to what holds for any design.

Each antenna is a half-wave wire dipole at its part's `antenna` block (freq_MHz, at, axis, length_mm). It runs twice:
alone in free space, and installed: in the design's parts with every other antenna in the model, terminated. The
difference is what the body costs it: the shift in its resonance, its efficiency, its realised gain at the horizon
(where a ground station kilometres off is seen from the air) and over the sky above, and how much of it reaches each
other antenna (S21).

Materials come from each part's material: carbon is a lossy conductor (sigma 1e4 S/m, est), metals and bought parts
(boards, motors, cells) perfect conductors, plastics lossy dielectrics; a part's `rf` overrides it ("pec", "carbon",
"air", or {eps_r, tan_d} / {sigma}). Parts of unknown material are left out, and said so.

openEMS (GPL-3, openems.de) is not on PyPI or conda: `python -m scotty.antenna setup` builds it from source (about
ten minutes). Runs go to Highland's computers when this computer has no openEMS, or its settings say so. This file is
also the worker: it runs under openEMS's own Python, so nothing at the top imports Scotty or numpy.
"""
from __future__ import annotations

import json
import math
import os
import re
import subprocess
import sys
import time
from pathlib import Path

C0 = 299792458.0


def safe(name):
    """A name fit for a file: letters, digits, _ and - only."""
    return re.sub(r"[^\w-]", "_", str(name))


EPS0 = 8.854187817e-12
OPENEMS_REF = "13a54ec06eeb4d1e9fde15c253900ea591df006c"   # openEMS-Project, 2026-12-03: openEMS v0.37.0-87, CSXCAD v0.7.0-11
ROOT = Path.home() / ".cache" / "scotty" / "antenna"
SETUP = f"""set -e
if ! command -v git >/dev/null; then apt-get update -qq && apt-get install -y -qq git ca-certificates; fi
mkdir -p ~/.cache/scotty && cd ~/.cache/scotty
[ -d openems-src ] || git clone -q https://github.com/thliebig/openEMS-Project.git openems-src
cd openems-src && git fetch -q origin && git checkout -q {OPENEMS_REF} && test "$(git rev-parse HEAD)" = {OPENEMS_REF}
git submodule update -q --init --recursive
scripts/install_deps.sh --auto --python --disable-gui
./update_openEMS.sh ~/opt/openEMS --python --disable-GUI
"""
INSTALL = ("openEMS is not installed: python -m scotty.antenna setup builds it into ~/opt/openEMS (Linux or macOS, about ten "
           "minutes). Windows: run Scotty in WSL.")
DIEL = {"asa": (2.8, 0.01), "abs": (2.8, 0.01), "pla": (2.9, 0.01), "petg": (2.6, 0.01), "tpu": (3.6, 0.05),
        "nylon": (3.2, 0.02), "pa12": (3.0, 0.02), "pc": (2.9, 0.01), "polycarbonate": (2.9, 0.01), "fr4": (4.4, 0.02),
        "glass": (4.8, 0.015), "epp": (1.05, 0.001), "epo": (1.05, 0.001), "foam": (1.05, 0.001), "rubber": (3.0, 0.03)}
METALS = ("alumin", "steel", "titan", "copper", "brass", "magnes", "bronze", "nickel", "inconel", "metal")
PRIORITY = dict(pec=10, carbon=6, dielectric=2)
HORIZON = (90, 100)       # deg from the design's up (+z): just under the horizon
LIMITS = dict(horizon_function_dB=3.0, horizon_improve_dB=1.5, blind_dB=10.0, coupling_function_dB=-10.0,
              coupling_improve_dB=-20.0, shift_pct=5.0)
LENGTH_K = 0.872          # a one-cell wire in this mesh resonates at 0.872 of a thin dipole's half wave (the Scout's 152 mm test)


def openems_python():
    """A Python that imports openEMS: SCOTTY_OPENEMS_PYTHON, setup's ~/opt/openEMS/venv, or this one."""
    for p in (os.environ.get("SCOTTY_OPENEMS_PYTHON"), str(Path.home() / "opt/openEMS/venv/bin/python"), sys.executable):
        if p and Path(p).is_file():
            try:
                if subprocess.run([p, "-c", "import openEMS, CSXCAD"], capture_output=True, timeout=60).returncode == 0:
                    return p
            except (OSError, subprocess.TimeoutExpired):
                pass
    return None


def setup():
    """Builds openEMS from source at OPENEMS_REF into ~/opt/openEMS (installs its build tools with apt or brew)."""
    if os.environ.get("SCOTTY_OFFLINE", "") not in ("", "0"):
        print("openEMS is not fetched and Scotty is offline (SCOTTY_OFFLINE): run `scotty prefetch` on a connected machine (docs/offline.md)")
        return 1
    if sys.platform == "win32":
        print(INSTALL)
        return 1
    return subprocess.run(["bash", "-c", SETUP]).returncode


def rf_of(p):
    """(class, props) for a part: pec, carbon, dielectric (eps_r, tan_d) or None (left out)."""
    o = p.get("rf")
    if isinstance(o, dict):
        if "sigma" in o:
            return "carbon", dict(sigma=float(o["sigma"]))
        return "dielectric", dict(eps_r=float(o.get("eps_r", 3.0)), tan_d=float(o.get("tan_d", 0.01)))
    if o:
        return (None, {}) if o == "air" else (str(o), {})
    m = str(p.get("material") or "").lower()
    if "carbon" in m or "cfrp" in m:
        return "carbon", {}
    if any(k in m for k in METALS):
        return "pec", {}
    for k, (e, t) in DIEL.items():
        if re.search(rf"\b{k}", m):
            return "dielectric", dict(eps_r=e, tan_d=t)
    if not m and p.get("kind") == "bought":
        return "pec", {}
    return None, {}


def antennas_of(d):
    out, errs = [], []
    for p in d.get("parts", []):
        a = p.get("antenna")
        if not a:
            continue
        f = float(a.get("freq_MHz") or 0)
        at = a.get("at") or p.get("pos") or [0, 0, 0]
        ax = a.get("axis", "z")
        if not 100 <= f <= 10000:
            errs.append(f"{p['id']}.antenna.freq_MHz: 100 to 10000")
        elif ax not in ("x", "y", "z") or len(at) != 3:
            errs.append(f"{p['id']}.antenna: axis x, y or z and at [x, y, z] mm")
        else:
            L = float(a.get("length_mm") or LENGTH_K * C0 / (f * 1e6) / 2 * 1e3)
            out.append(dict(id=p["id"], f=f * 1e6, at=[float(v) for v in at], axis=ax, L=round(L, 2), gap=round(min(2.0, max(0.5, L / 50)), 2)))
    return out, errs


def start(spec: dict) -> dict:
    """Writes the run (job.json and the parts' surfaces) and starts it here or on Highland's computers."""
    import numpy as np
    from .cfd import place, send_out, write_stl
    from .drop_sim import read_stl
    design = Path(spec["design"])
    if not design.is_file():
        return {"error": f"no design at {design}"}
    d = json.loads(design.read_text())
    ants, errs = antennas_of(d)
    if errs:
        return {"error": "; ".join(errs)}
    if not ants:
        return {"error": "no part has an antenna block: {freq_MHz, at [x, y, z] mm (default its pos), axis x/y/z, length_mm}"}
    if want := spec.get("antennas"):
        if bad := set(want) - {a["id"] for a in ants}:
            return {"error": f"antennas: no antenna on {sorted(bad)}"}
    base = design.parent
    run = Path(spec.get("run_dir") or ROOT / f"{safe(d.get('name') or design.stem)}-{time.strftime('%Y%m%d-%H%M%S')}")
    (run / "geometry").mkdir(parents=True, exist_ok=True)
    parts, left = [], []
    for p in d.get("parts", []):
        cls, props = rf_of(p)
        if not (p.get("mesh") or p.get("box")):
            continue
        if cls is None:
            left.append(p["id"])
            continue
        if cls not in ("pec", "carbon", "dielectric"):
            return {"error": f"{p['id']}.rf: pec, carbon, air, {{eps_r, tan_d}} or {{sigma}}"}
        pos = np.array(p.get("pos", (0, 0, 0)), float)
        q = dict(id=p["id"], cls=cls, **props)
        if p.get("mesh"):
            files = [p["mesh"]] if isinstance(p["mesh"], str) else p["mesh"]
            if miss := [x for x in files if not (base / x).is_file()]:
                return {"error": f"{p['id']}: no mesh {miss}"}
            tris = np.concatenate([read_stl(base / x) for x in files]) + pos
            q["stl"] = f"geometry/{safe(p['id'])}.stl"
            write_stl(run / q["stl"], tris)
            q["bb"] = tris.reshape(-1, 3).min(0).tolist() + tris.reshape(-1, 3).max(0).tolist()
        else:
            h = np.array(p["box"], float) / 2
            q["bb"] = (pos - h).tolist() + (pos + h).tolist()
        parts.append(q)
    py = openems_python()
    where, cores, why = place(spec, "antenna")
    if where == "local" and not py:
        from .cfd import ASK                            # here, not at the top: the worker runs this file as a script
        return {"error": f"{INSTALL} Or {ASK}."}
    job = dict(design=str(design.resolve()), antennas=ants, excite=spec.get("antennas") or [a["id"] for a in ants], parts=parts,
               left_out=left, sigma=float(spec.get("sigma") or 1e4), cores=int(cores or 0), started=time.time(), limits=LIMITS)
    (run / "job.json").write_text(json.dumps(job, indent=1))
    out = dict(run_dir=str(run), status="started", where=where, why=why, antennas=[a["id"] for a in ants], parts=len(parts),
               left_out=left, next="antenna_status with this run_dir: it says how far it has got, then gives the result")
    if where == "rented":
        r = send_out(run, job, "antenna", f"{Path(job['design']).parent.name} antennas")
        return {**r, "run_dir": str(run)} if "error" in r else {**out, **r}
    with open(run / "worker.log", "w") as log:
        pid = subprocess.Popen([py, str(Path(__file__).resolve()), str(run)], stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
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
        return {"error": f"no antenna run at {run}"}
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


# ------------------------------------------------------------------------------------------ the worker (openEMS's Python)
def build(job, run, ex, body):
    """The openEMS model: the excited antenna ex, and with body the parts and the other antennas, terminated."""
    import numpy as np
    from CSXCAD import ContinuousStructure
    from openEMS import openEMS
    a0 = next(a for a in job["antennas"] if a["id"] == ex)
    f, fc = a0["f"], 0.35 * a0["f"]
    FDTD = openEMS(EndCriteria=1e-4, NrTS=400000)
    FDTD.SetGaussExcite(f, fc)
    FDTD.SetBoundaryCond(["PML_8"] * 6)
    CSX = ContinuousStructure()
    FDTD.SetCSX(CSX)
    mesh = CSX.GetGrid()
    mesh.SetDeltaUnit(1e-3)
    lam_min = C0 / (f + fc) * 1e3
    fine = min(max(C0 / f * 1e3 / 40, 1.0), 4.0)             # the body's cell: lambda/40, 1 to 4 mm
    keep, lines = {d: [] for d in "xyz"}, {d: [] for d in "xyz"}
    lo, hi = np.full(3, 1e9), np.full(3, -1e9)
    if body:
        w = 2 * math.pi * f
        pec = CSX.AddMetal("pec")
        for i, p in enumerate(job["parts"]):
            if p["cls"] == "pec":
                m = pec
            elif p["cls"] == "carbon":
                m = CSX.AddMaterial(f"m{i}", kappa=p.get("sigma", job["sigma"]))
            else:
                m = CSX.AddMaterial(f"m{i}", epsilon=p["eps_r"], kappa=w * EPS0 * p["eps_r"] * p["tan_d"])
            if p.get("stl"):
                m.AddPolyhedronReader(str(run / p["stl"]), priority=PRIORITY[p["cls"]]).ReadFile()
            else:
                m.AddBox(p["bb"][:3], p["bb"][3:], priority=PRIORITY[p["cls"]])
            lo, hi = np.minimum(lo, p["bb"][:3]), np.maximum(hi, p["bb"][3:])
            for k, d in enumerate("xyz"):                     # a line on each face, so thin sheets keep a cell
                lines[d] += [p["bb"][k], p["bb"][k + 3]]
    ports, ant = [], CSX.AddMetal("antenna")
    for i, a in enumerate([a0] + ([b for b in job["antennas"] if b["id"] != ex] if body else [])):
        j = "xyz".index(a["axis"])
        e = np.zeros(3)
        e[j] = 1.0
        c = np.array(a["at"])
        p0, p1, g0, g1 = c - e * a["L"] / 2, c + e * a["L"] / 2, c - e * a["gap"] / 2, c + e * a["gap"] / 2
        ant.AddBox(list(p0), list(g0), priority=30)
        ant.AddBox(list(g1), list(p1), priority=30)
        ports.append((a["id"], FDTD.AddLumpedPort(i + 1, 73.0, list(g0), list(g1), a["axis"], 1.0 if i == 0 else 0.0, priority=40)))
        for k, d in enumerate("xyz"):
            keep[d] += [c[k]] if k != j else [p0[k], g0[k], g1[k], p1[k]]
        lo, hi = np.minimum(lo, p0), np.maximum(hi, p1)
    margin = C0 / f * 1e3 / 4 + 8 * lam_min / 15              # a quarter wave of air inside the far-field box, then the PML
    for k, d in enumerate("xyz"):
        a, b = lo[k] - margin, hi[k] + margin
        kept = sorted(set(round(float(v), 3) for v in keep[d]))
        out = []
        for v in sorted(set(round(float(v), 3) for v in keep[d] + lines[d] + list(np.arange(lo[k], hi[k], fine)) + [a, b])):
            if v not in kept and (any(abs(v - q) < 0.25 for q in kept) or (out and v - out[-1] < 0.25)):
                continue
            out.append(v)
        mesh.AddLine(d, out)
    mesh.SmoothMeshLines("all", lam_min / 15, 1.4)
    return FDTD, mesh, ports, FDTD.CreateNF2FFBox(), f, fc


def far_field(nf2ff, sd, f, Pacc, Pinc):
    """Gain on accepted power, realised gain on incident power (the mismatch counted), at the horizon and over the sky."""
    import numpy as np
    th, ph = np.arange(0, 181, 5.0), np.arange(0, 360, 10.0)
    r = nf2ff.CalcNF2FF(sd, f, th, ph, center=[0, 0, 0], read_cached=False)
    U = (np.abs(r.E_theta[0]) ** 2 + np.abs(r.E_phi[0]) ** 2) / (2 * 376.73) * r.r ** 2
    Gr = 4 * math.pi * U / Pinc
    db = lambda v: float(10 * np.log10(max(float(v), 1e-12)))
    sin = np.sin(np.radians(th))[:, None]
    up, band = th <= 90, (th >= HORIZON[0]) & (th <= HORIZON[1])
    by_phi = Gr[band].mean(0)
    return dict(eta_rad=float(r.Prad[0] / Pacc), eta_tot=float(r.Prad[0] / Pinc), Dmax_dBi=db(r.Dmax[0]),
                horizon_dBi=db(by_phi.mean()), horizon_worst_dBi=db(by_phi.min()), worst_at_deg=float(ph[int(by_phi.argmin())]),
                sky_dBi=db((Gr[up] * sin[up]).sum() / (sin[up].sum() * Gr.shape[1])))


def solve(job, run, ex, body, cores):
    import numpy as np
    FDTD, mesh, ports, nf2ff, f0, fc = build(job, run, ex, body)
    sd = run / "sims" / f"{safe(ex)}_{'installed' if body else 'free'}"
    sd.mkdir(parents=True, exist_ok=True)
    t = time.time()
    FDTD.Run(str(sd), cleanup=True, verbose=0, numThreads=cores)
    f = np.linspace(f0 - fc, f0 + fc, 401)
    for _, p in ports:
        p.CalcPort(str(sd), f)
    p0 = ports[0][1]
    s11 = p0.uf_ref / p0.uf_inc
    zin = p0.uf_tot / p0.if_tot
    i = int(np.argmin(abs(f - f0)))
    Pacc = float(0.5 * np.real(p0.uf_tot[i] * np.conj(p0.if_tot[i])))
    Pinc = float(0.5 * abs(p0.uf_inc[i]) ** 2 / p0.Z_ref)
    a1 = p0.uf_inc / np.sqrt(p0.Z_ref)
    x = np.imag(zin)                                          # series resonance: the reactance rising through zero nearest f0
    up = np.where((x[:-1] < 0) & (x[1:] >= 0))[0]
    if len(up):
        k = up[np.argmin(abs(f[up] - f0))]
        fres = f[k] - x[k] * (f[k + 1] - f[k]) / (x[k + 1] - x[k])
    else:
        fres = f[int(np.argmin(abs(s11)))]
    out = dict(cells=int(np.prod([mesh.GetQtyLines(d) for d in "xyz"])), run_s=round(time.time() - t),
               f_res_MHz=round(float(fres) / 1e6, 1), best_match_MHz=round(float(f[int(np.argmin(abs(s11)))]) / 1e6, 1), s11_dB=round(float(20 * np.log10(abs(s11[i]))), 2),
               Zin_ohm=[round(float(np.real(zin[i])), 1), round(float(np.imag(zin[i])), 1)],
               **{k: round(v, 3) for k, v in far_field(nf2ff, str(sd), f0, Pacc, Pinc).items()},
               coupling_dB={sid: round(float(20 * np.log10(abs((p.uf_ref / np.sqrt(p.Z_ref))[i] / a1[i]))), 1) for sid, p in ports[1:]})
    import shutil
    shutil.rmtree(sd, ignore_errors=True)                     # the field dumps: hundreds of MB
    return out


def report(job, got):
    L, ants, findings = job["limits"], {a["id"]: a for a in job["antennas"]}, []
    out = {}
    for ex in job["excite"]:
        fr, ins = got[ex]["free"], got[ex]["installed"]
        a = ants[ex]
        loss = round(fr["horizon_dBi"] - ins["horizon_dBi"], 2)
        blind = round(fr["horizon_dBi"] - ins["horizon_worst_dBi"], 2)
        shift = round(100 * (ins["f_res_MHz"] - fr["f_res_MHz"]) / fr["f_res_MHz"], 1)
        out[ex] = dict(freq_MHz=a["f"] / 1e6, length_mm=a["L"], free=fr, installed=ins, horizon_loss_dB=loss, blind_side_loss_dB=blind,
                       blind_side_toward_deg=ins["worst_at_deg"], sky_loss_dB=round(fr["sky_dBi"] - ins["sky_dBi"], 2), resonance_shift_pct=shift)
        if loss > L["horizon_improve_dB"]:
            findings.append(dict(severity="function" if loss > L["horizon_function_dB"] else "improve", id=f"{ex}_horizon",
                                 what=f"{ex}: the body costs {loss} dB at the horizon ({fr['horizon_dBi']} free, {ins['horizon_dBi']} dBi installed)",
                                 fix="move it out from the carbon and metal: under the belly, on a mast or the tail, or behind a plastic window"))
        lost = loss > L["horizon_function_dB"]                 # lost all round: a blind side or a retune is beside the point
        if blind > L["blind_dB"] and not lost:
            findings.append(dict(severity="improve", id=f"{ex}_blind", what=f"{ex}: {blind} dB down toward {ins['worst_at_deg']:.0f} deg "
                                 "(azimuth from +x toward +y) at the horizon: a blind side", fix="a second antenna on the far side, or one placed clear of the body"))
        if abs(shift) > L["shift_pct"] and not lost:
            findings.append(dict(severity="improve", id=f"{ex}_detuned", what=f"{ex}: installed, it resonates at {ins['f_res_MHz']} MHz, {shift} % off free space",
                                 fix=f"retune: length about {a['L'] * fr['f_res_MHz'] / ins['f_res_MHz']:.1f} mm, or move it off the nearby parts"))
        for o, c in ins["coupling_dB"].items():
            if c > L["coupling_improve_dB"]:
                findings.append(dict(severity="function" if c > L["coupling_function_dB"] else "improve", id=f"{ex}_{o}_coupling",
                                     what=f"{ex} into {o}: {c} dB at {a['f'] / 1e6:.0f} MHz", fix="space them further apart or cross their axes; a filter on the receiver"))
    notes = ["Each antenna is a half-wave wire dipole (73 ohm), not the real one: compare installed with free space, not the absolute numbers.",
             f"Carbon as a conductor of {job['sigma']:g} S/m (est); wires and leads are not modelled."]
    if job["left_out"]:
        notes.append(f"Left out (no material it knows; give rf): {', '.join(job['left_out'])}")
    return dict(antennas=out, findings=findings, notes=notes, run_s=sum(v[k]["run_s"] for v in got.values() for k in v))


def work(run):
    run = Path(run).resolve()
    job = json.loads((run / "job.json").read_text())
    cores = int(os.environ.get("SCOTTY_CORES") or job.get("cores") or 0)       # 0: all

    def say(stage, **kw):
        (run / "status.json").write_text(json.dumps(dict(stage=stage, pid=os.getpid(), **kw)))

    try:
        got = {}
        for ex in job["excite"]:
            say(f"{ex}: free space")
            got[ex] = dict(free=solve(job, run, ex, False, cores))
            say(f"{ex}: installed")
            got[ex]["installed"] = solve(job, run, ex, True, cores)
        (run / "result.json").write_text(json.dumps(report(job, got), indent=1))
        say("done")
    except Exception as e:                                                # the worker's only reader is status()
        import traceback
        say("failed", error=traceback.format_exc()[-2500:])


if __name__ == "__main__":
    arg = sys.argv[1] if len(sys.argv) > 1 else ""
    if arg == "setup":
        sys.exit(setup())
    try:
        import openEMS  # noqa: F401
    except ImportError:                                                   # run under openEMS's own Python
        py = openems_python()
        if not py:
            sys.exit(INSTALL)
        os.execv(py, [py, str(Path(__file__).resolve()), arg])
    work(arg)
