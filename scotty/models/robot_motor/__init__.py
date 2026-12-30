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
ROOT = 1.45                                             # bracket.PEAK
CLASS_F, COERCIVE, TWO_WAYS, MASS_OFF = 155.0, 0.85, 0.03, 0.05
LIB = json.loads((HERE / "library.json").read_text())      # published numbers with their sources
MAGNET_WARMER = 10.0                                    # K the magnets are taken over the solved rotor (est)


def size(spec: dict, out_dir: str) -> dict:
    if spec["magnet_grade"] > (top := by_limit("strongest_grade", spec["magnet_max_c"])):
        return {"error": f"magnet_grade = {spec['magnet_grade']} is not made for {spec['magnet_max_c']:g} C: the strongest sold at that working limit is N{top}"}
    if bad := no_mount(spec["mount"]):
        return {"error": bad}
    uv = shutil.which("uv")
    if not uv:
        return {"error": "uv is not installed: see https://docs.astral.sh/uv/ (it fetches the field solver's scipy)"}
    from ...cfd import uv_python
    from ..sweep import _cores
    import os
    job = dict(spec, hold_still=spec["hold_still"] == "yes", magnet_c=70.0, cores=_cores(os.cpu_count() or 4)[0])
    env = dict(os.environ, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", VECLIB_MAXIMUM_THREADS="1")
    r = uv_python(uv, str(HERE / "search.py"), PKGS, job, 1800, env=env)
    if "error" in r:
        return r
    if spec["mount"]:
        r = grown(spec, r, lambda more: uv_python(uv, str(HERE / "search.py"), PKGS, dict(job, **more), 900, env=env))
        if "error" in r:
            return r
    d, g, wd, L = r["d"], r["g"], r["wd"], r["L"]
    params, summary = drawing(spec, r)
    b = r.get("bracket")
    metal = "AZ31B-H24" if spec["structure"] != "aluminium" else None
    M = r["mass"]
    summary["winding"] = D.coils(d["slots"], d["poles"], r["phases"])
    kit = powered(spec, r)
    params["drive"], lay = kit["layout"] or 0, kit["layout"]
    if lay:
        summary["drive"], summary["length_with_drive_mm"] = lay["board"], round(g["zc"] + g["hub_h"] - (lay["z_pcb"] - lay["pcb"] - lay["behind"]), 2)
    return dict(params=params, summary=summary, found=r, kit=kit, timeout_s=300, held=held(kit["board"], spec["iron"]), wiring=D.wiring(lay, wd["amps_peak"], b["dz"] if b else 0.0) if lay else UNDRIVEN,
                materials=(kit_density(kit) if lay else {}) | dict(stator=round((8120 if spec["iron"] == "cobalt" else 7650) * .95, 1), winding=0, magnets=7550.0, back_iron=7850.0, bell=metal or "7075-T6", base=b["material"] if b else metal or "6061-T6",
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
                                        rm=g["rm"], arc=d["arc"], ring_h=g["ring_h"], coat=0.2, coil=r["coil"], end=g["end"], d_sh=d["d_sh"], bear_od=d["bear_od"], bear_w=d["bear_w"],
                                        zc=g["zc"], cap=g["cap"], zb=g["zb"], plate=g["plate"], wall=g["wall"], tube=g["tube"], tall=g["tall"], hub=g["hub"], hub_h=g["hub_h"],
                                        skirt_i=g["skirt_i"], skirt_o=g["skirt_o"], bell_open=r["window"], base_open=r["window"]).items()}
    params |= dict(slots=d["slots"], poles=d["poles"], halbach=d["halbach"], bracket=0)
    b = r.get("bracket")
    if b:
        params["bracket"] = dict(tubes=b["tubes"], slabs=b["slabs"], dz=round(b["dz"], 4), face=spec["mount"]["face_mm"], holes=[[x, round(z - b["dz"], 4)] for x, z in spec["mount"]["holes_mm"]], hole=spec["mount"]["hole_mm"])
        summary["bracket"] = dict(material=b["material"], grams=round(b["grams"], 1), ribs_mm=b["ribs"], rib_height_mm=b["H"], webs=b["webs"], frames_solved=b["solved"], solved_in_3d=b.get("tries"), motor_centre_z_mm=round(b["dz"], 2))
    return params, summary


def grown(spec: dict, r: dict, again) -> dict:
    """The motor whose bracket holds when its drawing is solved in 3D: grown on beams, solved, and grown anew with what the solution taught
    until it holds with little to spare. The lightest that held is kept; if none did, the last, and verify() says so."""
    import tempfile
    from ... import cad, fea
    bare, root, give, kept, tries = r.pop("bare"), ROOT, 1.0, None, []
    for turn in range(4):
        params, _ = drawing(spec, r)
        b = r["bracket"]
        with tempfile.TemporaryDirectory(prefix="scotty-bracket-") as out:
            built = cad.build(str(HERE / "bracket_build.py"), out, dict(bracket=params["bracket"]), timeout_s=120)
            got = built if "error" in built else solved(Path(built["out_dir"]) / built["parts"][0]["step"], b["material"], params, spec, r["peak_nm"])
        allowed = fea.TABLE[b["material"]]["yield_MPa"] / 1.5
        tries.append(dict(grams=round(b["grams"], 1), **{k: got[k] for k in ("stress_MPa", "moves_mm", "error") if k in got}))
        if "error" in got:
            root *= 1.1                                                    # another shape: this one could not be drawn or meshed
        else:
            hard, soft = got["stress_MPa"] / allowed, got["moves_mm"] / spec["moves_max_mm"]
            if hard <= 1 and soft <= 1 and (kept is None or b["grams"] < kept["bracket"]["grams"]): kept = r
            if (hard <= 1 and soft <= 1 and max(hard, soft) > 0.88) or turn == 3: break
            root = min(8.0, max(0.7, root * (hard * 1.05 if b["stress"] > 0.8 * b["allowed"] or hard > 1 else 1)))
            give = min(4.0, max(0.5, give * soft * 1.05 if b["pinion"] > 0.6 * spec["moves_max_mm"] / give or soft > 1 else give))
        nxt = again(dict(again=json.loads(json.dumps(bare)), root=root, give=give, near=[b["metal"], b["H"]]))
        if "error" in nxt: break
        nxt.update(looked=r["looked"], others=r["others"], seconds=r["seconds"])
        r = nxt
    out = kept or r
    out["bracket"]["tries"] = tries
    return out


UNDRIVEN = dict(devices={"motor": dict(part="winding", pins=dict(A="phase", B="phase", C="phase"))}, leads=[])


def no_mount(m) -> str | None:
    """What is wrong with the mount given, if anything."""
    if m is None: return None
    say = "mount is {face_mm: the face's distance from the motor's axis, holes_mm: [[x, z], ...] with 2 to 8 screws, hole_mm: 2 to 13}"
    num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
    if set(m) != {"face_mm", "holes_mm", "hole_mm"} or not (num(m["face_mm"]) and num(m["hole_mm"]) and 2 <= m["hole_mm"] <= 13 and 15 <= m["face_mm"] <= 500):
        return say
    h = m["holes_mm"]
    if not isinstance(h, list) or not 2 <= len(h) <= 8 or not all(isinstance(q, (list, tuple)) and len(q) == 2 and all(num(x) and abs(x) <= 500 for x in q) for q in h):
        return say
    if sorted(q[0] for q in h) != sorted(-q[0] for q in h) or any((-x, z) not in {tuple(q) for q in map(tuple, h)} for x, z in h):
        return "mount: the screws have to stand the same on both sides of the motor's axis (every [x, z] with its [-x, z])"
    return None


def powered(spec: dict, r: dict) -> dict:
    """What the motor asks of a drive, and the board that gives it."""
    wd, d, g = r["wd"], r["d"], r["g"]
    peak = (r["peak_current"] or r["curve"][-1][0]) * wd["amps_peak"]
    need = dict(volts=spec["volts"], amps=round(wd["amps_peak"], 2), amps_peak=round(peak, 1), watts=round(spec["torque_nm"] * spec["rpm"] * math.pi / 30 + r["loss"], 1),
                electrical_hz=round(r["hz"], 1), pole_pairs=d["poles"] // 2)
    board, why = D.pick(need) if spec["drive"] == "auto" else (None, [])
    lead = D.lead_for(need["amps"], need["amps_peak"])
    lay = D.layout(board, g, d, r["L"], r["phases"], lead, bool(spec["mount"])) if board else None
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
    d, g, L, w, coat, coil, end = r["d"], r["g"], r["L"], r["s"]["tooth"], 0.2, r["coil"], r["g"]["end"]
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
                  slot_fill=round(wd["fill"], 3), tooth_T=round(r["q"]["b_tooth"], 2), yoke_T=round(r["q"]["b_yoke"], 2), electrical_hz=round(r["hz"], 1),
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
    if spec["mount"] and "built" in sized:
        out["structure"], more = stressed(spec, sized)
        f += more
    return dict(checks=out, findings=f)


def solved(step, metal: str, p: dict, spec: dict, peak: float) -> dict:
    """The drawn bracket in 3D (stress_and_modes' solver): the side load at its place beyond the front face, across and towards the screws'
    face, with the peak torque either way; the screws' holes held. The load is a weight held to the bearing seats and set off to one side
    until its pull is the torque too, so the webs carry the torque as well, which in the motor goes from the stator straight to the ring."""
    from concurrent.futures import ThreadPoolExecutor
    from ... import fea
    m = spec["mount"]
    seen = fea.run(dict(step=str(step), material=metal, faces_only=True))
    if "error" in seen: return seen
    near = lambda f, r, axis: f["kind"] == "cylinder" and abs(f["radius_mm"] - r) < 0.03 and abs(f["axis"][axis]) > 0.99
    bore, holes = ([f["id"] for f in seen["faces"] if near(f, r, a)] for r, a in ((p["bear_od"] / 2, 2), (m["hole_mm"] / 2, 1)))
    if not bore or not holes: return dict(error="its bearing seats or screw holes were not found in the drawing")
    F, z = max(spec["side_load_n"], 20.0), p["zc"] + p["hub_h"] + spec["side_load_mm"] + p["bracket"]["dz"]
    g, arm = F / 0.1 / 9.80665, peak * 1e3 / F
    r, (lo, hi) = p["bear_od"] / 2, (p["bracket"]["tubes"][1][k] + p["bracket"]["dz"] for k in (2, 3))
    seats = [[x * r, y * r, h] for h in (lo, hi) for x, y in ((1, 0), (-1, 0), (0, 1), (0, -1))]          # the seats move as one: where they go, the shaft's end goes

    def case(c):
        return fea.run(dict(step=str(step), material=metal, modes=0, mesh_check=False, probes=seats, fixed=[dict(faces=holes)], accel_g=[g, 0, 0] if c[0] == "x" else [0, -g, 0],
                            masses=[dict(faces=bore, mass_g=100.0, at=[0, c[1] * arm, z] if c[0] == "x" else [arm, 0, z])]))
    with ThreadPoolExecutor(3) as pool:
        got = list(pool.map(case, (("x", 1), ("x", -1), ("y", 1))))
    if bad := next((r for r in got if "error" in r), None): return bad
    top = max(got, key=lambda r: r["peak_away_MPa"]["von_mises"])
    def end(r):
        a, b = ([sum(q["deflection_mm"][k] for q in r["probes"][i:i + 4]) / 4 for k in (0, 1)] for i in (0, 4))
        return math.hypot(*(u + (v - u) * (z - lo) / (hi - lo) for u, v in zip(a, b)))
    return dict(stress_MPa=top["peak_away_MPa"]["von_mises"], at=top["peak_away_MPa"]["at"], moves_mm=round(max(map(end, got)), 4))


def stressed(spec: dict, sized: dict) -> tuple[dict, list]:
    from ... import fea
    from ...checks import finding
    s = sized["sizing"]["bracket"]
    step = next(q["step"] for q in sized["built"]["parts"] if q["id"] == "base")
    r = solved(Path(sized["built"]["out_dir"]) / step, s["material"], sized["params"], spec, sized["checks"]["peak"]["nm"])
    if "error" in r:
        return r, [finding("structure", "function", "base", f"the bracket could not be solved in 3D: {r['error'][-300:]}")]
    allowed = fea.TABLE[s["material"]]["yield_MPa"] / 1.5
    num = dict(r, allowed_MPa=round(allowed, 1), safety=round(1.5 * allowed / r["stress_MPa"], 2))
    return num, [finding("structure", "safety", "base", f"the bracket reaches {r['stress_MPa']:.0f} MPa under the side load and the peak torque, over the {allowed:.0f} MPa allowed "
                         f"({s['material']}, yield / 1.5): raise wall_min_mm")] if r["stress_MPa"] > allowed else []
