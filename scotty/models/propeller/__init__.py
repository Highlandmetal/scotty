"""The propeller model: a hover thrust, a diameter and a blade count in; one printable solid and its checks out.

Sizing (size.py, under uv with rotor_hover's NeuralFoil) follows the ideal hovering rotor: uniform induced velocity
through the disc, pitch = each station's inflow angle + one design angle of attack, chord from blade-element = momentum
with Prandtl's tip loss, then one scale on the chord until rotor.py's bemt(), the function rotor_hover runs, gives the
thrust at the design rpm. Where logged tests have calibrated rotor_hover's thrust in this regime, the blade is sized so
the calibrated thrust, not the raw one, meets the spec.

Every simplification, so nobody reads more into the part than is there:

Aerodynamics
- Hover only, an isolated rotor in still sea-level air (1.225 kg/m3): no climb, forward flight, arm, duct or
  neighbouring rotor. rotor_hover's own limits apply (its notes come back with the result).
- One airfoil, SD7037, its thickness scaled from 9 % of chord at the tip to 16 % inboard, with a shank reaching 46 %
  at the hub; one design angle of attack for the whole blade, the best lift / drag at 75 % radius, not each station's
  own. The shank is stalled and its polars are rough (a section that thick is outside what NeuralFoil learned); it is
  in rotor_hover's sum and makes almost none of the thrust.
- The twist is the ideal rotor's (uniform inflow) capped at 35 deg near the hub; the chord is the ideal one held
  between a printable floor (1.2 mm of section thickness) and a planform cap (0.25 x radius, narrower at the hub so the
  root fits in it). Only the chord's scale is iterated: it is a good hover blade, not a proven optimum.
- The left-out rpm is the one for a thrust coefficient of 0.11, capped at a 120 m/s tip speed: a rule of thumb for
  noise, not a noise calculation (rotor_hover gives that from the stations returned).
- The polars are for a sharp trailing edge; the built one is 0.5 mm thick.

Structure (blade_stress, a hand formula)
- Each blade is a beam fixed at the hub. Stress at a station = the centrifugal pull of the blade outboard of it / the
  section's area + the thrust's bending moment there x the farthest fibre / the section's flap-wise second moment.
- The whole thrust moment is put on the section's weak axis and centrifugal straightening is left out (both on the safe
  side); drag (in-plane) bending, torsion, the stress raiser where blade meets hub, the hub's own hoop stress around
  the bore, fatigue and resonance are not checked. stress_and_modes and vibration_check cover the last ones.
- Loads are the hover point's. The safety factor asked for, SF_NEED = 4 on the material table's yield_MPa (tensile
  strength for plastics and composites), is 2 at twice the hover thrust, where stress doubles with rpm squared.
- The root's thickness is one fixed law (size.py), not sized to the material: a weak material fails the check, it
  does not get a thicker root.
- A printed blade is weaker across its layers: print it flat, layers along the span. Stiffness is not calculated;
  a material under 1 GPa (TPU) is flagged as too soft and nothing finer.

Geometry (build.py)
- Straight stacking axis at 40 % chord (no sweep or rake), square tip, no root fillet, a plain cylinder hub with a
  through bore: no motor bolt pattern, no keyway, no spinner. Counter-clockwise seen from above.
- "Printable" is two thickness floors (trailing edge 0.4 mm, tip 0.8 mm, a 0.4 mm nozzle's): overhang, supports and
  layer orientation are the slicer's.
"""
from __future__ import annotations

import math
import shutil
from pathlib import Path

from .size import TIP_LIMIT  # m/s, kept for noise: size.py picks the rpm under it

THRUST_TOL = 0.03         # rotor_hover's thrust on the built stations against the spec
SF_NEED = 4.0             # on hover loads: 2 at twice the hover thrust
TE_MIN, TIP_MIN = 0.4, 0.8     # mm: the thinnest trailing edge and tip section that print
MACH_MAX = 0.6            # past it the blade-element method grows rough (rotor.py warns from 0.5)
HUB_SHARE, WALL = 0.3, 2.0     # hub diameter / diameter at most; least hub wall round the bore, mm
ROOT_IN = 0.5             # the blade starts this share of the hub radius in from the hub's surface, to fuse with it
SOFT_GPA = 1.0


def design(spec: dict, thrust_n: float) -> dict:
    uv = shutil.which("uv")
    if not uv:
        return {"error": "uv is not installed: see https://docs.astral.sh/uv/ (it fetches the airfoil model)"}
    from ...cfd import uv_python
    from ...rotor import NEURALFOIL
    job = dict(spec, thrust_n=thrust_n)
    return uv_python(uv, str(Path(__file__).with_name("size.py")), [NEURALFOIL], job, 900)


