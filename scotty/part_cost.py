"""What one part costs to make by each process at a quantity, from sourced rates only. Every answer is "est": an
estimate from public sources for design decisions, not a quote (Highland does not quote or sell machining).

A part is what can be measured on it: vol_cm3, bbox_mm [x, y, z] (z: the build or draw direction), area_cm2,
wall_min_mm, wall_max_mm, holes, undercuts (count), closed_channels (true for passages no tool or core can reach),
surface_patches or faces (for a mould's machining), setups (clampings for CNC). A rate no source gives is left out:
the answer then lists it under `missing` and its total is a floor ("at least"), never filled in.
"""
from __future__ import annotations

import math

from .fea import TABLE

# US dollars per unit of each currency, ECB reference rates of 2026-12-16 (1 EUR = 1.0704 USD = 0.83885 GBP = 7.1843 CNY)
EUR, GBP, CNY = 1.0704, 1.0704 / 0.83885, 1.0704 / 7.1843
LB = 0.45359237
SRC = {
    "ecb": "ECB euro reference rates, 2026-12-16: 1 EUR = 1.0704 USD = 0.83885 GBP = 7.1843 CNY",
    "eos": "EOS M 290 process data sheets (eos.info, last changed 2026-11-27; CuCrZr on the M 290 1kW, 2026-11-02): volume rate "
           "AlSi10Mg 5.1 mm3/s at 30 um, Ti64 5 at 30 um, 316L 3.7 at 40 um, CuCrZr 15.4 at 80 um; build volume 250 x 250 x 325 mm",
    "baumers12": "Baumers et al., SFF Symposium 2012, EOSINT M270: 10.82 s per layer (alpha_Time); indirect cost 26.64 GBP/h; 17-4PH "
                 "78.81 GBP/kg; 85-part build C_Build 3,218.87 GBP",
    "colosimo": "Colosimo, Cavalli, Grasso, Int. J. Production Economics 2020, Table 4 (open preprint, re.public.polimi.it): LPBF "
                "system 28, energy 0.64, inert gas 5, operator 20, software 2.5 EUR/h; build prep 0.5 h, setup 2 h, removal 0.5 h; "
                "baseplate cut 2 EUR per 0.0625 m2; unrecycled powder 5 %; Ti6Al4V powder 320, stainless 92 EUR/kg",
    "openstax": "OpenStax, Additive Manufacturing Essentials 8.3, 2025-03-05: AlSi10Mg powder $70-90/kg",
    "baumers15": "Baumers, Tuck, Hague, SFF Symposium 2015, EOSINT P100 with PA2200 (PA12): bed 260 x 210 x 330 mm, 100 um "
                 "layers; warm-up 149.93 min, cool-down 300 min; deposition 131.67 min (1 part, 29.48 cm3) and 168.72 min (5 parts, "
                 "147.40 cm3) per 30 mm of height; indirect 25.11 $/h; powder 70.42 $/kg, refresh 40 %, loose powder 0.6 g/cm3 "
                 "(after Ruffo et al. 2006); part density 1.01 g/cm3",
    "umich": "Lovejoy, Fixson, Jackson, IPD Product Costing Guidelines, Univ. of Michigan (rev. 2007, 2010), after Boothroyd, "
             "Dewhurst & Knight 2002: mould base 1000 + 10.58 A (d + 6)^0.4 $, machining 75 A^0.5 + 2700 (0.08 + 0.04 SP)^1.27 + "
             "300 + 120 A^1.2 $ (A in2, a square round the part with a 2 in border; d depth in; SP surface patches); press $60/h "
             "on the cooling time; material x 1.03; die casting tooled the same way at $60/h",
    "bdk": "Boothroyd, Dewhurst & Knight 2002 p. 358 (table as reprinted in umich): specific gravity, diffusivity mm2/s, "
           "injection, mould and ejection C; cooling t = h^2/(pi^2 a) ln(4 (Ti - Tm)/(pi (Tx - Tm))) (BDK eq. 8.5, as in MIT "
           "2.810 2015 quiz 1 solutions); PC 30 % glass $5.54/kg (2002)",
    "ba": "BusinessAnalytiq price indexes, North America, December 2026: PA66 2.97, ABS 2.06, PC 3.11 $/kg",
    "protolabs": "Protolabs, 2022-07-20: a single side action might add $1,500+",
    "dynacast": "Dynacast, Benefits of zinc die casting, 2024-07-12: aluminium cold chamber 2-3 shots a minute; Dynacast metal "
                "selector: A380 2.71, AZ91D 1.81 g/cm3",
    "otai": "Otai Special Steel, 2020-03-09: an aluminium casting up to 1 kg, 80,000-100,000 shots a die",
    "smm": "SMM (news.metal.com): ADC12 23,400 yuan/t, 2026-12-02; magnesium alloy FOB China $2,565-2,645/t, 2026-09-17",
    "dfma_mim": "dfma.com, Metal injection molding cost, March 2026 (gives no sources of its own): feedstock 17-4PH $20-30/lb, "
                "316L $12-18/lb; moulding cycle 25-65 s; moulds $10,000-100,000+",
    "amt": "AMT MIM design handbook, 2026: parts 0.1 g to 250 g",
    "haas": "Haas HSAM2 3-flute end mill speeds and feeds (2023-12-08): 1/2 in, wrought aluminium, side cut ae 0.5 D, ap 1.5 D, "
            "414 in/min at 23,000 rpm, feed scaled by available rpm; finish ae 2 % of D or less. Haas VF-2: 8,100 rpm spindle",
    "silva": "Silva et al., Metals 12(7) 1205, 2022-07-15: machine preparation 10 min, CAM 10 min, 10 min a further clamping",
    "fabcon": "fabcon.com, 2026-03-30: 3-axis CNC milling $35-60 an hour",
    "speedy": "speedymetals.com, read 2026-12-16: 6061-T6511 1 x 4 in bar, 72 in, 28.2024 lb, $235.02",
}

