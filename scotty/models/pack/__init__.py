"""The battery pack model: a voltage, a current and a run time in; the series x parallel count, the pack as geometry
and its electrical and thermal checks out.

The cell is one of the three Scotty's battery tools know (flight_sim's Pack and battery_cells): li-ion, lipo, lihv.
Every cell number comes from them or from the spec: the open-circuit curve (flight_sim.OCV), the resistance when
cell_r_mohm is left out (flight_sim.R_AH / the cell's Ah), the mass when cell_g is left out (70 g li-ion, 25 g / Ah
lipo), the cut-off and the 60 C discharge limit (cells.SETS). Capacity and the current rating are the spec's, from the
cell's data sheet; the defaults are the Molicel INR-21700-P45B's (4500 mAh, 45 A continuous).

Sizing
- Series: voltage_v / the label voltage a cell (li-ion 3.6, lipo 3.7, lihv 3.8 V), to the nearest cell; or series.
- Parallel: the fewest cells, 20 at most, that pass the capacity, cell-current, sag and temperature checks below; or
  parallel, given, which is then checked and not changed.

Checks, and the formula behind each
- Capacity: continuous_a x run_min is at most USABLE = 80 % of the rated Ah (a rule of thumb: the last fifth is where
  the voltage falls away and where deep cycles wear a cell), and the rated Ah and label Wh asked for are there.
- Cell current: continuous_a / parallel against cell_max_a. The peak is only compared (improve): a pulse rating is the
  data sheet's, and Scotty has none.
- Sag and temperature: flight_sim's Pack stepped at 1 s through the run at continuous_a (constant current, not constant
  power): one RC equivalent circuit a cell (Thevenin model; R0 62 %, an RC pair 38 % with 15 s), resistance rising in the
  cold (Arrhenius, x4 at -20 C) and under 20 % charge, heat = I2R in every cell into a lumped mass of 0.95 J/g K losing
  heat to still air from the pack's outer box at H_AIR = 10 W/m2 K (cells.py's still-air value; against six measured
  cells and packs the rise reads 5 to 50 % low at 2C and over, docs/validation.md). The cells must stay above
  the cut-off to the end, and still do so at peak_a at the end with the RC pair settled (the whole resistance x the
  peak current: a peak of some seconds, the safe side for a shorter one). The hottest moment must stay under 60 C.
- Strip (li-ion): one link strip carries one cell's current, continuous_a / parallel, between welds a cell pitch apart
  on two cans at the cells' peak temperature. It is a fin with its own Joule heat q = I2 rho / A2 a cubic metre,
  losing heat to still air on its outer face and edges (h = 10 W/m2 K) and conducting the rest into the cans; its
  middle runs hotter than the cans by dT = I2 rho / (A h (w + 2t)) (1 - 1 / cosh(m L / 2)), m = sqrt(h (w + 2t) /
  (k w t)) (Incropera's fin with uniform generation). Nickel 200 from Special Metals' bulletin: rho 9.6e-8 ohm m at
  20 C rising 0.44 % a kelvin, k 70.3 W/m K, both taken at the cells' limit. The middle must stay under the cells'
  60 C. The weld's own resistance is left out. Not checked against a credible measured strip (docs/models.md).

Geometry (build.py)
- li-ion: 21700 cells at the P45B data sheet's largest size (21.55 x 70.15 mm), standing in a square grid, one
  series group a row; a holder slab at each end; nickel strips as a ladder (a strip along each row, a link a cell
  between rows on alternate ends). Mass = the cells' (cell_g each) + the holders' (the material's density) + the
  strips' (Nickel 200, 8890 kg/m3).
- lipo, lihv: the pouches as slabs in one stack. No RC pouch size is known to Scotty: each is Ecker 2015's Kokam pouch
  (7.5 Ah, 7.5 x 106 x 100 mm) scaled to the cell's Ah at the same proportions, an estimate of the volume only. A
  bought pack's own size replaces it. No holders, no strips, no strip check (pouch tabs are soldered or clamped).
- Not drawn and not in the mass: leads, connectors, the balance harness, a BMS, insulation, wrap, a case.

Not checked: cell-to-cell imbalance, ageing (resistance grows, capacity fades), a load at constant power (current
rises as the volts fall), charging, the weld's own resistance, short-circuit protection, vibration, crush and thermal
runaway spreading from one cell to the next. battery_cells runs the same pack through PyBaMM as a second opinion.
"""
from __future__ import annotations

import math

