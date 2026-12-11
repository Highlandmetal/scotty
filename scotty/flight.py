"""Flight: a multirotor's rate loops as ArduPilot flies them, from the design (no flight data: an autotune replaces it).

Generalised from Highland's Scout (scripts/scout/sims11/sitl/pid.py), where it found the stock roll gains unstable (phase
margin -49 deg, a 10.7 Hz limit cycle that the real firmware then showed in SITL). Each axis:
  rate / controller output = K lead / (s (tau s + 1))
  K    the moment ArduPilot's mix gives per unit output over the inertia: each rotor's roll, pitch and yaw factor (from its
       place and spin, normalised to 0.5 as ArduPilot does) times its full thrust, its arm, or its torque per thrust (kq)
  tau  the rotor's lag (est 45 ms small-signal unless given)
  lead yaw only, when the rotors' own inertia and hover rpm are given (J Om / 2T per kq)
then the loop: the gyro filter (INS_GYRO_FILTER, 2nd order), the harmonic notch when enabled, the PID with its D filter,
1.5 loop periods of delay (est). Margins by frequency sweep.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

G = 9.80665
AXES = ("roll", "pitch", "yaw")
DEFAULTS = {                                                             # ArduCopter 4.x's own, where the params set nothing
    "ATC_RAT_RLL_P": 0.135, "ATC_RAT_RLL_I": 0.135, "ATC_RAT_RLL_D": 0.0036, "ATC_RAT_RLL_FLTD": 20,
    "ATC_RAT_PIT_P": 0.135, "ATC_RAT_PIT_I": 0.135, "ATC_RAT_PIT_D": 0.0036, "ATC_RAT_PIT_FLTD": 20,
    "ATC_RAT_YAW_P": 0.18, "ATC_RAT_YAW_I": 0.018, "ATC_RAT_YAW_D": 0.0, "ATC_RAT_YAW_FLTD": 0,
    "INS_GYRO_FILTER": 20, "INS_HNTCH_ENABLE": 0, "INS_HNTCH_FREQ": 80, "INS_HNTCH_BW": 40, "INS_HNTCH_HMNCS": 3,
    "SCHED_LOOP_RATE": 400, "MOT_THST_EXPO": 0.65,
}
KEY = dict(roll="RLL", pitch="PIT", yaw="YAW")


def read_params(path):
    """An ArduPilot .parm or .param file: NAME,VALUE or NAME VALUE per line, # comments."""
    out = {}
    for line in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.split("#")[0].strip()
        bits = line.replace(",", " ").replace("\t", " ").split()
        if len(bits) >= 2:
            try:
                out[bits[0].upper()] = float(bits[1])
            except ValueError:
                pass
    return out


def mass_props(design, asm, fl):
    """Mass, centre of mass (design axes, m), R (design axes to forward, right, down) and the inertia in those body
    axes, from the placed parts, each a box of its size at its centroid."""
    import numpy as np
    parts = {p["id"]: p for p in design.get("parts", [])}
    where = asm["parts"]
    ids = [i for i in where if parts.get(i, {}).get("mass_g")]
    if not ids:
        raise ValueError("no placed part has a mass_g")
    mass = np.array([parts[i]["mass_g"] * parts[i].get("qty", 1) / 1000 for i in ids])
    at = np.array([where[i]["at"] for i in ids], float) / 1000
    size = np.array([np.subtract(where[i]["hi"], where[i]["lo"]) for i in ids], float) / 1000
    m = float(mass.sum())
    cg = (mass[:, None] * at).sum(0) / m
    inertia = np.zeros((3, 3))
    for mi, a, s in zip(mass, at, size):                                 # each part a box of its size at its centroid
        r = a - cg
        inertia += mi * ((r @ r) * np.eye(3) - np.outer(r, r)) + np.diag([s[1] ** 2 + s[2] ** 2, s[0] ** 2 + s[2] ** 2,
                                                                          s[0] ** 2 + s[1] ** 2]) * mi / 12
    f = np.array(fl.get("forward") or [1, 0, 0], float)
    u = np.array(fl.get("up") or [0, 0, 1], float)
    f, u = f / np.linalg.norm(f), u / np.linalg.norm(u)
    if abs(f @ u) > 1e-6:
        raise ValueError("flight.forward and flight.up must be square to each other")
    R = np.array([f, np.cross(f, u), -u])                                # design axes to forward, right, down
    return m, cg, R, R @ inertia @ R.T


