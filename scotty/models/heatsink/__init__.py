"""The heat sink model: heat to shed, the air and a footprint in; one plate-fin solid and its checks out.

Sizing (size.py, plain Python) tries every fin count, thickness and height the footprint and the process allow and
keeps the lightest that sheds the heat with 20 % of the allowed temperature rise in hand; when none does, the one
that sheds the most, and the temperature check fails. The correlations are named in size.py and docs/models.md.

Every simplification, so nobody reads more into the part than is there:

Heat
- The heat is spread evenly over the whole mounting face. A source smaller than the base adds spreading resistance
  this model does not have: the base runs hotter under the source than it says.
- The base's own conduction is one-dimensional, through its thickness. No interface (paste, pad) is in it: add the
  interface's rise to the part's own.
- The fins are at one temperature along their length (the base's, less the fin's own drop by its efficiency).

Still air (air_speed_m_s = 0)
- Base and fins vertical, air free to rise along the fins from below and leave above, nothing nearby. A horizontal
  base, a box round the sink or a ceiling above it sheds less: not modelled.
- Bar-Cohen & Rohsenow's correlation is for wide plates; short fins draw some air in from the open tips too, which
  helps a little and is left out.
- Radiation leaves the sink's outer envelope (the fins see each other, not the room) at the base's temperature and
  the given emissivity, to surroundings at the air's temperature.
- Sea-level air. At altitude still-air cooling falls with the density.

Ducted air (air_speed_m_s 0.5 to 20)
- Every bit of the air goes between the fins: a duct as high as the fins. An open sink in a breeze lets air round and
  over it and runs hotter. No radiation and no natural convection is added.
- Laminar flow between the fins (the check says when the Reynolds number passes 2300). The speed is what reaches the
  sink: where the fan's curve crosses the pressure drop is not worked out here.

Making it
- The process limits (thinnest fin, narrowest gap, slot depth / gap, fin height / thickness) are estimates for a
  slitting saw or long end mill, and for laser powder bed. A shop's own numbers override them.
- Geometry: a plain base and square-ended fins flush with both edges. No mounting holes, no fillets at the fin
  roots, no draft.
"""
from __future__ import annotations

from .size import LIMITS, MARGIN, broken, pressure, search, solve

V_MIN = 0.5               # m/s: under it ducted flow is no stronger than the air's own buoyancy, which is left out
ROOM = 2.0                # mm of fin the envelope must leave over the base
RISE_MIN = 5.0            # C between ambient_c and base_max_c
ETA_MIN = 0.6
RE_MAX = 2300
WORDS = dict(fin="fin thickness {0:g} mm is under the {1:g} mm", gap="the gap between fins, {0:g} mm, is under the {1:g} mm",
             depth="the slots are {0:g} x as deep as they are wide, over the {1:g} x",
             slender="the fins are {0:g} x as tall as they are thick, over the {1:g} x")


def size(spec: dict, out_dir: str) -> dict:
    from ...fea import TABLE
    v, W, room = spec["air_speed_m_s"], spec["width_mm"], spec["height_max_mm"] - spec["base_mm"]
    if 0 < v < V_MIN:
        return {"error": f"air_speed_m_s = {v:g} m/s is outside the allowed range, 0 (still air) or {V_MIN:g} to 20 m/s"}
    if spec["base_max_c"] - spec["ambient_c"] < RISE_MIN:
        return {"error": f"base_max_c = {spec['base_max_c']:g} C is outside the allowed range for air at "
                         f"{spec['ambient_c']:g} C, {spec['ambient_c'] + RISE_MIN:g} to 200 C"}
    if room < ROOM:
        return {"error": f"base_mm = {spec['base_mm']:g} mm is outside the allowed range for a height_max_mm of "
                         f"{spec['height_max_mm']:g} mm, 1 to {spec['height_max_mm'] - ROOM:g} mm"}
    if (h := spec["fin_height_mm"]) and h > room:
        return {"error": f"fin_height_mm = {h:g} mm is outside the allowed range over a {spec['base_mm']:g} mm base in "
                         f"{spec['height_max_mm']:g} mm, 1 to {room:g} mm"}
    row = TABLE[spec["material"]]
    g, c = search(spec, row["k_W_mK"], row["density"])
    if g is None:
        return {"error": f"no fins fit: {spec['fins'] or 2} fins {spec['fin_mm'] or LIMITS[spec['process']]['fin']:g} mm "
                         f"thick leave no gap in a width_mm of {W:g} mm"}
    tb = spec["base_mm"] / 1000
    st = solve(g, tb, c, spec["heat_w"])
    n, t, H = g["n"], round(g["t"] * 1000, 3), round(g["H"] * 1000, 3)
    gap = round((W - n * t) / (n - 1), 3)
    flow = pressure(g["W"], g["L"], n, g["t"], g["H"], spec["ambient_c"], v) if v else None
    summary = dict(fins=n, fin_mm=t, gap_mm=gap, fin_height_mm=H, height_mm=round(spec["base_mm"] + H, 3),
                   cooling="ducted air" if v else "still air, base and fins vertical")
    params = dict(width_mm=W, length_mm=spec["length_mm"], base_mm=spec["base_mm"], fins=n, fin_mm=t, fin_height_mm=H)
    mass = row["density"] * g["L"] * (g["W"] * tb + n * g["t"] * g["H"]) * 1000
    return dict(params=params, summary=summary, state=st, flow=flow, gap_mm=gap, mass_g=mass, k=row["k_W_mK"])