LPBF = dict(plate_mm=(250, 250, 325), layer_s=10.82, machine_h=(28 + 0.64 + 5) * EUR, operator_h=20 * EUR, pc_h=2.5 * EUR,
            prep_h=0.5, setup_h=2, removal_h=0.5, cut_m2=2 * EUR / 0.0625, waste=0.05,
            # alloy: (materials.json row, mm3/s, layer mm, powder $/kg or None)
            alloys={"AlSi10Mg": ("AlSi10Mg", 5.1, 0.03, 80), "Ti-6Al-4V": ("Ti-6Al-4V printed", 5, 0.03, 320 * EUR),
                    "316L": ("316L printed", 3.7, 0.04, 92 * EUR), "CuCrZr": ("CuCrZr printed", 15.4, 0.08, None)})
SLS = dict(bed_mm=(260, 210, 330), fixed_min=149.93 + 300, slice_mm=30, one=(131.67, 29.48), five=(168.72, 147.40), rate_h=25.11,
           refresh=0.40, loose=0.6, powders={"PA12": (1.01, 70.42), "PA12-GF": (None, None)})
# polymer: (SG, diffusivity mm2/s, Ti, Tm, Tx C, $/kg); None where no source gives it
IM = dict(press_h=60, scrap=1.03, side_action=1500, inch=25.4,
          polymers={"ABS": (1.05, 0.13, 260, 54, 82, 2.06), "PA66": (1.13, 0.10, 291, 91, 129, 2.97), "PC": (1.2, 0.13, 302, 91, 127, 3.11),
                    "PC-GF30": (1.43, 0.13, 329, 102, 141, 5.54), "PA66-GF30": (1.363, None, 290, 80, None, None),
                    "PA12": (None, None, None, None, None, None)})
DIE = dict(press_h=60, scrap=1.03, side_action=1500, die_life=80_000,
           alloys={"A380": (2.71, 25.0, 23_400 * CNY / 1000), "AZ91D": (1.81, None, 2605 / 1000)})   # g/cm3, cycle s, $/kg
MIM = dict(press_h=60, cycle_s=45, mass_max_g=250, steels={"17-4PH": ("17-4 PH H900", 25 / LB), "316L": ("316L printed", 15 / LB)})
CNC = dict(rate_h=47.5, mrr_cm3_min=0.25 * 0.75 * 414 * 8100 / 23000 * 16.387, finish_cm2_min=0.01 * 414 * 8100 / 23000 * 6.4516,
           prep_min=10, cam_min=10, clamp_min=10, usd_kg=235.02 / (28.2024 * LB), rho=TABLE["6061-T6"]["density"] / 1000,
           stock={"6061": None})
RATES = dict(lpbf=(LPBF, "alloys"), sls=(SLS, "powders"), injection=(IM, "polymers"), die_cast=(DIE, "alloys"), mim=(MIM, "steels"), cnc=(CNC, "stock"))
PROCESSES = {k: r[key] for k, (r, key) in RATES.items()}


