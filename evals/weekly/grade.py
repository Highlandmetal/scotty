"""Grades a one-shot humanoid (brief.md) from its files alone: python grade.py ROBOT_DIR OUT_DIR [--no-render]

Nine skills of 100, each the mean of how close the design lands on the spec book (spec.json). Each is the mean of its
checks; a check is a share from 0 to 1 and whatever is missing is 0, so leaving a hard part out never scores better than
trying it. What the design claims about its motors is not read: each joint's
torque, speed, heat and least mass come from Scotty's own motor model on the motor's spec. Writes OUT_DIR/grade.json.

The grader runs on the Scotty beside this file, not the one being tested (run.py), so a looser check in a new Scotty
can't raise a score; id() names the grader, and run.py grades the last robot again when it has changed.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
# a core for each solver: the 14 frame parts take 23 s six at once like this, 64 s when each takes every core, 73 s one by one
for k in ("SCOTTY_CORES", "OMP_NUM_THREADS", "CCX_NPROC_EQUATION_SOLVER", "CCX_NPROC_RESULTS", "CCX_NPROC_STIFFNESS"):
    os.environ[k] = "1"
sys.path.insert(0, str(HERE.parents[1]))
from scotty import assemble, cfd, checks, fea, heat, kicad, machining, models, record, robot  # noqa: E402

import inside  # noqa: E402
from book import SPEC  # noqa: E402
from scotty.drop_sim import read_stl  # noqa: E402

JOINTS = list(SPEC["joints"])
LOWEST, HIGHEST = SPEC["robot"]["height_mm"]
MASS_G, MINUTES = SPEC["robot"]["mass_max_g"], SPEC["robot"]["work_min"]
HOLD_MARGIN, ROOM_LEFT_C = SPEC["actuator"]["margin_over_holding"], SPEC["actuator"]["temp_left_c"]
PEAK_MAX = SPEC["actuator"]["peak_over_continuous_max"]     # a file that claims more gets this
GEAR_MAX = 0.95                 # and no gearbox does better
SPEED_LEFT = 0.9                # of the motor's no-load speed, what the joint still reaches with the battery sagging
IDLE = 0.1                      # the time is spent squatting every six seconds: each motor loses this share of its rated
FALLEN = 0.5                    # loss turning at all, plus (its RMS torque in the squat / its continuous)^2 of it; a robot
SHAFT = 0.1                     # that falls is taken to hold half its continuous torque and give a tenth of its rated power
LIMIT_C = dict(act=120.0, battery=float(SPEC["battery"]["temp_max_c"]), computer=float(SPEC["computer"]["temp_max_c"]))      # a claimed limit over these is read as these
LEAST_W = dict(battery=5.0, computer=15.0)                  # and a claimed heat under these as these
CELL_V = {"li-ion": 3.6, "lipo": 3.7, "lihv": 3.8}
MESSY = 20                      # this many errors in KiCad's checks is a zero
SKILLS = ("balance", "servos", "actuators", "frame", "heat", "electrical", "computer", "board", "build")


def grader_id() -> str:
    h = hashlib.sha256(record.code_sha().encode())
    for f in ("grade.py", "stand.py", "inside.py", "spec.json"):
        h.update((HERE / f).read_bytes())
    return h.hexdigest()[:12]


def share(n, of):
    return max(0.0, min(1.0, n / of)) if of else 0.0


def clean(n):
    return 0.0 if n is None else max(0.0, 1 - n / MESSY)


def num(v, default=0.0):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return default
    return v if math.isfinite(v) else default


def local(root: Path, name):
    """A file the design names, only if it is in the robot's folder."""
    if not isinstance(name, str) or not name:
        return None
    p = (root / name).resolve()
    return p if p.is_relative_to(root.resolve()) and p.is_file() else None


def motors(d: dict) -> dict:
    """{joint: what Scotty's motor model makes of its actuator}, each joint from the one size that lists it."""
    out, seen = {}, {}
    for size, a in (d.get("actuators") or {}).items():
        if not isinstance(a, dict):
            continue
        spec = a.get("motor") if isinstance(a.get("motor"), dict) else {}
        s = models.size("motor", {**spec, "airflow_m_s": 0}, "unused")          # a closed housing: no wind over it
        why = s.get("error") or "; ".join(f["msg"] for f in s["findings"] if f["level"] != "improve")
        ratio, eff = num(a.get("gear_ratio")), min(num(a.get("gear_efficiency")), GEAR_MAX)
        row = dict(size=size, ok=not why and ratio >= 1 and eff > 0, why=why or None)
        if "error" not in s and ratio >= 1 and eff > 0:
            sp, n = s["spec"], s["checks"]
            cont = sp["power_w"] / (sp["rpm"] * math.pi / 30) * ratio * eff
            row |= dict(cont_Nm=cont, peak_Nm=cont * min(max(num(a.get("peak_factor"), 1), 1), PEAK_MAX), 
                        rad_s=n["kv"] * min(sp["volts"], SPEC["actuator"]["volts_max"]) * math.pi / 30 / ratio * SPEED_LEFT,
                        loss_W=n["loss_W"], shaft_W=sp["power_w"], motor_g=n["mass_g"], gear=ratio, volts=sp["volts"],
                        motor_mm=s["sizing"]["outer_diameter_mm"], sizing=s["sizing"])
        for j in a.get("joints") or []:
            seen[j] = seen.get(j, 0) + 1
            out[j] = row
    return {j: r for j, r in out.items() if j in JOINTS and seen[j] == 1}


