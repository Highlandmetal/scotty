"""What is inside an actuator: grades one size from its own design file (brief.md, "Inside each actuator").

The gear ratio comes from the teeth, the tooth stress from the joint's peak torque (Lewis bending), the mass from the
drawn solids, and the drawn motor and gears must be the calculated ones. Not checked: tooth contact stress and wear,
bearing loads and life, lubrication, backlash, noise.
"""
import json
import math
import re

ROLES = ("housing", "stator", "rotor", "shaft", "sun", "planet", "ring", "carrier", "output", "bearing", "board")
GEARS = ("sun", "planet", "ring")
SF = 1.5                           # on yield at the tooth's root, at the joint's peak torque
SHARING = 1.2                      # planets never share a load evenly
# MPa, quenched and tempered as bought for gears (est. for the steels, from usual data sheets); anything else is taken as mild steel
YIELD = {"17-4": 1170, "4340": 860, "4140": 655, "8620": 690, "maraging": 1900, "7075": 503, "6061": 276}
# g/cm3, for weighing a drawn solid; a winding is copper and air, a board is glass and copper
DENSITY = {"winding": 5.0, "silicon steel": 7.65, "electrical steel": 7.65, "lamination": 7.65, "ndfeb": 7.5, "magnet": 7.5, "copper": 8.9, "brass": 8.5, "titanium": 4.43, "ti-6al": 4.43,
           "stainless": 8.0, "steel": 7.85, "4140": 7.85, "4340": 7.85, "8620": 7.85, "17-4": 7.78, "7075": 2.81, "6061": 2.7, "alumin": 2.7, "peek": 1.3, "pa12": 0.95, "nylon": 1.15,
           "petg": 1.27, "fr4": 2.5, "fr-4": 2.5}


def look(table, words, default=None):
    words = str(words or "").lower()
    return next((v for k, v in table.items() if k in words), default)


def teeth(gears, ratio, peak):
    """(does the ratio follow from the teeth, 0 to 1; tooth safety factor, or None; what is wrong) for planetary stages,
    motor side first, the ring held: each stage turns its carrier 1 + ring / sun slower."""
    wrong, total, sf, torque = [], 1.0, [], peak
    try:
        stages = [dict(s=int(g["sun"]), p=int(g["planet"]), r=int(g["ring"]), n=int(g["planets"]), m=float(g["module_mm"]), b=float(g["face_mm"]), of=g.get("material")) for g in gears]
        if not stages or any(min(g["s"], g["p"], g["n"], g["m"], g["b"]) <= 0 or g["s"] < 8 for g in stages):
            raise ValueError("no stages, or a gear with under 8 teeth")
    except (KeyError, TypeError, ValueError) as e:
        return 0.0, None, f"gears can't be read: {e}"
    for k, g in list(enumerate(stages, 1))[::-1]:                  # from the joint back to the motor
        i = 1 + g["r"] / g["s"]
        if g["r"] != g["s"] + 2 * g["p"]:
            wrong.append(f"stage {k}: ring {g['r']} is not sun {g['s']} + 2 x planet {g['p']}")
        if (g["s"] + g["r"]) % g["n"]:
            wrong.append(f"stage {k}: {g['n']} planets don't go in evenly")
        if g["n"] > 1 and (g["s"] + g["p"]) * math.sin(math.pi / g["n"]) <= g["p"] + 2:
            wrong.append(f"stage {k}: its planets touch")
        total, torque = total * i, torque / i
        d, z = g["m"] * g["s"], min(g["s"], g["p"])
        force = 2000 * torque / d / g["n"] * (SHARING if g["n"] > 1 else 1)
        form = 0.484 - 2.87 / z                                   # Lewis's, for 20 degree full-depth teeth
        sf.append(look(YIELD, g["of"], 250) / (force / (g["b"] * g["m"] * form)))
    off = abs(total / ratio - 1) if ratio else 1.0
    if off > 0.02:
        wrong.append(f"the teeth make {total:.2f}:1, {ratio:g}:1 is claimed")
    return max(0.0, 1 - max(0.0, off - 0.02) * 5) * (0.5 if any("stage" in w for w in wrong) else 1.0), min(sf), "; ".join(wrong)


def volume(tris):
    return abs(float((tris[:, 0] * __import__("numpy").cross(tris[:, 1], tris[:, 2])).sum())) / 6


