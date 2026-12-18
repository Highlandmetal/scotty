"""A plug (aerospike) nozzle: its contour, annular or linear, and its thrust with altitude beside a bell of the same area
ratio. In this process, no install beyond numpy; with propellants given, the gas comes from rocket.py (Cantera).

The contour is Angelino's approximate method (G. Angelino, AIAA Journal 2 (10), 1964): the gas leaves a sonic throat
at the lip turned inward by the whole Prandtl-Meyer angle and fans out around the lip, each Mach line straight and
carrying one pressure. Continuity through the fan's line at Mach M gives the plug's radius there:

    Re^2 - r^2 = At eps(M) M sin(a) / pi  (annular),   h - y = (At / w) eps(M) M sin(a)  (linear),   a = mu(M) + nu(Me) - nu(M)

Thrust follows from momentum. Down to the design ambient pressure the gas leaves at the ambient pressure, turned back to
the axis by the plug: the thrust of an ideal nozzle matched to every altitude. Under it the plug has no more surface to
expand on, and the thrust is the design nozzle's. Cutting the plug loses the pressure its missing tip would have
carried over that on the flat base, taken at the ambient pressure, or at the design exit pressure once the ambient is
under that (a closed wake): the low side.
"""
from __future__ import annotations

import math

import numpy as np

G0 = 9.80665
DEFAULTS = dict(shape="annular", gamma=0.0, cstar_ms=0.0, pc_bar=0.0, area_ratio=0.0, pressure_ratio=0.0, design_alt_m=None, thrust_N=0.0,
                thrust_alt_m=0.0, throat_area_mm2=0.0, width_mm=0.0, keep_pct=100.0, cf_eff=1.0, altitudes_m=None, points=40,
                fuel=None, oxidizer=None, of=0.0, fuel_water_pct=0.0, oxidizer_water_pct=0.0, cstar_eff=1.0)
LAYERS = [(0, 288.15, -0.0065), (11000, 216.65, 0.0), (20000, 216.65, 0.001), (32000, 228.65, 0.0028), (47000, 270.65, 0.0),
          (51000, 270.65, -0.0028), (71000, 214.65, -0.002)]      # the 1976 standard atmosphere's


def ambient(alt_m):
    """The standard atmosphere's pressure in bar (geopotential height); over 84 km it is taken as vacuum."""
    if alt_m > 84000:
        return 0.0
    p = 1.01325
    for i, (h, T, a) in enumerate(LAYERS):
        top = min(alt_m, LAYERS[i + 1][0] if i + 1 < len(LAYERS) else 84000)
        if top <= h:
            break
        p *= math.exp(-0.0341632 * (top - h) / T) if not a else (1 + a * (top - h) / T) ** (-0.0341632 / a)
    return p


def nu(M, g):
    k = math.sqrt((g + 1) / (g - 1))
    return k * np.arctan(np.sqrt(np.maximum(M * M - 1, 0)) / k) - np.arctan(np.sqrt(np.maximum(M * M - 1, 0)))


def eps(M, g):
    return (2 / (g + 1) * (1 + (g - 1) / 2 * M * M)) ** ((g + 1) / (2 * (g - 1))) / M


def p_ratio(M, g):
    return (1 + (g - 1) / 2 * M * M) ** (-g / (g - 1))


def mach_of(pr, g):
    """The Mach number whose total over static pressure is pr."""
    return math.sqrt(2 / (g - 1) * (pr ** ((g - 1) / g) - 1))


def solve(f, lo, hi):
    """f rises through 0 between lo and hi."""
    for _ in range(200):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if f(mid) < 0 else (lo, mid)
    return (lo + hi) / 2


