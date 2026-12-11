"""A turbojet's cycle and its flame: pyCycle (NASA / OpenMDAO, Apache-2.0; matched NPSS within 0.03 % in its paper)
for the thermodynamic cycle at the design point and every off-design point, Cantera (BSD-3) for the combustor's
equilibrium and its primary zone's flame.

The engine: inlet, one compressor, a burner, one turbine on the same shaft, a nozzle (convergent or convergent-
divergent). The design point sizes it (airflow from the thrust asked, fuel from the turbine inlet temperature, the
turbine's pressure ratio from the shaft's balance); every other point (part power, a hot day, altitude, flight speed)
runs on the compressor and turbine maps scaled to that design, finding the rpm, fuel and airflow that give its thrust.
pyCycle's maps are NASA's generic axial ones (AXI5, LPT2269): for a hobby engine's radial compressor the off-design
trends hold better than the numbers, and the surge margin is the generic map's.

run() starts this file under uv with pyCycle and Cantera; JSON in on stdin, JSON out on the last line of stdout.
"""
from __future__ import annotations

import json
import math
import shutil
import subprocess
import sys
from pathlib import Path

PKGS = ["om-pycycle==4.4.0", "openmdao==3.39.0", "cantera==3.2.0", "numpy==2.3.5"]   # pyCycle 4.4 breaks on numpy 2.4 (its ThermoAdd)
DEFAULTS = dict(alt_m=0.0, mach=0.0, dT_C=0.0, T4_K=1173.0, eta_c=0.75, eta_t=0.82, rpm=100000.0, burner_dP=0.06, eta_b=0.95,
                inlet_recovery=0.98, nozzle_Cv=0.98, nozzle="convergent", T4_max_K=1223.0, fuel_kg_l=0.80)
LBF, LBM = 4.4482216, 0.45359237
TSFC_SI = LBM / 3600 / LBF * 1e6                     # lbm/(h lbf) to g/(kN s)
FAR_ST = 170.34 / (18.5 * (31.998 + 3.76 * 28.014))   # n-dodecane in air (kerosene's stand-in)


def run(spec: dict) -> dict:
    eng = dict(spec.get("engine") or {})
    if spec.get("design"):
        design = Path(spec["design"])
        if not design.is_file():
            return {"error": f"no design at {design}"}
        eng = dict(json.loads(design.read_bytes()).get("engine") or {}, **eng)
    if not (eng.get("thrust_N") or 0) > 0 or not (eng.get("PR") or 0) > 1:
        return {"error": "engine: thrust_N (at the design point) and PR (the compressor's pressure ratio) at least; optional "
                         + ", ".join(f"{k} ({v})" for k, v in DEFAULTS.items()) + ", points [{name, thrust_N or thrust_frac, alt_m, mach, dT_C}]"}
    if (eng.get("nozzle") or "convergent") not in ("convergent", "cd"):
        return {"error": "engine.nozzle: convergent or cd"}
    eng = dict(DEFAULTS, **eng)
    pts = []
    for i, p in enumerate(eng.get("points") or []):
        p = dict(dict(alt_m=0.0, mach=0.0, dT_C=0.0), **p)
        p["thrust_N"] = p.get("thrust_N") or (p.get("thrust_frac") or 0) * eng["thrust_N"]
        if not p["thrust_N"] > 0:
            return {"error": f"engine.points[{i}]: thrust_N or thrust_frac"}
        pts.append(dict(p, name=str(p.get("name") or f"point {i + 1}")))
    eng["points"] = pts
    uv = shutil.which("uv")
    if not uv:
        return {"error": "uv is not installed: see https://docs.astral.sh/uv/ (it fetches pyCycle and Cantera)"}
    cmd = [uv, "run", "--no-project", "--quiet", "--python", "3.12"] + [a for p in PKGS for a in ("--with", p)] + ["python", "-I", __file__]
    r = subprocess.run(cmd, input=json.dumps(eng), capture_output=True, text=True, timeout=900)
    out = r.stdout.strip().splitlines()
    if r.returncode or not out or not out[-1].startswith("{"):
        return {"error": (r.stderr or r.stdout).strip()[-2000:]}
    return report(eng, json.loads(out[-1]))