def hover(spec: dict, sized: dict, thrust_n: float) -> dict:
    """rotor_hover on the sized stations: thrust and power at the design rpm, and the hover at the thrust."""
    from ... import rotor
    return rotor.run(dict(diameter_mm=spec["diameter_mm"], stations=sized["stations"], blades=spec["blades"],
                          airfoil=sized["airfoil"], rpm=[sized["rpm"]], thrust_g=thrust_n / rotor.G * 1000))


def thrust_factor(out_dir: str, hov: dict) -> float | None:
    """Measured / predicted thrust at an rpm from this folder's logged rotor_hover tests, when they cover this result:
    logged as thrust at an rpm (curve.0.thrust_g), or as the rpm that hovers a thrust (hover.rpm: thrust goes as rpm squared)."""
    from ...record import calibrated
    cal = calibrated("rotor_hover", {"out_dir": out_dir}, hov)
    if "curve.0.thrust_g" in cal:
        return cal["curve.0.thrust_g"]["factor"]
    if "hover.rpm" in cal:
        return 1 / cal["hover.rpm"]["factor"] ** 2
    return None


def size(spec: dict, out_dir: str) -> dict:
    D, hub, bore = spec["diameter_mm"], spec["hub_diameter_mm"], spec["bore_mm"]
    if hub > HUB_SHARE * D:
        return {"error": f"hub_diameter_mm = {hub:g} mm is outside the allowed range for a {D:g} mm propeller, 8 to {HUB_SHARE * D:g} mm"}
    if bore > hub - 2 * WALL:
        return {"error": f"bore_mm = {bore:g} mm is outside the allowed range for a {hub:g} mm hub, 1.5 to {hub - 2 * WALL:g} mm "
                         f"({WALL:g} mm of wall)"}
    T, factor = spec["thrust_n"], None
    sized = design(spec, T)
    hov = hover(spec, sized, T) if "error" not in sized else sized
    if "error" not in hov and (factor := thrust_factor(out_dir, hov)):
        sized = design(spec, T / factor)                 # logged tests say thrust runs factor x the prediction
        hov = hover(spec, sized, T / factor) if "error" not in sized else sized
    if "error" in hov:
        return hov
    st = sized["stations"]
    chords, pitches = [s[1] for s in st], [s[2] for s in st]
    summary = dict(rpm=sized["rpm"], rpm_chosen=sized["rpm_chosen"], airfoil=sized["airfoil"],
                   design_alpha_deg=sized["alpha_design_deg"], chord_mm=[min(chords), max(chords)],
                   pitch_deg=dict(tip=pitches[-1], root=pitches[0]), thickness_ratio=dict(tip=st[-1][3], root=st[0][3]),
                   hub_height_mm=sized["hub_height_mm"], stations=st)
    if factor:
        summary["calibrated_thrust_factor"] = factor
    params = dict(stations=st, sections=sized["sections"], root_mm=round(ROOT_IN * hub / 2, 3), blades=spec["blades"],
                  hub_diameter_mm=hub, bore_mm=bore, hub_height_mm=sized["hub_height_mm"], hub_z_mm=sized["hub_z_mm"],
                  rpm=sized["rpm"])
    return dict(params=params, summary=summary, sized=sized, hover=hov, thrust_factor=factor)


def blade_stress(sized: dict, density: float) -> dict:
    """The worst centrifugal + thrust-bending stress along one blade, MPa, and where. density kg/m3."""
    import numpy as np
    r = np.array([s[0] for s in sized["stations"]])
    area, inertia, far = [], [], []
    for pts in sized["sections"]:                        # polygon area, centroid and second moment about the chord-wise axis
        x, y = np.array(pts).T
        x1, y1 = np.roll(x, -1), np.roll(y, -1)
        k = x * y1 - x1 * y
        a = k.sum() / 2
        yc = ((y + y1) * k).sum() / (6 * a)
        area.append(abs(a))
        inertia.append(abs(((y * y + y * y1 + y1 * y1) * k).sum() / 12) - abs(a) * yc * yc)
        far.append(np.abs(y - yc).max())
    area, om = np.array(area), sized["rpm"] * math.pi / 30
    lr, lt = np.array(sized["loads"]["r_mm"]), np.array(sized["loads"]["thrust_n"])
    worst = None
    for j in range(len(r) - 1):
        pull = density * om ** 2 * np.trapezoid(area[j:] * r[j:], r[j:]) * 1e-12       # N (mm4 to m4)
        moment = float((lt * np.clip(lr - r[j], 0, None)).sum())                       # N mm
        sc, sb = pull / area[j], moment * far[j] / inertia[j]
        if worst is None or sc + sb > worst["stress_MPa"]:
            worst = dict(stress_MPa=float(sc + sb), centrifugal_MPa=float(sc), bending_MPa=float(sb), at_mm=float(r[j]))
    return {k: round(v, 2) for k, v in worst.items()}


