"""A rocket chamber's chemistry and what its nozzle makes of it: the flame temperature, the exhaust's composition,
molecular weight and specific-heat ratio, the characteristic velocity, and the specific impulse and thrust coefficient
of an ideal nozzle, for a fuel and an oxidiser at a mixture ratio and a chamber pressure.

Cantera (BSD-3) finds the chemical equilibrium on NASA's thermodynamic data (its nasa_gas.yaml: the NASA Glenn
coefficients that NASA's CEA code uses). The method is CEA's (NASA RP-1311): burn at constant enthalpy and pressure
in a chamber far wider than its throat, then expand at constant entropy, once with the composition following
equilibrium all the way (shifting, the upper bound) and once frozen at the chamber's (the lower bound). A real nozzle
sits between the two. The throat is where the mass flux peaks. Where the gas would hold more carbon than graphite
allows, the rest comes out as solid carbon (soot), which keeps the gas's speed and temperature and takes no room.

The propellants' formulas and enthalpies are CEA's reactant cards as RocketCEA 1.2.3 ships them (cal/mol at the
temperature given: a cryogenic liquid at its boiling point).

run() starts this file under uv with Cantera; JSON in on stdin, JSON out on the last line of stdout.
"""
from __future__ import annotations

import json
import math
import shutil
import sys

PKGS = ["cantera==3.2.0", "numpy==2.3.5"]
G0 = 9.80665
ATM = 1.01325
# name: (formula, cal/mol, K it is stored at, the gas species its heating value is taken from when that is not 298 K)
OXIDIZERS = {
    "lox": ({"O": 2}, -3102.0, 90.18, None),
    "gox": ({"O": 2}, 0.0, 298.15, None),
    "n2o": ({"N": 2, "O": 1}, 19467.0, 298.15, None),
    "h2o2": ({"H": 2, "O": 2}, -44880.0, 298.15, None),
}
FUELS = {
    "lh2": ({"H": 2}, -2154.0, 20.27, "H2"),
    "gh2": ({"H": 2}, 0.0, 298.15, None),
    "methane": ({"C": 1, "H": 4}, -21390.0, 111.66, "CH4"),
    "methane_gas": ({"C": 1, "H": 4}, -17895.0, 298.15, None),
    "propane": ({"C": 3, "H": 8}, -30372.0, 231.08, "C3H8"),
    "rp1": ({"C": 1, "H": 1.9423}, -5430.0, 298.15, None),
    "jet_a": ({"C": 12, "H": 23}, -72466.6, 298.15, None),
    "ethanol": ({"C": 2, "H": 6, "O": 1}, -66370.0, 298.15, None),
    "methanol": ({"C": 1, "H": 4, "O": 1}, -57040.0, 298.15, None),
    "isopropanol": ({"C": 3, "H": 8, "O": 1}, -65133.0, 298.15, None),
    "htpb": ({"C": 7.3165, "H": 10.336, "O": 0.1063}, 1200.0, 298.15, None),
}
WATER = ({"H": 2, "O": 1}, -68317.0, 298.15, None)
DEFAULTS = dict(pa_bar=ATM, area_ratio=0.0, pe_bar=0.0, thrust_N=0.0, cstar_eff=1.0, cf_eff=1.0, fuel_water_pct=0.0,
                oxidizer_water_pct=0.0, of_sweep=None)


