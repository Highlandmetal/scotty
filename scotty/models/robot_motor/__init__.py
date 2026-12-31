"""The robot motor model: a torque held for good, a speed, a supply and an envelope in; an outrunner whose iron follows its
own magnetic field out, as eight parts with their checks. field.py is the field solver, search.py the search.

Next to the motor model (formulas, hobby motors, propellers) this one is for slow, strong, short motors: robot joints, gimbals.
It solves the field of every candidate, so slots, poles, magnet, gap, teeth and iron are found, not taken from a rule.

Every simplification, so nobody reads more into the motor than is there. No motor from this model has been built.

Field
- 2D at mid stack, nonlinear, magnetostatic, the current in quadrature with the magnets. A stack's two ends leak: the torque
  is cut by end_loss (search.K_END, est). No 3D solution. Laminations fill 95 % of the stack.
- B-H curves are data-sheet curves; punching or laser cutting makes the edges worse, which narrow teeth feel most.
- Loss in the iron from one catalogue point x a built-motor factor; loss in magnets and ring only through that factor.
- Demagnetisation: the reverse field over the worst twentieth of the magnets at the peak, against the grade's least
  coercivity at magnet temperature (a typical -0.6 %/K). Steered magnets are the more exposed: their check matters.

Heat (steady, 25 C still air, no heat into the mount)
- Four lumps: winding, stator, base, rotor; films by heat.film. Est: a varnished coil's 0.5 W/m K, the coat, how much of the
  end turns' air is fresh. Held still, the worst rotor angle puts the peak current through one phase, twice its mean loss: the
  hot phase is counted, the cooler teeth beside it not. No winding temperature has been measured.

Structure and making
- The bell, base, shaft and bearings come from proportions, not from a stress analysis: run check_strength on the built parts
  for the joint's loads, and for the magnets' pull on a rotor that runs off centre.
- Steered magnets push each other out of place while the glue sets: they need a jig, and the tangential blocks have to be
  ordered magnetised along their width.
- The waved ring is laser or wire cut (or turned and milled); the scalloped stator is an ordinary lamination cut.
- Coils are drawn as blocks at the copper's mean density; the joints between them and the star are in the winding table, not drawn. No fillets.

Running it (drive.py)
- With drive = auto the motor comes with a drive board that fits it by its maker's figures, bolted behind the base with its
  position sensor on the axis, the sensor's magnet on the shaft and three phase leads. The board is its outline, not its parts.
- What is left to wire is the robot's: the supply and the bus. check_design asks for both until they are.
"""
from __future__ import annotations

import json
import math
import shutil
from pathlib import Path

from . import drive as D

HERE = Path(__file__).parent
PKGS = ["numpy==2.3.5", "scipy==1.16.3", "shapely==2.1.2"]
CLASS_F, COERCIVE, TWO_WAYS, MASS_OFF = 155.0, 0.85, 0.03, 0.05
LIB = json.loads((HERE / "library.json").read_text())      # published numbers with their sources
MAGNET_WARMER = 10.0                                    # K the magnets are taken over the solved rotor (est)


