"""The actuator model: what a robot's joint needs in; a whole planetary-geared joint actuator out, every part its own solid.
size.py holds the method and its sources, gears.py the teeth. The motor is the motor model's, called, not copied.

Every simplification, so nobody reads more into the actuator than is there. None from this model has been built.

Gears
- Planetary stages, the ring held, sun in, carrier out: 1 to 4 of them. Full-depth 20 degree spur teeth with no profile
  shift, so no sun or planet has under 18 teeth (none is undercut); the rings' teeth are cut 0.2 module short to clear the
  planets' fillets. Sun + ring divides by the planet count, so equally spaced planets go in; neighbours clear each other by
  at least a carrier web.
- Bending and contact by AGMA's method as Shigley gives it, with the tooth's J factor worked out from the drawn outline, at
  the continuous torque for 1e7 tooth loads and at the peak torque for 1e5 (an estimate of a joint's life, not given by
  the spec). Grade 1 steel, 99 % reliability, quality 8. The ring's tooth is taken as a rack's, the thinner. The heaviest
  loaded planet's share is IEC 61400-4's. Not checked: scuffing, micropitting, wear, a seized or struck joint (no shock
  factor: the peak is the peak), tooth deflection, noise. 17-4 PH is not in AGMA's table: its numbers are estimates.
- Backlash is 0.06 module a mesh, drawn and counted in J. What it comes to at the output is not worked out.
- Efficiency is mesh friction (0.08, est) and 1 % a stage for bearings and grease (est); grease drag at cold is not in it.

Bearings
- Each planet runs on a needle cage (static load at peak, life at the continuous torque and full speed) or, where none
  fits, straight on its hardened greased pin (pressure and pressure x speed, both limits est).
- The motor's two bearings are the motor model's sizes and carry almost nothing here; their life is not checked.
- The output runs on two thin ball bearings side by side, at least 0.3 x the last ring's diameter in the bore. The spec has no side
  load or bending moment on the joint, so none is checked: the moment the pair can stand at rest is reported.

Structure
- Carriers (7075): the pins' bending and bearing pressure, the webs' bending, the hub's torsion. Housing (6061): torsion
  only. Not checked: carrier wind-up, the housing under the limb's bending, stiffness, resonance. FEA on the STEP files can.
- Rings, sun 1, the bell, the two housings, the cover and the output flange are held by retaining compound, so it does
  not come apart without heat. The bonds carrying torque are checked, at half a data sheet's strength. The mounting
  screws are checked for grip by friction; their threads are not.

Motor and heat
- The motor is sized by the motor model as it stands, in open 25 C air at airflow_m_s. Inside a closed housing it runs
  hotter; that is not solved. What is worked out is the housing's own temperature with no frame to carry heat away, and
  the heat the frame has to take. Peak torque: the time from the working temperature to the winding's limit with no
  heat leaving, and the speed the supply still reaches. The motor model has no saturation, so the current at peak is low.
- The bell's propeller mount is replaced by a plain boss, as long as its bond needs.

Geometry
- No fillets, chamfers, seals, shims, thrust washers, retaining rings, wires or encoder. The drive board is an envelope
  (a notched 1.6 mm board and a ring of parts on it), not a circuit.
"""
from __future__ import annotations

import math

import numpy as np

from . import gears as G
from .size import (AL_SHEAR, BOND, D_BOARD, HOUSING_SHEAR, MU, NEEDLES, PEAK_S, P_PLAIN, PIN_OK, PV_PLAIN, SF_BEND, SF_CONTACT, SF_GRIP,
                   design, web_stress)

HOT = 80.0                # C: a housing over this burns a hand and cooks the grease
SUPPLY = 0.95             # of it, what the motor model lets the motor use
STEEL_NAME = {"8620 carburised": "8620 steel, case carburised HRC 58-62", "17-4 PH H900": "17-4 PH H900"}
MADE = dict(stator=("0.2 mm electrical steel laminations", "stamped, stacked, coated"), winding=("copper winding", "wound"),
            magnets=("NdFeB magnets", "sintered, cut"), flux_ring=("low-carbon steel", "turned"), bell=("7075-T6", "CNC"),
            housing=("6061-T6", "CNC"), cover=("6061-T6", "CNC"), carrier=("7075-T6", "CNC"), output=("7075-T6", "CNC"),
            shaft=("hardened steel", "ground"), pin=("100Cr6 steel, hardened", "ground"), board=("FR4 board and its parts", "PCB"))