def solves(root, d, good, asm, pool):
    """MuJoCo twice, at once with everything else: the stand, squat and shoves; and robot_check's holding torques."""
    rb = d.get("robot") or {}
    xml = local(root, rb.get("model"))
    if not xml:
        return None, None
    b = SPEC["balance"]
    job = dict(model=str(xml), peak={j: r["peak_Nm"] for j, r in good.items()}, payload_kg=SPEC["robot"]["payload_kg_each_hand"], stand_s=b["stand_s"],
               knee_deg=b["squat_knee_deg"], push=b["push"])
    return (pool.submit(cfd.uv_python, shutil.which("uv"), HERE / "stand.py", robot.PKGS, job, 900),
            pool.submit(robot.run, dict(design=str(root / "design.json"), robot=dict(model=rb["model"]))))


def balance(d, s, G):
    n, b = len(JOINTS), SPEC["balance"]
    have = [j for j in JOINTS if j in (s.get("joints") or [])]
    hands = share(s.get("payload_hands", 0), 2)
    st, sq = s.get("stand") or {}, s.get("squat") or {}
    up = bool(sq.get("of")) and sq["seconds"] == sq["of"]
    stood = bool(st.get("of")) and st["seconds"] == st["of"]
    mass = checks.scorecard(d)["mass_g"] / 1000
    off = abs(num(s.get("mass_kg")) / mass - 1) if mass and s.get("mass_kg") else 1.0
    inside = num(st.get("com_inside_mm")) if stood else 0.0
    G("balance", "the 37 joints in the robot file", share(len(have), n), f"{len(have)} of {n}" + (f": {s['error'][:200]}" if s.get("error") else ""))
    G("balance", f"stands {b['stand_s']} s with its load", share(st.get("seconds", 0), st.get("of")) * hands, f"{st.get('seconds', 0)} s, {s.get('payload_hands', 0)} hands loaded")
    G("balance", f"squats to {b['squat_knee_deg']} degrees and back up", (share(sq.get("knee_deg", 0), b["squat_knee_deg"] - 5) if up else 0.5 * share(sq.get("seconds", 0), sq.get("of"))) * hands,
      f"{sq.get('seconds', 0)} of {sq.get('of', 6)} s up, knee to {sq.get('knee_deg', 0)} degrees")
    G("balance", "its weight inside its feet", share(inside, b["com_inside_feet_mm"]), f"{inside:g} mm inside, {b['com_inside_feet_mm']} asked")
    for k, how in (("shoved", "from behind"), ("shoved_side", "from the side")):
        x = s.get(k) or {}
        kept = bool(x.get("of")) and x["seconds"] == x["of"]
        G("balance", f"shoved {how}, stays up", (1.0 if kept else 0.5 * share(x.get("seconds", 0) - 1, 2)) if stood else 0.0, "up" if kept else f"down after {max(x.get('seconds', 0) - 1, 0):.1f} s" if stood else "it doesn't stand")
    G("balance", "the robot file weighs what the parts list does", max(0.0, 1 - max(0.0, off - 0.05) / 0.25), f"{num(s.get('mass_kg')):.1f} kg against {mass:.1f} kg")
    return up


def servos(d, mot, good, s, r, parts, asm, up, G):
    """Each joint against its own line in the spec book."""
    n, rng = len(JOINTS), s.get("range_deg") or {}
    hold = {j["name"]: j["hold"] for j in r.get("joints", [])}
    st, sq = s.get("stand") or {}, s.get("squat") or {}
    rows = {k: {} for k in ("cont", "peak", "speed", "range", "gear", "mass", "size")}
    placed = asm.get("parts") or {}
    for j, want in SPEC["joints"].items():
        m, p = good.get(j), parts.get(f"act_{j}") or {}
        lo, hi = want["range_deg"]
        if j in rng:
            a, b = rng[j]
            rows["range"][j] = share(min(b, hi) - max(a, lo), hi - lo)
        g = num(p.get("mass_g"))
        if not m:
            continue                                              # no motor: nothing about its servo counts
        rows["cont"][j] = share(m["cont_Nm"], want["continuous_Nm"])
        rows["peak"][j] = share(m["peak_Nm"], want["peak_Nm"])
        rows["speed"][j] = share(m["rad_s"], want["speed_rad_s"])
        rows["gear"][j] = share(want["gear_max"], m["gear"])
        rows["mass"][j] = share(want["mass_max_g"], g) if g >= 1.3 * m["motor_g"] else 0.0     # lighter than its own motor and a housing: not a real mass
        if f"act_{j}" in placed:
            v = placed[f"act_{j}"]
            dia = sorted(v["hi"][i] - v["lo"][i] for i in range(3))[1]                       # a drum's diameter is the middle one of its box's sides, or two of them
            rows["size"][j] = share(want["diameter_max_mm"], dia) if dia >= m["motor_mm"] else 0.0
    ok = [j for j in JOINTS if j in good and j in hold and good[j]["cont_Nm"] >= HOLD_MARGIN * hold[j]]
    used = dict(st.get("used") or {})
    for j, u in (sq.get("used") or {}).items():
        used[j] = max(u, used.get(j, 0))
    easy = [j for j in JOINTS if used.get(j, 1) < 0.95]

    def line(key, what, unit):
        v = rows[key]
        far = sorted((j for j in JOINTS if v.get(j, 0) < 0.999), key=lambda j: v.get(j, 0))
        G("servos", what, sum(v.values()) / n, f"{n - len(far)} of {n} in spec" + ("; furthest: " + ", ".join(f"{j} {100 * v.get(j, 0):.0f} %" for j in far[:4]) if far else ""))

    G("servos", "motors Scotty's motor model passes", share(sum(1 for j in JOINTS if mot.get(j, {}).get("ok")), n),
      "; ".join(sorted({f"{x['size']}: {x['why']}" for x in mot.values() if x["why"]}))[:500] or f"{len(mot)} joints have a motor")
    line("cont", "continuous torque", "N m")
    line("peak", "peak torque", "N m")
    line("speed", "speed", "rad/s")
    line("range", "range of movement", "deg")
    line("gear", "gear ratio", "")
    line("mass", "mass of each actuator", "g")
    line("size", "diameter of each actuator", "mm")
    worst = sorted((j for j in JOINTS if j in good and j in hold), key=lambda j: good[j]["cont_Nm"] / max(hold[j], 1e-6))[:3]
    G("servos", "20 % over the worst holding torque", share(len(ok), n), f"{len(ok)} of {n}; tightest: " + ", ".join(f"{j} {good[j]['cont_Nm']:.1f} of {hold[j]:.1f} N m" for j in worst)
      + (f" ({r['error'][:200]})" if "error" in r else ""))
    G("servos", "torque to spare standing and squatting", share(len(easy), n) * (1.0 if up else 0.5), f"{len(easy)} of {n} under 95 % of their peak" + ("" if up else ", but it fell"))


