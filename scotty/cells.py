"""Battery cells: the design's pack (flight.pack) through PyBaMM (BSD-3), a cell model built from published measured
parameters, at each ambient, and the same load through flight_sim's own equivalent circuit (Pack), so the user knows
how far to trust flight_sim's battery case, most of all in the cold.

The pack maps to the closest published PyBaMM set, run as one cell at the same C-rate (the user's cell's current times
the set's capacity over the user's): SPMe (the single-particle model with electrolyte; at 1C within 0.1 % of the full
DFN here, and it converges at -20 C where DFN does not) with a lumped thermal model (the set's own cooling, 10 W/m2 K
to still air: a lone cell, not one inside a pack). Each set's own published cell, not the user's: a power cell sags
less than an energy cell at the same C-rate.
- li-ion: O'Regan et al. 2022 (Electrochimica Acta 425, 140700), the LG M50T 21700 (NMC811 / graphite-SiOx, 5 Ah),
  with its measured temperature dependence; charged to 4.2 V (LG's spec). Chen2020 is the same cell without it, so
  blind to the cold. Its Arrhenius fits come from near room temperature: at -20 C they are extrapolated.
- lipo: Ecker et al. 2015 (J. Electrochem. Soc. 162 A1836), the Kokam SLPB 75106100 (NMC / graphite, 7.5 Ah high-power
  pouch), its 48 layers and real case (7.5 x 106 x 100 mm) for the heat. No RC LiPo (LCO, 50C+) has a published set.
- lihv: the same pouch: no LiHV has a published set; it stops at 4.2 V, so the top 0.15 V of a LiHV's charge is missing.
run() starts this file under uv with PyBaMM; JSON in on stdin, JSON out on the last line of stdout.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

PKGS = ["pybamm==26.12.0.0"]
SETS = {
    "li-ion": dict(set="ORegan2022", ah=5.0, cutoff=3.3, limit_c=60.0, rated_a=7.28,
                   cell="LG M50T 21700 (NMC811 / graphite-SiOx, 5 Ah energy cell; O'Regan et al. 2022)",
                   upd={"Open-circuit voltage at 100% SOC [V]": 4.2, "Upper voltage cut-off [V]": 4.2}),
    "lipo": dict(set="Ecker2015", ah=7.5, cutoff=3.5, limit_c=60.0,
                 cell="Kokam SLPB 75106100 (NMC / graphite, 7.5 Ah high-power pouch; Ecker et al. 2015)",
                 upd={"Number of electrodes connected in parallel to make a cell": 48, "Nominal cell capacity [A.h]": 7.5,
                      "Cell volume [m3]": 7.5e-3 * 0.106 * 0.100, "Cell cooling surface area [m2]": 2 * 0.106 * 0.100 + 2 * 7.5e-3 * 0.206}),
}
SETS["lihv"] = dict(SETS["lipo"], cutoff=3.5)
STAND_IN = {"li-ion": "the LG M50T is an energy cell (LG rates the M50 to 7.28 A continuous): a power cell (Molicel "
                      "P45B / P60B, Samsung 40T) sags less and runs cooler at the same C-rate, so PyBaMM here is the "
                      "pessimistic side",
            "lipo": "no RC LiPo has a published parameter set: a high-power NMC pouch stands in; an RC LiPo (LCO, "
                    "rated 50C+) sags less at high current",
            "lihv": "no LiHV has a published parameter set: a 4.2 V high-power NMC pouch stands in, so the charge "
                    "above 4.2 V (about 5 % of a LiHV's) is missing"}
DIFF = 0.10                                   # Pack against PyBaMM, in minutes to cut-off


def cells(runs: list[dict]) -> list[dict]:
    """Run each cell case under uv with PyBaMM. A run: {set, upd, ambient_c, cutoff, current (A, or [[t_s, A]]) or
    power_W, t_max_s, initial_soc (1), thermal (lumped|isothermal)}."""
    uv = shutil.which("uv")
    if not uv:
        return [{"error": "uv is not installed: see https://docs.astral.sh/uv/ (it fetches PyBaMM)"}]
    cmd = [uv, "run", "--no-project", "--quiet", "--python", "3.12"] + [a for p in PKGS for a in ("--with", p)] + ["python", "-I", __file__]
    r = subprocess.run(cmd, input=json.dumps(runs), capture_output=True, text=True, timeout=1800)
    out = r.stdout.strip().splitlines()
    if r.returncode or not out or not out[-1].startswith("["):
        return [{"error": (r.stderr or r.stdout).strip()[-2000:]}]
    return json.loads(out[-1])


def pack_run(pk, ambient, cutoff, amps_at, power_w, t_max, dt=1.0):
    """flight_sim's Pack under the same load: amps_at(t) (pack A) or power_w (W), until a cell is under cutoff."""
    from .flight_sim import OCV, Pack
    b = Pack(dict(pk, temp_c=ambient))
    ocv0, v, t, ah, peak, trace = b.ocv(), pk["series"] * b.ocv(), 0.0, 0.0, ambient, []
    vmin30 = ocv0
    while t < t_max:
        i = power_w / max(v, 1.0) if power_w else amps_at(t)
        v = b.voltage(i, dt)
        t, ah, peak = t + dt, ah + i * dt / 3600, max(peak, b.temp)
        cv = v / pk["series"]
        if t <= 30:
            vmin30 = min(vmin30, cv)
        if int(t) % 30 == 0:
            trace.append([round(t), round(cv, 3), round(b.temp, 1)])
        if cv < cutoff or b.soc <= 0:
            return dict(minutes=round(t / 60, 2), mah=round(ah * 1000), peak_c=round(peak, 1), sag_v=round(ocv0 - vmin30, 3),
                        trace=trace)
    return dict(minutes=None, mah=round(ah * 1000), peak_c=round(peak, 1), sag_v=round(ocv0 - vmin30, 3), trace=trace,
                note=f"not down to {cutoff} V a cell in {t_max / 60:.0f} min")