def _out(process, material, q, unit, tooling=0.0, breakdown=None, sources=(), notes=(), missing=(), why=None):
    if why:
        return dict(est=True, process=process, material=material, qty=q, feasible=False, why=why)
    total = unit * q + tooling
    return dict(est=True, process=process, material=material, qty=q, feasible=True,
                unit_usd=round(unit, 4), tooling_usd=round(tooling, 2), per_unit_at_qty=round(total / q, 4),
                complete=not missing, missing=list(missing), breakdown={k: round(v, 4) for k, v in (breakdown or {}).items()},
                sources=[SRC[s] for s in ("ecb",) + tuple(sources)], notes=list(notes))


def _fit(box, room):
    """How many boxes stand side by side on a floor (x, y may turn 90 degrees), and whether one fits at all."""
    x, y, z = box
    if z > room[2] or min(x, y) > min(room[:2]) or max(x, y) > max(room[:2]):
        return 0
    return max(math.floor(room[0] / x) * math.floor(room[1] / y), math.floor(room[0] / y) * math.floor(room[1] / x))


def _lpbf(p, q, mat, r):
    row, rate, layer, powder = r["alloys"][mat]
    v, box = p["vol_cm3"], p["bbox_mm"]
    n = _fit(box, r["plate_mm"])
    if not n:
        return dict(why=f"{box} mm does not fit the {r['plate_mm']} mm build volume")
    full, rest = divmod(q, n)
    once = r["prep_h"] * (r["operator_h"] + r["pc_h"]) + (r["setup_h"] + r["removal_h"]) * (r["operator_h"] + r["machine_h"])
    hours = lambda k: (box[2] / layer * r["layer_s"] + k * v * 1000 / rate) / 3600
    machine = (full * hours(n) + (hours(rest) if rest else 0)) * r["machine_h"]
    builds = full + (rest > 0)
    mass = v * TABLE[row]["density"] / 1000
    b = dict(builds=builds, parts_a_build=n, build_hours=hours(min(q, n)), machine=machine / q, setup_and_removal=builds * once / q,
             plate_cut=r["cut_m2"] * box[0] * box[1] / 1e6, powder=(powder or 0) * mass / 1000 * (1 + r["waste"]), mass_g=mass)
    return dict(unit=sum(b[k] for k in ("machine", "setup_and_removal", "plate_cut", "powder")), b=b, src=("eos", "baumers12", "colosimo", "openstax"),
                missing=["powder price"] * (powder is None), notes=["supports, stress relief, inspection and finishing are not counted",
                "parts stand side by side on the plate with no gap; one layer of parts a build"] + ["AlSi10Mg powder: the middle of OpenStax's $70-90/kg"] * (mat == "AlSi10Mg"))


def _sls(p, q, mat, r):
    rho, price = r["powders"][mat]
    v, box = p["vol_cm3"], p["bbox_mm"]
    level = _fit(box, r["bed_mm"])
    if not level:
        return dict(why=f"{box} mm does not fit the {r['bed_mm']} mm bed")
    n = level * math.floor(r["bed_mm"][2] / box[2])
    per_cm3 = (r["five"][0] - r["one"][0]) / (r["five"][1] - r["one"][1])        # minutes a cm3 scanned, from the two builds
    per_mm = (r["one"][0] - per_cm3 * r["one"][1]) / r["slice_mm"]               # minutes a mm of height, empty
    full, rest = divmod(q, n)

    def build(k):
        h = math.ceil(k / level) * box[2]
        powder = (k * v * (rho or 0) + r["refresh"] * r["bed_mm"][0] * r["bed_mm"][1] * h / 1000 * r["loose"]) / 1000
        return (r["fixed_min"] + per_mm * h + per_cm3 * k * v) / 60 * r["rate_h"], powder * (price or 0)
    m, s = zip(*([build(n)] * full + ([build(rest)] if rest else [])))
    b = dict(builds=len(m), parts_a_build=n, machine=sum(m) / q, powder=sum(s) / q)
    return dict(unit=b["machine"] + b["powder"], b=b, src=("baumers15",), missing=["powder price and density"] * (price is None),
                notes=["EOSINT P100, a small laser sintering machine, as measured in 2015; no rate for HP Multi Jet Fusion was found",
                       "parts packed by their boxes in layers, no gap", "depowdering, bead blasting and dyeing are not counted"])