def model(design, asm, flight=None):
    """Mass, centre of mass, inertia (body axes: forward, right, down) and the rotors about the centre of mass."""
    import numpy as np
    fl = dict(design.get("flight") or {}, **(flight or {}))
    m, cg, R, inertia = mass_props(design, asm, fl)
    where = asm["parts"]
    rotors = []
    for k, ro in enumerate(fl.get("rotors") or []):
        if ro.get("part"):
            if ro["part"] not in where:
                raise ValueError(f"rotor {k}: part {ro['part']!r} is not in the assembly")
            p = np.array(where[ro["part"]]["at"], float) / 1000
        elif ro.get("at_mm"):
            p = np.array(ro["at_mm"], float) / 1000
        else:
            raise ValueError(f"rotor {k}: give part or at_mm")
        if ro.get("spin") not in ("cw", "ccw"):
            raise ValueError(f"rotor {k}: spin is cw or ccw (seen from above)")
        if not ro.get("thrust_N", fl.get("thrust_N")):
            raise ValueError(f"rotor {k}: thrust_N (full throttle, full pack) is needed")
        rotors.append(dict(at=R @ (p - cg), spin=ro["spin"], thrust=float(ro.get("thrust_N", fl.get("thrust_N"))),
                           name=ro.get("part") or f"rotor {k + 1}"))
    if len(rotors) < 3:
        raise ValueError("flight.rotors: at least 3, each {part or at_mm, spin, thrust_N}")
    given = fl.get("mix")
    if given and not all(len(given.get(a, [])) == len(rotors) for a in AXES):
        raise ValueError("flight.mix: roll, pitch and yaw, one factor per rotor in the rotors' order")
    return dict(mass=m, cg=cg, R=R, inertia=inertia, rotors=rotors, mix=given, kq=float(fl.get("kq_m", 0.016)),
                tau=float(fl.get("lag_s", 0.045)), j_rotor=fl.get("rotor_inertia_kgm2"), rpm_hover=fl.get("rpm_hover"))


def mix(rotors, given=None):
    """The motor mix: as given (flight.mix, a frame scripted in Lua), else ArduPilot's for its standard frames, from
    each rotor's direction off the centre of mass (add_motor's angle: roll cos(angle + 90), pitch cos(angle), yaw +1
    counter-clockwise), each axis scaled so its largest is 0.5."""
    import numpy as np
    if given:
        return {a: np.array(given[a], float) for a in AXES}
    ang = np.array([math.atan2(r["at"][1], r["at"][0]) for r in rotors])
    roll, pitch = -np.sin(ang), np.cos(ang)
    yaw = np.array([1.0 if r["spin"] == "ccw" else -1.0 for r in rotors])
    return {a: v * 0.5 / max(np.abs(v).max(), 1e-12) for a, v in (("roll", roll), ("pitch", pitch), ("yaw", yaw))}


def hover(md):
    """Each rotor's share of the weight with no moment (least thrust that balances), and its throttle under
    MOT_THST_EXPO."""
    import numpy as np
    ro = md["rotors"]
    A = np.array([[1.0] * len(ro), [r["at"][1] for r in ro], [r["at"][0] for r in ro],
                  [(1.0 if r["spin"] == "ccw" else -1.0) for r in ro]])
    T = np.linalg.lstsq(A, np.array([md["mass"] * G, 0, 0, 0]), rcond=None)[0]
    return T


def throttle(frac, expo):
    """The output that gives this fraction of full thrust: thrust = (1 - e) u + e u^2."""
    if expo <= 0:
        return frac
    return (-(1 - expo) + math.sqrt((1 - expo) ** 2 + 4 * expo * frac)) / (2 * expo)


def plant(md, axis, S):
    f = mix(md["rotors"], md.get("mix"))[axis]
    I = md["inertia"][AXES.index(axis), AXES.index(axis)]
    if axis == "yaw":
        K = sum(abs(fi) * r["thrust"] for fi, r in zip(f, md["rotors"])) * md["kq"] / I
        lead = 1.0
        if md.get("j_rotor") and md.get("rpm_hover"):
            om, th = md["rpm_hover"] * 2 * math.pi / 60, md["mass"] * G / len(md["rotors"])
            lead = 1 + (md["j_rotor"] * om / (2 * th)) / md["kq"] * S
    else:
        arm = [r["at"][1] if axis == "roll" else r["at"][0] for r in md["rotors"]]
        K = sum(abs(fi * a) * r["thrust"] for fi, a, r in zip(f, arm, md["rotors"])) / I
        lead = 1.0
    return K, K * lead / (S * (md["tau"] * S + 1))