def contour(g, Me, linear=False, n=2000):
    """The plug in units of the lip's radius (annular) or the lip's height over the plug's axis (linear), x from the lip
    along the axis: arrays of M, x and r, from the throat to the tip."""
    M = np.linspace(1.0, Me, n)
    a = np.arcsin(1 / M) + nu(Me, g) - nu(M, g)
    drop = eps(M, g) * M * np.sin(a) / eps(Me, g)                       # its share of the exit's area: 1 at the tip
    r = 1 - drop if linear else np.sqrt(np.maximum(1 - drop, 0))
    return M, (1 - r) / np.tan(a), r


def bell(g, Me, npr):
    """An ideal bell of the same area ratio: its thrust coefficient at pc / pa = npr, and whether its flow separates (the
    wall's pressure under 0.4 x the ambient, Summerfield's rule; the thrust is then the nozzle's up to there)."""
    pa, pe, e = (1 / npr if npr else 0.0), p_ratio(Me, g), eps(Me, g)
    cut = pe < 0.4 * pa
    if cut:
        M = max(1.0, mach_of(1 / min(0.4 * pa, p_ratio(1.0, g)), g))
        pe, e = p_ratio(M, g), eps(M, g)
    return ideal(g, pe) + (pe - pa) * e, bool(cut)


def ideal(g, pe):
    return math.sqrt(2 * g * g / (g - 1) * (2 / (g + 1)) ** ((g + 1) / (g - 1)) * (1 - pe ** ((g - 1) / g)))


def thrust(g, Me, M, r, n, npr, linear=False):
    """The plug's thrust coefficient at pc / pa = npr (0: vacuum), cut after the contour's first n points: ideal, less what
    the missing tip carried over the base's pressure."""
    pa, pe, e = (1 / npr if npr else 0.0), float(p_ratio(Me, g)), float(eps(Me, g))
    out = max(pa, pe)
    p = np.maximum(p_ratio(M[n - 1:], g), out) - out
    area = e * (r[n - 1:] if linear else r[n - 1:] ** 2)                 # over the throat's
    return ideal(g, out) + (out - pa) * e - float(np.sum((p[1:] + p[:-1]) / 2 * -np.diff(area)))