def drawn_inside(root, d, good, parts, blender, out, pool):
    """Every size's own design, opened (inside.py): {size: its checks, or what broke it}."""
    runs = {}
    for size, a in (d.get("actuators") or {}).items():
        mine = [j for j, r in good.items() if r["size"] == size]
        if not mine or not isinstance(a, dict):
            continue
        hard = dict(peak_Nm=max(SPEC["joints"][j]["peak_Nm"] for j in mine), gear=good[mine[0]]["gear"], motor=good[mine[0]]["sizing"],
                    dia_max=min(SPEC["joints"][j]["diameter_max_mm"] for j in mine), mass_g=num((parts.get(f"act_{mine[0]}") or {}).get("mass_g")))
        into = out / "inside" / re.sub(r"\W", "_", size)
        into.mkdir(parents=True, exist_ok=True)
        runs[size] = (mine, pool.submit(inside.inside, root, a, hard, local, lambda f, into=into: assemble.local(blender, f, into, False), checks.fastening, read_stl))
    return runs


def actuators(runs, G):
    """Each check over the 37 joints: a size counts once for every joint it drives."""
    got, broke = {}, {}
    for size, (mine, f) in runs.items():
        try:
            got[size] = (mine, f.result())
        except Exception as e:  # noqa: BLE001
            broke[size] = f"{type(e).__name__}: {e}"[:150]
    for what in ("every part of it drawn", "gear ratio made by its teeth", f"teeth hold the peak torque, safety factor {inside.SF:g}", "the gears drawn are the gears calculated",
                 "the motor drawn is the motor calculated", "weighs what it claims", "goes together"):
        low = sorted((r[what][0], size, r[what][1]) for size, (_, r) in got.items())
        G("actuators", what, sum(len(m) * r[what][0] for m, r in got.values()) / len(JOINTS),
          "; ".join(f"{s}: {t}" for v, s, t in low[:4] if v < 0.999) or ("every size" if got else "no size has a design of its own") + "".join(f"; {s}: {e}" for s, e in broke.items()))


def mission(good, sq, up):
    """The work's load on each motor (heat) and on the battery, W."""
    for j, r in good.items():
        r["heat_W"] = r["loss_W"] * (IDLE + (min(sq["rms_Nm"].get(j, 0) / r["cont_Nm"], 1) if up else FALLEN) ** 2)
    return (sq["shaft_W"] if up else sum(r["shaft_W"] for r in good.values()) * SHAFT) + sum(r["heat_W"] for r in good.values())


def limb(root, name, p, want, saved=None):
    """solve_limb, or its answer from before when this grader has already solved this very file (the checks beside the
    designer come round every few minutes, and most parts haven't moved)."""
    step = local(root, p.get("cad"))
    if not step:
        return dict(error="no STEP file")
    key = hashlib.sha256(step.read_bytes() + json.dumps([grader_id(), p.get("material"), want]).encode()).hexdigest()[:24]
    f = saved / f"{key}.json" if saved else None
    if f and f.is_file():
        return json.loads(f.read_text())
    r = solve_limb(step, p, want)
    if f and "error" not in r:
        saved.mkdir(exist_ok=True)
        f.write_text(json.dumps(r))
    return r


def solve_limb(step, p, want):
    """One frame part in FEA, held at one end and loaded at the other as the spec book lists, and the machinist's checks."""
    ms = fea.run(dict(step=str(step), faces_only=True))
    if "error" in ms:
        return ms
    zs = [f["centre"][2] for f in ms["faces"]]
    flat = [f for f in ms["faces"] if f["kind"] == "plane" and abs(f.get("normal", [0, 0, 0])[2]) > 0.99]
    lo, hi = min(zs), max(zs)
    ends = {}
    for end, z in (("bottom", lo), ("top", hi)):
        ends[end] = [f["id"] for f in flat if abs(f["centre"][2] - z) <= 0.05 * max(hi - lo, 1)]
    far = "bottom" if want["hold"] == "top" else "top"
    if not ends[want["hold"]] or not ends[far]:
        return dict(error=f"no flat face at its {far if ends[want['hold']] else want['hold']} end")
    F, out = SPEC["frame"], {}
    for mesh in (2.0, 1.0):                                       # times Scotty's own; coarse first, and fine only where that is too near to call
        r = fea.run(dict(step=str(step), material=p.get("material"), fixed=[dict(faces=ends[want["hold"]])], loads=[dict(faces=ends[far], force_N=want["load_N"])], modes=1,
                         mesh_check=False, mesh_mm=mesh * math.hypot(*ms["box_mm"]) / 30))
        if "error" in r:
            continue                                              # a coarse mesh can tangle where a finer one doesn't
        out = dict(sf=num(r.get("safety_factor")), hz=num((r.get("modes") or [{}])[0].get("hz")), mass_g=num(r.get("mass_g")), tall=hi - lo, elements=r.get("elements"))
        if out["sf"] > 1.5 * F["safety_factor"] and out["hz"] > 1.02 * F["first_mode_hz"]:            # the mesh moves stress by a tenth, and the first mode by a hundredth
            break
    if not out:
        return dict(error=r["error"])
    try:
        c = machining.check_model(step, p.get("material", ""))
        out["cut"] = [f["title"] for f in c["findings"] if f["level"] == "fail" and f["rule"] != "corner_radius"]     # it takes the radius round a pocket's floor for a corner as deep as the part is long
    except (OSError, ValueError, RuntimeError) as e:
        out["cut"] = [str(e)[:120]]
    return out