def run(spec: dict) -> dict:
    import numpy as np
    from .flight_sim import R_AH
    design = Path(spec["design"])
    if not design.is_file():
        return {"error": f"no design at {design}"}
    d = json.loads(design.read_text())
    pk = (d.get("flight") or {}).get("pack") or {}
    chem = pk.get("cell", "lipo")
    if chem not in SETS or not pk.get("series") or not pk.get("capacity_mah"):
        return {"error": "flight.pack: series (cells in series), capacity_mah (a cell's), cell (li-ion, lipo or lihv), "
                         "parallel (1)"}
    st = SETS[chem]
    series, par, cap = int(pk["series"]), int(pk.get("parallel", 1)), float(pk["capacity_mah"]) / 1000
    cutoff = float(pk.get("cutoff_v") or st["cutoff"])
    charge = float(pk.get("charge", 1.0))
    k = st["ah"] / cap                                                   # the set's cell over the user's: same C-rate
    profile, power_w = spec.get("profile"), None
    if profile:
        prof = np.array(profile, float)
        if prof.ndim != 2 or prof.shape[1] != 2 or len(prof) < 1 or np.any(np.diff(prof[:, 0]) < 0):
            return {"error": "profile: [[t_s, amps], ...] for the whole pack, times rising"}
        t_end = float(prof[-1, 0])                                       # then twice the pack's time at the last current
        t_max = min(t_end + 2 * 3600 * cap * par / max(float(prof[-1, 1]), 0.01), max(t_end, 6 * 3600.0))
        amps_at = lambda t: float(np.interp(t, prof[:, 0], prof[:, 1]))  # held at the last current past the end
        load = f"the profile given ({len(prof)} points, {prof[-1, 0]:g} s, then held at its last {prof[-1, 1]:g} A)"
    elif pk.get("hover_W"):
        power_w, amps_at = float(pk["hover_W"]), None
        t_max = 2 * 3600 * cap * par * 3.7 * series / power_w
        load = f"a hover at flight.pack.hover_W {power_w:g} W (constant power)"
    else:
        return {"error": "give a profile [[t_s, amps], ...] (the whole pack's current) or flight.pack.hover_W (battery "
                         "power at hover: rotor_hover gives it)"}
    ambients = [float(a) for a in (spec.get("ambient_c") or [25, 0, -20])]
    base = dict(set=st["set"], upd=st["upd"], cutoff=cutoff, t_max_s=t_max, initial_soc=charge)
    if power_w:
        base["power_W"] = power_w / (series * par) * k
    else:
        t = np.arange(0.0, t_max + 2, 2.0)
        base["current"] = np.column_stack([t, np.interp(t, prof[:, 0], prof[:, 1]) / par * k]).tolist()
    res = cells([dict(base, ambient_c=a) for a in ambients])
    if len(res) == 1 and len(ambients) > 1 and "error" in res[0]:
        return res[0]
    ep = dict(cell=chem, series=series, parallel=par, ah=cap, charge=charge,
              r_cell=float(pk["r_cell_mohm"]) / 1000 if pk.get("r_cell_mohm") else R_AH[chem] / cap,
              cell_g=float(pk.get("cell_g", 70.0 if chem == "li-ion" else 25.0 * cap)))
    need = spec.get("required_min") or (d.get("requirements") or {}).get("flight_min")
    out, find = [], []
    for a, r in zip(ambients, res):
        e = pack_run(ep, a, cutoff, amps_at, power_w, t_max)
        row = dict(ambient_c=a, pack_sim=e)
        if "error" in r:
            row["pybamm"] = r
            out.append(row)
            continue
        pb = dict(minutes=r["minutes"], mah=round(r["ah"] / k * par * 1000), peak_c=r["peak_c"], sag_v=r["sag_v"],
                  trace=r["trace"], **({"note": r["note"]} if r.get("note") else {}))
        row["pybamm"] = pb
        if pb["minutes"] and e["minutes"]:
            row["pack_vs_pybamm"] = dict(minutes_pct=round(100 * (e["minutes"] / pb["minutes"] - 1)),
                                         sag_v=round(e["sag_v"] - pb["sag_v"], 3))
        out.append(row)
        where = f"{a:g}C"
        if pb["peak_c"] > st["limit_c"]:
            find.append(dict(severity="safety", id=f"cells_hot_{where}", what=(
                f"at {a:g} C ambient the cells reach {pb['peak_c']} C ({st['limit_c']:g} C is the discharge limit)"),
                fix="more cells in parallel (less current each), a power cell, or air across the pack; then a thermocouple "
                    "on the middle cell in the first long hover"))
        if need and pb["minutes"] is not None and pb["minutes"] < float(need):
            find.append(dict(severity="function", id=f"cells_short_{where}", what=(
                f"at {a:g} C the cells reach {cutoff} V after {pb['minutes']} min: {float(need):g} min is required"),
                fix="more capacity, a lower cut-off if the cell's data sheet allows, or, in the cold, a pack kept warm "
                    "until launch (an insulated sleeve, a heater pad)"))
        p, q = e["minutes"], pb["minutes"]
        if q and (p is None or abs(p / q - 1) > DIFF):
            way = "longer (optimistic)" if p is None or p > q else "shorter (pessimistic)"
            find.append(dict(severity="improve", id=f"pack_model_{where}", what=(
                f"at {a:g} C flight_sim's Pack flies {p if p is not None else 'past ' + str(round(t_max / 60))} min to "
                f"PyBaMM's {q}: {way}" + (f", and its start sag is {e['sag_v']} V against {pb['sag_v']} V a cell" if p else "")),
                fix=("trust flight_sim's battery case less here; " + ("in the cold its resistance x4 and 75 % capacity at "
                     "-20 C are estimates, and PyBaMM's set is extrapolated there too: a cold-chamber test of one cell at this "
                     "current settles which is nearer, then set flight.pack.r_cell_mohm from it" if a < 10 else
                     "set flight.pack.r_cell_mohm from the cell's data sheet or a bench test"))))
    notes = [f"PyBaMM {PKGS[0].split('==')[1]}, SPMe with a lumped thermal model; the {chem} pack ({series}S{par}P, "
             f"{cap * 1000:g} mAh a cell) as the {st['cell']} at the same C-rate (x{k:.2f}): {STAND_IN[chem]}",
             f"load: {load}; cut-off {cutoff} V a cell; mAh and minutes are the user's pack's",
             "est: the lumped thermal model is one cell cooled by still air (10 W/m2 K): cells inside a pack run hotter, "
             "cells in prop wash cooler",
             "sag_v: the open-circuit volts at the start less the lowest cell volts in the first 30 s"]
    if chem == "li-ion":
        notes.append("O'Regan 2022's temperature fits are from near room temperature: at 0 and -20 C they are extrapolated, "
                     "and a cell that sags to cut-off in the first minutes in the cold may in fact warm itself and recover: "
                     "a cold-chamber test settles it")
        if (power_w / (series * 3.6) if power_w else float(np.max(prof[:, 1]))) / par * k > st["rated_a"]:
            notes.append(f"the stand-in M50 is past its rated {st['rated_a']} A continuous here: its heat and sag are a bound")
    return dict(set=st["set"], stand_in=st["cell"], ambients=out, findings=find, notes=notes)


