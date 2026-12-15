"""The heat exchanger model: heat, two water flows and a size limit in; one printed block and its checks out.

Sizing (size.py, plain Python) tries every whole-cell cube core the size limit allows and keeps the smallest that moves
the heat on the low estimate within the pressure drop allowed. The shape (build.py) is a field part: the two waters
are drawn first and the metal is grown round them, so walls are what the spec says by construction. After the build
the shape itself is measured (verify): closed, one piece, two hollows, the metal between them, overhangs.

Every simplification, so nobody reads more into the part than is there:

Heat and flow
- Water only, both sides, 5 to 95 C, single phase. No other fluid, no boiling, no fouling.
- The film correlation has been met by one printed metal gyroid in air and overshot 2 to 3 times by one plastic gyroid
  on water below its range (size.py names both). The block is sized on a low estimate, films at 35 % of the formula;
  the formula's own heat is reported beside it. The truth for this part is a bench test: nothing from this model has
  been built and measured.
- Crossflow with neither water mixed, every channel taking its share of the flow. The headers are plain 45 degree
  funnels: when the core's pressure drop is small beside the jet from the port, the water will not spread evenly and
  the block moves less (the flow spread check says when; the loss is not worked out).
- The wall's own resistance is its thickness over the material's conductivity as built. Heat through the outer
  skin to the room, and along the metal from the hot side's headers to the cold side's, is left out.
- Pressure drop is the lattice (a fit to simulated friction, raised 60 % for printed roughness) plus 1.5 velocity
  heads a port. Fittings and hoses are not in it.

Strength
- Hand formulas: each flat header wall and each span of lattice wall as a plate clamped on all edges under the working
  pressure, against yield as built. Thin printed walls test weaker than the data sheet's bars: the factor of 3 is
  for that. No fatigue, no thermal stress, no thread check, no water hammer. Proof-test with water, never air.

Making it
- Laser powder bed, built with the core's plates flat on the build plate (Z up). The headers are 45 degree funnels,
  each boss has a keel down to the plate, and the lattice carries itself, so no support is needed inside. The port
  bores print 1 mm under size with a rough roof: drill and tap them after.
- The limits (cell 5 mm, channel 1.5 mm, wall 0.5 mm) are the store's: what was printed and tested, not a printer's
  promise. Ask the shop for theirs, and how they get the powder out.
- The part is a mesh (STL), not a STEP file: a lattice has no boundary-representation form worth having.
"""
from __future__ import annotations

import math

from . import size as phys

SF_MIN = 3.0
SPREAD_MIN = 5.0          # core pressure drop over the port jet's velocity head, est
WALL_MIN = 0.5            # mm, laser powder bed, leak-tight (W4417294905, W4405471554, W3198482819)
BOSS_WALL, BOSS_LEN = 4.0, 14.0     # mm of metal round the bore for a 1/4 NPT thread, and the boss's length
POINTS_MAX = 40e6         # grid points: about 3 GB in the build
HANG_MAX = 10.0           # mm2 of metal starting in mid-air outside the bores: a few grid points at creases
PLATE = 0.5               # a long clamped plate under pressure: stress = PLATE x p x (span / thickness)^2 (Roark)


def layout(spec: dict, core: float) -> dict:
    """The block's fixed proportions from its core edge (all mm)."""
    half, lip = core / 2, max(1.5, spec["skin_mm"])
    mouth = half - lip                                   # half-width of each header where it meets the core
    r = spec["port_bore_mm"] / 2
    funnel = mouth - r / math.sqrt(2)                    # 45 degrees from the mouth down to a square inside the bore
    return dict(half=half, mouth=mouth, funnel=funnel, reach=half + funnel + BOSS_LEN, boss=r + BOSS_WALL)


def rise(cell: float, wall: float) -> float:
    """Height over the core that a 45 degree tent over the widest channel outline needs (mm): half of the widest cut
    through a channel, which is a quarter cell less half a wall, with a quarter of that again in hand."""
    return round(1.25 * (cell / 4 - wall / 2), 3)


