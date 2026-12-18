"""A rocket wall's heat flux, and the wall's and coolant's temperatures with coolant in channels behind it (regenerative
cooling), station by station along a round chamber, an annular one or a plug's surface.

Gas side: Bartz's closed-form equation (D. R. Bartz, Jet Propulsion 27 (1), 1957) with his viscosity and Prandtl number,
the frozen specific heat and the flame temperature from rocket.py (Cantera), on the local hydraulic diameter:

    h = 0.026 / D^0.2 (mu^0.2 cp / Pr^0.6) G^0.8 s,   q = h (Taw - Tw)

It reads high: over seven measured sets the throat's flux was 0.69 x Bartz's (90 % of chambers 0.43 to 1.08), the chamber's
0.93 x (0.58 to 1.46) (M. Kiracoglu 2026, doi 10.5281/zenodo.24839440). BAND carries that into the answer.

Coolant side: real-fluid properties (CoolProp, MIT) in Jackson's correlation for fluids over their critical pressure (2002;
equations 4 and 5 of DOE/NETL-2021/2842): Nu = 0.0183 Re^0.82 Pr^0.5 (rho_wall / rho_bulk)^0.3 (mean cp / bulk cp)^n, which
carries the hot, thin layer on the wall. Of six correlations it alone held on fired chambers for hydrogen and methane both
(evals/validation/cooling.py). Under Re 10,000 Gnielinski's, with the same two ratios (est). The ribs are fins; Haaland's
friction and acceleration take the pressure.

run() starts this file under uv with CoolProp; JSON in on stdin, JSON out on the last line of stdout.
"""
from __future__ import annotations

import json
import math
import shutil
import sys
from pathlib import Path

PKGS = ["CoolProp==8.1.0", "numpy==2.3.5"]
FLUIDS = {"lh2": "ParaHydrogen", "gh2": "Hydrogen", "methane": "Methane", "methane_gas": "Methane", "propane": "n-Propane", "ethanol": "Ethanol",
          "methanol": "Methanol", "rp1": "n-Dodecane", "jet_a": "n-Dodecane", "lox": "Oxygen", "gox": "Oxygen", "water": "Water", "nitrogen": "Nitrogen",
          "isopropanol": "isopropanol.json"}                              # a .json: a table in fluids/, for a fluid CoolProp lacks
# the coolant's wetted wall in K: (over this, what happens, source)
COKING = {"rp1": (578, "RP-1 laid tar on copper over 578 K"), "jet_a": (578, "RP-1 laid tar on copper over 578 K, and jet fuel is no cleaner"),
          "methane": (774, "methane was tested clean on copper only up to 774 K"), "propane": (736, "propane was tested clean on copper only up to 736 K")}
COKING_SOURCE = "NASA CR-185203, 1990"
# wall: W/mK at K, the hot side's limit in K, where they come from
WALLS = {
    "copper": ([(100, 482), (200, 413), (300, 401), (400, 393), (600, 379), (800, 366), (1000, 352)], 667,
               "pure copper's textbook conductivity (Incropera A.1, unverified); limit 667 K, NASA's for copper liners' fatigue life (Wadel 1998)"),
    "grcop84": ([(100, 308), (200, 274), (300, 286), (400, 296), (600, 305), (800, 303), (1000, 291), (1173, 273)], 973,
                "NASA/CR-2000-210055 (Ellis & Keller): its equation 17, and 973 K where yield falls to 100 MPa"),
    "grcop42": ([(300, 320)], 973, "320 W/mK at room temperature (Metals 15 (6) 604, 2025), held constant (est); limit taken from GRCop-84 (est)"),
    "cucrzr": ([(300, 320)], 700, "320 W/mK printed and aged, at room temperature (store W7118001736), held constant (est); limit 700 K, under its 770 K ageing (est)"),
    "inconel718": ([(294, 11.4), (811, 19.0), (1033, 22.8)], 980, "the maker's data sheet (unverified); limit 980 K, its ageing range (est)"),
    "316l": ([(300, 14.0), (800, 21.5), (1100, 26.0)], 1090, "14 W/mK printed at room temperature (store W4408103749), its rise and the limit (est)"),
    "alsi10mg": ([(300, 150)], 500, "printed, stress relieved (est); it softens over about 500 K (est)"),
}
BAND = dict(throat=(0.69, 0.43, 1.08), chamber=(0.93, 0.58, 1.46))
DEFAULTS = dict(fuel=None, oxidizer=None, of=0.0, pc_bar=0.0, fuel_water_pct=0.0, oxidizer_water_pct=0.0, cstar_eff=0.95, stations=None,
                throat_area_mm2=0.0, coolant=None, coolant_kg_s=0.0, coolant_in_K=0.0, coolant_in_bar=0.0, flow="counter", channels=0.0,
                channel_width_mm=0.0, channel_height_mm=0.0, wall_mm=0.0, wall="copper", wall_k=0.0, wall_max_K=0.0, roughness_um=1.0, wall_K=700.0,
                gas_factor=1.0)