def _mould(p, r, sources):
    """A mould or die, as umich after Boothroyd, Dewhurst & Knight: (USD, missing)."""
    x, y, z = (s / IM["inch"] for s in p["bbox_mm"])
    a, d = (max(x, y) + 4) ** 2, z
    sp = p.get("surface_patches", p.get("faces"))
    cost = 1000 + 10.58 * a * (d + 6) ** 0.4 + 75 * a ** 0.5 + 2700 * (0.08 + 0.04 * (sp or 0)) ** 1.27 + 300 + 120 * a ** 1.2
    cost += r["side_action"] * p.get("undercuts", 0)
    sources += ("umich", "protolabs") if p.get("undercuts") else ("umich",)
    return cost, ["surface patches (the mould's machining is counted for none)"] * (sp is None) + ["side actions: $1,500 each is Protolabs' floor"] * bool(p.get("undercuts"))


def _injection(p, q, mat, r):
    sg, alpha, ti, tm, tx, price = r["polymers"][mat]
    gone = [k for k, x in (("diffusivity", alpha), ("ejection temperature", tx), ("resin price", price), ("density", sg)) if x is None]
    h = p.get("wall_max_mm")
    if h is None:
        gone.append("thickest wall")
    cool = h ** 2 / (math.pi ** 2 * alpha) * math.log(4 * (ti - tm) / (math.pi * (tx - tm))) if not gone else 0
    tooling, miss = _mould(p, r, src := ["bdk", "ba"])
    b = dict(cooling_s=cool, press=cool / 3600 * r["press_h"], resin=p["vol_cm3"] * (sg or 0) / 1000 * (price or 0) * r["scrap"], mould=tooling)
    return dict(unit=b["press"] + b["resin"], tooling=tooling, b=b, src=src, missing=gone + miss,
                notes=["one cavity; the press is charged for the cooling time only, as umich does (filling and mould opening not counted)",
                       "mould costs in about 2002 US dollars, not inflated; the mould's life is not counted"] +
                      ["PC-GF30 resin: BDK's 2002 price"] * (mat == "PC-GF30"))


def _die_cast(p, q, mat, r):
    rho, cycle, price = r["alloys"][mat]
    die, miss = _mould(p, r, src := ["dynacast", "otai", "smm"])
    dies = math.ceil(q / r["die_life"])
    b = dict(cycle_s=cycle or 0, press=(cycle or 0) / 3600 * r["press_h"], metal=p["vol_cm3"] * rho / 1000 * price * r["scrap"], dies=dies, die=die)
    return dict(unit=b["press"] + b["metal"], tooling=die * dies, b=b, src=src,
                missing=miss + ["trim die and trimming"] + ["cycle time for magnesium"] * (cycle is None),
                notes=["die costed like a mould (umich), 2002 dollars; a die lasts 80,000 shots, the low end for aluminium up to 1 kg, "
                       "also used for magnesium (sources disagree on how much longer a magnesium die lasts)", "A380 priced as ADC12"])


def _mim(p, q, mat, r):
    row, usd_kg = r["steels"][mat]
    mass = p["vol_cm3"] * TABLE[row]["density"] / 1000
    if mass > r["mass_max_g"]:
        return dict(why=f"{mass:.0f} g is over the 250 g that metal injection moulding makes")
    mould, miss = _mould(p, IM, src := ["dfma_mim", "amt"])
    b = dict(mass_g=mass, press=r["cycle_s"] / 3600 * r["press_h"], feedstock=mass / 1000 * usd_kg, mould=mould)
    return dict(unit=b["press"] + b["feedstock"], tooling=mould, b=b, src=src, missing=miss + ["debinding and sintering a part"],
                notes=["feedstock counted at the part's mass (the binder burnt off is not)", "cycle 45 s, the middle of dfma.com's 25-65 s",
                       "mould costed as a plastic mould (umich); dfma.com gives $10,000-100,000+", "dfma.com gives no sources of its own"])