def size(spec: dict, out_dir: str) -> dict:
    from ...fea import TABLE
    if spec["hot_in_c"] - spec["cold_in_c"] < 5:
        return {"error": f"hot_in_c = {spec['hot_in_c']:g} C is outside the allowed range for cold water at "
                         f"{spec['cold_in_c']:g} C, {spec['cold_in_c'] + 5:g} to 95 C"}
    row = TABLE[spec["material"]]
    printed = [k for k, m in TABLE.items() if m.get("prints")]
    if not row.get("prints"):
        return {"error": f"material: {spec['material']} is not a printed metal in the materials table (a lattice like "
                         f"this is only made by printing): name one of {', '.join(printed)}"}
    if spec["wall_mm"] < row["prints"]["wall_min_mm"]:
        return {"error": f"wall_mm = {spec['wall_mm']:g} mm is outside the allowed range for {spec['material']}, "
                         f"{row['prints']['wall_min_mm']:g} to 2 mm: its maker's sheet gives no thinner printed wall"}
    bore = spec["port_bore_mm"] / 1000
    core, cell = phys.search(spec, row["k_W_mK"], bore)
    if core is None:
        return {"error": f"no core fits: {phys.CELLS_MIN} cells of {phys.CELL_MIN:g} mm need a core_max_mm of "
                         f"{phys.CELLS_MIN * phys.CELL_MIN:g} mm or more with a wall_mm of {spec['wall_mm']:g} mm"}
    lay = layout(spec, core)
    if lay["funnel"] < 2:
        return {"error": f"port_bore_mm = {spec['port_bore_mm']:g} mm is outside the allowed range for a {core:g} mm core, "
                         f"3 to {(lay['mouth'] - 2) * 2 * math.sqrt(2):.1f} mm"}
    height = core + 2 * spec["skin_mm"] + rise(cell, spec["wall_mm"])
    points = lambda v: (2 * lay["reach"] / v + 5) ** 2 * (height / v + 5)
    coarsest = round(0.8 * spec["wall_mm"], 3)           # a wall needs a grid point inside it
    finest = 0.1
    while points(finest) > POINTS_MAX:
        finest = round(finest + 0.01, 2)
    voxel = spec["voxel_mm"] or max(round(0.6 * spec["wall_mm"], 2), finest)
    if finest > coarsest:
        return {"error": f"wall_mm = {spec['wall_mm']:g} mm is outside the allowed range for a {core:g} mm core, "
                         f"{math.ceil(finest / 0.8 * 100) / 100:g} to 2 mm: a thinner wall needs a finer grid than the "
                         f"{POINTS_MAX / 1e6:g} million points the build holds. Or a smaller core_max_mm"}
    if not finest <= voxel <= coarsest:
        return {"error": f"voxel_mm = {voxel:g} mm is outside the allowed range for this block, {finest:g} to {coarsest:g} mm "
                         f"(a wall needs a grid point inside it, and the grid holds {POINTS_MAX / 1e6:g} million points)"}
    args = (core / 1000, cell / 1000, spec["wall_mm"] / 1000, row["k_W_mK"], spec, bore)
    low, formula = phys.state(*args, phys.FILM_LOW), phys.state(*args)
    params = dict(core_mm=core, cell_mm=cell, wall_mm=spec["wall_mm"], skin_mm=spec["skin_mm"],
                  bore_mm=spec["port_bore_mm"], boss_mm=2 * lay["boss"], boss_len_mm=BOSS_LEN,
                  rise_mm=rise(cell, spec["wall_mm"]), voxel_mm=voxel)
    summary = dict(core_mm=core, cell_mm=cell, cells_across=round(core / cell, 2), wall_mm=spec["wall_mm"],
                   voxel_mm=voxel, size_mm=[round(2 * lay["reach"], 1)] * 2 + [round(height, 1)],
                   flow="crossflow: hot along X, cold along Y", build="Z up, plates flat on the build plate")
    return dict(params=params, summary=summary, low=low, formula=formula, layout=lay, row=row,
                timeout_s=120 + points(voxel) / 1e6 * 12)