TEXT = ("fuel", "oxidizer", "stations", "coolant", "flow", "wall")


def run(spec: dict) -> dict:
    job = dict(DEFAULTS, **{k: v for k, v in spec.items() if v is not None})
    try:
        for k in DEFAULTS:
            if k not in TEXT:
                job[k] = float(job[k])
        st = [{k: float(v) for k, v in s.items() if k in KEYS and v is not None} for s in job["stations"] or []]
    except (TypeError, ValueError, AttributeError):
        return {"error": "the settings are numbers; stations is a list of {x_mm, r_mm, and r_other_mm, area_mm2 or mach}"}
    if not all(math.isfinite(v) for v in [*(v for v in job.values() if isinstance(v, float)), *(v for s in st for v in s.values())]):
        return {"error": "the settings are finite numbers"}
    if not 2 <= len(st) <= 500 or any("x_mm" not in s or not s.get("r_mm", 0) > 0 for s in st):
        return {"error": "stations: 2 to 500 of {x_mm, r_mm (the cooled wall's radius)} in the gas's order, with r_other_mm (an annulus's other "
                         "wall), area_mm2 (the flow's area) or mach (a plug's surface, as plug_nozzle's contour gives it) where it is not a round bore, and channels, channel_width_mm or channel_height_mm where they change (they hold to the next station)"}
    if any(b["x_mm"] <= a["x_mm"] for a, b in zip(st, st[1:])):
        return {"error": "stations: x_mm rises along the gas's flow"}
    if any(s.get("r_other_mm", 0) < 0 or s.get("r_other_mm") == s["r_mm"] or s.get("area_mm2", 1) <= 0 or s.get("mach", 1) <= 0 for s in st):
        return {"error": "stations: r_other_mm is 0 or more and not r_mm; area_mm2 and mach are above 0"}
    if not 0 < job["cstar_eff"] <= 1 or not 0.2 <= job["gas_factor"] <= 3 or job["roughness_um"] < 0:
        return {"error": "cstar_eff over 0 to 1, gas_factor 0.2 to 3, roughness_um 0 or more"}
    wall = str(job["wall"]).lower().replace("-", "").replace(" ", "")
    if not job["wall_k"] and wall not in WALLS:
        return {"error": f"wall: one of {', '.join(WALLS)}, or wall_k (W/mK) and wall_max_K"}
    if job["wall_k"] < 0 or (job["wall_k"] and not job["wall_max_K"] > 0):
        return {"error": "wall_k (W/mK) needs wall_max_K, the hottest the wall may run"}
    job["wall"] = wall if not job["wall_k"] else "given"
    job["k_table"], job["limit_K"], job["wall_source"] = ([(300, job["wall_k"])], job["wall_max_K"], "given") if job["wall_k"] else WALLS[wall]
    job["limit_K"] = job["wall_max_K"] or job["limit_K"]
    cool = str(job["coolant"] or "").lower()
    if cool:
        if cool not in FLUIDS:
            return {"error": f"coolant: one of {', '.join(FLUIDS)} (nitrous oxide and peroxide have no property data here), or none for the heat flux alone"}
        if job["flow"] not in ("counter", "with"):
            return {"error": "flow: counter (in at the nozzle's end, as most engines) or with (in at the injector's end)"}
        low = [k for k in ("coolant_in_K", "coolant_in_bar", "channels", "channel_width_mm", "channel_height_mm", "wall_mm") if not job[k] > 0]
        if low:
            return {"error": f"with a coolant, also give {', '.join(low)}"}
        if not job["coolant_kg_s"] and cool not in (str(job["fuel"]).lower(), str(job["oxidizer"]).lower()):
            return {"error": "coolant_kg_s: the coolant's flow (left out, it is all of the fuel's or the oxidiser's when the coolant is that)"}
        for s in st:
            n, w, _ = (s.setdefault(k, job[k]) for k in ("channels", "channel_width_mm", "channel_height_mm"))
            if min(n, w, _) <= 0 or n * w >= 0.98 * 2 * math.pi * s["r_mm"]:
                return {"error": f"{n:.0f} channels {w:g} mm wide do not fit around a radius of {s['r_mm']:g} mm"}
    elif not 100 <= job["wall_K"] <= 3000:
        return {"error": "wall_K: the wall temperature the heat flux is wanted at, 100 to 3000 K"}
    from . import rocket
    gas = rocket.run(dict(fuel=job["fuel"], oxidizer=job["oxidizer"], of=job["of"], pc_bar=job["pc_bar"], pa_bar=0, area_ratio=2,
                          fuel_water_pct=job["fuel_water_pct"], oxidizer_water_pct=job["oxidizer_water_pct"]))
    if "error" in gas:
        return gas
    c = gas["equilibrium"]["chamber"]
    job.update(coolant=cool, stations=st, gas=dict(T0_K=c["T_K"], cp=c["cp_J_kgK"], M=c["molecular_weight"], gamma_frozen=c["gamma_frozen"],
                                                  gamma=c["gamma_equilibrium"], cstar=gas["equilibrium"]["cstar_ms"]))
    uv = shutil.which("uv")
    if not uv:
        return {"error": "uv is not installed: see https://docs.astral.sh/uv/ (it fetches CoolProp)"}
    from .cfd import uv_python
    got = uv_python(uv, __file__, PKGS, job, 300, python="3.12")
    return got if "error" in got else report(job, got, gas)