ROLE = dict(winding="stator", magnets="rotor", flux_ring="rotor", bell="rotor", cover="housing", needle="bearing")


def size(spec: dict, out_dir: str) -> dict:
    if spec["peak_nm"] < spec["continuous_nm"]:
        return {"error": f"peak_nm = {spec['peak_nm']:g} N m is outside the allowed range for a continuous_nm of "
                         f"{spec['continuous_nm']:g} N m, {spec['continuous_nm']:g} to 1500 N m"}
    if spec["speed_rad_s"] * spec["continuous_nm"] > 4000:
        return {"error": f"{spec['continuous_nm']:g} N m at {spec['speed_rad_s']:g} rad/s is {spec['speed_rad_s'] * spec['continuous_nm']:.0f} "
                         "W: over the 4000 W this model designs for, as the motor model stops at 5000 W"}
    d = design(spec)
    if "error" in d:
        return d
    tr, (mspec, ms, mc), lay = d["train"], d["motor"], d
    stages, flat = tr["stages"], lambda q: [[round(float(x), 4) for x in r] for r in q]
    teeth, gear = {}, []
    for x in lay["gear"]:
        key = f"{'ring' if x.get('inside') else 'z'}{x['z']}m{x['m']:g}"
        runs = [G.ring_space(x["z"])] if x.get("inside") else G.half_tooth(x["z"])
        teeth[key] = [[[round(float(r) * x["m"], 6), round(float(h), 8)] for r, h in run] for run in runs]
        gear.append({k: round(float(v), 6) if isinstance(v, float) else v for k, v in x.items() if k != "m"} | {"teeth": key})
    last, held, order, mats = len(stages), {}, [], {}

    def add(q, *to, **more):
        """One part, in the order it goes together: what holds it, (to, how, the play between them)."""
        kind = q.split("_")[0].rstrip("0123456789")
        kind = q if q in MADE else kind
        mat, how = MADE.get(kind, (STEEL_NAME[spec["gear_material"]], "hobbed or shaped, hardened, ground"))
        held[q] = dict(kind="made", role=ROLE.get(kind, kind), material=mat, process=how,
                       held_by=[dict(to=t, how=h, **({"clearance_mm": c} if c else {})) for t, h, c in to]) | more
        order.append(q)
        mats[q] = mc_mats[q] if q in mc_mats else mat if mat in ("7075-T6", "6061-T6", "17-4 PH H900") else round(
            D_BOARD if kind == "board" else 5100 if kind == "bearing" else 2700 if kind == "needle" else 7850, 1)

    def bought(name, standard):
        return dict(kind="bought", name=name, standard=standard, material="bearing steel", process="bought")

    mc_mats = {k: v for k, v in ms["design"]["mass"]["materials"].items() if k in ("stator", "winding", "magnets", "flux_ring", "bell")}
    g, air = ms["design"]["g"], G.THIN * 2
    small = {2: "682", 3: "693", 4: "684", 5: "685", 6: "686", 8: "688", 10: "6800", 12: "6801", 15: "6802", 20: "6804", 25: "6805"}
    b_name = f"{small.get(g['d_sh'], 'miniature')} deep-groove ball bearing, {g['d_sh']:g} x {g['bear_od']:g} x {g['bear_w']:g} mm"
    add("housing_back", root=True)
    add("board", ("housing_back", "bond", 0))
    add("stator", ("housing_back", "bond", 0))
    add("winding", ("stator", "wound on", 0))
    add("bearing_back", ("housing_back", "press fit", 0), **bought(b_name, "ISO 15"))
    add("bearing_front", ("housing_back", "press fit", 0), **bought(b_name, "ISO 15"))
    add("shaft", ("bearing_back", "press fit", 0), ("bearing_front", "press fit", 0))
    add("bell", ("shaft", "bond", 0))
    add("flux_ring", ("bell", "bond", 0))
    add("magnets", ("flux_ring", "bond", 0))
    add("housing_front", ("housing_back", "bond", 0))
    for j, st in enumerate(stages, 1):
        add(f"ring{j}", ("housing_front", "bond", 0))
        add(f"sun{j}", ("shaft", "bond", 0) if j == 1 else (f"carrier{j - 1}", "spline and bond", 0))
        for k in range(1, st["n"] + 1):
            on = [(f"ring{j}", "gear mesh", round(air * st["m"] + 0.02, 3)), (f"sun{j}", "gear mesh", round(air * st["m"] + 0.02, 3))]
            add(f"planet{j}_{k}", *on)
            if st["nd"] >= 0:
                fw, ew, u, *_ = NEEDLES[st["nd"]]
                add(f"needle{j}_{k}", (f"planet{j}_{k}", "runs in", 0), **bought(f"K {fw}x{ew}x{u} needle roller and cage assembly", "ISO 3030"))
            add(f"pin{j}_{k}", (f"{'needle' if st['nd'] >= 0 else 'planet'}{j}_{k}", "runs on", 0))
        add(f"carrier{j}", *[(f"pin{j}_{k}", "press fit", 0) for k in range(1, st["n"] + 1)])
    ob = lay["output_bearing"]
    for k in (1, 2):
        add(f"bearing_out{k}", (f"carrier{last}", "press fit", 0),
            **bought(f"{ob['name']} deep-groove ball bearing, {ob['bore']} x {ob['od']} x {ob['width']} mm", "ISO 15"))
    add("cover", ("housing_front", "bond", 0), ("bearing_out1", "press fit", 0), ("bearing_out2", "press fit", 0))
    add("output", (f"carrier{last}", "bond", 0))

    params = dict(turned={k: flat(v) for k, v in lay["turned"].items()}, holes={k: flat(v) for k, v in lay["holes"].items()},
                  bosses=flat(lay["bosses"]), at={k: [round(x, 6) for x in v] for k, v in lay["at"].items()}, teeth=teeth, gear=gear,
                  cages={k: {q: round(float(x), 4) if isinstance(x, float) else x for q, x in v.items()} for k, v in lay["cages"].items()},
                  motor=ms["params"] | dict(boss=lay["boss"], r_boss=round(lay["r_boss"], 4)), motor_z=round(lay["motor_z"], 4), order=order)
    k = ms["summary"]
    summary = dict(
        ratio=round(tr["i"], 4), diameter_mm=round(lay["diameter"], 2), length_mm=round(lay["length"], 2),
        gears=[dict(sun=s["s"], planet=s["p"], ring=s["r"], planets=s["n"], module_mm=s["m"], face_mm=s["b"], material=spec["gear_material"])
               for s in stages],
        motor=dict({q: mspec[q] for q in ("power_w", "rpm", "volts", "max_diameter_mm", "airflow_m_s")},
                   **{q: k[q] for q in ("outer_diameter_mm", "stack_mm", "stator_diameter_mm", "slots", "poles", "turns", "kv", "shaft_mm")}),
        output_bearing=f"2 x {ob['name']}", mount=dict(zip(("screw", "count", "radius_mm"), (f"M{lay['bolt_back'][0]:g}", lay["bolt_back"][1], round(lay["bolt_back"][2], 2)))),
        output_mount=dict(zip(("screw", "count", "radius_mm"), (f"M{lay['bolt_out'][0]:g}", lay["bolt_out"][1], round(lay["bolt_out"][2], 2)))),
        parts_g={q: round(float(x), 2) for q, x in lay["grams"].items()})
    return dict(params=params, summary=summary, materials=mats, held=held, design=d)