def run(spec: dict) -> dict:
    job = dict(DEFAULTS, **{k: v for k, v in spec.items() if v is not None})
    try:
        for k in DEFAULTS:
            if k not in ("shape", "fuel", "oxidizer", "altitudes_m", "design_alt_m"):
                job[k] = float(job[k])
        alts = [float(a) for a in (job["altitudes_m"] or [0, 2000, 5000, 10000, 15000, 20000, 30000, 100000])]
        alt_d = None if job["design_alt_m"] is None else float(job["design_alt_m"])
    except (TypeError, ValueError):
        return {"error": "the settings are numbers, altitudes_m a list of them"}
    if not all(math.isfinite(v) for v in [*alts, alt_d or 0.0, *(v for v in job.values() if isinstance(v, float))]):
        return {"error": "the settings are finite numbers"}
    linear = job["shape"] == "linear"
    if job["shape"] not in ("annular", "linear"):
        return {"error": "shape: annular or linear"}
    if not 0.5 <= job["pc_bar"] <= 500:
        return {"error": "pc_bar: the chamber pressure, 0.5 to 500 bar"}
    if not 5 <= job["keep_pct"] <= 100 or not 0 < job["cf_eff"] <= 1 or not 0 < job["cstar_eff"] <= 1 or not 5 <= job["points"] <= 400:
        return {"error": "keep_pct 5 to 100 (the share of the full plug's length kept), cf_eff and cstar_eff over 0 to 1, points 5 to 400"}
    if any(a < 0 for a in [*alts, alt_d or 0, job["thrust_alt_m"]]) or len(alts) > 100:
        return {"error": "altitudes are 0 or more, at most 100 of them"}
    if sum(map(bool, (job["area_ratio"], job["pressure_ratio"], alt_d is not None))) != 1:
        return {"error": "the design point by one of area_ratio (exit over throat), pressure_ratio (pc over the ambient pressure it is "
                         "designed for) or design_alt_m"}
    if bool(job["thrust_N"] > 0) == bool(job["throat_area_mm2"] > 0):
        return {"error": "its size by one of thrust_N (at thrust_alt_m, 0 unless given) or throat_area_mm2"}
    if any(job["pc_bar"] < 2 * ambient(a) for a in [*alts, job["thrust_alt_m"]]):
        return {"error": "pc_bar is under twice the ambient pressure at one of the altitudes: the throat would not choke there"}
    if linear and not job["width_mm"] > 0:
        return {"error": "width_mm: the linear plug's width"}
    pr = job["pressure_ratio"]
    if alt_d is not None:
        if not ambient(alt_d) > 0:
            return {"error": "design_alt_m: up to 84000 (there is no pressure to expand to above)"}
        pr = job["pc_bar"] / ambient(alt_d)
    if (pr and not 3 <= pr <= 1e5) or (job["area_ratio"] and not 1.1 <= job["area_ratio"] <= 1000):
        return {"error": f"the design point is out of range: pressure ratio 3 to 100000{f' (it is {pr:.3g})' if pr else ''}, area ratio 1.1 to 1000"}
    gas = None
    if job["fuel"] or job["oxidizer"]:
        from . import rocket
        gas = rocket.run(dict(fuel=job["fuel"], oxidizer=job["oxidizer"], of=job["of"], pc_bar=job["pc_bar"], pa_bar=0, area_ratio=job["area_ratio"],
                              pe_bar=job["pc_bar"] / pr if pr else 0, fuel_water_pct=job["fuel_water_pct"], oxidizer_water_pct=job["oxidizer_water_pct"]))
        if "error" in gas:
            return gas
        q = gas["equilibrium"]
        pr, er = job["pc_bar"] / q["exit"]["p_bar"], q["area_ratio"]
        # one constant gamma for the method: the one whose expansion has the burnt gas's own area ratio at its pressure ratio
        g = solve(lambda g: er - eps(mach_of(pr, g), g), 1.02, 1.66)
        cstar = q["cstar_ms"] * job["cstar_eff"]
    else:
        g, cstar = job["gamma"], job["cstar_ms"] * job["cstar_eff"]
        if not 1.02 <= g <= 1.67:
            return {"error": "fuel, oxidizer and of (the gas is then worked out), or gamma (1.02 to 1.67) and, for Isp and flow, cstar_ms"}
    Me = mach_of(pr, g) if pr else solve(lambda M: eps(M, g) - job["area_ratio"], 1.0, 60.0)
    if nu(Me, g) > math.radians(120):
        return {"error": "the gas would turn more than 120 degrees at the lip: a smaller area ratio"}
    M, x, r = contour(g, Me, linear)
    # cut where its length from the throat's plug point is keep_pct of the full one's
    n = len(x) if job["keep_pct"] >= 100 else max(2, int(np.searchsorted(x, x[0] + (x[-1] - x[0]) * job["keep_pct"] / 100)))
    cf = lambda npr, n=n: thrust(g, Me, M, r, n, npr, linear)
    pc = job["pc_bar"] * 1e5
    npr = lambda alt: job["pc_bar"] / ambient(alt) if ambient(alt) else 0.0
    if job["thrust_N"]:
        cf0 = cf(npr(job["thrust_alt_m"])) * job["cf_eff"]
        At = job["thrust_N"] / (cf0 * pc)
    else:
        At = job["throat_area_mm2"] * 1e-6
    Ae = At * eps(Me, g)
    R = Ae / (job["width_mm"] / 1000) if linear else math.sqrt(Ae / math.pi)          # the lip's height or radius
    gap = math.hypot(x[0], 1 - r[0]) * R
    rows = []
    for a in alts:
        t, (cb, sep) = cf(npr(a)), bell(g, Me, npr(a))
        F = t * job["cf_eff"] * pc * At
        rows.append(dict(alt_m=a, pa_bar=round(ambient(a), 5), cf=round(t * job["cf_eff"], 4), thrust_N=round(F, 2),
                         isp_s=round(t * job["cf_eff"] * cstar / G0, 2) if cstar else None,
                         bell_cf=round(cb * job["cf_eff"], 4), bell_separated=sep, gain_over_bell_pct=round(100 * (t / cb - 1), 2)))
    pick = np.unique(np.linspace(0, n - 1, int(job["points"])).round().astype(int))
    mm = R * 1000
    out = dict(shape=job["shape"], gamma=round(g, 4), design=dict(pressure_ratio=round(1 / float(p_ratio(Me, g)), 3), exit_mach=round(Me, 4),
               area_ratio=round(float(eps(Me, g)), 4), throat_angle_deg=round(math.degrees(nu(Me, g)), 3), cf=round(cf(1 / float(p_ratio(Me, g))) * job["cf_eff"], 4)),
               size=dict({"lip_height_mm" if linear else "lip_radius_mm": round(mm, 4)}, throat_area_mm2=round(At * 1e6, 3), throat_gap_mm=round(gap * 1000, 4),
                         thrust_pct_per_0_05mm_of_gap=round(5 / (gap * 1000), 2), full_length_mm=round(float(x[-1]) * mm, 3),
                         length_mm=round(float(x[n - 1]) * mm, 3), base_mm=round(float(r[n - 1]) * mm, 4),
                         flow_kg_s=round(pc * At / cstar, 5) if cstar else None),
               contour=[dict(x_mm=round(float(x[i]) * mm, 4), **{"y_mm" if linear else "r_mm": round(float(r[i]) * mm, 4)}, mach=round(float(M[i]), 4),
                             p_bar=round(float(p_ratio(M[i], g)) * job["pc_bar"], 5)) for i in pick],
               altitude=rows, truncation=dict(keep_pct=job["keep_pct"], vacuum_thrust_lost_pct=round(100 * (1 - cf(0.0) / cf(0.0, len(x))), 2)))
    if gas:
        out["gas"] = dict(fuel=gas["fuel"], oxidizer=gas["oxidizer"], of=gas["of"], chamber_T_K=gas["equilibrium"]["chamber"]["T_K"], cstar_ms=round(cstar, 1))
    return dict(out, findings=list((gas or {}).get("findings", [])) + report(job, out, linear), notes=NOTES + ([LINEAR] if linear else []))