KEYS = ("x_mm", "r_mm", "r_other_mm", "area_mm2", "mach", "channels", "channel_width_mm", "channel_height_mm")


def report(job, got, gas):
    find, pk = [f for f in gas["findings"] if f["id"] == "soot"], got["peak"]
    cool = got.get("coolant")
    if cool:
        T, lim = pk["wall_gas_side_K"], job["limit_K"]
        if cool.get("stopped"):
            find.append(dict(severity="safety", id="coolant_lost", what=cool["stopped"], fix="more coolant flow, a higher inlet pressure (over the "
                             "coolant's critical pressure), or less heat: a lower chamber pressure, film cooling"))
        if T > lim:
            find.append(dict(severity="safety", id="wall_hot", what=f"the wall reaches {T:.0f} K at x {pk['x_mm']:g} mm, over {job['wall']}'s {lim:.0f} K",
                             fix="more, narrower channels or faster coolant there (smaller height), a thinner wall, a copper alloy, film cooling, or a "
                                 "lower chamber pressure (the flux goes with its 0.8 power)"))
        elif T > 0.8 * lim:
            find.append(dict(severity="function", id="wall_margin", what=f"the wall reaches {T:.0f} K, within 20 % of {job['wall']}'s {lim:.0f} K, about this answer's own error",
                             fix="faster coolant at the hottest station, or a hot-fire measurement of the flux (gas_factor) before trusting it"))
        if cool["boiling_from_x_mm"] is not None:
            find.append(dict(severity="safety", id="boiling", what=f"the coolant is under its critical pressure and the channel's wall is over its boiling "
                             f"point (x {cool['boiling_from_x_mm']:g} mm): it boils on the wall, and past its critical heat flux, not worked out here, "
                             "the wall burns through", fix=f"an inlet pressure that keeps it over {cool['critical_bar']:.0f} bar, or a wall under the boiling point"))
        if cool["least_Re"] < 4000:
            find.append(dict(severity="function", id="laminar", what=f"the coolant's Reynolds number falls to {cool['least_Re']}: laminar or on the edge of it, "
                             "where it takes a fraction of the heat and this answer jumps with small changes", fix="faster coolant there (fewer or smaller "
                             "channels), or a warmer inlet if it is cold kerosene"))
        if job["coolant"] in COKING and cool["peak_channel_wall_K"] > COKING[job["coolant"]][0]:
            find.append(dict(severity="function", id="coking", what=f"the channel's wall reaches {cool['peak_channel_wall_K']:.0f} K: {COKING[job['coolant']][1]} "
                             f"({COKING_SOURCE})", fix="a cooler channel wall: faster coolant, more fin area; and low-sulfur fuel, as 1 ppm of sulfur "
                             "corrodes copper channels"))
        if not cool.get("stopped") and cool["out_bar"] < 1.2 * job["pc_bar"] and job["coolant"] in (job["fuel"], job["oxidizer"]):
            find.append(dict(severity="function", id="low_outlet", what=f"it leaves at {cool['out_bar']:.1f} bar: under 1.2 x the chamber's {job['pc_bar']:g}, "
                             "too little for the injector's own drop", fix="a higher inlet pressure, or taller channels away from the throat"))
    elif got["peak"]["q_MW_m2"] > 1 and job["wall_K"] >= job["limit_K"]:
        find.append(dict(severity="improve", id="wall_assumed_hot", what=f"the flux is worked out at a wall of {job['wall_K']:.0f} K, over {job['wall']}'s "
                         f"{job['limit_K']:.0f} K: a cooler wall takes more", fix="set wall_K to the hottest the wall may run"))
    notes = [f"Bartz's equation reads high as a rule: over seven measured sets the throat's flux was {BAND['throat'][0]} x it (90 % of chambers "
             f"{BAND['throat'][1]} to {BAND['throat'][2]}) and the chamber's {BAND['chamber'][0]} x ({BAND['chamber'][1]} to {BAND['chamber'][2]}); "
             "range_MW_m2 carries that. Near the injector the real flux can be several times higher or lower. Set gas_factor from a hot-fire test of this engine.",
             "Left out: film cooling, radiation (a few % with hydrogen, more with soot), soot's insulation, the throat's curvature, heat along the "
             "wall, the manifolds' pressure loss (out_head_bar, the coolant's velocity head at the outlet, is about what a plain one wastes), and the wall's thermal stress and fatigue life.",
             f"Wall: {job['wall_source']}."]
    if cool:
        notes.append("The wall's temperature against fired chambers with the flux known: methane 4 to 49 % too hot (19 % on average), hydrogen -21 to +15 %, "
                     "too cold in channels 30 times taller than wide. Kerosene, alcohols, oxygen and water were not compared.")
    if job["coolant"] == "isopropanol":
        notes.append("est: isopropanol is not in CoolProp; its properties are a table from thermo's correlations (fluids/isopropanol.json), "
                     "liquid only, to 483 K (0.95 of its critical temperature). A run that heats it past that stops and says so.")
    if job["coolant"] in ("rp1", "jet_a"):
        notes.append("Kerosene is taken as n-dodecane (est): its heat capacity and viscosity are close, its critical pressure 18 bar.")
    return dict(got, findings=find, notes=notes)