def size(spec: dict, out_dir: str) -> dict:
    if spec["magnet_grade"] > (top := by_limit("strongest_grade", spec["magnet_max_c"])):
        return {"error": f"magnet_grade = {spec['magnet_grade']} is not made for {spec['magnet_max_c']:g} C: the strongest sold at that working limit is N{top}"}
    uv = shutil.which("uv")
    if not uv:
        return {"error": "uv is not installed: see https://docs.astral.sh/uv/ (it fetches the field solver's scipy)"}
    from ...cfd import uv_python
    from ..sweep import _cores
    import os
    job = dict(spec, hold_still=spec["hold_still"] == "yes", magnet_c=70.0, cores=_cores(os.cpu_count() or 4)[0])
    env = dict(os.environ, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", VECLIB_MAXIMUM_THREADS="1")
    r = uv_python(uv, str(HERE / "search.py"), PKGS, job, 1800, python="3.12", env=env)     # the pinned builds stop at 3.14
    if "error" in r:
        return r
    d, g, wd, L = r["d"], r["g"], r["wd"], r["L"]
    params, summary = drawing(spec, r)
    metal = "AZ31B-H24" if spec["structure"] != "aluminium" else None
    M = r["mass"]
    summary["winding"] = D.coils(d["slots"], d["poles"], r["phases"])
    summary["magnet_directions"] = directions(d["poles"], d["halbach"])
    kit = powered(spec, r)
    params["drive"], lay = kit["layout"] or 0, kit["layout"]
    if lay:
        summary["drive"], summary["length_with_drive_mm"] = lay["board"], round(g["zc"] + g["hub_h"] - (lay["z_pcb"] - lay["pcb"] - lay["behind"]), 2)
    return dict(params=params, summary=summary, found=r, kit=kit, timeout_s=300, held=held(kit["board"], spec["iron"]), wiring=D.wiring(lay, wd["amps_peak"]) if lay else UNDRIVEN,
                materials=(kit_density(kit) if lay else {}) | dict(stator=round((8120 if spec["iron"] == "cobalt" else 7650) * .95, 1), winding=0, magnets=7550.0, back_iron=7850.0, bell=metal or "7075-T6", base=metal or "6061-T6",
                               shaft=7850.0, bearings=5100.0) | dict(winding=round(M["winding"] / coil_mm3(r) * 1e6, 1)))


def drawing(spec: dict, r: dict) -> tuple[dict, dict]:
    """Every dimension build.py reads, and the sizing in short."""
    d, s, g, wd, L = r["d"], r["s"], r["g"], r["wd"], r["L"]
    summary = dict(slots=d["slots"], poles=d["poles"], magnets="halbach" if d["halbach"] else "radial", stator_diameter_mm=round(2 * d["ro"], 2), stack_mm=round(L, 2),
                   outer_diameter_mm=round(g["D"], 2), length_mm=round(g["length"], 2), gap_mm=round(d["gap"], 3), magnet_mm=round(d["lm"], 2), magnet_arc=round(d["arc"], 3),
                   tooth_mm=[round(min(s["tooth"]), 2), round(max(s["tooth"]), 2)], ring_mm=[round(min(s["ring"]), 2), round(max(s["ring"]), 2)],
                   yoke_mm=[round(min(s["yoke"]), 2), round(max(s["yoke"]), 2)], turns=wd["turns"], strands=wd["strands"], awg=wd["awg"],
                   turns_in_series_per_phase=wd["turns"] * d["slots"] // 3, wire_copper_mm2=round(wd["copper_mm2"], 4), parts_g={k: round(v, 2) for k, v in r["mass"].items()},
                   field_solutions=r["looked"], runners_up=r["others"])
    lap = d["ro"] - d["shoe"] - d["ht"]
    p4 = lambda v: [round(x, 4) for x in v] if isinstance(v, list) else round(v, 4)
    params = {k: p4(v) for k, v in dict(stack=L, ro=d["ro"], ra=g["ra"], rb=lap, ri=g["ri"], open=d["open"], tooth=s["tooth"], yoke=s["yoke"], ring=s["ring"], rg=g["rg"],
                                        rm=g["rm"], arc=d["arc"], ring_h=g["ring_h"], coat=spec["coat_mm"], coil=r["coil"], end=g["end"], d_sh=d["d_sh"], bear_od=d["bear_od"], bear_w=d["bear_w"],
                                        zc=g["zc"], cap=g["cap"], zb=g["zb"], plate=g["plate"], wall=g["wall"], tube=g["tube"], tall=g["tall"], hub=g["hub"], hub_h=g["hub_h"],
                                        skirt_i=g["skirt_i"], skirt_o=g["skirt_o"], bell_open=r["window"], base_open=r["window"], bore=r["bore"]).items()}
    params |= dict(slots=d["slots"], poles=d["poles"], halbach=d["halbach"])
    if spec["back_screws"]:
        params["back"] = dict(n=spec["back_screws"], circle=spec["back_circle_mm"], drill=SCREW[spec["back_screw"]][0], boss=SCREW[spec["back_screw"]][1], deep=2 * float(spec["back_screw"][1:]), web=p4(g["web"]), low=p4(g["low"]), fins=g["fins"] and {k: p4(v) if k != "k" else v for k, v in g["fins"].items()})
        summary["back"] = dict(screws=f"{spec['back_screws']} x {spec['back_screw']} on a {spec['back_circle_mm']:g} mm circle, the first towards +x", web_mm=round(g["web"], 2), cooling_webs=spec["back_screws"] * g["fins"]["k"] if g["fins"] else 0, at_z=0.0)
    params["shaft_out"] = spec["shaft_out_mm"]
    return params, summary


SCREW = {"M2.5": (2.05, 2.2), "M3": (2.5, 2.6), "M4": (3.3, 3.4), "M5": (4.2, 4.2)}      # search.SCREW: tap drill, boss radius
UNDRIVEN = dict(devices={"motor": dict(part="winding", pins=dict(A="phase", B="phase", C="phase"))}, leads=[])


def directions(poles: int, halbach: bool) -> dict:
    """Which way each block is magnetised: a pole pair of [where its middle is, where it points], degrees anticlockwise from +x seen from the front."""
    a = 360 / poles
    pair = [[0.0, 0.0], [a / 2, a / 2 + 90], [a, a + 180], [3 * a / 2, 3 * a / 2 - 90]]
    pair = [[round(x, 4), round(y % 360, 4)] for x, y in (pair if halbach else pair[::2])]
    return dict(first_pole_pair_at_and_points_deg=pair, then=f"the next pair {2 * a:.6g} degrees on, both angles, {poles // 2} pairs in all; seen from the shaft's end (+z)")


def powered(spec: dict, r: dict) -> dict:
    """What the motor asks of a drive, and the board that gives it."""
    wd, d, g = r["wd"], r["d"], r["g"]
    peak = (r["peak_current"] or r["curve"][-1][0]) * wd["amps_peak"]
    need = dict(volts=spec["volts"], amps=round(wd["amps_peak"], 2), amps_peak=round(peak, 1), watts=round(spec["torque_nm"] * spec["rpm"] * math.pi / 30 + r["loss"], 1),
                electrical_hz=round(r["hz"], 1), pole_pairs=d["poles"] // 2)
    board, why = D.pick(need) if spec["drive"] == "auto" else (None, [])
    lead = D.lead_for(need["amps"], need["amps_peak"])
    lay = D.layout(board, g, d, r["L"], r["phases"], lead) if board and not spec["back_screws"] else None
    return dict(need=need, board=board, why=why, lead_awg=lead[0], layout=lay, grams=D.extra_g(lay, g) if lay else {})


def kit_density(kit) -> dict:
    b = kit["board"]
    solid = b["size"][0] * b["size"][1] * b["pcb"] + 0.45 * b["size"][0] * b["size"][1] * b["behind"]            # as build.py draws it
    return dict(drive=round(b["mass_g"] / solid * 1e6, 1), sense_magnet=7550.0, leads=float(D.D_LEAD), screws=7850.0)


def undriven(spec: dict, kit: dict) -> dict | None:
    """The finding on what runs the motor, if there is one to make."""
    from ...checks import finding
    need, board = kit["need"], kit["board"]
    asks = f"{need['volts']:g} V, {need['amps']:.1f} A a phase for good and {need['amps_peak']:.0f} at the peak, {need['pole_pairs']} pole pairs, {need['electrical_hz']:.0f} Hz electrical, and the rotor's position"
    if spec["drive"] == "none":
        return finding("not_driven", "improve", "robot_motor", f"nothing powers or controls this motor yet (drive = none). It needs a three-phase drive for {asks}")
    if board and spec["back_screws"]:
        return finding("drive_to_place", "improve", "robot_motor", f"it runs on a {board['maker']} {board['id']}, which has to go in the arm: the back is flat for fastening. Its position sensor needs the magnet on the shaft's rear end; bring the three phase leads out past the stator")
    if not board:
        return finding("no_drive", "function", "robot_motor", f"no drive board Scotty knows runs this motor, so it can't be used as it is: {'; '.join(kit['why'])}. Change volts, peak_nm or rpm, "
                       f"or say drive = none and bring one for {asks}")
    if need["amps"] > board["amps"]:
        return finding("drive_heat", "improve", "drive", f"{need['amps']:.1f} A a phase for good is over the {board['amps']:g} A the {board['id']} holds bare: give it a heat sink (up to {board['amps_cooled']:g} A)")


def held(board, iron) -> dict:
    """What design.json says of each part: how it is made and what holds it."""
    made = lambda how, to, by, **k: dict(kind="made", process=how, **({"held_by": [dict(to=to, how=by)]} if to else {"root": True}), **k)
    out = dict(base=made("CNC machined", None, None), stator=made("0.2 mm sheets, laser cut or punched, bonded", "base", "bond", material="silicon steel" if iron == "silicon" else "49 % cobalt iron"), winding=made("wound by the winding table, varnished", "stator", "bond", material="copper wire, enamelled"),
               bearings=dict(kind="made", process="bought: deep-groove ball bearings", material="bearing steel", held_by=[dict(to="base", how="press")]), shaft=made("turned and ground", "bearings", "press", material="steel"),
               bell=made("CNC machined", "shaft", "bond"), back_iron=made("wire or laser cut", "bell", "bond", material="1010 steel"), magnets=made("bought blocks, ground to size", "back_iron", "bond", material="NdFeB"))
    if board:
        out |= dict(drive=dict(kind="bought", name=board["id"], maker=board["maker"], url=board["url"], checked=D.DATA["checked"], mass_g=board["mass_g"], held_by=[dict(to="base", how="screw", count=4)],
                               **({"price": board["price"]} if board["price"] else {})),
                    sense_magnet=dict(kind="bought", name="diametric magnet, 1/4 in, comes with the board", maker=board["maker"], url=board["url"], checked=D.DATA["checked"], price=0.0, held_by=[dict(to="shaft", how="bond")]),
                    leads=made("silicone wire, soldered", "drive", "solder", material="copper wire, silicone"),
                    screws=dict(kind="made", process="bought: M2.5 x 6", fastener=True, into=["drive", "base"]))
    return out


def by_limit(name: str, max_c: float) -> float:
    return next(v for t, v in LIB[name]["value"].items() if max_c <= float(t))


def coil_mm3(r: dict) -> float:
    """The volume build.py's coil blocks take: the copper's mass is spread over it."""
    d, g, L, w, coat, coil, end = r["d"], r["g"], r["L"], r["s"]["tooth"], r["d"]["coat"], r["coil"], r["g"]["end"]
    n, tall, v = len(w) - 1, g["ra"] - g["rb"] - 2 * coat, 0.0
    for q, x in enumerate(w):                                                    # trapezoids up the tooth, as the drawing has it
        rq = g["rb"] + coat + tall * q / n
        out = min(x / 2 + coat + coil, rq * math.sin(math.pi / d["slots"]) - 0.05)
        v += (0.5 if q in (0, n) else 1) * tall / n * (2 * out * (L + 2 * end) - (x + 2 * coat) * (L + 2 * coat))
    return v * d["slots"]


def coercivity(max_c: float, c: float) -> float:
    """Intrinsic coercivity (A/m) of the grade family with this working limit, at c: the makers' minimum at 20 C, less 0.6 % a kelvin."""
    return by_limit("coercivity_kA_m", max_c) * 1e3 * (1 - LIB["coercivity_per_k"]["value"] * (c - 20))


def check(spec: dict, sized: dict) -> dict:
    from ...checks import finding
    r, where, f = sized["found"], "robot_motor", []
    d, wd, turning, still = r["d"], r["wd"], r["turning"], r["still"]
    kg = r["total"] * 1e-3
    km = spec["torque_nm"] / math.sqrt(turning[3])
    hcj = coercivity(spec["magnet_max_c"], turning[2] + MAGNET_WARMER)
    checks = dict(mass_g=round(r["total"], 1), loss_W=round(r["loss"], 2), copper_W=round(turning[3], 2), iron_W=round(r["iron_w"], 2), efficiency=round(r["eff"], 4),
                  motor_constant=round(km, 4), constant_per_kg=round(km / kg, 3), torque_per_kg=round(spec["torque_nm"] / kg, 2),
                  winding_turning_C=round(turning[0], 1), winding_still_C=round(still[0], 1), rotor_C=round(turning[2], 1),
                  current_peak_A=round(wd["amps_peak"], 3), current_density_A_mm2=round(r["j"], 2), resistance_phase_hot_ohm=round(wd["ohm_phase"], 4), volts_phase_peak=round(wd["volts_phase"], 2),
                  slot_fill=round(wd["slot_fill"], 3), coil_packing=round(wd["fill"], 3), tooth_T=round(r["q"]["b_tooth"], 2), yoke_T=round(r["q"]["b_yoke"], 2), electrical_hz=round(r["hz"], 1),
                  ripple=round(r["ripple"], 4), cogging_nm=round(r["cogging"], 4), end_loss=round(1 - r["keep"], 3),
                  peak=dict(nm=r["peak_nm"], times_current=r["peak_current"] and round(r["peak_current"], 2), curve=[[a, round(b, 3)] for a, b in r["curve"]]),
                  magnets=dict(reverse_kA_m=round(r["back"] / 1e3), coercivity_kA_m=round(hcj / 1e3)),
                  field=dict(two_ways=round(r["two_ways"], 4), residual=r["left"]),
                  drive=dict(needs=sized["kit"]["need"], board=sized["summary"].get("drive"), lead_awg=sized["kit"]["lead_awg"], adds_g=round(sum(sized["kit"]["grams"].values()), 1),
                             mount_g=round(sized["kit"]["grams"].get("mount", 0), 2)),
                  mass_with_drive_g=round(r["total"] + sum(sized["kit"]["grams"].values()), 1),
                  shaped_by_field=dict(plain_iron_mass_g=r["plain_g"] and round(r["plain_g"], 1), saved_g=r["plain_g"] and round(r["plain_g"] - r["total"], 1)))
    lim = spec["winding_max_c"]
    for name, t in (("turning", turning[0]), ("with the arm held still", still[0])):
        if t > lim + 0.5 and (name == "turning" or spec["hold_still"] == "yes"):
            f.append(finding("winding_temperature", "safety" if t > CLASS_F else "function", where,
                             f"the winding settles at {t:.0f} C {name}, over the {lim:g} C asked: raise max_diameter_mm or max_length_mm, or lower the torque"))
    if spec["hold_still"] == "no" and still[0] > lim:
        f.append(finding("held_still", "improve", where, f"with the arm held still at full torque the winding would reach {still[0]:.0f} C: hold_still yes sizes for it"))
    if r["peak_current"] is None:
        f.append(finding("peak_torque", "function", where, f"the iron gives out at {r['curve'][-1][1]:.3g} N m, under the {r['peak_nm']:.3g} N m peak: lower b by asking a larger motor, or cobalt iron"))
    if r["back"] > COERCIVE * hcj:
        f.append(finding("magnets", "function", where, f"at the peak the magnets' worst spot sees {r['back'] / 1e3:.0f} kA/m against its magnetisation; the grade stands about "
                         f"{hcj / 1e3:.0f} at {turning[2] + MAGNET_WARMER:.0f} C: take a hotter grade (magnet_max_c 150 or 180)"))
    for name, v, top, unit in (("diameter", r["g"]["D"], spec["max_diameter_mm"], "mm"), ("length", r["g"]["length"], spec["max_length_mm"], "mm"), ("loss", r["loss"], spec["max_loss_w"], "W")):
        if top and v > top:
            f.append(finding(name, "function", where, f"{name} {v:.2f} {unit} is over the {top:g} asked: nothing lighter or smaller passed"))
    if r["L"] < 2:
        f.append(finding("stack", "function", where, f"a {r['L']:.1f} mm stack is too thin to make: lower max_diameter_mm"))
    board = sized["kit"]["board"]
    if x := undriven(spec, sized["kit"]):
        f.append(x)
    if abs(r["two_ways"] - 1) > TWO_WAYS:
        f.append(finding("field_solution", "function", where, f"torque by flux linkage and by the gap's stress differ by {abs(r['two_ways'] - 1) * 100:.1f} %: do not trust this field"))
    notes = [f"est: no motor from this model has been built. {r['looked']:,} cross-sections were each solved for their own field and shaped by it,",
             "the torque is a 2D field solution less an estimated end loss; the temperatures are four lumps with estimated films; neither has met a test bench",
             "the bell, base, shaft and bearings come from proportions: check_strength on the built parts before cutting metal"]
    best = max(LIB["motor_constant_per_kg"]["value"], key=lambda m: m[1])
    if checks["constant_per_kg"] > best[1]:
        notes.append(f"its motor constant, {checks['constant_per_kg']:.2f} N m/sqrt(W) a kilogram, is over the best measured in Highland's library ({best[0]}: {best[1]:g}; doi "
                     f"{', '.join(LIB['motor_constant_per_kg']['doi'][:1])}): part is this motor's bare structure, and no one has built it")
    if board:
        notes.append(f"it runs on a {board['maker']} {board['id']} ({board['url']}), picked by its maker's figures, not tried. Still to wire: the {spec['volts']:g} V supply ({board['power']}) and the bus ({board['bus']})")
    if d["halbach"]:
        notes.append("steered magnets: order the narrow blocks magnetised along their width, and glue in a jig, because neighbours push each other out")
    return dict(checks=dict(checks, sources={k: v["doi"] for k, v in LIB.items() if isinstance(v, dict) and v["doi"]}), findings=f, notes=notes)


def verify(spec: dict, sized: dict, facts: dict) -> dict:
    """The built solids against the sizing: solids, overlaps and mass (build.py's facts)."""
    from ...checks import finding
    from ...fea import TABLE
    f, said = [], sized["checks"]["mass_g"]                                   # the answer so far, as models.build() hands it over
    dens = {k: v if isinstance(v, (int, float)) else TABLE[v]["density"] for k, v in sized["materials"].items()}
    kit = ("drive", "sense_magnet", "leads", "screws")
    built = sum(facts[f"mm3_{k}"] * dens[k] * 1e-6 for k in dens if k not in kit)
    off = built / (said + sized["checks"]["drive"]["mount_g"]) - 1
    if abs(off) > MASS_OFF:
        f.append(finding("geometry", "function", "robot_motor", f"the drawn motor weighs {built:.0f} g, the sizing says {said:.0f} g"))
    if facts["overlap_mm3"] > 0.5:
        f.append(finding("geometry", "function", "robot_motor", f"parts overlap by {facts['overlap_mm3']:.1f} mm3"))
    if facts["bad"]:
        f.append(finding("geometry", "function", "robot_motor", f"{facts['bad']:.0f} parts are not valid closed solids"))
    out = dict(built=dict(mass_g=round(built, 1), against_sizing=round(off, 4), overlap_mm3=round(facts["overlap_mm3"], 2)))
    if spec["back_screws"] and "built" in sized:
        out["structure"], more = stressed(spec, sized)
        f += more
    return dict(checks=out, findings=f)


def turning_part(spec: dict, sized: dict) -> tuple[list, dict | None]:
    """The drawn bell in 3D, held at its hub, with the ring and the magnets on its rim: the peak torque with a 20 g knock across and along, and the
    magnets' pull with the rotor a tenth of the gap off centre. How far the ring's far end swings in is taken from the disc's tilt."""
    from ... import fea
    from ...checks import finding
    p, metal, grams = sized["params"], sized["materials"]["bell"], sized["sizing"]["parts_g"]
    step = str(Path(sized["built"]["out_dir"]) / next(q["step"] for q in sized["built"]["parts"] if q["id"] == "bell"))
    seen = fea.run(dict(step=step, material=metal, faces_only=True))
    bore = [f["id"] for f in seen.get("faces", []) if f["kind"] == "cylinder" and abs(f["radius_mm"] - p["d_sh"] / 2) < 0.03]
    rim = [f["id"] for f in seen.get("faces", []) if f["kind"] == "plane" and f["normal"][2] < -0.99 and f["centre"][2] < min(q["centre"][2] for q in seen["faces"] if q["kind"] == "plane") + 0.05]
    if not bore or not rim: return [finding("structure", "function", "bell", f"the bell could not be solved in 3D: {seen.get('error', 'its bore or rim was not found')[-300:]}")], None
    gap, L, grams, z = p["rg"] - p["ro"], p["stack"], grams["back_iron"] + grams["magnets"], -p["back"]["low"]
    pull = math.pi * p["rg"] * L * 1e-6 * 0.5 / (2 * 4e-7 * math.pi) * 0.1 * gap / (gap + p["rm"] - p["rg"])          # N, at 0.5 T2 mean in the gap
    knock = grams * 1e-3 * 20 * 9.80665
    F = knock + pull
    arm = sized["checks"]["peak"]["nm"] * 1e3 / F                       # the torque: the pull across set off to one side
    run = lambda way, at: fea.run(dict(step=step, material=metal, modes=0, mesh_check=False, fixed=[dict(faces=bore)], accel_g=[x * F / grams / 9.80665e-3 for x in way], masses=[dict(faces=rim, mass_g=grams, at=at)]))
    got = [run([1, 0, 0], [0, 0, z]), run([1, 0, 0], [0, arm, z]), run([0, 0, 1], [0, 0, z])]
    if e := next((q["error"] for q in got if "error" in q), None): return [finding("structure", "function", "bell", f"the bell could not be solved in 3D: {e[-300:]}")], None
    top, allowed = max((q["peak_away_MPa"] for q in got), key=lambda q: q["von_mises"]), fea.TABLE[metal]["yield_MPa"] / 1.5
    out = dict(stress_MPa=top["von_mises"], at=top["at"], allowed_MPa=round(allowed, 1), tilts_mm=got[0]["max_deflection_mm"]["value"] / p["skirt_i"] * (p["zc"] + L / 2))
    return [finding("structure", "safety", "bell", f"the bell reaches {top['von_mises']:.0f} MPa with the peak torque and a 20 g knock, over the {allowed:.0f} MPa allowed ({metal}, yield / 1.5): raise bell_min_mm")] if top["von_mises"] > allowed else [], out


def stressed(spec: dict, sized: dict) -> tuple[dict, list]:
    """The drawn base in 3D (stress_and_modes' solver), held at its tapped holes: the peak torque, and with it a 20 g knock across and along the
    axis on all that the base carries. The load is a weight held to the bearing seats, set off to one side until its pull is the torque too, so
    the webs carry the torque from the tube as well, which in the motor goes from the stator straight to the ring."""
    import os
    from concurrent.futures import ThreadPoolExecutor
    from ... import fea
    from ...checks import finding
    p, metal, peak = sized["params"], sized["materials"]["base"], sized["checks"]["peak"]["nm"]
    step = str(Path(sized["built"]["out_dir"]) / next(q["step"] for q in sized["built"]["parts"] if q["id"] == "base"))
    bad = lambda why: (dict(error=why), [finding("structure", "function", "base", f"the base could not be solved in 3D: {why[-300:]}")])
    seen = fea.run(dict(step=step, material=metal, faces_only=True))
    if "error" in seen: return bad(seen["error"])
    find = lambda r: [f["id"] for f in seen["faces"] if f["kind"] == "cylinder" and abs(f["radius_mm"] - r) < 0.03 and abs(f["axis"][2]) > 0.99]
    bore, holes = find(p["bear_od"] / 2), find(p["back"]["drill"] / 2)
    if not bore or not holes: return bad("its bearing seats or screw holes were not found in the drawing")
    F = sized["checks"]["mass_g"] * 1e-3 * 20 * 9.80665
    arm, z = peak * 1e3 / F, p["ring_h"] / 2 - p["back"]["low"]
    ways = {"across": ([1, 0, 0], [0, arm, z]), "between": ([0.5 ** .5, 0.5 ** .5, 0], [-arm * 0.5 ** .5, arm * 0.5 ** .5, z]), "along": ([0, 0, 1], [0, 0, z])}
    run = lambda w: fea.run(dict(step=step, material=metal, modes=0, mesh_check=False, fixed=[dict(faces=holes)], accel_g=[x * F / 0.980665 for x in w[0]], masses=[dict(faces=bore, mass_g=100.0, at=w[1])]))
    with ThreadPoolExecutor(1 if os.environ.get("SCOTTY_CORES") else 3) as pool:   # a set share goes to CalculiX itself, one solve after another
        got = dict(zip(ways, pool.map(run, ways.values())))
    if e := next((r["error"] for r in got.values() if "error" in r), None): return bad(e)
    more, spin = turning_part(spec, sized)
    top = max((r["peak_away_MPa"] for r in got.values()), key=lambda q: q["von_mises"])
    allowed = fea.TABLE[metal]["yield_MPa"] / 1.5
    num = dict(stress_MPa=top["von_mises"], at=top["at"], allowed_MPa=round(allowed, 1), safety=round(1.5 * allowed / top["von_mises"], 2), moves_mm=max(r["max_deflection_mm"]["value"] for r in got.values()))
    if spin:
        num["rotor"], gap = spin, sized["sizing"]["gap_mm"]
        spin["gap_closes_mm"] = round(spin.pop("tilts_mm") + num["moves_mm"], 3)
        if spin["gap_closes_mm"] > gap / 4:
            more.append(finding("gap_closes", "function", "bell", f"a 20 g knock and the magnets' pull close the {gap:.2f} mm gap by {spin['gap_closes_mm']:.2f} mm, over a quarter of it: raise bell_min_mm or gap_mm"))
    return num, more + ([finding("structure", "safety", "base", f"the base reaches {top['von_mises']:.0f} MPa with the peak torque and a 20 g knock, over the {allowed:.0f} MPa allowed ({metal}, yield / 1.5): raise wall_min_mm")] if top["von_mises"] > allowed else [])