def housing_heat(spec, d, loss) -> tuple[float, float]:
    """(the housing's temperature with nothing but air to take the loss, the watts it sheds at HOT)."""
    from ...heat import EPS, film
    D, L = d["diameter"] / 1000, d["length"] / 1000
    top = math.pi / 4 * D * D
    shed = lambda t: film(math.pi * D * L + 2 * top, D, spec["airflow_m_s"], top, L, D / 4, EPS, t, 25.0) * (t - 25.0)
    lo, hi = 25.0, 2000.0
    for _ in range(50):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if shed(mid) < loss else (lo, mid)
    return lo, shed(HOT)


def check(spec: dict, sized: dict) -> dict:
    from ...checks import finding
    d = sized["design"]
    tr, (mspec, ms, mc), where = d["train"], d["motor"], "actuator"
    out_w = spec["continuous_nm"] * spec["speed_rad_s"]
    gear_loss = out_w * (1 / tr["eta"] - 1)
    loss = mc["checks"]["loss_W"] + gear_loss
    alone, sheds = housing_heat(spec, d, loss)
    hot = d["hot"]                                       # the motor at peak torque, and the joint speed the supply reaches there
    reach = max(0.0, (SUPPLY * mspec["volts"] - hot["amps"] * hot["r"]) / hot["ke"] / tr["i"])
    ob, hub, info = d["output_bearing"], d["hub"], d["info"]
    rows = []
    for st, x in zip(tr["stages"], info):
        f, pin = 2 * st["ft_p"], st["pin"]
        tall = st["b"] + 2 * d["gap"] + x["plate"]
        one = {q: np.array([float(v)]) for q, v in st.items() if isinstance(v, (int, float))}
        row = dict(ratio=round(st["i"], 4), safety={q: st["sf"][q] for q in st["sf"]}, torque_out_nm=round(st["tc"], 3), peak_out_nm=round(st["tp"], 3),
                   pitch_speed_m_s=round(st["v"], 2), efficiency=round(st["eta"], 4), planet_load_N=round(2 * st["ft_c"], 1), planet_peak_N=round(f, 1),
                   pin_mm=pin, pin_bending_sf=round(2 * PIN_OK / (32 * f * tall / 8 / (math.pi * pin ** 3)), 2),
                   web_bending_sf=round(503 / float(web_stress(one, st["m"], st["a"], pin, f, tall, d["gap"])[0]), 1))
        if st["nd"] >= 0:
            fw, ew, u, c, c0 = NEEDLES[st["nd"]]
            row["planet_bearing"] = dict(name=f"K {fw}x{ew}x{u}", static_sf=round(c0 * 1000 / f, 2),
                                         life_h=round((c * 500 / st["ft_c"]) ** (10 / 3) * 1e6 / (st["wp"] / (2 * math.pi) * 3600)))
        else:
            row["planet_bearing"] = dict(name=f"plain, {pin:g} mm pin", peak_MPa=round(f / (st["b"] * pin), 1), allowed_MPa=P_PLAIN,
                                         pv_MPa_m_s=round(2 * st["ft_c"] / (st["b"] * pin) * st["wp"] * pin / 2000, 2), allowed_pv=PV_PLAIN)
        rows.append(row)
    bend = min(min(v for q, v in st["sf"].items() if "bending" in q) for st in tr["stages"])
    cont = min(min(v for q, v in st["sf"].items() if "contact" in q) for st in tr["stages"])
    tau_hub = 1000 * spec["peak_nm"] * ob["bore"] / 2 / (math.pi / 2 * ((ob["bore"] / 2) ** 4 - (ob["bore"] / 2 - hub) ** 4))
    tau_shell = 1000 * spec["peak_nm"] / (2 * math.pi * d["rmi"] ** 2 * d["wall"])
    bond = max(d["weld"], key=d["weld"].get)
    checks = dict(mass_g=round(d["mass"], 1), diameter_mm=round(d["diameter"], 2), length_mm=round(d["length"], 2), ratio=round(tr["i"], 4),
                  stages=rows, bending_sf=bend, contact_sf=cont, gear_efficiency=round(tr["eta"], 4),
                  efficiency=round(out_w / (out_w + loss), 4), gear_loss_W=round(gear_loss, 1), loss_W=round(loss, 1),
                  motor={q: mc["checks"][q] for q in ("mass_g", "loss_W", "winding_C", "magnet_C", "current_A", "efficiency", "supply_share")},
                  peak_current_A=round(hot["amps"], 1), peak_seconds=round(d["seconds"], 2), speed_at_peak_rad_s=round(reach, 2),
                  hub_torsion_sf=round(AL_SHEAR / tau_hub, 1), housing_torsion_sf=round(HOUSING_SHEAR / tau_shell, 1),
                  bond=dict(weakest=bond, shear_MPa=round(d["weld"][bond], 1), safety_factor=round(BOND / d["weld"][bond], 2), needed=SF_GRIP),
                  output_bearing=dict(name=ob["name"], static_N=round(ob["C0"] * 1000), moment_at_rest_nm=round(ob["C0"] * ob["width"], 1)),
                  housing_alone_C=round(alone, 1), sheds_W=round(sheds, 1), to_frame_W=round(max(0.0, loss - sheds), 1))
    f = []
    heavy = {}
    for q, x in sized["summary"]["parts_g"].items():
        kind = "motor" if q in ("stator", "winding", "magnets", "flux_ring", "bell") else \
            "gears" if q.startswith(("sun", "planet", "ring")) else "housing" if q.startswith(("housing", "cover")) else "the rest"
        heavy[kind] = heavy.get(kind, 0) + x
    if d["mass"] > spec["max_mass_g"]:
        f.append(finding("mass", "function", where, f"{d['mass']:.0f} g is the lightest this model finds, over the {spec['max_mass_g']:g} g allowed: "
                         + ", ".join(f"{k} {v:.0f} g" for k, v in sorted(heavy.items(), key=lambda x: -x[1]))
                         + ". Mass is the limit: lower the torque, or allow more diameter, ratio or mass"))
    if spec["max_length_mm"] and d["length"] > spec["max_length_mm"]:
        f.append(finding("length", "function", where, f"{d['length']:.1f} mm is the shortest this model finds, over the {spec['max_length_mm']:g} mm "
                         "allowed. Length is the limit: allow more diameter or length, or a lower ratio"))
    if bend < SF_BEND - 0.005 or cont < SF_CONTACT - 0.005:
        f.append(finding("teeth", "safety" if min(bend, cont) < 1 else "function", "gears",
                         f"tooth safety factors {bend:.2f} in bending and {cont:.2f} in contact: {SF_BEND:g} and {SF_CONTACT:g} needed"))
    if BOND / d["weld"][bond] < SF_GRIP - 0.005:
        f.append(finding("bond", "function", bond, f"the bond at {bond} carries {d['weld'][bond]:.1f} MPa at peak torque against {BOND:g}: "
                         f"safety factor {BOND / d['weld'][bond]:.2f}, {SF_GRIP:g} needed. Key or spline it, or lower the peak torque"))
    if loss > sheds:
        f.append(finding("heat", "improve", "housing", f"{loss:.0f} W of loss at the continuous point, and the housing sheds {sheds:.0f} W at "
                         f"{HOT:g} C in this air (on its own it would settle at {alone:.0f} C): the limb it is bolted to has to take the "
                         f"other {loss - sheds:.0f} W, or the continuous torque holds only for part of the time"))
    if d["seconds"] < PEAK_S:
        f.append(finding("peak_time", "improve", "winding", f"the winding reaches its limit after {d['seconds']:.2f} s at peak torque from the "
                         "continuous point's temperature: a larger motor or a higher ratio lasts longer"))
    if reach < spec["speed_rad_s"]:
        f.append(finding("peak_speed", "improve", "motor", f"at peak torque the {spec['volts']:g} V supply turns the joint at {reach:.1f} rad/s, not "
                         f"{spec['speed_rad_s']:g}: a higher voltage or a lower ratio keeps the speed"))
    f += [dict(x, where="motor") for x in mc["findings"] if x["code"] != "few_turns"]
    notes = ["est: no actuator from this model has been built. docs/models.md shows it against an AGMA worked example, AGMA's tables and "
             "three makers' actuators on sale",
             f"est: 1e5 tooth loads at peak torque, friction {MU:g}, bonds at {BOND:g} MPa, plain pins at {P_PLAIN:g} MPa and {PV_PLAIN:g} MPa m/s, "
             "the drive board's mass",
             "not checked: side load and bending moment at the output (not in the spec), shock, scuffing, wear, stiffness, output backlash, "
             "resonance, the motor's own bearings, the screws' threads, the motor inside a closed housing (the motor model has it in open air)",
             "not drawn: seals, thrust washers, retaining rings, fillets, wires, encoder; the drive board is an envelope, not a circuit"]
    if out_w / tr["eta"] < 10:
        notes.append("the motor model starts at 10 W: the motor is larger than this joint needs")
    return dict(checks=checks, findings=f, notes=notes)