def check(spec: dict, sized: dict) -> dict:
    from ...checks import finding
    low, top, p, lay, row, where = sized["low"], sized["formula"], sized["params"], sized["layout"], sized["row"], "heat_exchanger"
    Q, limit = spec["heat_w"], spec["pressure_drop_max_kpa"] * 1000
    channel = p["cell_mm"] / 2 - p["wall_mm"]
    # strength: the widest flat span of each kind, clamped, under the working pressure
    press = spec["pressure_bar"] * 0.1                   # MPa
    slant = lay["funnel"] * math.sqrt(2)
    spans = dict(header=(min(slant, lay["mouth"] + spec["port_bore_mm"] / 2 / math.sqrt(2)), p["skin_mm"]),
                 lattice=(p["cell_mm"] / 2, p["wall_mm"]))
    stress = {k: PLATE * press * (s / t) ** 2 for k, (s, t) in spans.items()}
    worst = max(stress, key=stress.get)
    sf = row["yield_MPa"] / stress[worst]
    spread = min(s["core_pa"] / s["head_pa"] for s in (top["hot"], top["cold"]))
    res = (top["hot"]["re"], top["cold"]["re"])
    checks = dict(heat_low_w=round(low["q"], 1), heat_formula_w=round(top["q"], 1), core_mm=p["core_mm"], cell_mm=p["cell_mm"],
                  channel_mm=round(channel, 3), hydraulic_mm=round(top["dh"] * 1000, 3), area_m2=round(top["area"], 5),
                  U_low_W_m2K=round(low["u"], 1), U_formula_W_m2K=round(top["u"], 1),
                  effectiveness_low=round(low["eps"], 3), effectiveness_formula=round(top["eps"], 3),
                  hot_out_c=[round(low["hot"]["out"], 1), round(top["hot"]["out"], 1)],
                  cold_out_c=[round(low["cold"]["out"], 1), round(top["cold"]["out"], 1)],
                  reynolds_hot=round(res[0]), reynolds_cold=round(res[1]),
                  pressure_drop_pa=round(top["drop"], 1), pressure_drop_hot_pa=round(top["hot"]["core_pa"] + top["hot"]["port_pa"], 1),
                  pressure_drop_cold_pa=round(top["cold"]["core_pa"] + top["cold"]["port_pa"], 1),
                  flow_spread=round(spread, 2), stress_MPa=round(stress[worst], 2), stress_at=worst, safety_factor=round(sf, 2))
    f = []
    fixed = spec["cell_mm"] or spec["core_mm"]
    which = "this core" if fixed else f"the best core within {spec['core_max_mm']:g} mm"
    if low["q"] < Q:
        f.append(finding("too_little_heat", "function", where,
                         f"{which} moves {low['q']:.0f} W on the low estimate ({top['q']:.0f} W by the formula) and "
                         f"{Q:g} W is asked. Give it a larger core_max_mm, more flow, or a wider temperature difference"))
    if top["drop"] > limit:
        f.append(finding("pressure_drop", "function", where,
                         f"the water loses {top['drop'] / 1000:.2f} kPa and {limit / 1000:g} kPa is allowed. A larger cell_mm "
                         "or core, less flow, or a larger port_bore_mm"))
    if not all(phys.RE[0] <= r <= phys.RE[1] for r in res):
        f.append(finding("outside_correlation", "improve", where,
                         f"Reynolds number in the channels is {res[0]:.0f} hot and {res[1]:.0f} cold, outside the film "
                         f"correlation's {phys.RE[0]:g} to {phys.RE[1]:g}: read both heats as rough"))
    if spread < SPREAD_MIN:
        f.append(finding("flow_spread", "improve", where,
                         f"the core's pressure drop is {spread:.1f} x the velocity head of the jet from the port, under "
                         f"{SPREAD_MIN:g} x (est): the water will favour the middle of the core and the block will move less "
                         "than worked out. More flow, a smaller cell_mm, or a larger port_bore_mm"))
    if sf < SF_MIN:
        f.append(finding("strength", "safety" if sf < 1 else "function", where,
                         f"safety factor {sf:.1f} at {spec['pressure_bar']:g} bar, under {SF_MIN:g}: the {worst} wall, "
                         f"{spans[worst][1]:g} mm thick over a {spans[worst][0]:.1f} mm span, reaches {stress[worst]:.0f} MPa "
                         f"against {row['yield_MPa']:g} MPa yield. A thicker {'skin_mm' if worst == 'header' else 'wall_mm'}, "
                         "or a lower pressure_bar"))
    bad = []
    if p["cell_mm"] < phys.CELL_MIN:
        bad.append(f"cell {p['cell_mm']:g} mm is under the {phys.CELL_MIN:g} mm printed and tested")
    if channel < phys.GAP_MIN:
        bad.append(f"the open channel, {channel:.2f} mm, is under the {phys.GAP_MIN:g} mm the powder needs to come out (est)")
    if p["wall_mm"] < WALL_MIN:
        bad.append(f"wall {p['wall_mm']:g} mm is under the {WALL_MIN:g} mm that prints leak-tight")
    if p["core_mm"] / p["cell_mm"] < phys.CELLS_MIN:
        bad.append(f"{p['core_mm'] / p['cell_mm']:.1f} cells across is under {phys.CELLS_MIN}")
    if bad:
        f.append(finding("not_printable", "function", where, "; ".join(bad) + ": change cell_mm, core_mm or wall_mm, or "
                         "leave cell_mm and core_mm out for the model to pick"))
    notes = [f"est: the heat is between {low['q']:.0f} W (films at {phys.FILM_LOW * 100:g} % of the formula) and {top['q']:.0f} W "
             "(the formula): one water test in the store reads 2 to 3 times under the formula. Nothing from this model "
             "has been built and measured",
             "est: strength is a hand formula on flat spans; proof-test with water before use",
             "after printing: cut from the plate, clear the powder through the ports, drill the four bores to 11.1 mm and "
             "tap 1/4 NPT" if abs(spec["port_bore_mm"] - 10.1) < 0.01 else
             "after printing: cut from the plate, clear the powder through the ports, finish the four bores"]
    return dict(checks=checks, findings=f, notes=notes)