def inside(root, a, joint, local, assemble, fastening, read_stl):
    """{check: (share, detail)} for one size. `joint`: its hardest line {peak_Nm, gear, mass_g (claimed), dia_max, motor:
    the motor model's sizing}. The last four are the grader's own functions."""
    import numpy as np
    f = local(root, a.get("design"))
    d = json.loads(f.read_bytes()) if f else {}
    home, parts = f.parent if f else root, [p for p in d.get("parts", []) if isinstance(p, dict) and p.get("id")]
    roles = lambda p: {p["role"]} if isinstance(p.get("role"), str) else set(p.get("role") or [])
    at = lambda name: local(root, str((home / name).resolve().relative_to(root.resolve()))) if isinstance(name, str) and (home / name).resolve().is_relative_to(root.resolve()) else None
    solid = {}
    for p in parts:
        files = [at(m) for m in ([p["mesh"]] if isinstance(p.get("mesh"), str) else p.get("mesh") or [])]
        bought = p.get("kind") == "bought" and p.get("maker") and p.get("url")
        if files and all(files) and (at(p.get("cad")) or bought):
            t = np.concatenate([read_stl(x) for x in files])
            solid[p["id"]] = dict(p=p, size=t.reshape(-1, 3).max(0) - t.reshape(-1, 3).min(0), cm3=volume(t) / 1000,
                                  faces=len(re.findall(r"ADVANCED_FACE", at(p["cad"]).read_text(errors="replace"))) if at(p.get("cad")) else None)
    having = lambda r: [s for s in solid.values() if r in roles(s["p"])]
    gone = [r for r in ROLES if not having(r)]
    out = {"every part of it drawn": (1 - len(gone) / len(ROLES), "no " + ", ".join(gone) if gone else f"{len(solid)} parts")}

    gears = a.get("gears") if isinstance(a.get("gears"), list) else []
    ok, sf, why = teeth(gears, joint["gear"], joint["peak_Nm"])
    out["gear ratio made by its teeth"] = (ok, why or f"{joint['gear']:g}:1")
    out[f"teeth hold the peak torque, safety factor {SF:g}"] = (min(1.0, sf / SF) if sf else 0.0, f"{sf:.2f}" if sf else "no gears")

    wanted = [(r, g) for g in gears for r in GEARS for _ in range(int(g["planets"]) if r == "planet" else 1)] if sf else []
    free, met = {r: having(r) for r in GEARS}, 0
    for r, g in wanted:                                           # its size over the teeth, and enough faces to have teeth
        z, m = int(g[r]), float(g["module_mm"])
        def near(s):
            across = max(s["size"][:2])
            return across >= 0.99 * m * (z + 2) if r == "ring" else abs(across / (m * (z + 2)) - 1) < 0.08
        hit = next((s for s in free[r] if near(s) and s["faces"] and s["faces"] >= 2 * z), None)
        if hit:
            free[r].remove(hit)
            met += 1
    out["the gears drawn are the gears calculated"] = (met / len(wanted) if wanted else 0.0, f"{met} of {len(wanted)} with that size and teeth")

    motor, s = joint["motor"], having("stator") + having("rotor")
    across, stack = max((max(x["size"][:2]) for x in s), default=0.0), max((x["size"][2] for x in having("stator")), default=0.0)
    off = max(abs(across / motor["outer_diameter_mm"] - 1), 1 - min(1.0, stack / motor["stack_mm"])) if s else 1.0
    out["the motor drawn is the motor calculated"] = (max(0.0, 1 - max(0.0, off - 0.1) * 2.5) if s else 0.0, f"{across:.0f} mm across and {stack:.0f} mm of stack, {motor['outer_diameter_mm']:.0f} and {motor['stack_mm']:.0f} calculated")

    grams = sum(x["cm3"] * (look(DENSITY, f"{x['p'].get('material')} {x['p'].get('id')}") or 4.0) if x["p"].get("kind") != "bought" else float(x["p"].get("mass_g") or 0) for x in solid.values())
    off = abs(grams / joint["mass_g"] - 1) if grams and joint["mass_g"] else 1.0
    out["weighs what it claims"] = (max(0.0, 1 - max(0.0, off - 0.1) * 2.5), f"{grams:.0f} g drawn, {joint['mass_g']:.0f} g claimed")

    if not solid or gone:
        out["goes together"] = (0.0, "not all there")
        return out
    asm = assemble(f)
    gear = {p["id"] for p in parts if roles(p) & set(GEARS)}       # teeth in mesh cross by a hair
    bad = {w for x in asm.get("findings", []) if x["level"] != "improve" for w in x["where"].split("+") if not set(x["where"].split("+")) <= gear}
    loose = {x["where"] for x in fastening(d)}
    n = [p["id"] for p in parts if not p.get("fastener")]
    good = [i for i in n if i in (asm.get("parts") or {}) and i not in bad | loose]
    box = list((asm.get("parts") or {}).values())
    wide = max((max(v["hi"][i] for v in box) - min(v["lo"][i] for v in box) for i in (0, 1)), default=0)
    out["goes together"] = (len(good) / len(n) * min(1.0, joint["dia_max"] / wide if wide else 0.0), f"{len(good)} of {len(n)} parts held and in their own space; {wide:.0f} mm across, {joint['dia_max']} at most"
                            + (f" ({asm['error'][:120]})" if asm.get("error") else ""))
    return out
