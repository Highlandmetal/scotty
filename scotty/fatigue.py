"""Fatigue of parts under a steady and an alternating stress, the stress-life way of Budynas and Nisbett, Shigley's
Mechanical Engineering Design, 10th ed. (2015), ch. 6: the material's endurance limit, cut by the Marin factors for the
surface (Table 6-2), size and kind of load, and reliability (Table 6-5); the mean stress by the modified Goodman line,
and for ductile metals also Gerber's; Langer's line for first-cycle yield; an S-N line through f x Sut at 1e3 cycles
and the endurance limit (Basquin's form, S = a N^b); and Miner's rule over a load spectrum.

Stresses come as numbers (MPa) or from stress_and_modes results: the peak von Mises away from the held faces, which is
unsigned, so a compressive mean reads as tensile (on the safe side). Materials come from materials.json or as given.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from statistics import NormalDist

from .fea import TABLE

KPSI = 6.894757                                          # MPa
# Table 6-2: ka = a Sut^b, Sut in MPa.
SURFACE = {"ground": (1.58, -0.085), "machined": (4.51, -0.265), "cold-drawn": (4.51, -0.265),
           "hot-rolled": (57.7, -0.718), "as-printed": (1.0, 0.0),   # a printed metal's endurance_MPa was measured with its skin
           "as-forged": (272.0, -0.995), "polished": (1.0, 0.0)}
LOADING = {"bending": 1.0, "axial": 0.85, "torsion": 0.59}   # kc (combined loads in von Mises: bending, 1)


def f_fraction(sut):
    """f, the fraction of Sut the S-N line reaches at 1e3 cycles: Shigley's Fig. 6-18, 0.9 under 70 kpsi, else a
    quadratic fit to the figure (est, within about 0.005 of it from 70 to 200 kpsi)."""
    x = sut / KPSI
    return 0.9 if x < 70 else max(0.76, 1.06 - 2.8e-3 * x + 6.9e-6 * x * x)


def material(m) -> dict | str:
    if isinstance(m, dict):
        if not {"uts_MPa", "yield_MPa"} <= set(m):
            return "a given material needs uts_MPa and yield_MPa (and endurance_MPa with endurance_cycles if known)"
        return dict({"kind": "metal", "name": "given"}, **m)
    if m not in TABLE:
        return f"no material called {m!r}: name one of {', '.join(TABLE)}, or give uts_MPa, yield_MPa"
    return dict(TABLE[m], name=m)


def stress(v, solid=None) -> float:
    """A stress in MPa: a number, a stress_and_modes result, or a run record's path."""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    if isinstance(v, str):
        v = json.loads(Path(v).expanduser().read_bytes())["result"]
    if solid is not None:
        v = next(s for s in v["solids"] if s["id"] == solid)
    return float(v["peak_away_MPa"]["von_mises"])


def marin(m, p, reliability) -> dict:
    metal = m["kind"] == "metal"
    sut, load = m["uts_MPa"], p.get("loading", "bending")
    a, b = SURFACE[p.get("surface", "as-printed" if m.get("prints") else "machined")] if metal else (1.0, 0.0)
    ka = min(1.0, a * sut ** b)
    if "diameter_mm" in p:                               # Eq. 6-24: a non-rotating round's 95 % stress area
        de = p["diameter_mm"] * (1 if p.get("rotating") else 0.370)
    elif "section_mm" in p:                              # Table 6-3: a rectangle h x b in non-rotating bending
        de = 0.808 * math.sqrt(p["section_mm"][0] * p["section_mm"][1])
    else:
        de = None
    if not metal or load == "axial" or de is None:
        kb = 1.0
    else:
        de = min(max(de, 2.79), 254)                     # Eq. 6-20's range
        kb = (de / 7.62) ** -0.107 if de <= 51 else 1.51 * de ** -0.157
    kc = LOADING[load] if metal else 1.0
    ke = 1 - 0.08 * NormalDist().inv_cdf(reliability) if reliability > 0.5 else 1.0     # Table 6-5
    return dict(ka=round(ka, 4), kb=round(kb, 4), kc=kc, ke=round(ke, 4), de_mm=de and round(de, 2))