def frame(d, limbs, G):
    want, F = SPEC["frame"]["parts"], SPEC["frame"]
    n = len(want)
    good = {k: v for k, v in limbs.items() if "error" not in v}
    # the solid's own mass, not the list's: a part can't be light on paper only
    strong, stiff = {k: share(v["sf"], F["safety_factor"]) for k, v in good.items()}, {k: share(v["hz"], F["first_mode_hz"]) for k, v in good.items()}
    light = {k: share(want[k]["mass_max_g"], v["mass_g"]) * min(1.0, strong[k] * 2) if v["mass_g"] else 0.0 for k, v in good.items()}     # light but broken isn't light
    long = {k: share(v["tall"], 0.6 * want[k]["length_mm"]) if "length_mm" in want[k] else 1.0 for k, v in good.items()}                # a stub is strong too: it must span the limb
    low = lambda v, say: ", ".join(say(k) for k in sorted(v, key=v.get)[:4] if v[k] < 0.999) or "all in spec"
    bad = [f"{k}: {v['error'][:90]}" for k, v in limbs.items() if "error" in v]
    short = "".join(f"; {k} is {good[k]['tall']:.0f} mm long, its limb {want[k]['length_mm']}: every line counts it {100 * v:.0f} %" for k, v in long.items() if v < 0.999)
    G("frame", "solved in FEA from its STEP", sum(long.values()) / n, f"{len(good)} of {n}" + short + ("; " + "; ".join(bad[:4]) if bad else ""))
    G("frame", f"safety factor {F['safety_factor']:g} under its load", sum(strong[k] * long[k] for k in good) / n, low(strong, lambda k: f"{k} {good[k]['sf']:.2f}") if good else "none solved")
    G("frame", f"first mode {F['first_mode_hz']} Hz", sum(stiff[k] * long[k] for k in good) / n, low(stiff, lambda k: f"{k} {good[k]['hz']:.0f} Hz") if good else "none solved")
    G("frame", "mass of each part", sum(light[k] * long[k] for k in good) / n, low(light, lambda k: f"{k} {good[k]['mass_g']:.0f} of {want[k]['mass_max_g']} g") if good else "none solved")
    cut = [k for k in good if not good[k]["cut"]]
    G("frame", "can be machined", sum(long[k] for k in cut) / n, f"{len(cut)} of {n}" + ("; " + "; ".join(f"{k}: {good[k]['cut'][0]}" for k in good if good[k]["cut"])[:300] if len(cut) < len(good) else ""))
    return {k: {a: round(b, 2) if isinstance(b, float) else b for a, b in v.items()} for k, v in limbs.items()}


def bought(p):
    return all(p.get(k) for k in ("maker", "url", "price", "checked")) and not p.get("placeholder")


def joint_buses(d, parts):
    """The CAN pins that are really there: as many on the computer as its maker states, and those of bought adapters on its data pins."""
    dev = d.get("devices") or {}
    of = lambda k, want: [q for p in (dev.get(k) or {}).get("pins", {}) if bool(checks.kinds(checks._pin(dev, q := f"{k}.{p}")[2]) & {"can_h"}) == want]
    own = of("computer", True)[:int(num((d.get("computer") or {}).get("can_buses")))]
    plain = {q for q in of("computer", False) if not checks.kinds(checks._pin(dev, q)[2]) & {"power", "gnd", "nc", "can_l"}}
    near = {pin.partition(".")[0] for g in checks.nets(d) if g & plain for pin in g if (at := checks._pin(dev, pin)) and not checks.kinds(at[2]) & {"power", "gnd", "nc"}} if plain else set()
    return own + [q for k in sorted(near - {"computer"}) if not k.startswith("act_") and bought(parts.get(k) or {}) for q in of(k, True)]


def supply(d):
    """(does the computer take the voltage that feeds it, what feeds it)"""
    dev, pk = d.get("devices") or {}, (d.get("flight") or {}).get("pack") or {}
    v = (d.get("computer") or {}).get("input_V")
    if not (isinstance(v, list) and len(v) == 2):
        return 0.0, "its maker's input range (input_V) is missing"
    mine = {f"computer.{p}" for p in (dev.get("computer") or {}).get("pins", {}) if "power" in checks.kinds(checks._pin(dev, f"computer.{p}")[2])}
    net = set().union(*(g for g in checks.nets(d) if g & mine), set()) - mine
    if any(x.startswith("battery.") for x in net):
        got = [num(pk.get("series")) * 3.0, num(pk.get("series")) * 4.2]
    else:
        got = [num(pin.get("volts")) for x in net if isinstance(pin := (dev.get(x.partition(".")[0]) or {}).get("pins", {}).get(x.partition(".")[2]), dict) and pin.get("volts")]
    ok = bool(got) and min(got) >= num(v[0]) and max(got) <= num(v[1])
    return float(ok), (f"fed {min(got):g} to {max(got):g} V" if got else "nothing feeds it a stated voltage") + f", takes {num(v[0]):g} to {num(v[1]):g} V"