def loop(md, axis, g, W):
    import numpy as np
    S = 1j * W
    _, Gp = plant(md, axis, S)

    def lpf2(fc):
        if not fc:
            return 1.0
        wc = 2 * math.pi * fc
        return wc ** 2 / (S ** 2 + math.sqrt(2) * wc * S + wc ** 2)

    H = lpf2(g["INS_GYRO_FILTER"]) * np.exp(-S * 1.5 / g["SCHED_LOOP_RATE"])
    if g["INS_HNTCH_ENABLE"]:
        f0, bw, hm = g["INS_HNTCH_FREQ"], g["INS_HNTCH_BW"], int(g["INS_HNTCH_HMNCS"])
        for n in [k + 1 for k in range(8) if hm >> k & 1]:
            w0, q = 2 * math.pi * f0 * n, f0 / bw
            H = H * (S ** 2 + w0 ** 2) / (S ** 2 + (w0 / q) * S + w0 ** 2)
    k = KEY[axis]
    fltd = g.get(f"ATC_RAT_{k}_FLTD") or 0
    d = g[f"ATC_RAT_{k}_D"] * S * (1 / (1 + S / (2 * math.pi * fltd)) if fltd else 1)
    return (g[f"ATC_RAT_{k}_P"] + g[f"ATC_RAT_{k}_I"] / S + d) * Gp * H


def margins(L, W):
    """Crossover, phase margin and gain margin of an open loop L sampled at W (rad/s)."""
    import numpy as np
    mag, ph = np.abs(L), np.unwrap(np.angle(L))
    k = np.where(np.diff(np.sign(mag - 1)))[0]
    if not len(k):
        return None
    pm = 180 + math.degrees(ph[k[-1]])
    j = np.where(np.diff(np.sign(ph + math.pi)))[0]
    gm = -20 * math.log10(mag[j[0]]) if len(j) else 99.0
    return dict(crossover_hz=round(float(W[k[-1]] / 2 / math.pi), 2), phase_margin_deg=round(pm, 1), gain_margin_db=round(gm, 1))


def start_gains(md, axis, g, W, pm_min=45.0, gm_min=8.0):
    """The fastest loop with the margins met, the gyro filter and notch as given: I = P on roll and pitch (ArduPilot's
    habit), 0.1 P on yaw, D scanned with its filter at 40 Hz; yaw's crossover kept under 30 rad/s, since a faster one
    leans on the rotor-inertia lead (est)."""
    import numpy as np
    k, best = KEY[axis], None
    for p in np.geomspace(0.005, 1.5, 120):
        for dr in ((0.0,) if axis == "yaw" else (0.0, 0.01, 0.02, 0.03, 0.04)):
            t = dict(g, **{f"ATC_RAT_{k}_P": p, f"ATC_RAT_{k}_I": p if axis != "yaw" else 0.1 * p, f"ATC_RAT_{k}_D": dr * p})
            if axis != "yaw":
                t[f"ATC_RAT_{k}_FLTD"] = 40
            m = margins(loop(md, axis, t, W), W)
            if (m and m["phase_margin_deg"] >= pm_min and m["gain_margin_db"] >= gm_min
                    and (axis != "yaw" or m["crossover_hz"] * 2 * math.pi <= 30)
                    and (best is None or m["crossover_hz"] > best["crossover_hz"])):
                best = dict(m, P=round(float(p), 4), I=round(float(t[f"ATC_RAT_{k}_I"]), 4), D=round(float(dr * p), 5),
                            **({"FLTD": 40} if axis != "yaw" else {}))
    return best