def run(spec: dict) -> dict:
    job = dict(DEFAULTS, **{k: v for k, v in spec.items() if v is not None})
    fuel, ox = str(job.get("fuel") or "").lower(), str(job.get("oxidizer") or "").lower()
    if fuel not in FUELS or ox not in OXIDIZERS:
        return {"error": f"fuel: one of {', '.join(FUELS)}; oxidizer: one of {', '.join(OXIDIZERS)}"}
    job.update(fuel=fuel, oxidizer=ox)
    try:
        nums = {k: float(job.get(k) or 0) for k in ("of", "pc_bar", "pa_bar", "area_ratio", "pe_bar", "thrust_N", "cstar_eff",
                                                    "cf_eff", "fuel_water_pct", "oxidizer_water_pct")}
        sweep = [float(x) for x in job["of_sweep"]] if job["of_sweep"] else None
    except (TypeError, ValueError):
        return {"error": "of, pc_bar and the other settings are numbers; of_sweep is [lowest, highest] or [lowest, highest, points]"}
    job.update(nums, of_sweep=sweep)
    if not job["of"] > 0 or not 0.5 <= job["pc_bar"] <= 500:
        return {"error": "of (oxidiser mass over fuel mass, above 0) and pc_bar (chamber pressure, 0.5 to 500 bar)"}
    if job["pa_bar"] < 0 or job["thrust_N"] < 0 or not 0 <= job["fuel_water_pct"] < 100 or not 0 <= job["oxidizer_water_pct"] < 100:
        return {"error": "pa_bar and thrust_N are 0 or more; fuel_water_pct and oxidizer_water_pct are 0 to under 100"}
    if not 0 < job["cstar_eff"] <= 1 or not 0 < job["cf_eff"] <= 1:
        return {"error": "cstar_eff and cf_eff: above 0, at most 1"}
    if job["area_ratio"] and job["pe_bar"]:
        return {"error": "area_ratio or pe_bar, not both"}
    if job["area_ratio"] and not 1 < job["area_ratio"] <= 1000:
        return {"error": "area_ratio (exit area over throat area): over 1, at most 1000"}
    if not job["area_ratio"] and not job["pe_bar"]:
        if not job["pa_bar"] > 0:
            return {"error": "in vacuum (pa_bar 0) give area_ratio or pe_bar: there is no pressure to expand to"}
        job["pe_bar"] = job["pa_bar"]                  # neither given: the nozzle that just fills at the ambient pressure
    if job["pe_bar"] and not job["pe_bar"] < 0.5 * job["pc_bar"]:
        return {"error": "pe_bar (exit pressure) must be under half the chamber pressure for the flow to go supersonic"}
    if sweep and not (len(sweep) in (2, 3) and 0 < sweep[0] < sweep[1] and (len(sweep) == 2 or 2 <= sweep[2] <= 25)):
        return {"error": "of_sweep: [lowest, highest] or [lowest, highest, points (2 to 25)]"}
    uv = shutil.which("uv")
    if not uv:
        return {"error": "uv is not installed: see https://docs.astral.sh/uv/ (it fetches Cantera)"}
    from .cfd import uv_python
    got = uv_python(uv, __file__, PKGS, job, 300, python="3.12")
    return got if "error" in got else report(job, got)


def report(job, got):
    find, eq = [], got["equilibrium"]
    soot = {k: eq[k]["solid_carbon_mass_pct"] for k in ("chamber", "throat", "exit") if "solid_carbon_mass_pct" in eq[k]}
    if soot:
        find.append(dict(severity="function", id="soot", what="solid carbon (soot) forms: " + ", ".join(f"{v:.3g} % of the mass at the {k}" for k, v in soot.items()) +
                         ". It is counted here at equilibrium; a real flame this rich burns short of equilibrium, so its temperature and c* "
                         "differ from these, and the soot coats walls and blocks small passages",
                         fix="a higher mixture ratio (well over one oxygen atom a carbon atom), or a hot-fire test's own numbers for a rich gas generator"))
    if job["pa_bar"] > 0 and eq["exit"]["p_bar"] < 0.4 * job["pa_bar"]:
        find.append(dict(severity="function", id="overexpanded", what=f"exit pressure {eq['exit']['p_bar']:.3g} bar is under 0.4 x the "
                         f"ambient {job['pa_bar']:.3g} bar: the flow in a bell nozzle leaves the wall about there (est), and the "
                         "thrust here assumes it stays on", fix="a smaller area ratio at this altitude, or a plug nozzle, whose "
                         "outer flow follows the ambient pressure"))
    notes = ["Ideal: one-dimensional flow, complete burning to equilibrium, no boundary-layer, divergence or mixing loss. "
             "cstar_eff and cf_eff (1.0 unless given) scale the sizing only: take them from a hot-fire test of this engine "
             "or one like it.",
             "Shifting equilibrium is the upper bound and frozen the lower; a real nozzle sits between them, nearer shifting "
             "when it is big and the pressure high.",
             "Propellants enter at the temperature CEA stores them at (cryogenic liquids at their boiling points, the rest "
             "at 298.15 K); the heating value is the fuel's lower one at 298.15 K, as gas for lh2, methane and propane."]
    return dict(got, findings=find, notes=notes)