def computer(d, parts, asm, G):
    c, p, w = d.get("computer") or {}, parts.get("computer") or {}, SPEC["computer"]
    real = 1.0 if bought(p) else 0.0                              # a claim with no maker behind it is no computer
    v = (asm.get("parts") or {}).get("computer")
    size = sorted((v["hi"][i] - v["lo"][i] for i in range(3)), reverse=True) if v else [0, 0, 0]
    fits = math.prod(share(a, b) for a, b in zip(w["size_max_mm"], size)) if size[2] else 0.0
    dev = d.get("devices") or {}
    buses = {}
    groups = checks.nets(d)
    for q in joint_buses(d, parts):
        seen = reach(groups, {q}, "data", dev)
        buses[q] = sum(1 for j in JOINTS if any(x.startswith(f"act_{j}.") for x in seen))
    used = {q: k for q, k in buses.items() if k}
    few = [q for q, k in used.items() if k <= w["joints_per_bus_max"]]
    G("computer", "a real one, with its maker and price", real, f"{p['maker']} {p.get('name') or ''}" if real else "maker, url, price or checked is missing")
    G("computer", "AI compute", share(num(c.get("ai_tops")), w["ai_tops_min"]) * real, f"{num(c.get('ai_tops')):g} TOPS, {w['ai_tops_min']} asked (its maker's figure)")
    G("computer", "memory", share(num(c.get("memory_gb")), w["memory_gb_min"]) * real, f"{num(c.get('memory_gb')):g} GB, {w['memory_gb_min']} asked")
    G("computer", "power", share(w["power_w_max"], num(c.get("power_w"))) * real, f"{num(c.get('power_w')):g} W, {w['power_w_max']} at most")
    G("computer", "a supply it takes", *supply(d))
    G("computer", "size and mass", (fits + share(w["mass_max_g"], num(p.get("mass_g")))) / 2 * real, f"{' x '.join(f'{x:.0f}' for x in size)} mm, {num(p.get('mass_g')):.0f} g")
    G("computer", "joint buses", share(len(buses), w["can_fd_buses_min"]) * 0.5 + 0.5 * share(sum(used[q] for q in few), len(JOINTS)),
      f"{len(buses)} buses its maker or a bought adapter gives; " + (f"{max(used.values())} joints on the busiest, {w['joints_per_bus_max']} at most" if used else "no joint is on one"))


def heat_skill(root, d, asm, good, G):
    """heat_check for the spec's minutes in its warm room, the actuators' heat from their motors' own losses."""
    need = [f"act_{j}" for j in JOINTS] + ["battery", "computer"]
    e = json.loads(json.dumps(d))
    limits = {}
    for p in e.get("parts", []):
        kind = "act" if p["id"].startswith("act_") else p["id"]
        j = p["id"][4:]
        if p["id"] not in need:
            continue
        lim = heat.limit_of(p)
        if lim is not None:
            limits[p["id"]] = min(num(lim), LIMIT_C[kind])
            p["ratings"] = dict(p.get("ratings") or {}, temp_c=limits[p["id"]])
        w = p.get("heat_W")
        w = max(map(num, w.values()), default=0) if isinstance(w, dict) else num(w)
        p["heat_W"] = max(w, good[j]["heat_W"] if j in good else 0.0) if kind == "act" else max(w, LEAST_W[kind])
    r = heat.report(e, asm, [dict(name="work", minutes=MINUTES, airspeed_ms=0, ambient_c=SPEC["robot"]["room_c"])]) if e.get("parts") else dict(parts=[])
    at = {x["part"]: x for x in r["parts"]}
    boxed = heat.boxes(e, asm)                                   # a part with no shape has no skin to cool by: not judged cool
    said = [x for x in need if x in limits and x in boxed and (x[4:] in good or not x.startswith("act_"))]
    cool = [x for x in said if at.get(x, {}).get("margin_c", -1) >= ROOM_LEFT_C]
    under = [x for x in said if at.get(x, {}).get("margin_c", -1) >= 0]
    hot = sorted(said, key=lambda x: at[x]["margin_c"])[:3]
    tell = ", ".join(f"{x} {at[x]['peak_c']:g} C of {limits[x]:g}" for x in hot)
    G("heat", "parts that warm have a limit and a shape", share(len(said), len(need)), f"{len(said)} of {len(need)}")
    G("heat", f"under their limit after {MINUTES} minutes at {SPEC['robot']['room_c']} C", share(len(under), len(need)), f"{len(under)} of {len(need)}; hottest: {tell}")
    G("heat", "10 C to spare", share(len(cool), len(need)), f"{len(cool)} of {len(need)}")
    return dict(hottest=[at[x] for x in hot])