USABLE = 0.8                       # share of the rated capacity a run may use
P_MAX = 20
NOMINAL = {"li-ion": 3.6, "lipo": 3.7, "lihv": 3.8}      # the label voltage a cell
CELL_D, CELL_L = 21.55, 70.15      # mm: a 21700 at its largest (Molicel INR-21700-P45B data sheet)
CLEARANCE, WALL, HOLDER_H = 0.2, 1.6, 8.0                # mm: hole radius over the cell's, holder rim, holder height
NI_RHO, NI_ALPHA, NI_K, NI_DENSITY = 9.6e-8, 0.0044, 70.3, 8890.0   # Nickel 200: ohm m at 20 C, 1/K, W/m K, kg/m3 (Special Metals)
H_AIR = 10.0                       # W/m2 K to still air: cells.py's lumped value
KOKAM = (7.5, 7.5, 106.0, 100.0)   # Ah, then mm thick, long, wide: Ecker 2015's pouch (cells.SETS["lipo"])
BAD = ("safety", "function")


def cell(spec: dict) -> dict:
    """The cell's numbers, each from the spec or from Scotty's battery tools."""
    from ...cells import SETS
    from ...flight_sim import R_AH
    chem, ah = spec["cell"], spec["cell_capacity_mah"] / 1000
    return dict(chem=chem, ah=ah, cut=spec["cutoff_v"] or SETS[chem]["cutoff"], limit=SETS[chem]["limit_c"],
                r=spec["cell_r_mohm"] / 1000 if spec["cell_r_mohm"] else R_AH[chem] / ah,
                g=spec["cell_g"] or (70.0 if chem == "li-ion" else 25.0 * ah))       # flight_sim.model()'s estimate


def envelope(spec: dict, c: dict, S: int, P: int) -> list:
    """The pack's outer box in mm: the round cells' grid in its holders with two strip layers, or the pouch stack."""
    if c["chem"] == "li-ion":
        pitch, t = CELL_D + spec["cell_gap_mm"], spec["strip_thickness_mm"]
        layers = 0 if S * P == 1 else 2 if P > 1 else 1
        return [(P - 1) * pitch + CELL_D + 2 * WALL, (S - 1) * pitch + CELL_D + 2 * WALL, CELL_L + 2 * layers * t]
    k = (c["ah"] / KOKAM[0]) ** (1 / 3)
    return [KOKAM[2] * k, KOKAM[3] * k, S * P * KOKAM[1] * k]