# ---------------------------------------------------------------------------------------- below: run under uv only
def root(f, a, b, tol):
    """Where f crosses 0 between a and b (regula falsi, Illinois)."""
    fa, fb = f(a), f(b)
    while abs(b - a) > tol and fb:
        c = b - fb * (b - a) / (fb - fa)
        fc = f(c)
        if fc * fb < 0:
            a, fa = b, fb
        else:
            fa /= 2
        if abs(c - b) <= tol:
            return c
        b, fb = c, fc
    return b


def study(job):
    import cantera as ct
    import numpy as np

    W = {e: ct.Element(e).weight for e in "CHON"}                      # kg/kmol
    species = {s.name: s for s in ct.Species.list_from_file("nasa_gas.yaml")}

    def stream(card, water_pct):
        """kmol of each element and J, per kg of a propellant with water_pct of water in it."""
        atoms, h = {}, 0.0
        for (formula, h_cal, *_), share in ((card, 1 - water_pct / 100), (WATER, water_pct / 100)):
            m = sum(W[e] * n for e, n in formula.items())
            for e, n in formula.items():
                atoms[e] = atoms.get(e, 0.0) + share * n / m
            h += share * h_cal * 4184.0 / m
        return atoms, h

    fa, fh = stream(FUELS[job["fuel"]], job["fuel_water_pct"])
    oa, oh = stream(OXIDIZERS[job["oxidizer"]], job["oxidizer_water_pct"])
    elements = {e for e in W if fa.get(e, 0.0) + oa.get(e, 0.0) > 0}
    gas = ct.Solution(thermo="ideal-gas", species=[s for s in species.values() if set(s.composition) <= elements and s.charge == 0])
    pa = job["pa_bar"] * 1e5
    graphite = next(s for s in ct.Species.list_from_file("nasa_condensed.yaml") if s.name == "C(gr)").thermo
    R = ct.gas_constant

    # the mixture is the gas and y kmol of solid carbon, per kg of both
    enthalpy = lambda y: (1 - y * W["C"]) * gas.enthalpy_mass + y * graphite.h(gas.T)
    entropy = lambda y: (1 - y * W["C"]) * gas.entropy_mass + y * graphite.s(gas.T)
    density = lambda y: gas.density / (1 - y * W["C"])

    def excess():
        """The log of the carbon's activity in the gas over graphite's (2 CO = C + CO2): above 0 soot forms."""
        mu = gas.chemical_potentials
        return (2 * mu[gas.species_index("CO")] - mu[gas.species_index("CO2")] - graphite.h(gas.T) + gas.T * graphite.s(gas.T)) / (R * gas.T)

    def settle(pair, target, p, atoms, sooty=False):
        """The equilibrium at p with this enthalpy ("HP") or entropy ("SP") per kg: sets the gas, returns its solid carbon.
        sooty: soot is likely, so the gas alone is not tried first."""
        T0 = gas.T
        try:                                                           # the gas alone, right unless soot forms
            if not sooty:
                gas.TPX = T0, p, atoms
                gas.equilibrate("TP")
                setattr(gas, pair, (target, p))
                gas.equilibrate(pair)
                if "C" not in atoms or excess() <= 0:
                    return 0.0
                T0 = gas.T
        except ct.CanteraError:                                        # far too rich for gas alone to hold
            if "C" not in atoms:
                raise
            T0 = min(T0, 1500.0)
        y, total = 0.0, enthalpy if pair == "HP" else entropy

        def off(T):
            nonlocal y

            def over(solid):
                gas.TPX = T, p, dict(atoms, C=atoms["C"] - solid)
                gas.equilibrate("TP")
                return excess()
            y = root(over, 0.0, atoms["C"] * 0.9999, 1e-8) if over(0.0) > 0 else 0.0
            over(y)
            return (total(y) - target) / abs(target)
        lo = hi = T0
        while off(hi) < 0:
            lo, hi = hi, hi * 1.05
        while off(lo) > 0:
            lo, hi = lo / 1.05, lo
        off(root(off, lo, hi, 1e-3))
        return y

    def solve(of, full=True):
        pc = job["pc_bar"] * 1e5
        atoms = {e: (fa.get(e, 0.0) + of * oa.get(e, 0.0)) / (1 + of) for e in elements}
        h0 = (fh + of * oh) / (1 + of)
        gas.TPX = 3000.0, pc, atoms                                    # the atoms as gas: equilibrium sorts them out
        yc = settle("HP", h0, pc, atoms)
        s0, Tc, Xc = entropy(yc), gas.T, np.copy(gas.X)

        def at(p, shift):
            """The gas taken to p at the chamber's entropy: its speed, its mass flux and its solid carbon."""
            y = yc
            if shift:
                y = settle("SP", s0, p, atoms, bool(yc))
            elif not y:
                gas.SPX = s0, p, Xc
            else:
                def off(T):
                    gas.TPX = T, p, Xc
                    return (entropy(y) - s0) / s0
                off(root(off, Tc * (p / pc) ** 0.5, Tc, 1e-6))
            u = math.sqrt(max(0.0, 2 * (h0 - enthalpy(y))))
            return u, density(y) * u, y

        def here(u, shift, y):
            p, rho, share = gas.P, density(y), 1 - y * W["C"]
            cp = share * gas.cp_mass + y * graphite.cp(gas.T)
            out = dict(p_bar=round(p / 1e5, 5), T_K=round(gas.T, 1), molecular_weight=round(gas.mean_molecular_weight / share, 3),
                       gamma_frozen=round(cp / (cp - share * R / gas.mean_molecular_weight), 4), cp_J_kgK=round(cp, 1),
                       density_kg_m3=round(rho, 5), velocity_ms=round(u, 1))
            if y:
                out["solid_carbon_mass_pct"] = round(100 * y * W["C"], 3)
            if shift:
                out["mole_fractions"] = {n: round(float(x), 5) for n, x in sorted(zip(gas.species_names, gas.X), key=lambda a: -a[1]) if x >= 1e-4}
                after = at(p * 0.99, True)[2]                          # the exponent of p against density as the composition shifts
                out["gamma_equilibrium"] = round(math.log(0.99) / math.log(density(after) / rho), 4)
            return out

        def expand(shift):
            gas.TPX = Tc, pc, Xc
            chamber = here(0.0, shift, yc)
            a, b, r = math.log(0.40 * pc), math.log(0.70 * pc), (math.sqrt(5) - 1) / 2     # the throat: the mass flux's peak
            c, d = b - r * (b - a), a + r * (b - a)
            fc, fd = at(math.exp(c), shift)[1], at(math.exp(d), shift)[1]
            while b - a > 1e-5:                                   # flat there: 1e-5 of pressure is 1e-10 of the flux
                if fc > fd:
                    b, d, fd = d, c, fc
                    c = b - r * (b - a)
                    fc = at(math.exp(c), shift)[1]
                else:
                    a, c, fc = c, d, fd
                    d = a + r * (b - a)
                    fd = at(math.exp(d), shift)[1]
            pt = math.exp((a + b) / 2)
            ut, Gt, y = at(pt, shift)
            throat = here(ut, shift, y)
            if job["pe_bar"]:
                pe = job["pe_bar"] * 1e5
            else:                                                      # the supersonic pressure whose area is area_ratio x the throat's
                hi = lo = pt
                while Gt / at(lo, shift)[1] < job["area_ratio"]:
                    hi, lo = lo, lo / 2
                for _ in range(60):
                    mid = math.sqrt(lo * hi)
                    lo, hi = (mid, hi) if Gt / at(mid, shift)[1] >= job["area_ratio"] else (lo, mid)
                pe = math.sqrt(lo * hi)
            ue, Ge, y = at(pe, shift)
            exit_ = here(ue, shift, y)
            cstar = pc / Gt
            isp = lambda p_amb: (ue + (pe - p_amb) / Ge) / G0
            out = dict(chamber_T_K=chamber["T_K"], cstar_ms=round(cstar, 1), area_ratio=round(Gt / Ge, 4), isp_vacuum_s=round(isp(0.0), 2), isp_ambient_s=round(isp(pa), 2),
                       cf_vacuum=round(isp(0.0) * G0 / cstar, 4), cf_ambient=round(isp(pa) * G0 / cstar, 4))
            return dict(out, chamber=chamber, throat=throat, exit=exit_) if full else out

        return expand(True), expand(False) if full else None

    eq, frozen = solve(job["of"])
    card = FUELS[job["fuel"]]
    formula, m = card[0], sum(W[e] * n for e, n in card[0].items())
    h298 = lambda name: species[name].thermo.h(298.15)                 # J/kmol
    hf = h298(card[3]) if card[3] else card[1] * 4184.0
    lhv = (hf - formula.get("C", 0) * h298("CO2") - formula.get("H", 0) / 2 * h298("H2O")) / m
    mix = {e: fa.get(e, 0.0) + job["of"] * oa.get(e, 0.0) for e in "CO"}
    out = dict(fuel=job["fuel"], oxidizer=job["oxidizer"], of=job["of"], pc_bar=job["pc_bar"], pa_bar=job["pa_bar"],
               fuel_lower_heating_value_MJ_kg=round(lhv / 1e6, 2), o_per_c=round(mix["O"] / mix["C"], 3) if mix["C"] else None,
               equilibrium=eq, frozen=frozen)
    if job["thrust_N"]:
        isp = eq["isp_ambient_s"] * job["cstar_eff"] * job["cf_eff"]
        if isp <= 0:
            return {"error": "no thrust at this ambient pressure: the exit pressure is too far under it"}
        mdot = job["thrust_N"] / (isp * G0)
        at_m2 = mdot * eq["cstar_ms"] * job["cstar_eff"] / (job["pc_bar"] * 1e5)
        out["sizing"] = dict(thrust_N=job["thrust_N"], isp_s=round(isp, 2), flow_kg_s=round(mdot, 5),
                             fuel_kg_s=round(mdot / (1 + job["of"]), 5), oxidizer_kg_s=round(mdot * job["of"] / (1 + job["of"]), 5),
                             throat_area_mm2=round(at_m2 * 1e6, 3), throat_diameter_if_round_mm=round(2e3 * math.sqrt(at_m2 / math.pi), 3),
                             exit_area_mm2=round(at_m2 * eq["area_ratio"] * 1e6, 2))
    if job["of_sweep"]:
        lo, hi, *n = job["of_sweep"]
        rows = []
        for of in np.linspace(lo, hi, int(n[0]) if n else 9):
            r = solve(float(of), full=False)[0]
            rows.append(dict(of=round(float(of), 4), **r))
        out["sweep"] = rows
        out["best_of"] = max(rows, key=lambda r: r["isp_ambient_s"] if job["pa_bar"] else r["isp_vacuum_s"])["of"]
    return out


if __name__ == "__main__":
    print(json.dumps(study(json.loads(sys.stdin.read()))))