# ---------------------------------------------------------------------------------------- below: run under uv only
def study(job):
    import numpy as np

    g, pc = job["gas"], job["pc_bar"] * 1e5
    T0, cstar = g["T0_K"] * job["cstar_eff"] ** 2, g["cstar"] * job["cstar_eff"]
    Pr = 4 * g["gamma_frozen"] / (9 * g["gamma_frozen"] - 5)
    mu = 1.184e-7 * g["M"] ** 0.5 * T0 ** 0.6                          # Bartz's 46.6e-10 M^0.5 T^0.6 lb/(in s), T in R
    gam = g["gamma"]
    st = job["stations"]

    def area(s):
        if "area_mm2" in s:
            return s["area_mm2"]
        return math.pi * abs(s["r_mm"] ** 2 - s.get("r_other_mm", 0.0) ** 2)
    At = job["throat_area_mm2"] or min((area(s) for s in st if "mach" not in s), default=0)
    if not At:
        return {"error": "throat_area_mm2: needed when every station is given by its mach"}
    ratio = lambda M: (2 / (gam + 1) * (1 + (gam - 1) / 2 * M * M)) ** ((gam + 1) / (2 * (gam - 1))) / M
    A = [At * ratio(s["mach"]) if "mach" in s else area(s) for s in st]
    if min(A) < 0.999 * At:
        return {"error": f"a station's flow area ({min(A):.4g} mm2) is under the throat's ({At:.4g} mm2)"}
    throat = min(range(len(st)), key=lambda i: A[i])

    def mach(a, sub):
        lo, hi = (1e-6, 1.0) if sub else (1.0, 60.0)
        for _ in range(80):
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if (ratio(mid) > a) == sub else (lo, mid)
        return (lo + hi) / 2
    D = []
    for s, a in zip(st, A):                                            # twice the gas's thickness, or a round bore's diameter
        ring = "r_other_mm" in s and s["r_other_mm"] > 0
        D.append(2 * abs(s["r_mm"] - s["r_other_mm"]) if ring else a / (math.pi * s["r_mm"]) if "mach" in s or "area_mm2" in s else 2 * s["r_mm"])
    M = [s.get("mach") or mach(max(1.0, a / At), i < throat) for i, (s, a) in enumerate(zip(st, A))]
    # cells between the stations, at most 1/150 of the length each
    x, r = ([s[k] for s in st] for k in ("x_mm", "r_mm"))
    xs = sorted({round(float(v), 9) for a, b in zip(x, x[1:]) for v in np.linspace(a, b, 1 + max(1, math.ceil((b - a) / (x[-1] - x[0]) * 150)))})
    at = lambda y: np.interp(xs, x, y)
    R, AA, DD = at(r) / 1000, at(A), at(D) / 1000
    MM = np.array([mach(max(1.0, a / At), v < x[throat]) if not any("mach" in s for s in st) else m for v, a, m in zip(xs, AA, at(M))])

    def film(i, Tw):
        """The gas's coefficient at a wall temperature, and the temperature an uncooled wall would reach."""
        w = 1 + (gam - 1) / 2 * MM[i] ** 2
        s = 1 / ((0.5 * Tw / T0 * w + 0.5) ** 0.68 * w ** 0.12)
        h = 0.026 / DD[i] ** 0.2 * mu ** 0.2 * g["cp"] / Pr ** 0.6 * (pc / cstar * At / AA[i]) ** 0.8 * s * job["gas_factor"]
        return h, T0 * (1 + Pr ** (1 / 3) * (w - 1)) / w

    flow = pc / cstar * At * 1e-6
    out = dict(gas=dict(flame_T_K=round(T0, 1), cstar_ms=round(cstar, 1), flow_kg_s=round(flow, 5), fuel_kg_s=round(flow / (1 + job["of"]), 5),
                        oxidizer_kg_s=round(flow * job["of"] / (1 + job["of"]), 5), throat_area_mm2=round(At, 3), throat_x_mm=x[throat]))
    rows = []

    def row(i, Tw, h, q):
        lo, hi = BAND["throat" if AA[i] <= 1.2 * At else "chamber"][1:]
        rows.append(dict(x_mm=round(xs[i], 4), r_mm=round(float(R[i]) * 1000, 4), mach=round(float(MM[i]), 3), h_W_m2K=round(float(h), 1), q_MW_m2=round(q / 1e6, 4),
                         **({} if job["gas_factor"] != 1 else dict(range_MW_m2=[round(q * lo / 1e6, 3), round(q * hi / 1e6, 3)])), wall_gas_side_K=round(float(Tw), 1)))
        return rows[-1]
    slant = [0.0] + [math.hypot((xs[i + 1] - xs[i]) / 1000, R[i + 1] - R[i]) for i in range(len(xs) - 1)]
    if not job["coolant"]:
        heat = 0.0
        for i in range(len(xs)):
            h, Taw = film(i, job["wall_K"])
            row(i, job["wall_K"], h, h * (Taw - job["wall_K"]))
            if i:
                heat += (rows[i]["q_MW_m2"] + rows[i - 1]["q_MW_m2"]) / 2 * 1e6 * math.pi * (R[i] + R[i - 1]) * slant[i]
    else:
        heat = cooled(job, out, rows, row, film, flow, xs, R, slant, np)
        if isinstance(heat, dict):
            return heat
    out["total_heat_kW"] = round(heat / 1000, 3)
    out["peak"] = max(rows, key=lambda r: (r["wall_gas_side_K"] if job["coolant"] else r["q_MW_m2"], r["q_MW_m2"]))
    out["peak_flux"] = max(rows, key=lambda r: r["q_MW_m2"])
    out["wall"] = dict(material=job["wall"], limit_K=job["limit_K"])
    out["stations"] = [rows[i] for i in sorted({min(range(len(rows)), key=lambda j: abs(rows[j]["x_mm"] - v)) for v in np.linspace(xs[0], xs[-1], 25)}
                                               | {min(range(len(rows)), key=lambda j: abs(rows[j]["x_mm"] - x[throat]))})]
    return out