def electrical(spec: dict, c: dict, S: int, P: int) -> dict:
    """The S x P pack through the run on flight_sim's Pack: its numbers and what fails."""
    from ...checks import finding
    from ...flight_sim import Pack
    I, Ipk, T, amb = spec["continuous_a"], spec["peak_a"], round(spec["run_min"] * 60), spec["ambient_c"]
    x, y, z = envelope(spec, c, S, P)
    air = H_AIR * 2 * (x * y + y * z + x * z) * 1e-6     # W/K from the box's six faces to still air
    b = Pack(dict(cell=c["chem"], series=S, parallel=P, ah=c["ah"], r_cell=c["r"], cell_g=c["g"], temp_c=amb, air_w_k=air))
    r0, hot, joules, cut_at, v = b.r(), amb, 0.0, None, b.ocv()
    for t in range(1, T + 1):
        joules += S * P * b.r() * (I / P) ** 2
        v = b.voltage(I, 1.0) / S
        hot = max(hot, b.temp)
        if v < c["cut"] or b.soc <= 0:                   # empty counts as cut off, as cells.pack_run has it
            cut_at = t
            break
    v_peak = b.ocv() - b.r() * Ipk / P                   # the RC pair settled: the whole resistance
    used, rated = I * T / 3600, P * c["ah"]
    n = dict(series=S, parallel=P, cells=S * P, nominal_v=round(S * NOMINAL[c["chem"]], 2), capacity_ah=round(rated, 3),
             energy_wh=round(S * rated * NOMINAL[c["chem"]], 1), cells_mass_g=round(S * P * c["g"], 1),
             cell_a=dict(continuous=round(I / P, 2), peak=round(Ipk / P, 2), rated=spec["cell_max_a"]),
             sag_v=dict(continuous=round(S * r0 * I / P, 3), peak=round(S * r0 * Ipk / P, 3)),
             cell_v_end=dict(continuous=round(v, 3), peak=round(v_peak, 3), cutoff=c["cut"]),
             run=dict(asked_min=spec["run_min"], cutoff_at_min=round(cut_at / 60, 2) if cut_at else None,
                      used_pct=round(100 * used / rated, 1)),
             heat_w=round(joules / (cut_at or T), 2),
             temp=dict(peak_c=round(hot, 1), rise_c=round(hot - amb, 1), limit_c=c["limit"]))
    f, where, more = [], "pack", "More cells in parallel, or a larger cell"
    need = max(used / USABLE, spec["capacity_ah"] or 0)
    if rated < need - 1e-9:
        f.append(finding("pack_small", "function", where, (
            f"{rated:g} Ah rated is under the {need:.3g} Ah needed (" + (
                f"{spec['capacity_ah']:g} Ah asked for" if need == spec["capacity_ah"] else
                f"{I:g} A for {spec['run_min']:g} min is {used:.3g} Ah, {USABLE:.0%} of the pack at most") + f"). {more}")))
    elif spec["energy_wh"] and n["energy_wh"] < spec["energy_wh"]:
        f.append(finding("pack_small", "function", where, f"{n['energy_wh']:g} Wh on the label is under the "
                         f"{spec['energy_wh']:g} Wh asked for. {more}, or more in series"))
    if I / P > spec["cell_max_a"]:
        f.append(finding("cell_current", "function", where, f"{I / P:.3g} A a cell is over the cell's "
                         f"{spec['cell_max_a']:g} A continuous rating. More cells in parallel, or a cell rated higher"))
    elif Ipk / P > spec["cell_max_a"]:
        f.append(finding("cell_peak", "improve", where, f"the peak is {Ipk / P:.3g} A a cell, over the {spec['cell_max_a']:g} A "
                         "continuous rating: check it against the pulse rating on the cell's data sheet"))
    low = "More cells in parallel, a cell of lower resistance, or a lower cutoff_v if the cell's data sheet allows it"
    if cut_at:
        f.append(finding("sag_continuous", "function", where, f"at {I:g} A the cells reach the {c['cut']:g} V cut-off after "
                         f"{cut_at / 60:.1f} min of the {spec['run_min']:g} asked. {low}"))
    elif v_peak < c["cut"]:
        f.append(finding("sag_peak", "function", where, f"at the end of the run the {Ipk:g} A peak pulls the cells to "
                         f"{v_peak:.2f} V, under the {c['cut']:g} V cut-off. {low}"))
    if hot > c["limit"]:
        f.append(finding("cells_hot", "safety", where, f"the cells reach {hot:.0f} C ({c['limit']:g} C is the discharge "
                         "limit). More cells in parallel (less current each), a cell of lower resistance, or air across the pack"))
    return dict(numbers=n, findings=f)


def strip(spec: dict, c: dict, P: int, cans_c: float) -> dict:
    """One link strip at one cell's continuous current, welded to two cans a pitch apart at cans_c: the temperature at
    its middle, a fin with its own Joule heat, and the current that brings it to the limit."""
    w, t, i = spec["strip_width_mm"] / 1000, spec["strip_thickness_mm"] / 1000, spec["continuous_a"] / P
    span = (CELL_D + spec["cell_gap_mm"]) / 1000
    m = math.sqrt(H_AIR * (w + 2 * t) / (NI_K * w * t))
    k = NI_RHO * (1 + NI_ALPHA * (c["limit"] - 20)) / (w * t * H_AIR * (w + 2 * t)) * (1 - 1 / math.cosh(m * span / 2))   # K / A2
    room = c["limit"] - cans_c
    return dict(link_a=round(i, 2), area_mm2=round(w * t * 1e6, 2), span_mm=round(span * 1000, 2), cans_c=round(cans_c, 1),
                rise_c=round(i * i * k, 1), temp_c=round(cans_c + i * i * k, 1), limit_c=c["limit"],
                carries_a=round(math.sqrt(room / k), 1) if room > 0 else 0.0)


