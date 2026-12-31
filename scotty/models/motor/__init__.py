"""The motor model: a continuous shaft power at a speed, a supply voltage and an envelope in; an outrunner brushless
motor as eight parts and its checks out. size.py holds the method and names its sources.

Every simplification, so nobody reads more into the motor than is there. No motor from this model has been built.

Electromagnetics (formulas, no field solution)
- One magnetic circuit: the magnet's flux density in the gap from its remanence, thickness and the gap, with a fixed
  leakage factor (0.9) and Carter coefficient (1.05). No saturation curve: the teeth, yoke and bell are made wide
  enough to sit at 1.7, 1.4 and 1.6 T with cold magnets and are taken as ideal iron. No armature reaction, no
  demagnetisation check, no cogging or torque ripple, no inductance, so no field weakening and no current-rise limit.
- Slots and poles come from the stator's diameter: 9N12P under 16 mm, 12N14P under 45, 24N28P under 75, 36N42P
  above, or any of the combinations with fewer poles, whichever makes the lightest motor (12N10P, 9N6P, 6N4P for
  a fast one). Gap, magnet thickness, shoe and tooth length (twice its width, less where the slots would close) are
  rules read off hobby motors, not optimised. Diameter and stack are free: with no envelope the lightest is wide and
  thin, and a stack under 0.07 x the diameter is thinner than any real motor this was compared with.
- The winding is concentrated, one coil a tooth, the phase's coils in series, in star. Kv, Kt and the resistance are
  the hobby convention's (line to line, Kt = 60 / (2 pi Kv), copper loss = current^2 x resistance), which is a six-step
  drive's; a sine drive differs by a few percent. A delta winding, which many hobby motors use, has 1.73 x the Kv for
  the same turns: the turns here are a star winding's.
- The stator wears a 0.2 mm epoxy coat; copper fills 40 % of the slot inside it, and each turn runs round the coated
  tooth with rounded corners. Turns are whole, so Kv moves in steps: the share of the supply the design point really
  uses comes back with the result. Wire is a whole AWG gauge, in parallel strands when one would pass AWG 18.
- Resistance is direct-current: no skin or proximity loss, and no lead or connector resistance (makers' figures
  often include their leads: 25 of the MN3508's 205 mohm).

Losses
- Copper at the winding's solved temperature. Iron from one guaranteed point of 0.2 mm lamination steel (12 W/kg at
  1 T, 400 Hz) split into hysteresis (~f) and classical eddy loss (~f^2), with flux density^2, times 2.0 in the teeth
  and 1.6 in the yoke for the built stator, times 1.8 for the no-load loss nothing here computes (eddy loss in the
  magnets and the bell, punching damage, PWM ripple): the median of seven makers' idle currents over this iron loss.
  Five motors held out read 0.76 to 2.3 x their idle current, median 1.37 (docs/validation.md).
- Bearing friction (the rotor's weight only) and windage are computed: milliwatts, a few percent of the idle loss.
- Held still (hold_still, for joints): the same torque with the rotor stopped, so no iron loss and only airflow_m_s's air.
  Its heat is spread over the three phases; at a standstill one can carry up to twice its share, which is not counted.
- Peak torque, when asked for: the copper heats alone from the working temperature, with no more heat leaving it than
  before, for 1 s to 155 C (both est). The steady limit, 130 C, is not used here: the 25 K it keeps for the hot spot is
  for a lifetime, and seconds at 25 K over class F take under 1 % of it. Nothing saturates in this model, so the current
  at the peak is low and 3 x the continuous torque may ask more iron than it draws.
- Not counted: the ESC, and stray loss that grows with load. At makers' full-throttle points the model's loss is 0.45
  to 1.03 x the measured (median 0.73 on the fit motors), which has the ESC's loss in it: the efficiency reads high.

Heat (two nodes, steady state, 25 C air)
- The winding, stator and base are one node; the bell and magnets another. The winding's hot spot is hotter than its
  node: the check keeps 25 K for it. The stator and base lose heat to the air through heat.film (Scotty's heat tool:
  a laminar flat plate's forced film, natural convection and radiation) from the end turns and from the coil sides
  along the channel each slot keeps open between its two coils; the air inside is taken to move at half the rotor's
  rim speed and half the outside airflow, which assumes an open bell. The gap carries heat to the bell by conduction,
  or by Taylor vortices above their onset (Becker & Kaye). No heat goes into the mount, and none comes from the ESC
  or the sun.
- Every film coefficient is an estimate and no winding temperature has been measured: makers publish only "the
  motor's surface". At eleven makers' full-throttle points the model's winding is over the surface at ten (one, the
  smallest at its 3-minute point, runs away) and under it at one (MN4112, whose loss the model has 30 % low); its bell
  is under the surface at eight (docs/validation.md). The winding temperature, which sets the motor's size, is
  unvalidated: read it as pessimistic for small fast motors and not proven either way elsewhere.

Structure
- The flux ring's hoop stress, carrying the magnets' mass, at the no-load speed on the full supply. Not checked: the
  magnets' bond, the bell's cap and its joint to the ring, the shaft in bending under a propeller, bearing life,
  balance and critical speeds (rotor_dynamics does those on a design).
- The shaft is the smallest standard size that keeps torsion under 40 MPa, with a thin-section bearing for its bore.

Geometry (build.py)
- The winding is one solid ring round the teeth at the copper's mean density, not wire. The magnets are one part of
  separate bars. The bell is a flat cap with six vents and a boss, the prop mount; the base a disc, a stator carrier,
  a bearing tube and four bosses underneath for the frame's bolts. Both mounts are as deep as their tapped holes (twice
  an M3's diameter under a 60 mm stator, an M4's above; M2 under the base where M3 bosses would reach the bearing's
  bore), which are not drawn; no shaft stub or clip, no leads, no
  fillets. Leads and cable are not in the mass: most makers weigh their motors with them.
"""
from __future__ import annotations