def verify(spec: dict, sized: dict, facts: dict) -> dict:
    """What the built shape itself says, measured in the build (build.py's facts)."""
    from ...checks import finding
    where, f, wall = "heat_exchanger", [], sized["params"]["wall_mm"]
    if not facts.get("closed"):
        f.append(finding("open_surface", "function", where, "the surface is not closed: the file would not print as a solid"))
    if facts.get("metal_pieces") != 1:
        f.append(finding("loose_metal", "function", where, f"the metal is {facts.get('metal_pieces')} separate pieces, not one"))
    if facts.get("hollows") != 2:
        f.append(finding("hollows", "function", where,
                         f"the block holds {facts.get('hollows')} separate hollows, not two: " +
                         ("the two waters meet" if facts.get("hollows") == 1 else
                          "a pocket is sealed off, so its powder can't come out")))
    if facts.get("wall_min_mm", 0) < wall - 0.02:
        f.append(finding("thin_wall", "function", where, f"the least metal between the two waters is "
                         f"{facts.get('wall_min_mm')} mm, under the {wall:g} mm asked"))
    if facts.get("outside_off_mm", 0) > 0.5 or abs(facts.get("outside_volume", 1) - 1) > 0.005:
        f.append(finding("outside_solid", "improve", where, f"the STEP of the outside strays {facts.get('outside_off_mm')} mm "
                         f"from the printed shape and holds {facts.get('outside_volume')} times its volume: do not draw or fit from it"))
    if facts.get("unsupported_mm2", HANG_MAX + 1) > HANG_MAX:
        f.append(finding("unsupported", "function", where,
                         f"{facts.get('unsupported_mm2', 'an unknown area of')} mm2 of metal outside the port bores starts in "
                         "mid-air when printed Z up: it needs support there"))
    return dict(checks=facts, findings=f)