def size(spec: dict, out_dir: str) -> dict:
    c = cell(spec)
    chem, lo = c["chem"], spec["continuous_a"]
    if spec["peak_a"] < lo:
        return {"error": f"peak_a = {spec['peak_a']:g} A is outside the allowed range for continuous_a = {lo:g} A, {lo:g} to 800 A"}
    S = spec["series"] or round(spec["voltage_v"] / NOMINAL[chem])
    if not 1 <= S <= 12:
        return {"error": f"voltage_v = {spec['voltage_v']:g} V is {S} {chem} cells in series, outside the allowed range, 1 to 12 "
                         f"({NOMINAL[chem]:g} to {12 * NOMINAL[chem]:g} V)"}
    if spec["parallel"]:
        P, e = spec["parallel"], electrical(spec, c, S, spec["parallel"])
    else:
        need = max(lo * spec["run_min"] / 60 / USABLE, spec["capacity_ah"] or 0, (spec["energy_wh"] or 0) / (S * NOMINAL[chem]))
        P = max(1, math.ceil(need / c["ah"] - 1e-9), math.ceil(lo / spec["cell_max_a"] - 1e-9))
        if P > P_MAX:
            return {"error": f"the spec needs {P} of this cell in parallel, over the {P_MAX} this model builds: use a "
                             f"larger cell (cell_capacity_mah, cell_max_a) or ask for less"}
        while True:
            e = electrical(spec, c, S, P)
            if not any(f["level"] in BAD for f in e["findings"]):
                break
            if P == P_MAX:
                return {"error": f"no pack of up to {P_MAX} of this cell in parallel meets the spec: at {S}S{P_MAX}P, "
                                 + e["findings"][0]["msg"]}
            P += 1
    summary = dict(layout=f"{S}S{P}P", cell=chem, parallel_chosen=not spec["parallel"], cell_r_mohm=round(c["r"] * 1000, 2),
                   cell_r_from="given" if spec["cell_r_mohm"] else "est from the chemistry and capacity",
                   cell_g=round(c["g"], 1), cutoff_v=c["cut"])
    box = envelope(spec, c, S, P)
    if chem == "li-ion":
        params = dict(kind="round", series=S, parallel=P, cell_d=CELL_D, cell_l=CELL_L,
                      pitch=round(CELL_D + spec["cell_gap_mm"], 3), clearance=CLEARANCE, size_x=round(box[0], 3),
                      size_y=round(box[1], 3), holder_h=HOLDER_H, strip_w=spec["strip_width_mm"], strip_t=spec["strip_thickness_mm"])
        materials = dict(cells=round(c["g"] / (math.pi / 4 * CELL_D ** 2 * CELL_L) * 1e6, 1),      # g/mm3 to kg/m3
                         holders=spec["material"], strips=NI_DENSITY)
    else:
        k = (c["ah"] / KOKAM[0]) ** (1 / 3)
        tk, ln, wd = (round(v * k, 2) for v in KOKAM[1:])
        params = dict(kind="pouch", cells=S * P, cell_t=tk, cell_x=ln, cell_y=wd)
        materials = dict(cells=round(c["g"] / (tk * ln * wd) * 1e6, 1))
    summary["envelope_mm"] = [round(v, 1) for v in box]
    return dict(params=params, summary=summary, materials=materials, electrical=e, cell=c, parallel=P)


def check(spec: dict, sized: dict) -> dict:
    from ...checks import finding
    e, c, P = sized["electrical"], sized["cell"], sized["parallel"]
    checks, f = dict(e["numbers"]), list(e["findings"])
    notes = ["est: sag, run time and heat are flight_sim's battery model (one RC circuit a cell, its heat into a lumped "
             "mass losing heat from the pack's outer box to still air), at constant current: battery_cells runs the same "
             "pack through PyBaMM. Against measured cells the rise reads 5 to 50 % low at 2C and over: put a "
             "thermocouple on the middle cell",
             "not drawn and not in the mass: leads, connectors, the balance harness, a BMS, insulation, wrap, a case"]
    if not spec["cell_r_mohm"]:
        notes.append(f"est: the cell's resistance, {c['r'] * 1000:.3g} mOhm, is from the chemistry and capacity: give "
                     "cell_r_mohm from the data sheet or a bench test")
    if c["chem"] == "li-ion":
        s = checks["strip"] = strip(spec, c, P, e["numbers"]["temp"]["peak_c"])
        if s["temp_c"] > s["limit_c"] and sized["params"]["series"] * P > 1:
            f.append(finding("strip_hot", "function", "strips", (
                f"a {spec['strip_width_mm']:g} x {spec['strip_thickness_mm']:g} mm nickel link carrying {s['link_a']:g} A "
                f"settles at {s['temp_c']:.0f} C at its middle between cells at {s['cans_c']:.0f} C, over the cells' "
                f"{s['limit_c']:g} C: it carries {s['carries_a']:g} A. "
                "A wider or thicker strip, two layers, or copper (about a quarter of nickel's resistance, not modelled)")))
    else:
        notes.append("est: the pouch's size is Ecker 2015's Kokam pouch scaled to this capacity, a volume estimate only: "
                     "use the bought pack's own size. Pouch tabs are soldered or clamped: no strip is drawn or checked")
    return dict(checks=checks, findings=f, notes=notes)