import math

from .size import AWG_THIN, BELL_SF, BELL_YIELD, FILL, J_MAX, MAGNET_MARGIN, PEAK_C, PEAK_S, SHARE_MAX, STACK_REAL, T_TARGET, bell, design, \
    hotter, kv_cold, peak, settle

WINDING_MAX, WINDING_RATED = 130.0, 155.0    # C: the lumped node's limit, and class F (IEC 60085)
LOW_EFFICIENCY = 0.75


def size(spec: dict, out_dir: str) -> dict:
    torque = spec["power_w"] / (spec["rpm"] * math.pi / 30)
    if spec["peak_nm"] and spec["peak_nm"] < torque * (1 - 1e-5):
        return {"error": f"peak_nm = {spec['peak_nm']:g} N m is outside the allowed range: the continuous torque is already {torque:.4g} N m"}
    d = design(spec)
    if "error" in d:
        return d
    g, wd, m = d["g"], d["wd"], d["mass"]
    kv20 = kv_cold(g, wd, spec["magnet_grade"])
    summary = dict(torque_nm=round(d["torque"], 4), stator_diameter_mm=g["ds"], stack_mm=g["stack"], slots=g["slots"],
                   poles=g["poles"], turns=wd["turns"], strands=wd["strands"], awg=wd["awg"], wire_mm=wd["wire_mm"],
                   kv=round(kv20, 1), outer_diameter_mm=round(g["outer_diameter"], 2), length_mm=round(g["length"], 2),
                   shaft_mm=g["d_sh"], gap_mm=round(g["gap"], 2), magnet_mm=round(g["lm"], 2),
                   tooth_mm=round(g["wt"], 2), gap_flux_T=round(g["bg20"], 3), parts_g=m["parts"],
                   set_by=d["set_by"])
    keys = ("slots", "poles", "stack", "ro", "ra", "rb", "ri", "wt", "ht", "shoe", "open", "coil", "rg", "rm", "rbo", "lm",
            "gap_w", "ring_h", "d_sh", "bear_od", "bear_w", "cap", "boss", "base", "wall", "zb", "zc", "r_boss", "vent",
            "vent_r", "bolt", "mount", "mount_r", "length")
    params = {k: round(g[k], 4) for k in keys} | {"materials": m["materials"]}
    return dict(params=params, summary=summary, design=d, kv20=kv20)