NOTES = ["x is from the lip along the axis; the plug starts upstream of the lip (x under 0) at the throat's inner edge. The throat is the "
         "straight gap from the lip to the contour's first point, at right angles to the flow.",
         "Ideal gas at one gamma, no friction, mixing or chamber loss: a measured or CFD plug gives 2 to 5 % less; put it in cf_eff.",
         "Still air outside: in flight from about Mach 0.7 to 1.5 the slipstream lowers the pressure on the plug, and the gain over a bell "
         "shrinks or goes.",
         "The bell beside it is ideal and the same area ratio; past its separation (wall under 0.4 x ambient) it keeps the thrust up to there."]
LINEAR = "Linear: no end losses (the flow spilling past open ends without side fences), and one side of the plug only: double it for two."


def report(job, out, linear):
    find, s = [], out["size"]
    if s["throat_gap_mm"] < 1.0:
        find.append(dict(severity="function", id="thin_gap", what=f"the throat gap is {s['throat_gap_mm']:.2f} mm: 0.05 mm of error, print roughness or "
                         f"the plug growing hot changes the thrust by {s['thrust_pct_per_0_05mm_of_gap']:.0f} %",
                         fix="more thrust, a lower chamber pressure, a smaller area ratio (a smaller lip for the same throat), or several round cells "
                         "around the plug in place of one ring"))
    if job["keep_pct"] > 60 and not linear:
        find.append(dict(severity="improve", id="long_plug", what=f"{job['keep_pct']:.0f} % of the full plug is kept: its thin tip is hard to cool or print",
                         fix="cut it at 20 to 40 % (keep_pct) and read what it costs in truncation (a full plug's last half carries little thrust)"))
    return find