class Table:
    """A liquid from a table in fluids/ (T by P), answering the few questions cooled() asks CoolProp's AbstractState. Past the
    table's hottest, or where the pressure is under the boiling pressure, it raises ValueError as CoolProp does out of range;
    given an enthalpy at a pressure under the boiling pressure it reports a quality of 0.5: boiling."""
    def __init__(self, file):
        import numpy as np
        d = json.loads((Path(__file__).parent / "fluids" / file).read_text())
        self.np, self.d = np, d
        self.t, self.p = np.array(d["T_K"]), np.array(d["P_bar"]) * 1e5
        self.h, self.ps, self.cp = np.array(d["h_J_kg"]), np.array(d["psat_Pa"]), np.array(d["cp_J_kgK"])
        self.grid = {q: np.array(d[q]) for q in ("rho_kg_m3", "mu_Pa_s", "k_W_mK")}
        self._T, self._p, self._q = self.t[0], self.p[0], -1.0

    def _at(self, q):                                  # read at (T, p): along T in each pressure's column, then along p
        np = self.np
        col = [np.interp(self._T, self.t, self.grid[q][:, j]) for j in range(len(self.p))]
        return float(np.interp(min(max(self._p, self.p[0]), self.p[-1]), self.p, col))

    def update(self, kind, a, b):
        from CoolProp.CoolProp import PT_INPUTS, HmassP_INPUTS, PQ_INPUTS
        np = self.np
        if kind == PT_INPUTS:
            p, T = a, b
            if not self.t[0] <= T <= self.t[-1]:
                raise ValueError(f"the table holds {self.t[0]:.0f} to {self.t[-1]:.0f} K, liquid only")
            if p < np.interp(T, self.t, self.ps):
                raise ValueError(f"at {p / 1e5:.3g} bar it boils below {T:.0f} K: the table holds the liquid only")
            self._T, self._p, self._q = T, p, -1.0
        elif kind == HmassP_INPUTS:
            h, p = a, b
            if not self.h[0] <= h <= self.h[-1]:
                raise ValueError(f"the table holds {self.t[0]:.0f} to {self.t[-1]:.0f} K, liquid only")
            T = float(np.interp(h, self.h, self.t))
            boils = p < np.interp(T, self.t, self.ps)
            self._T, self._p, self._q = (float(np.interp(p, self.ps, self.t)) if boils else T), p, (0.5 if boils else -1.0)
        elif kind == PQ_INPUTS:
            self._p, self._q = a, b
            self._T = float(np.interp(a, self.ps, self.t))     # past the table's hottest it reads the hottest: nothing boils inside it
        else:
            raise ValueError("Table answers PT, HmassP and PQ only")

    T = lambda self: self._T
    Q = lambda self: self._q
    hmass = lambda self: float(self.np.interp(self._T, self.t, self.h))
    cpmass = lambda self: float(self.np.interp(self._T, self.t, self.cp))
    rhomass = lambda self: self._at("rho_kg_m3")
    viscosity = lambda self: self._at("mu_Pa_s")
    conductivity = lambda self: self._at("k_W_mK")
    Tmin = lambda self: float(self.t[0])
    Tmax = lambda self: float(self.t[-1])
    p_critical = lambda self: self.d["p_crit_Pa"]
    T_critical = lambda self: self.d["T_crit_K"]
    rhomass_critical = lambda self: self.d["rho_crit_kg_m3"]