def check(spec: dict, sized: dict) -> dict:
    from ...checks import finding
    from .size import resistance
    d = sized["design"]
    g, wd, op, where = d["g"], d["wd"], d["op"], "motor"
    loss = op["copper"] + op["iron"] + op["friction"]
    st, holds = settle(g, wd, spec, d["torque"], still=True), spec["hold_still"] == "yes"
    fill = wd["turns"] * wd["copper_mm2"] / (g["room"] / 2)
    free_rpm = sized["kv20"] * spec["volts"]             # no load, full supply, cold magnets: the fastest it turns
    rim = free_rpm * math.pi / 30 * g["rbo"] / 1000
    hoop, sf = bell(g, free_rpm)
    checks = dict(kv=sized["summary"]["kv"], kt_Nm_A=round(op["ke"], 5),
                  resistance_ohm=round(resistance(g, wd, 20), 5), resistance_hot_ohm=round(op["r"], 5),
                  current_A=round(op["amps"], 2), no_load_A=round(op["i0"], 3), back_emf_V=round(op["back_emf"], 2),
                  supply_share=round(op["share"], 3), copper_W=round(op["copper"], 2), iron_W=round(op["iron"], 2),
                  friction_W=round(op["friction"], 3),
                  loss_W=round(loss, 2), efficiency=round(spec["power_w"] / (spec["power_w"] + loss), 4),
                  electrical_hz=round(op["hz"], 1), winding_C=round(op["winding_c"], 1), magnet_C=round(op["magnet_c"], 1),
                  winding_still_C=round(st["winding_c"], 1), magnet_still_C=round(st["magnet_c"], 1),
                  to_air_W_K=round(op["to_air_W_K"], 3), current_density_A_mm2=round(op["j"], 1), slot_fill=round(fill, 3),
                  no_load_rpm=round(free_rpm), rim_m_s=round(rim, 1),
                  bell=dict(hoop_MPa=round(hoop / 1e6, 2), strength_MPa=BELL_YIELD / 1e6, safety_factor=round(sf, 1), needed=BELL_SF),
                  mass_g=round(d["mass"]["total"], 1))
    if spec["peak_nm"]:
        pk = peak(g, wd, hotter(op, st if holds else None), spec)
        reach = max(0.0, (SHARE_MAX * spec["volts"] - pk["amps"] * pk["r"]) / pk["ke"]) * 30 / math.pi
        checks["peak"] = dict(seconds=round(pk["seconds"], 2), current_A=round(pk["amps"], 1), current_density_A_mm2=round(pk["j"], 1),
                              rpm_reached=round(reach, 1))
    f = []
    limit = " The envelope is the limit: raise max_diameter_mm or max_length_mm, or lower the power." if d["capped"] else \
        " This is the largest motor the model draws: lower the power."
    if op["share"] > SHARE_MAX:
        f.append(finding("voltage", "function", where,
                         f"the design point needs {op['share'] * 100:.0f} % of the {spec['volts']:g} V supply (back EMF "
                         f"{op['back_emf']:.1f} V + {op['amps'] * op['r']:.1f} V in the winding) with {wd['turns']} "
                         f"turn{'s' if wd['turns'] > 1 else ''} a coil, the fewest: raise the voltage or lower the rpm"))
    if op["winding_c"] > WINDING_MAX:
        hot = op["winding_c"] > WINDING_RATED
        f.append(finding("winding_temperature", "safety" if hot else "function", where,
                         ("the winding runs away: over 600 C" if op["winding_c"] >= 600 else f"the winding settles at {op['winding_c']:.0f} C")
                         + f" in 25 C air with {loss:.0f} W of loss, over the {WINDING_MAX:g} C kept for a class F "
                         f"({WINDING_RATED:g} C) winding" + (": the insulation burns." if hot else ".") + limit))
    if op["magnet_c"] > spec["magnet_max_c"] - MAGNET_MARGIN:
        f.append(finding("magnet_temperature", "function", where,
                         f"the magnets reach {op['magnet_c']:.0f} C, inside {MAGNET_MARGIN:g} K of the grade's "
                         f"{spec['magnet_max_c']:g} C limit, past which they lose flux for good: use a higher-temperature "
                         "grade or more airflow"))
    still_msg = ("the winding runs away: over 600 C" if st["winding_c"] >= 600 else f"the winding settles at {st['winding_c']:.0f} C") \
        + f" held still at {d['torque']:.3g} N m, with no air moved by the rotor"
    if holds and st["winding_c"] > WINDING_MAX:
        hot = st["winding_c"] > WINDING_RATED
        f.append(finding("winding_held_still", "safety" if hot else "function", where, still_msg + f", over the {WINDING_MAX:g} C kept for a "
                         f"class F ({WINDING_RATED:g} C) winding" + (": the insulation burns." if hot else ".") + limit))
    if holds and st["magnet_c"] > spec["magnet_max_c"] - MAGNET_MARGIN:
        f.append(finding("magnets_held_still", "function", where, f"held still the magnets reach {st['magnet_c']:.0f} C, inside {MAGNET_MARGIN:g} K "
                         f"of the grade's {spec['magnet_max_c']:g} C limit: use a higher-temperature grade or more airflow"))
    if op["j"] > J_MAX:
        f.append(finding("current_density", "function", where,
                         f"{op['j']:.0f} A/mm2 RMS in the wire is over {J_MAX:g}: hot spots between turns that the lumped "
                         "temperature misses." + limit))
    if wd["awg"] > AWG_THIN or fill > FILL + 1e-9:
        f.append(finding("slot_fill", "function", where,
                         f"{wd['turns']} turns a coil need wire thinner than AWG {AWG_THIN} (0.1 mm) to fit the slot at "
                         f"{FILL * 100:g} % copper: lower the voltage or raise the rpm, so fewer turns are needed"))
    if sf < BELL_SF:
        f.append(finding("bell_stress", "safety" if sf < 1 else "function", where,
                         f"the flux ring's hoop stress is {hoop / 1e6:.0f} MPa at {free_rpm:,.0f} rpm (no load, full "
                         f"supply; rim {rim:.0f} m/s) against {BELL_YIELD / 1e6:g} MPa: safety factor {sf:.1f}, {BELL_SF:g} "
                         "needed. " + ("It bursts. " if sf < 1 else "") + "Lower the rpm or the diameter"))
    if spec["peak_nm"] and pk["seconds"] < PEAK_S:
        f.append(finding("peak_torque", "function", where,
                         f"the winding is at {PEAK_C:g} C after {pk['seconds']:.2f} s of {spec['peak_nm']:g} N m, {PEAK_S:g} s needed: "
                         "a joint that steps or catches a fall needs longer." + limit))
    if spec["peak_nm"] and pk["share"] > SHARE_MAX:
        f.append(finding("peak_speed", "function", where,
                         f"at {spec['peak_nm']:g} N m the {spec['volts']:g} V supply turns it at {reach:,.0f} rpm, not {spec['rpm']:,.0f}: raise the "
                         "voltage, or lower the rpm or the peak torque"))
    eff = checks["efficiency"]
    if eff < LOW_EFFICIENCY:
        f.append(finding("efficiency", "improve", where, f"efficiency {eff * 100:.0f} % is low: "
                         + ("most of the loss is copper: a larger motor or a higher voltage helps" if op["copper"] > op["iron"]
                            else "most of the loss is iron: a lower rpm or fewer poles helps")))
    if wd["turns"] <= 2:
        f.append(finding("few_turns", "improve", where,
                         f"{wd['turns']} turn{'s' if wd['turns'] > 1 else ''} a coil: Kv moves in large steps here, and the "
                         f"design point uses {op['share'] * 100:.0f} % of the supply, not the {spec['throttle'] * 100:g} % asked"))
    notes = ["est: no motor from this model has been built. Kv and the resistance come from formulas (no field solution), "
             "checked against twelve makers' motors; the temperatures are two lumped nodes with estimated films, not "
             "checked against a measured winding (docs/validation.md)",
             f"the lightest the model draws with a winding at or under {T_TARGET:g} C in 25 C air with "
             f"{spec['airflow_m_s']:g} m/s over the motor; what stops a smaller one: {', '.join(d['set_by'])}",
             "not counted: the ESC, stray loss that grows with load, demagnetisation, cogging; magnet and bell eddy loss "
             "only as makers' idle currents show it",
             "the turns are a star winding's, the phase's coils in series: " + f"{wd['turns']} turns of "
             + (f"{wd['strands']} x " if wd["strands"] > 1 else "") + f"AWG {wd['awg']} ({wd['wire_mm']:g} mm) on each of "
             f"{g['slots']} teeth"]
    if not holds and st["winding_c"] > WINDING_MAX:
        notes.append(still_msg + f", over the {WINDING_MAX:g} C kept for it. Fine for a propeller, a fan or a wheel; a robot joint or a gimbal needs hold_still yes, "
                     "which sizes for it")
    if holds:
        notes.append("held still, one phase may carry more than its share of the heat, and that phase's extra is not counted; robot_motor counts it")
    peak_a = checks.get("peak", {}).get("current_A")
    notes.append(f"drawn without what runs it: a three-phase controller (ESC or FOC drive) for {spec['volts']:g} V and {checks['current_A']:.0f} A or more"
                 + (f" ({peak_a:.0f} A at the peak)" if peak_a else "") + f", {g['poles'] // 2} pole pairs, three phase leads, and a position sensor if it must hold still or start "
                 "under load. check_design reports a motor with none; robot_motor brings a board that has both")
    if g["stack"] < STACK_REAL * g["ds"]:
        notes.append(f"a {g['stack']:g} mm stack on a {g['ds']:g} mm stator is thinner than any real motor the model was "
                     "compared with: set max_diameter_mm for a narrower, longer one")
    return dict(checks=checks, findings=f, notes=notes)