def report(eng, got):
    find, des = [], got["design"]
    for p in [des] + got["points"]:
        if not p.get("converged"):
            r = p.get("reached")
            find.append(dict(severity="function", id=f"{p['name']}_no_solution", what=f"{p['name']}: the cycle found no running point "
                             f"for {p['thrust_asked_N']:.0f} N" + (f"; it got as far as {r['thrust_N']:.0f} N at {r['alt_m']:.0f} m, "
                             f"Mach {r['mach']}, {r['dT_C']:+.0f} C" if r else ""),
                             fix="usually the generic map's end (low power): the engine's own map, or trust the trend from the last point"))
            continue
        if p["T4_K"] > eng["T4_max_K"]:
            find.append(dict(severity="safety", id=f"{p['name']}_turbine_hot", what=f"{p['name']}: turbine inlet {p['T4_K']:.0f} K, over "
                             f"its {eng['T4_max_K']:.0f} K limit (blade creep and loss)", fix="less thrust there, a bigger engine, or a cooler design point"))
        if p["rpm_pct"] > 105:
            find.append(dict(severity="safety", id=f"{p['name']}_overspeed", what=f"{p['name']}: {p['rpm_pct']:.0f} % of design rpm "
                             "(disc and blade stress)", fix="limit the thrust there in the ECU, or design for this point"))
        if eng.get("egt_max_C") and p["EGT_C"] > eng["egt_max_C"]:
            find.append(dict(severity="function", id=f"{p['name']}_egt", what=f"{p['name']}: exhaust {p['EGT_C']:.0f} C over {eng['egt_max_C']} C",
                             fix="less thrust there or a better compressor (efficiency)"))
        if p.get("surge_margin_pct") is not None and p["surge_margin_pct"] < 10:
            find.append(dict(severity="function", id=f"{p['name']}_surge", what=f"{p['name']}: {p['surge_margin_pct']:.0f} % surge margin "
                             "(on the generic map)", fix="a lower pressure ratio at this point, or a bigger nozzle"))
    notes = ["pyCycle's generic axial maps (AXI5, LPT2269) scaled to the design point: for a radial compressor trust the "
             "trends off-design more than the numbers.",
             f"Fuel flow divided by the burner's efficiency ({eng['eta_b']}); kerosene at {eng['fuel_kg_l']} kg/l. The flame from "
             "n-dodecane vapour in equilibrium (Cantera): liquid fuel's evaporation would take about 10 K off.",
             f"Turbine inlet limit {eng['T4_max_K']:.0f} K (an uncooled cast nickel blade, est) unless T4_max_K is given."]
    return dict(design=des, points=got["points"], combustor=got.get("combustor"), findings=find, notes=notes)


# ---------------------------------------------------------------------------------------- below: run under uv only
def isa(alt_m, mach, dT):
    T = 288.15 - 0.0065 * alt_m
    P = 101325 * (T / 288.15) ** 5.2559
    T += dT
    f = 1 + 0.2 * mach * mach
    return T * f, P * f ** 3.5