def cooled(job, out, rows, row, film, flow, xs, R, slant, np):
    """Marches the coolant from its inlet, balancing gas, wall and coolant at each cell; returns the heat in W."""
    from CoolProp.CoolProp import AbstractState, PT_INPUTS, HmassP_INPUTS, PQ_INPUTS
    name = job["coolant"]
    share = job["coolant_kg_s"] or flow * (1 if name == job["fuel"] else job["of"]) / (1 + job["of"])
    t, rough = job["wall_mm"] / 1e3, job["roughness_um"] / 1e6
    st = job["stations"]
    held = [max((k for k in range(len(st)) if st[k]["x_mm"] <= x + 1e-9), default=0) for x in xs]
    chan = [(int(st[k]["channels"]), st[k]["channel_width_mm"] / 1e3, st[k]["channel_height_mm"] / 1e3) for k in held]
    Tk, kk = zip(*job["k_table"])
    k_wall = lambda T: float(np.interp(T, Tk, kk))
    s, probe = (Table(FLUIDS[name]), Table(FLUIDS[name])) if FLUIDS[name].endswith(".json") else (AbstractState("HEOS", FLUIDS[name]), AbstractState("HEOS", FLUIDS[name]))
    p_crit, T_crit = s.p_critical(), s.T_critical()
    T, p = job["coolant_in_K"], job["coolant_in_bar"] * 1e5
    try:
        if not s.Tmin() <= T <= s.Tmax():
            raise ValueError(f"it holds from {s.Tmin():.0f} to {s.Tmax():.0f} K")
        s.update(PT_INPUTS, p, T)
        h_b = s.hmass()
        s.viscosity(), s.conductivity()
    except ValueError as e:
        return {"error": f"the coolant at {T:g} K and {p / 1e5:g} bar is outside its property data: {e}"}
    order = list(range(len(xs)))[::1 if job["flow"] == "with" else -1]
    grid = [0.0] + [1.0 * 1.08 ** k for k in range(96)]                # K over the bulk: fine near it, to over 1600
    ridge_p, ridge_T = np.geomspace(1.001 * p_crit, max(p, 1.01 * p_crit), 12), []     # where the specific heat peaks, by pressure
    for pr in ridge_p:
        best = (0.0, T_crit)
        for T_ in np.linspace(T_crit, 2 * T_crit, 120):
            try:
                probe.update(PT_INPUTS, float(pr), float(T_))
                best = max(best, (probe.cpmass(), float(T_)))
            except ValueError:
                break
        ridge_T.append(best[1])
    heat, run_m, boil, channel_peak, fastest, least_Re = 0.0, 0.0, None, 0.0, 0.0, math.inf
    cells, stopped, side = {}, None, -1 if st[0].get("r_other_mm", 0) > st[0]["r_mm"] or any("mach" in q for q in st) else 1
    for i in order:
        n, w, H = chan[i]
        Dh, G = 2 * w * H / (w + H), share / (n * w * H)
        rho, Tb = s.rhomass(), s.T()
        mu, k, Pr = s.viscosity(), s.conductivity(), s.cpmass() * s.viscosity() / s.conductivity()
        Re = G * Dh / mu
        f = 64 / Re if Re < 2300 else (-1.8 * math.log10((rough / Dh / 3.7) ** 1.11 + 6.9 / Re)) ** -2
        gasish = Tb > T_crit or (p < p_crit and rho < s.rhomass_critical() / 2)
        Ts = None
        if p < p_crit and not gasish:
            probe.update(PQ_INPUTS, p, 0)
            Ts = probe.T()
        # enthalpy and density from the bulk's temperature up: held at the boiling point, carried on as a gas past the fluid's data
        table = [(Tb, s.hmass(), rho)]
        for d in grid[1:]:
            T0, h0, r0 = table[-1]
            try:
                if Ts and Tb + d >= Ts:
                    break
                probe.update(PT_INPUTS, p, Tb + d)
                table.append((Tb + d, probe.hmass(), probe.rhomass()))
            except ValueError:
                up = (h0 - table[-2][1]) / (T0 - table[-2][0]) if len(table) > 1 else s.cpmass()
                table.append((Tb + d, h0 + up * (Tb + d - T0), r0 * T0 / (Tb + d)))
        at_T, at_h, at_rho = zip(*table)
        Tpc = Ts or (float(np.interp(p, ridge_p, ridge_T)) if p > p_crit else T_crit)

        def coolant(Tw):
            if Re < 2300:
                return 4.36 * k / Dh
            Tf = min(max(Tw, Tb + 0.5), at_T[-1]) if len(at_T) > 1 else Tb
            cp_ = (float(np.interp(Tf, at_T, at_h)) - at_h[0]) / (Tf - Tb) if Tf > Tb else Pr * k / mu
            e = 0.4
            if Tf > Tpc and Tb < 1.2 * Tpc:
                e += 0.2 * (Tf / Tpc - 1) * (1 - 5 * max(0.0, Tb / Tpc - 1))
            Nu = 0.0183 * Re ** 0.82 * Pr ** 0.5 if Re >= 1e4 else f / 8 * (Re - 1000) * Pr / (1 + 12.7 * math.sqrt(f / 8) * (Pr ** (2 / 3) - 1))
            return max(4.36, Nu * (float(np.interp(Tf, at_T, at_rho)) / rho) ** 0.3 * (cp_ * mu / k / Pr) ** e) * k / Dh
        rib = 2 * math.pi * (R[i] + side * (t + H / 2)) / n - w         # the land between two channels, at mid height

        def balance(Tg):
            h, Taw = film(i, Tg)
            q = h * (Taw - Tg)
            Tc = Tg
            for _ in range(4):
                Tc = Tg - q * t / k_wall((Tg + Tc) / 2)
            hc = coolant(Tc)
            m = math.sqrt(2 * hc / (k_wall(Tc) * rib))
            took = hc * n * (w + 2 * H * math.tanh(m * H) / (m * H)) / (2 * math.pi * R[i]) * (Tc - Tb)
            return took - q, h, q, Tc, hc
        if rib <= 0:
            return {"error": f"no land is left between the channels at x {xs[i]:g} mm, radius {R[i] * 1000:g} mm"}
        # the coolest balance: a hot channel thins the coolant on its wall, so a second, far hotter one can exist above it
        top = film(i, Tb)[1]
        steps = [Tb + (top - Tb) * (q / 80) ** 1.5 for q in range(81)]
        hi = next((T for T in steps[1:] if balance(T)[0] >= 0), top)
        lo = max((T for T in steps if T < hi), default=Tb)
        for _ in range(40):
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if balance(mid)[0] < 0 else (lo, mid)
        _, h, q, Tc, hc = balance(hi)
        cells[i] = (hi, h, q, dict(channel_wall_K=round(Tc, 1), coolant_K=round(Tb, 2), coolant_bar=round(p / 1e5, 3), coolant_ms=round(G / rho, 1),
                                   coolant_h_W_m2K=round(hc, 0), coolant_Re=round(Re)))
        channel_peak, fastest, least_Re = max(channel_peak, Tc), max(fastest, G / rho), min(least_Re, Re)
        if Ts and Tc > Ts and boil is None:
            boil = round(xs[i], 3)
        if i != order[-1]:                                             # on to the next cell: heat in, friction and acceleration out
            j = i + (1 if job["flow"] == "with" else -1)
            ds = slant[max(i, j)]
            dq = q * 2 * math.pi * (R[i] + R[j]) / 2 * ds
            heat, run_m, h_b = heat + dq, run_m + ds, h_b + dq / share
            p_new = p - f * ds / Dh * G * G / (2 * rho)
            try:
                s.update(HmassP_INPUTS, h_b, p_new)
                nj, wj, Hj = chan[j]
                G2 = share / (nj * wj * Hj)
                p_new -= G2 * G2 / s.rhomass() / 2 - G * G / rho / 2 + (G * G + G2 * G2) / 4 * (1 / s.rhomass() - 1 / rho)
                s.update(HmassP_INPUTS, h_b, p_new)
                if p_new < p_crit and 0 < s.Q() < 1:
                    stopped = f"the coolant itself starts to boil at x {xs[j]:g} mm ({s.T():.0f} K, {p_new / 1e5:.1f} bar): past there this has no answer"
                s.viscosity()
            except ValueError:
                stopped = stopped or (f"the coolant's pressure runs out at x {xs[j]:g} mm" if p_new <= 0 else
                                      f"the coolant leaves its property data at x {xs[j]:g} mm")
            if stopped:
                break
            p = p_new
    for i in sorted(cells):
        Tg, h, q, extra = cells[i]
        row(i, Tg, h, q).update(extra)
    out["coolant"] = dict(fluid=FLUIDS[name], flow_kg_s=round(share, 5), in_K=job["coolant_in_K"], in_bar=job["coolant_in_bar"], out_K=round(s.T(), 2) if not stopped else None,
                          out_bar=round(p / 1e5, 3) if not stopped else None, drop_bar=round(job["coolant_in_bar"] - p / 1e5, 3) if not stopped else None,
                          out_head_bar=round(G * G / s.rhomass() / 2e5, 3) if not stopped else None, fastest_ms=round(fastest, 1), least_Re=round(least_Re), peak_channel_wall_K=round(channel_peak, 1), boiling_from_x_mm=boil, critical_bar=round(p_crit / 1e5, 2),
                          **(dict(stopped=stopped) if stopped else {}))
    return heat


if __name__ == "__main__":
    print(json.dumps(study(json.loads(sys.stdin.read()))))