def check(spec: dict, sized: dict) -> dict:
    from ...checks import finding
    st, flow, p, where = sized["state"], sized["flow"], sized["params"], "heatsink"
    Q, ta, top = spec["heat_w"], spec["ambient_c"], spec["base_max_c"]
    base, allowed = ta + st["rise"], top - ta
    margin = top - base
    checks = dict(base_temp_c=round(base, 2), margin_c=round(margin, 2), thermal_resistance_K_W=round(st["rise"] / Q, 4),
                  needed_K_W=round(allowed / Q, 4), fins=p["fins"], fin_mm=p["fin_mm"], gap_mm=sized["gap_mm"],
                  fin_height_mm=p["fin_height_mm"], film_W_m2K=round(st["h"], 2), fin_efficiency=round(st["eta"], 3),
                  radiated_W=round(st["radiated"], 3), mass_g=round(sized["mass_g"], 3),
                  pressure_drop_Pa=round(flow["pa"], 2) if flow else None, flow_m3_h=round(flow["flow_m3_h"], 2) if flow else None,
                  reynolds=round(flow["re"]) if flow else None)
    f = []
    which = "this sink" if spec["fins"] or spec["fin_mm"] or spec["fin_height_mm"] else "the best sink that fits"
    more = "more air" if flow else "black anodising (emissivity 0.8)" if spec["emissivity"] < 0.5 else "moving air"
    if margin < 0:
        f.append(finding("over_temperature", "function", where,
                         f"the base reaches {base:.1f} C at {Q:g} W, {-margin:.1f} C over the {top:g} C allowed: {which} "
                         f"manages {st['rise'] / Q:.2f} K/W and {allowed / Q:.2f} K/W is needed. Give it a "
                         f"larger footprint or height, {more}, or less heat"))
    elif margin < MARGIN * allowed - 0.05:
        f.append(finding("thin_margin", "improve", where,
                         f"the base reaches {base:.1f} C, {margin:.1f} C under the {top:g} C allowed: less than the "
                         f"{MARGIN * 100:g} % of the rise ({MARGIN * allowed:.1f} C) kept for the correlations' own error. "
                         f"Give it a larger footprint or height, or {more}"))
    if bad := broken(LIMITS[spec["process"]], p["fin_mm"], sized["gap_mm"], p["fin_height_mm"]):
        f.append(finding("not_makeable", "function", where,
                         "; ".join(WORDS[k].format(*v) for k, v in bad.items()) + f" a {spec['process']} sink keeps (est): "
                         "change fins, fin_mm or fin_height_mm, or leave them out for the model to pick"))
    if st["eta"] < ETA_MIN:
        f.append(finding("fin_efficiency", "improve", where,
                         f"fin efficiency {st['eta']:.2f} is under {ETA_MIN:g}: the outer part of each fin does little in "
                         f"{spec['material']} ({sized['k']:g} W/m K). Thicker or shorter fins, or a better conductor"))
    if flow and flow["re"] > RE_MAX:
        f.append(finding("turbulent", "improve", where,
                         f"Reynolds number {flow['re']:,.0f} between the fins is over {RE_MAX}: the flow is turning turbulent, "
                         "past where these laminar correlations hold. Read the temperature and pressure drop as rough"))
    if spec["process"] == "printed" and spec["material"] == "6061-T6":
        f.append(finding("alloy_for_process", "improve", where, "6061 cracks in laser powder bed printing: AlSi10Mg is the "
                         "printed aluminium (lower conductivity as built, so run it as the material)"))
    notes = ["est: heat spread evenly over the base, no interface resistance; nothing from this model has been built and measured"]
    notes.append(f"est: ducted, all the air between the fins: the fan must give {flow['flow_m3_h']:.1f} m3/h against "
                 f"{flow['pa']:.1f} Pa" if flow else
                 "est: still air, base and fins vertical with the air free to rise; a horizontal base or a closed box sheds less")
    return dict(checks=checks, findings=f, notes=notes)