def endurance(m) -> tuple[float, float, str]:
    """Se' (MPa), the cycles it holds at, and where it came from."""
    if m.get("endurance_MPa"):
        return m["endurance_MPa"], m.get("endurance_cycles") or 1e6, "materials table" if m["name"] != "given" else "given"
    sut = m["uts_MPa"]
    if m.get("prints"):                                  # the four measured with their skin on hold 0.13 to 0.16 of their UTS
        return 0.13 * sut, 1e6, "est: 0.13 x UTS, the least of the printed metals measured with their as-printed skin"
    if m["kind"] == "metal":
        return (0.5 * sut if sut <= 1400 else 700.0), 1e6, "est: 0.5 x Sut, capped at 700 MPa (Shigley Eq. 6-8)"
    return 0.25 * sut, 1e7, "est: 0.25 x UTS at 1e7 cycles (no published S-N for this form); measure it"


def cycles_to_failure(s_rev, a, b, se, ne, limit) -> float:
    """Cycles to failure at a fully reversed stress on S = a N^b; inf below an endurance limit."""
    if s_rev <= 0 or (limit and s_rev <= se):
        return math.inf
    return (s_rev / a) ** (1 / b)


def part(p, reliability, spectrum, vib, need_h) -> tuple[dict, list]:
    m = material(p.get("material"))
    if isinstance(m, str):
        raise ValueError(f"{p.get('id')}: {m}")
    sut, sy = m["uts_MPa"], m["yield_MPa"]
    kf = p.get("Kf", 1.0)
    sa = kf * stress(p["alt"], p.get("solid")) * p.get("alt_scale", 1.0)
    sm = kf * stress(p.get("mean", 0), p.get("solid")) * p.get("mean_scale", 1.0)
    k = marin(m, p, p.get("reliability", reliability))
    se0, ne, src = endurance(m)
    se = se0 * k["ka"] * k["kb"] * k["kc"] * k["ke"]
    f = m.get("f") or f_fraction(sut)
    b = math.log10(se / (f * sut)) / math.log10(ne / 1e3)       # through (1e3, f Sut) and (Ne, Se): Eq. 6-14, 6-15
    a = f * sut / 1e3 ** b
    limit = bool(m.get("endurance_limit", m["kind"] == "metal"))
    ductile = m["kind"] == "metal"

    def goodman(sa, sm):
        return se / sa if sm <= 0 else 1 / (sa / se + sm / sut)

    def gerber(sa, sm):
        if sm <= 0:
            return se / sa
        return 0.5 * (sut / sm) ** 2 * sa / se * (-1 + math.sqrt(1 + (2 * sm * se / (sut * sa)) ** 2))

    def life(sa, sm):                                    # Goodman's equivalent fully reversed stress on the S-N line
        return math.inf if sa <= 0 else (0 if sm >= sut else cycles_to_failure(sa / (1 - max(sm, 0) / sut), a, b, se, ne, limit))

    out = dict(id=p.get("id"), material=m["name"], uts_MPa=sut, yield_MPa=sy, endurance_MPa=round(se0, 1),
               endurance_cycles=ne, endurance_from=src, marin=k, Se_MPa=round(se, 2), alt_MPa=round(sa, 2),
               mean_MPa=round(sm, 2), Kf=kf, sn=dict(a_MPa=round(a, 1), b=round(b, 5), f=round(f, 4)))
    out["goodman_sf"] = round(goodman(sa, sm), 3) if sa > 0 else None
    if ductile and sa > 0:
        out["gerber_sf"] = round(gerber(sa, sm), 3)
    out["yield_sf"] = round(sy / max(sa + abs(sm), 1e-9), 3)    # Langer
    n = life(sa, sm)
    out["life_cycles"] = None if math.isinf(n) else round(n)
    if p.get("hz"):
        out["life_hours"] = None if math.isinf(n) else round(n / p["hz"] / 3600, 2)
    found = []
    if spectrum:
        rows, dmg, hours = [], 0.0, 0.0
        for blk in spectrum:
            if blk.get("parts") and p.get("id") not in blk["parts"]:
                continue
            hz = blk.get("hz")
            if blk.get("order"):
                if not vib:
                    raise ValueError(f"spectrum block {blk.get('name')}: an order needs vibration (vibration_check's result)")
                rpm = vib["full_rpm"] if blk.get("throttle") == "full" else sum(vib["bands"]["hover"]) / 2
                hz = vib["orders"][blk["order"]] * rpm / 60
            n_i = blk.get("cycles") or (blk.get("hours", 0) * 3600 * (hz or 0))
            if not n_i:
                raise ValueError(f"spectrum block {blk.get('name')}: give cycles, or hours with hz or an order")
            N_i = life(sa * blk.get("alt_scale", 1.0), sm * blk.get("mean_scale", 1.0))
            d = 0.0 if math.isinf(N_i) else n_i / max(N_i, 1)
            dmg += d
            hours += blk.get("hours", 0)
            rows.append(dict(name=blk.get("name") or blk.get("order"), hz=hz and round(hz, 2), cycles=round(n_i),
                             life_cycles=None if math.isinf(N_i) else round(N_i), damage=round(d, 6)))
        out["miner"] = dict(blocks=rows, damage=round(dmg, 6), repeats=None if not dmg else round(1 / dmg, 3),
                            life_hours=(round(hours / dmg, 1) if dmg else None) if hours else None)
        if dmg >= 1:
            found.append(dict(code="fatigue_spectrum_fails", level="function", where=p.get("id"),
                              msg=f"Miner's sum {dmg:.2f} over one pass of the spectrum: it cracks before the spectrum ends"))
        elif hours and need_h and hours / dmg < need_h:
            found.append(dict(code="fatigue_life_short", level="function", where=p.get("id"),
                              msg=f"{hours / dmg:.0f} h to a crack against the {need_h:g} h required"))
    sf = out.get("gerber_sf") or out["goodman_sf"]
    if out["yield_sf"] < 1:
        found.append(dict(code="fatigue_yields", level="function", where=p.get("id"),
                          msg=f"yields on the first cycle: max stress {sa + abs(sm):.0f} MPa against {sy:g} MPa"))
    if out["goodman_sf"] is not None and out["goodman_sf"] < 1 and not spectrum:
        found.append(dict(code="fatigue_finite_life", level="function" if need_h else "improve", where=p.get("id"),
                          msg=f"Goodman safety factor {out['goodman_sf']:.2f}: finite life, about {out['life_cycles']} cycles"))
    elif sf is not None and sf < 1.5:
        found.append(dict(code="fatigue_margin_thin", level="improve", where=p.get("id"),
                          msg=f"fatigue safety factor {sf:.2f} (under 1.5): scatter in real parts eats that"))
    return out, found