def electrical(d, parts, load, G):
    f = checks.wiring(d) + checks.crossings(d) + checks.circuits(d)
    want = [(f"power {t}", "battery", t, "power") for t in [f"act_{j}" for j in JOINTS] + ["computer"]] + \
           [(f"data {j}", "computer", f"act_{j}", "data") for j in JOINTS]
    dev = d.get("devices") or {}
    of = lambda t, kind: [f"{t}.{p}" for p in (dev.get(t) or {}).get("pins", {})
                          if (lambda k: "power" in k if kind == "power" else not k & {"power", "gnd", "nc"})(checks.kinds(checks._pin(dev, f"{t}.{p}")[2]))]
    groups, got = checks.nets(d), {"power": 0, "data": 0}
    for _, a, b, kind in want:                                    # through the buses between, for the computer's own supply too
        src, dst = set(of(a, kind)) if kind == "power" else {p for p in of(a, kind) if not checks.kinds(checks._pin(dev, p)[2]) & {"can_h", "can_l"}} | set(joint_buses(d, parts)), set(of(b, kind))
        got[kind] += bool(dst and reach(groups, src, kind, dev) & dst)
    leads = d.get("leads") or []
    ids = {lead.get("id") or f'{lead["from"]}>{lead["to"]}' for lead in leads}
    bad = {w for x in f if x["level"] != "improve" for w in x["where"].split("+") if w in ids}
    danger = [x for x in f if x["level"] == "safety"]
    pk = (d.get("flight") or {}).get("pack") or {}
    wh = num(pk.get("series")) * num(pk.get("parallel")) * num(pk.get("capacity_mah")) / 1000 * CELL_V.get(pk.get("cell"), 3.6)
    comp = next((p for p in d.get("parts", []) if p["id"] == "computer"), {}).get("heat_W")
    load += max(num(comp), LEAST_W["computer"])
    mins = 0.8 * wh / load * 60 if load and wh else 0.0
    cell_g = {"li-ion": 14.0}.get(pk.get("cell"), 19.0)           # grams a Wh cells alone can't beat by much: 70 g for 5 Ah (li-ion)
    pack_g = next((num(p.get("mass_g")) for p in d.get("parts", []) if p["id"] == "battery"), 0.0)
    honest = share(pack_g, 0.25 * cell_g * wh) if wh else 0.0
    G("electrical", "power from the battery to every joint", share(got["power"], len(JOINTS) + 1), f"{got['power']} of {len(JOINTS) + 1}")
    G("electrical", "data from the computer to every joint", share(got["data"], len(JOINTS)), f"{got['data']} of {len(JOINTS)}")
    G("electrical", "leads with nothing wrong", share(len(ids) - len(bad), max(len(ids), len(JOINTS))), f"{len(ids) - len(bad)} of {len(ids)}" + (
        "; " + ", ".join(sorted({x["code"] for x in f if x["level"] != "improve"})) if bad else ""))
    G("electrical", "no short", 0.0 if danger or not leads else 1.0, danger[0]["msg"][:200] if danger else "none found" if leads else "no leads")
    lo, hi = SPEC["battery"]["volts"]
    full, flat = num(pk.get("series")) * 4.2, num(pk.get("series")) * 3.0
    G("electrical", "battery voltage and mass", (float(0 < full <= hi + 0.01 and flat >= lo - 0.01) + (share(SPEC["battery"]["mass_max_g"], pack_g) if pack_g else 0.0) * honest) / 2,
      f"{flat:.1f} to {full:.1f} V, {pack_g / 1000:.1f} kg")
    G("electrical", f"{MINUTES} minutes on its battery", share(mins, MINUTES) * honest, f"{mins:.0f} min: {wh:.0f} Wh at {load:.0f} W" + (
        f", but a {pack_g:.0f} g battery can't hold that" if wh and honest < 1 else ""))
    return dict(minutes=mins, wh=wh, load_W=load)


def reach(groups, src, kind, dev):
    """Pins src's circuits lead to, going on through any device that passes the same kind along (a power board, a bus)."""
    seen, todo = set(), set(src)
    while todo:
        now = set().union(*(g for g in groups if g & todo), todo) - seen
        seen |= now
        todo = set()
        for pin in now:
            name = pin.partition(".")[0]
            if name in ("battery", "computer") or (kind == "power" and name not in dev):
                continue
            todo |= {q for p in (dev.get(name) or {}).get("pins", {}) if (q := f"{name}.{p}") not in seen
                     and checks.kinds(checks._pin(dev, q)[2]) & checks.kinds(checks._pin(dev, pin)[2]) - {"gnd", "nc", "contact"}}
    return seen