def study(eng):
    import contextlib
    import io
    import numpy as np
    import openmdao.api as om
    import pycycle.api as pyc

    class Jet(pyc.Cycle):
        def setup(self):
            design = self.options["design"]
            self.options["thermo_method"] = "TABULAR"
            self.options["thermo_data"] = pyc.AIR_JETA_TAB_SPEC
            self.add_subsystem("fc", pyc.FlightConditions())
            self.add_subsystem("inlet", pyc.Inlet())
            self.add_subsystem("comp", pyc.Compressor(map_data=pyc.AXI5, map_extrap=True), promotes_inputs=["Nmech"])
            self.add_subsystem("burner", pyc.Combustor(fuel_type="FAR"))
            self.add_subsystem("turb", pyc.Turbine(map_data=pyc.LPT2269), promotes_inputs=["Nmech"])
            self.add_subsystem("nozz", pyc.Nozzle(nozzType="CD" if eng["nozzle"] == "cd" else "CV", lossCoef="Cv"))
            self.add_subsystem("shaft", pyc.Shaft(num_ports=2), promotes_inputs=["Nmech"])
            self.add_subsystem("perf", pyc.Performance(num_nozzles=1, num_burners=1))
            for a, b in (("fc", "inlet"), ("inlet", "comp"), ("comp", "burner"), ("burner", "turb"), ("turb", "nozz")):
                self.pyc_connect_flow(f"{a}.Fl_O", f"{b}.Fl_I", **({"connect_w": False} if a == "fc" else {}))
            for a, b in (("comp.trq", "shaft.trq_0"), ("turb.trq", "shaft.trq_1"), ("fc.Fl_O:stat:P", "nozz.Ps_exhaust"),
                         ("inlet.Fl_O:tot:P", "perf.Pt2"), ("comp.Fl_O:tot:P", "perf.Pt3"), ("burner.Wfuel", "perf.Wfuel_0"),
                         ("inlet.F_ram", "perf.ram_drag"), ("nozz.Fg", "perf.Fg_0")):
                self.connect(a, b)
            bal = self.add_subsystem("balance", om.BalanceComp())
            if design:
                bal.add_balance("W", units="lbm/s", eq_units="lbf", rhs_name="Fn_target")
                self.connect("balance.W", "inlet.Fl_I:stat:W")
                self.connect("perf.Fn", "balance.lhs:W")
                bal.add_balance("FAR", eq_units="degR", lower=1e-4, val=.017, rhs_name="T4_target")
                self.connect("balance.FAR", "burner.Fl_I:FAR")
                self.connect("burner.Fl_O:tot:T", "balance.lhs:FAR")
                bal.add_balance("turb_PR", val=1.5, lower=1.001, upper=8, eq_units="hp", rhs_val=0.)
                self.connect("balance.turb_PR", "turb.PR")
                self.connect("shaft.pwr_net", "balance.lhs:turb_PR")
            else:
                bal.add_balance("FAR", eq_units="lbf", lower=1e-4, val=.3, rhs_name="Fn_target")
                self.connect("balance.FAR", "burner.Fl_I:FAR")
                self.connect("perf.Fn", "balance.lhs:FAR")
                bal.add_balance("Nmech", val=1.5, units="rpm", lower=1., eq_units="hp", rhs_val=0.)
                self.connect("balance.Nmech", "Nmech")
                self.connect("shaft.pwr_net", "balance.lhs:Nmech")
                bal.add_balance("W", val=1.0, units="lbm/s", eq_units="inch**2")
                self.connect("balance.W", "inlet.Fl_I:stat:W")
                self.connect("nozz.Throat:stat:area", "balance.lhs:W")
            n = self.nonlinear_solver = om.NewtonSolver()
            for k, v in dict(atol=1e-6, rtol=1e-6, iprint=-1, maxiter=40, solve_subsystems=True, max_sub_solves=100,
                             reraise_child_analysiserror=False).items():
                n.options[k] = v
            self.linear_solver = om.DirectSolver()
            super().setup()

    pts = eng["points"]

    class MP(pyc.MPCycle):
        def initialize(self):
            self.options.declare("od", default=False)
            super().initialize()

        def setup(self):
            self.pyc_add_pnt("DESIGN", Jet())
            self.set_input_defaults("DESIGN.Nmech", eng["rpm"], units="rpm")
            for k, v in (("inlet.MN", 0.6), ("comp.MN", 0.02), ("burner.MN", 0.02), ("turb.MN", 0.4)):
                self.set_input_defaults(f"DESIGN.{k}", v)
            self.pyc_add_cycle_param("burner.dPqP", eng["burner_dP"])
            self.pyc_add_cycle_param("nozz.Cv", eng["nozzle_Cv"])
            self.pyc_add_cycle_param("inlet.ram_recovery", eng["inlet_recovery"])
            if self.options["od"]:
                self.pyc_add_pnt("OD", Jet(design=False))
                self.pyc_use_default_des_od_conns()
                self.pyc_connect_des_od("nozz.Throat:stat:area", "balance.rhs:W")
            super().setup()

    def flight(prob, pt, p):
        prob.set_val(f"{pt}.fc.alt", p["alt_m"], units="m")
        prob.set_val(f"{pt}.fc.MN", max(p["mach"], 1e-6))
        prob.set_val(f"{pt}.fc.dTs", p["dT_C"] * 1.8, units="degR")          # a difference: 1 K is 1.8 R
        Tt, Pt = isa(p["alt_m"], p["mach"], p["dT_C"])
        prob[f"{pt}.fc.balance.Tt"] = Tt * 1.8
        prob[f"{pt}.fc.balance.Pt"] = Pt / 6894.757

    w0 = eng["thrust_N"] / (300 + 250 * math.log(eng["PR"]))              # kg/s: a first guess at the specific thrust
    sol = dict(W=w0 / LBM, FAR=0.018, tpr=max(1.2, eng["PR"] ** 0.8 / 1.2))

    def problem(od):
        prob = om.Problem(model=MP(od=od), reports=False)
        prob.setup(check=False)
        prob.set_solver_print(level=-1)
        flight(prob, "DESIGN", eng)
        prob.set_val("DESIGN.balance.Fn_target", eng["thrust_N"], units="N")
        prob.set_val("DESIGN.balance.T4_target", eng["T4_K"], units="degK")
        prob.set_val("DESIGN.comp.PR", eng["PR"])
        prob.set_val("DESIGN.comp.eff", eng["eta_c"])
        prob.set_val("DESIGN.turb.eff", eng["eta_t"])
        prob["DESIGN.balance.W"], prob["DESIGN.balance.FAR"], prob["DESIGN.balance.turb_PR"] = sol["W"], sol["FAR"], sol["tpr"]
        return prob

    def solved(prob, pt, asked):
        try:
            prob.run_model()
        except om.AnalysisError:
            return False
        g = lambda k, u=None: float(np.ravel(prob.get_val(f"{pt}.{k}", units=u))[0])
        Fn = g("perf.Fn", "N")
        return bool(np.isfinite(Fn) and abs(Fn - asked) / asked + abs(g("shaft.pwr_net", "W")) / max(1.0, abs(g("comp.power", "W"))) < 1e-3)

    def point(prob, pt, name, asked, ok, reached=None):
        g = lambda k, u=None: float(np.ravel(prob.get_val(f"{pt}.{k}", units=u))[0])
        if not ok:
            return dict(name=name, thrust_asked_N=asked, converged=False, **({"reached": reached} if reached else {}))
        Fn, W = g("perf.Fn", "N"), g("inlet.Fl_O:stat:W", "kg/s")
        wf = g("burner.Wfuel", "kg/s") / eng["eta_b"]
        rpm = g("Nmech", "rpm")
        out = dict(name=name, thrust_asked_N=asked, converged=True, thrust_N=round(Fn, 2), airflow_kg_s=round(W, 4),
                   FAR=round(g("burner.Fl_I:FAR"), 6), fuel_g_s=round(wf * 1000, 3), fuel_ml_min=round(wf / eng["fuel_kg_l"] * 1000 * 60, 1),
                   TSFC_g_kNs=round(wf * 1e6 / Fn, 2), rpm=round(rpm), rpm_pct=round(100 * rpm / eng["rpm"], 1),
                   comp_PR=round(g("comp.PR"), 3), T3_K=round(g("comp.Fl_O:tot:T", "degK"), 1), P3_bar=round(g("comp.Fl_O:tot:P", "Pa") / 1e5, 3),
                   T4_K=round(g("burner.Fl_O:tot:T", "degK"), 1), turb_PR=round(g("turb.PR"), 4),
                   EGT_C=round(g("turb.Fl_O:tot:T", "degK") - 273.15, 1), jet_ms=round(g("nozz.Fl_O:stat:V", "m/s"), 1),
                   specific_thrust_N_kg_s=round(Fn / W, 1), surge_margin_pct=round(g("comp.SMN"), 1),
                   TSFC_lbm_h_lbf=round(wf * eng["eta_b"] * 1e6 / Fn / TSFC_SI, 6))         # pyCycle's own, no burner loss
        return out

    log = io.StringIO()
    with contextlib.redirect_stdout(log):
        prob = problem(False)
        des = point(prob, "DESIGN", "design", eng["thrust_N"], solved(prob, "DESIGN", eng["thrust_N"]))
        out = []
        if des["converged"]:
            sol.update(W=prob.get_val("DESIGN.inlet.Fl_O:stat:W", units="lbm/s")[0], FAR=des["FAR"], tpr=des["turb_PR"])
        for p in pts if des["converged"] else []:
            # from the design point to this one in steps, each from the last solution (halved on a failure)
            prob = problem(True)
            pt, base = "OD", dict(alt_m=0.0, mach=0.0, dT_C=0.0, thrust_N=eng["thrust_N"]) if eng["alt_m"] == 0 and eng["mach"] == 0 and eng["dT_C"] == 0 else \
                dict(alt_m=eng["alt_m"], mach=eng["mach"], dT_C=eng["dT_C"], thrust_N=eng["thrust_N"])
            prob["OD.balance.W"], prob["OD.balance.FAR"], prob["OD.balance.Nmech"], prob["OD.turb.PR"] = sol["W"], sol["FAR"], eng["rpm"], sol["tpr"]
            s, ds, ok, good, last = 0.0, 0.25, True, None, None
            while s < 1 and ds > 0.01:
                t = min(1.0, s + ds)
                q = {k: base[k] + t * (p[k] - base[k]) for k in ("alt_m", "mach", "dT_C", "thrust_N")}
                flight(prob, pt, q)
                prob.set_val("OD.balance.Fn_target", q["thrust_N"], units="N")
                keep = {k: np.copy(prob[k]) for k in ("OD.balance.W", "OD.balance.FAR", "OD.balance.Nmech", "OD.turb.PR")}
                if solved(prob, pt, q["thrust_N"]):
                    s, good, last = t, True, {k: round(v, 1) for k, v in q.items()}
                    ds = min(0.5, ds * 1.5)
                else:
                    for k, v in keep.items():
                        prob[k] = v
                    ds /= 2
            ok = s >= 1 and bool(good)
            out.append(point(prob, pt, p["name"], p["thrust_N"], ok, last))
    return dict(design=des, points=out, combustor=flame(des) if des["converged"] else None)


def flame(des):
    """The combustor at the design point: equilibrium at its overall fuel-air ratio (against the cycle's T4) and the
    primary zone's flame at stoichiometric, both from the compressor's delivery."""
    import cantera as ct
    mech = "nDodecane_Reitz.yaml"

    def burn(far):
        air, fuel = ct.Solution(mech), ct.Solution(mech)
        air.TPX = des["T3_K"], des["P3_bar"] * 1e5, "o2:0.21, n2:0.79"
        fuel.TPX = 298.15, des["P3_bar"] * 1e5, "c12h26:1"
        mix = ct.Quantity(air, mass=1.0) + ct.Quantity(fuel, mass=far)
        mix.equilibrate("HP")
        return float(mix.T)

    T = burn(des["FAR"])
    return dict(equivalence_ratio=round(des["FAR"] / FAR_ST, 3), exit_K=round(T, 1), cycle_T4_K=des["T4_K"],
                exit_vs_cycle_pct=round(100 * (T / des["T4_K"] - 1), 2), primary_zone_stoich_K=round(burn(FAR_ST), 1))


if __name__ == "__main__":
    print(json.dumps(study(json.loads(sys.stdin.read()))))