def check(spec: dict, sized: dict) -> dict:
    from ... import rotor
    from ...checks import finding
    from ...fea import MATERIALS
    s, hov, factor = sized["sized"], sized["hover"], sized["thrust_factor"]
    h, row, T, where = hov["hover"], hov["curve"][0], spec["thrust_n"], "propeller"
    raw = row["thrust_g"] * rotor.G / 1000
    thrust = raw * (factor or 1)
    tip = math.pi * spec["diameter_mm"] / 1000 * s["rpm"] / 60
    E, _, density, strength = MATERIALS[spec["material"]]
    st = blade_stress(s, density)
    sf = strength / st["stress_MPa"]
    te, tip_t = min(s["te_mm"]), s["stations"][-1][1] * s["stations"][-1][3]
    checks = dict(thrust_n=round(thrust, 3), thrust_error_pct=round((thrust / T - 1) * 100, 2), rpm=s["rpm"],
                  shaft_W=row["shaft_W"], figure_of_merit=h["fm"], tip_m_s=round(tip, 1), tip_mach=round(tip / rotor.C0, 3),
                  re_75=h["re_75"], blade_stress=dict(st, strength_MPa=strength, safety_factor=round(sf, 2), needed=SF_NEED),
                  trailing_edge_mm=te, tip_thickness_mm=round(tip_t, 2))
    if factor:
        checks["thrust_raw_n"], checks["calibrated_thrust_factor"] = round(raw, 3), factor
    f = []
    if abs(thrust / T - 1) > THRUST_TOL:
        short = thrust < T
        f.append(finding("thrust", "function", where,
                         f"rotor_hover gives {thrust:.2f} N at {s['rpm']:g} rpm, {abs(thrust / T - 1) * 100:.0f} % "
                         f"{'under' if short else 'over'} the {T:g} N asked: the blade is at its "
                         f"{'widest' if short else 'narrowest'}. {'Raise' if short else 'Lower'} the rpm or the diameter"
                         + (", or add blades" if short and spec["blades"] < 4 else "")))
    if tip / rotor.C0 > MACH_MAX:
        f.append(finding("tip_mach", "function", where, f"tip Mach {tip / rotor.C0:.2f} is over {MACH_MAX:g}, past where the "
                         "blade-element method holds (no drag rise): lower the rpm or the diameter"))
    elif tip > TIP_LIMIT:
        f.append(finding("tip_speed", "improve", where, f"tip speed {tip:.0f} m/s is over the {TIP_LIMIT:g} m/s kept for "
                         "noise: a larger diameter at a lower rpm is quieter"))
    if sf < SF_NEED:
        f.append(finding("blade_stress", "safety" if sf < 1 else "function", where,
                         f"blade stress {st['stress_MPa']:g} MPa at {st['at_mm']:g} mm radius ({st['centrifugal_MPa']:g} "
                         f"centrifugal + {st['bending_MPa']:g} bending) against {spec['material']}'s {strength:g} MPa: safety "
                         f"factor {sf:.1f} at hover, {SF_NEED:g} needed (2 at twice the hover thrust). "
                         + ("It breaks at hover. " if sf < 1 else "") + "Use a stronger material, a lower rpm or a larger hub"))
    if E < SOFT_GPA:
        f.append(finding("soft_material", "function", where, f"{spec['material']} (E {E:g} GPa) is too soft for a blade: it "
                         "untwists and flaps under load, which this model does not calculate"))
    if te < TE_MIN:
        f.append(finding("thin_trailing_edge", "function", where, f"the trailing edge is {te:g} mm thick at its thinnest, "
                         f"under the {TE_MIN:g} mm that prints: use a larger diameter or fewer blades"))
    if tip_t < TIP_MIN:
        f.append(finding("thin_tip", "function", where, f"the tip section is {tip_t:.2f} mm thick, under the {TIP_MIN:g} mm "
                         "that prints: use a larger diameter or fewer blades"))
    if h["fm"] < 0.5:
        f.append(finding("figure_of_merit", "improve", where, f"figure of merit {h['fm']:g} is low (0.6-0.75 is good at this "
                         "size): the blade is far from its design point"))
    if h["re_75"] < rotor.LOW_RE:
        f.append(finding("low_reynolds", "improve", where, f"Reynolds number {h['re_75']:,} at 75 % radius is under "
                         f"{rotor.LOW_RE:,}: the polars are unreliable there, so read the thrust as a lower bound and test it"))
    if h["min_confidence"] < 0.5:
        f.append(finding("airfoil_confidence", "improve", where, "NeuralFoil is unsure somewhere on the span (stalled or "
                         "outside its training): the thrust and power are rougher than usual"))
    return dict(checks=checks, findings=f, notes=[n for n in hov["notes"] if n.startswith("est:")])