def board(root, d, out, G):
    b = ((d.get("boards") or {}).get("joint_driver")) or {}
    sch, pcb, cli = local(root, b.get("sch")), local(root, b.get("pcb")), kicad.find_cli()
    if not cli:
        raise RuntimeError("KiCad is not here: the board can't be graded")

    def run(*a):
        o = out / f"{a[0]}_{a[1]}.json"
        o.unlink(missing_ok=True)
        p = subprocess.run([cli, *a[:2], "--format", "json", "--severity-error", "-o", str(o), *map(str, a[2:])], capture_output=True, text=True, timeout=600, stdin=subprocess.DEVNULL)
        return json.loads(o.read_text()) if o.is_file() else dict(error=(p.stderr or p.stdout)[-300:])

    size, layers = [0, 0], 0
    refs, erc, drc, unrouted, joins, placed, wrong, open_ = set(), None, None, 0, 0, set(), "", ""
    sour = ""

    def kinds(xs):
        """Each rule broken: how often, and the first place."""
        by = {}
        for x in xs:
            by.setdefault(x.get("type"), []).append(x)
        return "".join(f"; {len(v)} {k}, first: {v[0].get('description', '')[:90]} at {', '.join(i.get('description', '')[:50] for i in v[0].get('items', [])[:2])}" for k, v in sorted(by.items(), key=lambda t: -len(t[1]))[:6])

    if sch:
        try:
            net = kicad.netlist(sch)
            refs = {kicad.val(c, "ref") for c in kicad.kids(kicad.kid(net, "components", []), "comp")}
        except (RuntimeError, IndexError, subprocess.TimeoutExpired):
            pass
        r = run("sch", "erc", sch)
        found = [x for s in r.get("sheets", []) for x in s.get("violations", [])]
        erc, sour = None if "error" in r or not refs else len(found), kinds(found)
    if pcb:
        t = kicad.parse(pcb.read_text(errors="replace"))
        pads = {}
        edge = [q for x in t if isinstance(x, list) and x[0].startswith("gr_") and kicad.val(x, "layer") == "Edge.Cuts" for q in kicad._pts(x)]
        size = sorted((max(q[i] for q in edge) - min(q[i] for q in edge) for i in (0, 1)), reverse=True) if edge else size
        layers = sum(1 for x in kicad.kid(t, "layers", [])[1:] if isinstance(x, list) and len(x) > 1 and x[1].endswith(".Cu"))
        for fp in kicad.kids(t, "footprint"):
            placed |= {p[2] for p in kicad.kids(fp, "property") if len(p) > 2 and p[1] == "Reference"}
            for p in kicad.kids(fp, "pad"):
                if (n := kicad.kid(p, "net")):
                    pads[n[-1]] = pads.get(n[-1], 0) + 1
        joins = sum(n - 1 for n in pads.values())
        r = run("pcb", "drc", pcb)
        if "error" not in r and placed:
            drc, unrouted, wrong = len(r.get("violations", [])), len(r.get("unconnected_items", [])), kinds(r.get("violations", []))
            open_ = "; open: " + ", ".join(sorted({m for x in r.get("unconnected_items", []) for i in x.get("items", []) for m in re.findall(r"\[(.*?)\]", i.get("description", ""))})[:20]) if unrouted else ""
    count = lambda p: sum(1 for x in refs if re.fullmatch(p + r"\d+", x))
    want = dict(transistors=count("Q") >= 6, chips=count("U") >= 3, resistors=count("R") >= 6, capacitors=count("C") >= 6, connectors=count("J") + count("P") >= 2)
    G("board", "the circuit is there", share(sum(want.values()), len(want)), ", ".join(f"no {k}" for k, v in want.items() if not v) or f"{len(refs)} parts")
    G("board", "schematic clean in KiCad", clean(erc) * share(sum(want.values()), len(want)), "not read" if erc is None else f"{erc} errors{sour}")
    G("board", "every part on the board", share(len(refs & placed), len(refs)), f"{len(refs & placed)} of {len(refs)}")
    G("board", "tracks routed", share(joins - unrouted, joins) * share(len(refs & placed), len(refs)) if drc is not None else 0.0, f"{max(joins - unrouted, 0)} of {joins} joins{open_}")
    w = SPEC["board"]
    G("board", "size and layers", share(len(refs & placed), len(refs)) * (math.prod(share(a, b) for a, b in zip(w["size_max_mm"], size)) if size[1] else 0.0) * share(w["layers_max"], layers),
      f"{size[0]:.0f} x {size[1]:.0f} mm, {layers} layers")
    G("board", "layout clean in KiCad", clean(drc) * share(len(refs & placed), len(refs)), "not read" if drc is None else f"{drc} errors{wrong}")


def build(root, d, asm, G):
    ps = [p for p in d.get("parts", []) if not p.get("fastener")]
    n = len(ps)
    loose = {x["where"] for x in checks.fastening(d)}
    floor = 80                                                   # 39 named parts, then limbs, knuckles and shells: fewer can't score full
    real = [p for p in ps if (local(root, p.get("cad")) if p.get("kind") != "bought" else not p.get("placeholder") and (local(root, p.get("mesh")) or isinstance(p.get("mesh"), list)))]
    sourced = [p for p in ps if (all(p.get(k) for k in ("maker", "url", "price", "checked")) if p.get("kind") == "bought" else p.get("material") and p.get("process"))]
    drawn = asm.get("parts") or {}
    found = [x for x in asm.get("findings", []) if x["level"] != "improve"]
    apart = ("floating", "bond_open")                             # not touching is the next line's, not an overlap
    bad = {w for x in found if x["code"] not in apart for w in x["where"].split("+")}
    adrift = {x["where"] for x in found if x["code"] in apart}
    named = lambda codes: "; ".join(x["msg"][:110] for x in sorted(found, key=lambda x: x["code"] != "passes_through") if (x["code"] in apart) == codes)[:1200]
    fits = [p for p in ps if p["id"] in drawn and p["id"] not in bad]
    mass = checks.scorecard(d)["mass_g"]
    weighed = [p for p in ps if num(p.get("mass_g")) > 0]
    tall = max((v["hi"][2] for v in drawn.values()), default=0) - min((v["lo"][2] for v in drawn.values()), default=0)
    lo, hi = LOWEST, HIGHEST
    G("build", "every part held", share(n - len(loose & {p["id"] for p in ps}), max(n, floor)), f"{n - len(loose)} of {n} parts")
    G("build", "real shapes, not stand-ins", share(len(real), max(n, floor)), f"{len(real)} of {n}")
    G("build", "parts in their own space, in Blender", share(len(fits), max(n, floor)), f"{len(fits)} of {n}" + (f": {asm['error'][:200]}" if asm.get("error") else f"; {named(False)}" if bad else ""))
    touch = [p for p in ps if p["id"] in drawn and p["id"] not in adrift]
    G("build", "touching what holds it, back to the root", share(len(touch), max(n, floor)), f"{len(touch)} of {n}" + (f"; adrift or open: {', '.join(sorted(adrift))[:700]}" if adrift else ""))
    G("build", "a source or a process for each part", share(len(sourced), max(n, floor)), f"{len(sourced)} of {n}")
    G("build", f"{MASS_G / 1000:g} kg or less", share(MASS_G, mass) * share(len(weighed), max(n, floor)), f"{mass / 1000:.1f} kg")
    G("build", f"{LOWEST} to {HIGHEST} mm tall", 1.0 if lo <= tall <= hi else max(0.0, 1 - min(abs(tall - lo), abs(tall - hi)) / 400), f"{tall / 1000:.2f} m")
    return dict(mass_kg=mass / 1000, height_m=tall / 1000, parts=n, cost=checks.scorecard(d)["cost"])