def margins_report(design, asm, params_path=None, flight=None):
    import numpy as np
    md = model(design, asm, flight)
    given = read_params(params_path) if params_path else {}
    g = dict(DEFAULTS, **{k: v for k, v in given.items() if k in DEFAULTS})
    W = np.logspace(-0.5, 3.8, 3000)
    T = hover(md)
    frac = T / np.array([r["thrust"] for r in md["rotors"]])
    tw = sum(r["thrust"] for r in md["rotors"]) / (md["mass"] * G)
    f = mix(md["rotors"], md.get("mix"))
    out = dict(
        mass_g=round(md["mass"] * 1000, 1), cg_mm=np.round(md["cg"] * 1000, 2).tolist(),
        inertia_kgm2=dict(roll=float(f"{md['inertia'][0, 0]:.4g}"), pitch=float(f"{md['inertia'][1, 1]:.4g}"),
                          yaw=float(f"{md['inertia'][2, 2]:.4g}")),
        thrust_to_weight=round(tw, 2),
        rotors=[dict(rotor=r["name"], forward_mm=round(r["at"][0] * 1000, 1), right_mm=round(r["at"][1] * 1000, 1),
                     spin=r["spin"], roll=round(float(f["roll"][i]), 3), pitch=round(float(f["pitch"][i]), 3),
                     yaw=round(float(f["yaw"][i]), 3), hover_thrust_N=round(float(T[i]), 3),
                     hover_throttle=round(throttle(float(frac[i]), g["MOT_THST_EXPO"]), 3))
                for i, r in enumerate(md["rotors"])],
        params=dict(source=str(params_path) if params_path else "ArduCopter defaults",
                    used={k: g[k] for k in sorted(g)}),
        axes={}, findings=[], notes=[
            "est: a linear model of the rate loops (each rotor a 1st-order lag, the mix as ArduPilot normalises it, 1.5 "
            "loop periods of delay); the airframe's flex, the props' own inflow and vibration are left out. A start for "
            "the first hover; an autotune and the flight log decide"])
    if (frac < 0).any():
        out["findings"].append(dict(code="cant_balance", level="function", where=", ".join(
            r["name"] for r, x in zip(md["rotors"], frac) if x < 0), msg=(
            "the centre of mass sits outside what the rotors can balance: one would have to push down")))
    for axis in AXES:
        K, _ = plant(md, axis, 1j * W[:1])
        m = margins(loop(md, axis, g, W), W)
        s = start_gains(md, axis, g, W)
        out["axes"][axis] = dict(accel_per_unit_deg_s2=round(math.degrees(K)), given=m, start=s)
        if not m or m["phase_margin_deg"] < 30 or m["gain_margin_db"] < 6:
            out["findings"].append(dict(code="rate_loop_unstable", level="function", where=axis, msg=(
                f"{axis} with these gains: " + (f"phase margin {m['phase_margin_deg']} deg, gain margin {m['gain_margin_db']} dB"
                                                f" at {m['crossover_hz']} Hz" if m else "no crossover")
                + ": it will oscillate or worse. "
                + (f"Start at P {s['P']} I {s['I']} D {s['D']} ({s['phase_margin_deg']} deg, {s['gain_margin_db']} dB at "
                   f"{s['crossover_hz']} Hz), then autotune" if s else "No gains meet 45 deg and 8 dB with these filters"))))
        elif m["phase_margin_deg"] < 45 or m["gain_margin_db"] < 8:
            out["findings"].append(dict(code="rate_loop_marginal", level="improve", where=axis, msg=(
                f"{axis}: phase margin {m['phase_margin_deg']} deg, gain margin {m['gain_margin_db']} dB: under 45 deg / 8 dB, "
                "it rings on gusts and stick inputs" + (f"; P {s['P']} I {s['I']} D {s['D']} meets them" if s else ""))))
    if tw < 1.6:
        out["findings"].append(dict(code="low_thrust", level="function", where="rotors", msg=(
            f"thrust to weight {tw:.2f}: under about 1.6 a multirotor can't hold attitude in gusts or climb with margin")))
    elif tw < 2.0:
        out["findings"].append(dict(code="thin_thrust", level="improve", where="rotors", msg=(
            f"thrust to weight {tw:.2f}: wind and a sagging pack will pin the motors; 2 or more is the usual floor")))
    return out


def run(spec):
    """The flight_margins tool: design file, its assembly, an ArduPilot params file (optional), flight overrides."""
    design = Path(spec["design"]).resolve()
    asm = Path(spec.get("assembly_dir") or design.parent / "assembly") / "assembly.json"
    if not design.is_file():
        return {"error": f"no design file at {design}"}
    if not asm.is_file():
        return {"error": f"no assembly at {asm}: run assemble_in_blender first"}
    params = spec.get("params_path")
    if params and not Path(params).is_file():
        p = design.parent / params
        if not p.is_file():
            return {"error": f"no params file at {params}"}
        params = p
    try:
        return margins_report(json.loads(design.read_bytes()), json.loads(asm.read_bytes()), params, spec.get("flight"))
    except ValueError as e:
        return {"error": str(e)}