# ---------------------------------------------------------------------------------------- below: run under uv only
def one(r):
    import numpy as np
    import pybamm
    p = pybamm.ParameterValues(r["set"])
    p.update(dict(r.get("upd") or {}))
    tk = 273.15 + float(r["ambient_c"])
    p.update({"Ambient temperature [K]": tk, "Initial temperature [K]": tk,
              "Lower voltage cut-off [V]": min(float(p["Lower voltage cut-off [V]"]), r["cutoff"] - 0.1)})
    model = pybamm.lithium_ion.SPMe(options={"thermal": r.get("thermal", "lumped")})
    term = f"<{r['cutoff']} V"
    if r.get("power_W"):
        step = pybamm.step.power(r["power_W"], duration=r["t_max_s"], termination=term, period=2)
    elif isinstance(r["current"], list):
        step = pybamm.step.current(np.array(r["current"]), termination=term)
    else:
        step = pybamm.step.current(r["current"], duration=r["t_max_s"], termination=term, period=10)
    try:
        s = pybamm.Simulation(model, parameter_values=p, experiment=pybamm.Experiment([step])).solve(
            initial_soc=r.get("initial_soc", 1.0))
    except Exception as e:                                               # noqa: BLE001 the solver's own message
        return dict(error=f"PyBaMM: {str(e)[:300]}")
    if s is None or not s.cycles or s.cycles[0] is None:
        return dict(minutes=0.0, ah=0.0, peak_c=r["ambient_c"], sag_v=None, trace=[], note="at cut-off from the start")
    t, v = s["Time [s]"].entries, s["Voltage [V]"].entries
    temp = s["Volume-averaged cell temperature [C]"].entries
    ocv0 = float(s["Bulk open-circuit voltage [V]"].entries[0])
    cut = v[-1] <= r["cutoff"] + 2e-3
    keep = np.unique(np.searchsorted(t, np.arange(0, t[-1], 30.0)).tolist() + [len(t) - 1])
    out = dict(minutes=round(float(t[-1]) / 60, 2) if cut else None, ah=float(s["Discharge capacity [A.h]"].entries[-1]),
               peak_c=round(float(temp.max()), 1), sag_v=round(ocv0 - float(v[t <= 30].min()), 3),
               trace=[[round(float(t[i])), round(float(v[i]), 3), round(float(temp[i]), 1)] for i in keep])
    if not cut:
        out["note"] = f"not down to {r['cutoff']} V a cell in {t[-1] / 60:.0f} min"
    return out


if __name__ == "__main__":
    import pybamm
    pybamm.set_logging_level("ERROR")
    print(json.dumps([one(r) for r in json.loads(sys.stdin.read())]))