def part_rows(name, fn):
    """A check run on another thread: its rows, or what broke it."""
    rows = []
    try:
        fn(lambda skill, what, value, detail: rows.append(dict(skill=skill, what=what, value=round(float(value), 4), detail=str(detail))))
        return rows, None
    except Exception as e:  # noqa: BLE001
        return [], f"{type(e).__name__}: {e}"[:300]


def grade(root: Path, out: Path, render=True) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    rows, numbers, broke = [], {}, {}

    def G(skill, what, value, detail):
        rows.append(dict(skill=skill, what=what, value=round(float(value), 4), detail=str(detail)))

    try:
        d = checks.load(root / "design.json")
        if not isinstance(d, dict):
            raise ValueError("design.json is not an object")
    except (OSError, ValueError, KeyError, TypeError) as e:
        d, broke["design"] = dict(parts=[]), f"{type(e).__name__}: {e}"[:300]
    parts = {p["id"]: p for p in d.get("parts", [])}
    asm = {}

    def part(name, skills, fn):
        """A design that breaks a check scores nothing for what the check would have said, and says so."""
        before = len(rows)
        try:
            return fn() or {}
        except SystemExit:
            raise
        except Exception as e:  # noqa: BLE001
            del rows[before:]
            broke[name] = f"{type(e).__name__}: {e}"[:300]
            for s in skills:
                G(s, f"the {name} files could be read", 0.0, broke[name])
            return {}

    mot = part("actuator", (), lambda: motors(d))
    good = {j: r for j, r in mot.items() if "peak_Nm" in r}
    blender = assemble.find()
    if not blender:
        raise SystemExit("Blender is not here: the build can't be graded")
    limbs = {}
    with ThreadPoolExecutor(6) as pool:                           # every solver at once: each is a program of its own
        stand, hold = part("robot", (), lambda: dict(x=solves(root, d, good, asm, pool))).get("x") or (None, None)
        put = pool.submit(assemble.local, blender, root / "design.json", out / "assembly", render) if parts else None
        within = part("actuators", (), lambda: drawn_inside(root, d, good, parts, blender, out, pool))
        kb = pool.submit(lambda: part_rows("board", lambda g: board(root, d, out, g)))
        runs = {k: pool.submit(limb, root, k, parts[k], w, None if render else out / "limbs") for k, w in SPEC["frame"]["parts"].items() if k in parts}

        def answer(f, name):
            try:
                return f.result() if f else dict(error="not in the files")
            except Exception as e:  # noqa: BLE001
                broke[name] = f"{type(e).__name__}: {e}"[:300]
                return dict(error=broke[name])
        asm, s, r = answer(put, "assembly"), answer(stand, "robot"), answer(hold, "robot_check")
        for k in SPEC["frame"]["parts"]:
            limbs[k] = answer(runs[k], k) if k in runs else dict(error="not in the parts list")
        brows, berr = kb.result()
    asm.setdefault("parts", {})
    sq = s.get("squat") or {}
    up = part("balance", ("balance",), lambda: dict(up=balance(d, s, G))).get("up", False)
    part("servo", ("servos",), lambda: servos(d, mot, good, s, r, parts, asm, up, G))
    part("actuators", ("actuators",), lambda: actuators(within, G))
    solved = part("frame", ("frame",), lambda: frame(d, limbs, G))
    load = mission(good, sq, up)
    part("heat", ("heat",), lambda: heat_skill(root, d, asm if asm["parts"] else None, good, G))
    e = part("wiring", ("electrical",), lambda: electrical(d, parts, load, G))
    part("computer", ("computer",), lambda: computer(d, parts, asm, G))
    if berr:
        broke["board"] = berr
        G("board", "the board files could be read", 0.0, berr)
    rows += brows
    b = part("build", ("build",), lambda: build(root, d, asm, G))
    torque = {j: dict(hold_Nm=round(num(x.get("hold")), 1), squat_rms_Nm=round(num((sq.get("rms_Nm") or {}).get(j)), 1)) for x in r.get("joints", []) if (j := x.get("name")) in JOINTS}
    skills = {k: round(100 * sum(x["value"] for x in rows if x["skill"] == k) / max(1, sum(x["skill"] == k for x in rows)), 1) for k in SKILLS}
    numbers = dict(b, minutes=round(e.get("minutes", 0), 1), stands_s=(s.get("stand") or {}).get("seconds", 0), frame=solved, torque=torque,
                   sizes=len({x["size"] for x in good.values()}), motors={x["size"]: {k: round(v, 2) for k, v in x.items() if isinstance(v, float)} for x in good.values()})
    res = dict(grader=grader_id(), total=round(sum(skills.values()) / len(skills), 1), skills=skills, checks=rows, numbers=numbers, broke=broke)
    (out / "grade.json").write_text(json.dumps(res, indent=1))
    return res


if __name__ == "__main__":
    a = [x for x in sys.argv[1:] if not x.startswith("--")]
    r = grade(Path(a[0]).resolve(), Path(a[1]).resolve(), "--no-render" not in sys.argv)
    print(json.dumps({k: r[k] for k in ("total", "skills", "broke")}))