def _cnc(p, q, mat, r):
    x, y, z = p["bbox_mm"]
    stock = x * y * z / 1000
    minutes = (stock - p["vol_cm3"]) / r["mrr_cm3_min"] + p.get("area_cm2", 0) / r["finish_cm2_min"]
    setup = (r["prep_min"] + r["cam_min"] + r["clamp_min"] * (p.get("setups", 1) - 1)) / 60 * r["rate_h"]
    b = dict(minutes=minutes, machine=minutes / 60 * r["rate_h"], stock=stock * r["rho"] / 1000 * r["usd_kg"], setup=setup)
    return dict(unit=b["machine"] + b["stock"], tooling=setup, b=b, src=("haas", "silva", "fabcon", "speedy"),
                missing=["area_cm2 (finishing)"] * ("area_cm2" not in p) + ["loading a part, tool changes, deburring"],
                notes=["stock is the part's box, no allowance; one job for the whole quantity", "roughing at Haas's 1/2 in side cut, feed scaled to "
                       "a VF-2's 8,100 rpm; every face finished at 2 % of D stepover at that feed", "shop rate $47.50/h, the middle of $35-60",
                       "bar at the retail price for any quantity"])


MODELS = dict(lpbf=_lpbf, sls=_sls, injection=_injection, die_cast=_die_cast, mim=_mim, cnc=_cnc)
NO_CORE = ("injection", "die_cast", "mim", "cnc")       # cannot reach a closed channel


def cost(part, process, qty, material, region="US", rates=None):
    """{unit_usd, tooling_usd, per_unit_at_qty, breakdown, sources, notes, missing, complete, feasible}. rates: replace any of the
    process's numbers (for a test against a published example)."""
    if process not in MODELS:
        return dict(error=f"process: one of {', '.join(MODELS)}")
    base, key = RATES[process]
    r = {**base, **(rates or {})}
    if material not in r[key]:
        return dict(error=f"{process} materials: {', '.join(r[key])}")
    q = int(qty)
    if q < 1 or not part.get("vol_cm3") or len(part.get("bbox_mm") or ()) != 3:
        return dict(error="qty 1 or more, and the part's vol_cm3 and bbox_mm [x, y, z]")
    if process in NO_CORE and part.get("closed_channels"):
        return _out(process, material, q, 0, why="closed channels inside: no tool or core reaches them; only printing makes them")
    m = MODELS[process](part, q, material, r)
    if "why" in m:
        return _out(process, material, q, 0, why=m["why"])
    notes = m["notes"] + [f"region {region}: rates are from their sources' own countries, converted at the ECB rate; no regional or inflation "
                          "adjustment is sourced"]
    return _out(process, material, q, m["unit"], m.get("tooling", 0), m["b"], m["src"], notes, m["missing"])


def cheapest(part, qty, materials_allowed=None):
    """Every process and material allowed, cheapest first at qty; those with a missing rate after, as floors."""
    rows = [cost(part, pr, qty, m) for pr, ms in PROCESSES.items() for m in ms if not materials_allowed or m in materials_allowed]
    ok = sorted((r for r in rows if r["feasible"] and r["complete"]), key=lambda r: r["per_unit_at_qty"])
    return dict(est=True, qty=qty, ranked=[_brief(r) for r in ok], at_least=[_brief(r) for r in rows if r["feasible"] and not r["complete"]],
                cannot=[dict(process=r["process"], material=r["material"], why=r["why"]) for r in rows if not r["feasible"]],
                crossovers=crossovers(part, materials_allowed))


def _brief(r):
    return {k: r[k] for k in ("process", "material", "per_unit_at_qty", "unit_usd", "tooling_usd", "missing")}


def crossovers(part, materials_allowed=None, top=1_000_000, floors=False):
    """The quantities where the cheapest process changes (printing wins below N, moulding above), among those with every
    rate known. floors: also those missing a rate (not a material's price), as floors; such a crossover is marked floor
    and may come later in truth than it says."""
    priced = lambda r: r["complete"] or floors and not any("price" in x or "density" in x for x in r["missing"])

    def best(q):
        rows = [cost(part, pr, q, m) for pr, ms in PROCESSES.items() for m in ms if not materials_allowed or m in materials_allowed]
        return min((r for r in rows if r["feasible"] and priced(r)), key=lambda r: r["per_unit_at_qty"], default=None)
    key = lambda r: r and (r["process"], r["material"])
    out, q, w = [], 1, best(1)
    while q < top:
        q2 = min(top, q * 2)
        w2 = best(q2)
        if key(w2) != key(w):
            lo, hi = q, q2
            while hi - lo > 1:
                mid = (lo + hi) // 2
                lo, hi = (mid, hi) if key(best(mid)) == key(w) else (lo, mid)
            a = best(hi)
            out.append(dict(qty=hi, before=key(w), after=key(a), floor=not (w["complete"] and a["complete"])))
        q, w = q2, w2
    return out