def check(parts, spectrum=None, vibration=None, reliability=0.99, life_hours_required=0) -> dict:
    if not parts:
        return {"error": "give parts: [{id, material, alt (MPa or a stress_and_modes result), mean, ...}]"}
    if not 0.5 <= reliability < 1:
        return {"error": "reliability is between 0.5 and 0.999999"}
    for p in parts:
        if p.get("surface", "machined") not in SURFACE or p.get("loading", "bending") not in LOADING:
            return {"error": f"{p.get('id')}: surface is one of {', '.join(SURFACE)}; loading one of {', '.join(LOADING)}"}
        if "alt" not in p:
            return {"error": f"{p.get('id')}: give alt, the alternating stress (MPa or a stress_and_modes result)"}
    if isinstance(vibration, str):
        vibration = json.loads(Path(vibration).expanduser().read_bytes())["result"]
    rows, found = [], []
    try:
        for p in parts:
            r, f = part(p, reliability, spectrum, vibration, life_hours_required)
            rows.append(r)
            found += f
    except (ValueError, KeyError, StopIteration, OSError) as e:
        return {"error": f"{type(e).__name__}: {e}"}
    return dict(parts=rows, findings=found, reliability=reliability, notes=[
        "Shigley 10th ed. ch. 6 stress-life: Marin factors are fitted to steel and applied to aluminium and titanium as is "
        "usual; plastics and composites get only the reliability factor, and their endurance is an estimate unless given",
        "stresses from stress_and_modes are the peak von Mises away from the held faces: unsigned (a compressive mean "
        "reads as tensile, on the safe side), and a fine mesh already holds the notch's Kt, so leave Kf at 1 for them",
        "life uses Goodman's equivalent fully reversed stress on the S-N line; under 1e3 cycles the line does not hold "
        "(low-cycle fatigue: use strain-life)",
        "Miner's rule ignores the order of the blocks; real lives scatter by 3-10x either way. A prediction until a "
        "fatigue test agrees"])
