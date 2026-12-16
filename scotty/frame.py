"""Frame parts computed from their loads: the room, the mounts and the forces in, the lightest machinable part that
holds them out. Two styles: "side", for limbs, links and brackets whose main force lies in the view (milled from both
sides: ribs on a floor, or a truss), and "plate", for feet, palms and mounting plates whose main force is across it (ribs
on one side, the other flat).

How: (1) topology optimisation of the side view, as a sheet whose thickness is free between the pocket's floor and the
full width (stiffest for a given mass: SIMP, density filter, projection, optimality criteria, every load case at once);
(2) what it leaves out becomes pockets an end mill can cut, every inside corner at the cutter's radius; (3) the solid is
drawn as a STEP and solved in 3D with stress_and_modes' own solver, every case; (4) the metal is added to or taken from
until the safety factor, the first mode and any temperature limit just hold. Several widths and floors run side by side and the lightest that
passes is kept. Every try is in the answer, so nobody has to take the last one on trust.

Two things it takes from how bone does it. A cable run is led where the metal works least, the way a vessel goes in by a
bone's quiet side, and the ribs then grow round its groove. A mount that gives off heat pulls metal towards it: the
shape is grown for stiffness and for carrying that heat out to the frame's own skin, both in one search.

This file also runs as the child that does (1) and (2) under uv (numpy, scipy, shapely, contourpy).
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

PKGS = ["numpy", "scipy", "shapely==2.*", "contourpy"]
PLANES = {"XZ": (0, 2, 1), "YZ": (1, 2, 0), "XY": (0, 1, 2)}      # u, v and the width w as assembly axes
KEEP = 1.05            # over the safety factor and the mode asked for: the mesh's own error
TRIES, SIDE = 6, 3     # steps of mass for one width and floor; how many of those run at once
HEAT = 0.5             # what carrying heat counts for in the growing, against the loads' 1
THIN = 1.5             # mm: a wall beside a cable's groove under this is taken away with it
ARC, SHORT = 8, 0.3     # chords to a quarter turn while a corner is worked out; mm: the shortest edge drawn
BEND = 4               # a cable's tightest bend, in its own diameters
CELLS = 42_000         # of the side view's grid: about 20 s a shape
NAMES = dict(id="part", style="side", material="7075-T6", plane="XZ", origin_mm=[0, 0, 0], keep_out=[], floor_mm=2.0, rib_mm=3.0, cutter_mm=6.0, safety_factor=2.0,
             first_mode_hz=0, cables=[], heat=[], air_C=25.0, h_W_m2K=10.0, temp_max_C=None, mass_max_g=None, width_min_mm=None, boss_mm=0.5)


def read(spec: dict) -> tuple[dict, str | None]:
    """The spec with its defaults, or what is wrong with it."""
    need = ("room_mm", "width_mm", "mounts", "cases")
    if not isinstance(spec, dict) or (gone := [k for k in need if not spec.get(k)]):
        return {}, f"give {', '.join(need)}" + (f": {', '.join(gone)} is missing" if isinstance(spec, dict) else "")
    if extra := sorted(set(spec) - set(NAMES) - set(need)):
        return {}, f"no field called {', '.join(extra)}: the fields are {', '.join([*need, *NAMES])}"
    s = {**NAMES, **spec}
    from .fea import find
    s["material"], asked = find(s["material"]), s["material"]
    if not s["material"]:
        return {}, f"no material called {asked!r} in materials.json"
    if s["style"] not in ("side", "plate"):
        return {}, "style is side (the main force lies in the view) or plate (it is across it)"
    if s["plane"] not in PLANES:
        return {}, "plane is XZ (seen from the side, v up), YZ (from the front) or XY (from above)"
    try:
        u0, v0, u1, v1 = map(float, s["room_mm"])
        W, r = float(s["width_mm"]), float(s["cutter_mm"]) / 2
        assert u1 > u0 and v1 > v0 and W > 0 and r > 0 and s["rib_mm"] > 0 and s["floor_mm"] >= 0 and len(s["origin_mm"]) == 3
        ids = []
        for m in s["mounts"]:
            ids.append(m["id"])
            a, b, c, d = map(float, m["pad_mm"])
            if not (c > a and d > b and a >= u0 - 1e-6 and b >= v0 - 1e-6 and c <= u1 + 1e-6 and d <= v1 + 1e-6):
                return {}, f"mount {m['id']}: pad_mm [u0, v0, u1, v1] has to lie inside room_mm"
            if (e := m.get("end")) is not None and (e not in ("u-", "u+", "v-", "v+") or abs(dict(zip(("u-", "v-", "u+", "v+"), (a - u0, b - v0, c - u1, d - v1)))[e]) > 1e-6):
                return {}, f"mount {m['id']}: end is the room's side its face is on (u-, u+, v-, v+), and the pad has to reach it"
            if extra := set(m) - {"id", "pad_mm", "end", "holes", "rise_mm", "spread"}:
                return {}, f"mount {m['id']}: no field called {', '.join(sorted(extra))}"
            if m.get("spread") and s["style"] != "plate":
                return {}, f"mount {m['id']}: spread is a plate's flat underside"
            for h in m.get("holes") or []:
                if float(h["d"]) <= 0 or len(h["at"]) != 2:
                    raise ValueError("holes")
        if len(set(ids)) != len(ids):
            return {}, "two mounts have the same id"
        for k in s["cases"]:
            if not k.get("fixed") or not k.get("loads") or (set(k["fixed"]) | set(k["loads"])) - set(ids) or any(len(f) != 3 for f in k["loads"].values()):
                return {}, f"case {k.get('name')}: fixed [mount ids] and loads {{mount id: [Fu, Fv, Fw] in N}}, with mounts from the list ({', '.join(ids)})"
        for a, b, c, d in s["keep_out"]:
            assert c > a and d > b
        for c in s["cables"]:
            d = float(c["d_mm"])
            for u, v in (c["from"], c["to"]):
                assert u0 - 1e-6 <= u <= u1 + 1e-6 and v0 - 1e-6 <= v <= v1 + 1e-6, "a cable starts and ends inside room_mm"
            if d < 2:
                return {}, f"cable {c.get('id')}: d_mm is the bundle's diameter, 2 or more"
        for q in s["heat"]:
            if q["mount"] not in ids or float(q["W"]) <= 0:
                return {}, f"heat: [{{mount, W}}], with mounts from the list ({', '.join(ids)})"
        if s["heat"] and (not s["temp_max_C"] or s["temp_max_C"] <= s["air_C"] or s["h_W_m2K"] <= 0):
            return {}, "heat needs temp_max_C, the hottest its mounts may get, above air_C"
    except (KeyError, TypeError, ValueError, AssertionError) as e:
        return {}, f"the spec doesn't read ({type(e).__name__} {e}): see compute_frame's description"
    if s["rib_mm"] < 1.0 or 0 < s["floor_mm"] < 0.8:
        return {}, "rib_mm of 1 or more, and floor_mm of 0 (cut through) or 0.8 and more: thinner walls don't machine"
    need_w = max([2 * abs(h["at"][1]) + 2 * h["d"] for m in s["mounts"] if m.get("end") for h in m.get("holes") or []] + [2 * s["cutter_mm"], 8.0])
    need_w = max([need_w] + [2 * (c["d_mm"] + 1) + s["floor_mm"] for c in s["cables"]])
    if need_w > W:
        return {}, f"width_mm {W:g} is under the {need_w:g} mm the end holes, the cables and the cutter need"
    s["width_min_mm"] = max(float(s["width_min_mm"] or 0.6 * W), need_w)
    return s, None


def compute(spec: dict, out_dir: str) -> dict:
    """The lightest passing shape, built in out_dir; or the best that was tried, with what it misses as a finding."""
    import shutil
    from concurrent.futures import ThreadPoolExecutor

    s, bad = read(spec)
    if bad:
        return {"error": bad}
    if not out_dir:
        return {"error": "out_dir is needed: the folder the part, its records and its tries go in"}
    if not shutil.which("uv"):
        return {"error": "uv is not installed: see https://docs.astral.sh/uv/"}
    out = Path(out_dir).expanduser().resolve()
    W = float(s["width_mm"])
    widths = sorted({W, round(max(s["width_min_mm"], 0.78 * W), 1), round(s["width_min_mm"], 1)}, reverse=True)
    ways = [(w, f) for w in widths for f in dict.fromkeys((s["floor_mm"],) if any(m.get("spread") for m in s["mounts"]) else (s["floor_mm"], 0.0))]
    held = []                                                     # masses that passed, of any width: a way that fails while heavier is given up
    with ThreadPoolExecutor(SIDE) as ex:
        tries = [t for ts in ex.map(lambda a: search(s, *a, out / "tries", held), ways) for t in ts]
    solved = [t for t in tries if "error" not in t]
    if not solved:
        return {"error": "no shape could be built and solved: " + "; ".join(dict.fromkeys(t["error"][:200] for t in tries))}
    good = sorted((t for t in solved if t["margin"] >= 1), key=lambda t: t["mass_g"])
    first = None
    for t in good[:4] or [max(solved, key=lambda t: t["margin"])]:  # the lightest, unless a shop would send it back and a heavier one it wouldn't
        r = finish(s, t, tries, out)
        if "error" in r or r["passed"]:
            return r
        first = first or t
    return finish(s, first, tries, out) if len(good) > 1 else r


def search(s, width, floor, where, held):
    """One width and pocket floor, walked to the least metal that holds."""
    out, share, seen = [], 0.25 if s["style"] == "plate" else 0.4, []    # a plate is mostly floor
    for n in range(TRIES):
        t = attempt(s, width, floor, share, where / f"w{width:g}_f{floor:g}_{n}")
        out.append(t)
        if "error" in t:
            if up := [x for x, m in seen if m >= 1 and x > share]:  # too thin to be one part, or to mesh: halfway back to one that held
                share = (share + min(up)) / 2
                continue
            share = min(share * 1.25, 0.9)
            if n > 2 or not seen and share >= 0.9:
                break
            continue
        seen.append((share, t["margin"]))
        if t["margin"] >= 1:
            held.append(t["mass_g"])
        elif held and t["mass_g"] > min(held):
            break
        ok, short = [x for x in seen if x[1] >= 1], [x for x in seen if x[1] < 1]
        if ok and (min(ok)[1] < 1.06 or short and min(ok)[0] / max(short)[0] < 1.05):
            break
        share = math.sqrt(min(ok)[0] * max(short)[0]) if ok and short and max(short)[0] < min(ok)[0] else \
            share * min(max(t["margin"] ** -0.7, 0.55), 1.5)
        if not 0.04 < share < 0.95:
            break
    return out


def attempt(s, width, floor, share, d):
    import shutil

    from . import cad
    from .cfd import uv_python
    shape = uv_python(shutil.which("uv"), __file__, PKGS, dict(s, width_mm=width, floor_mm=floor, share=share, k_W_mK=conducts(s["material"])), 900)
    tag = dict(width_mm=width, floor_mm=floor, share=round(share, 3))
    if "error" in shape:
        return tag | shape
    params = dict(shape, width_mm=width, floor_mm=floor, mounts=[dict(m, seats=seats(s, m)) for m in s["mounts"]],
                  **{k: s[k] for k in ("id", "style", "plane", "origin_mm", "cutter_mm", "boss_mm")})
    b = cad.build(str(Path(__file__).with_name("frame_build.py")), str(d), params, s["material"], timeout_s=300)
    if "error" in b:
        return tag | dict(error=b["error"])
    part = b["parts"][0]
    got = solve(s, width, str(d / part["step"]))
    if (h := shape.get("heat")) and "margin" in got:
        got["margin"] = round(min(got["margin"], (s["temp_max_C"] - s["air_C"]) / (h["hottest_C"] - s["air_C"])), 3)
    return tag | dict(mass_g=part["mass_g"], step=str(d / part["step"]), params=params) | got


def seats(s, m):
    """The view's boxes a mount is solid in: its pad, or on a plate only the bosses round its bolts (a solid pad is most of a foot's mass)."""
    if m.get("spread"):
        return []
    if s["style"] == "plate" and not m.get("end") and m.get("holes"):
        a, b, c, d = m["pad_mm"]
        return [[max(a, u - g), max(b, v - g), min(c, u + g), min(d, v + g)] for h in m["holes"] for (u, v), g in [(h["at"], max(1.8 * h["d"], h["d"] / 2 + 3))]]
    return [m["pad_mm"]]


def face(s, width, m):
    """The box (assembly mm) that picks the face a mount is held or loaded by: its end, or its raised bosses."""
    (a, b, c, d), e, W, boxes = [float(x) for x in m["pad_mm"]], m.get("end"), width / 2, []
    if e:
        at = dict(zip(("u-", "v-", "u+", "v+"), (a, b, c, d)))[e]
        lo, hi = [a, b, -W - 1], [c, d, W + 1]
        k = "uv".index(e[0])
        lo[k], hi[k] = at - 0.05, at + 0.05
        boxes.append((lo, hi))
    elif m.get("spread"):                                         # the plate's flat underside, all of it
        boxes.append(([a, b, -width / 2 - 0.05], [c, d, -width / 2 + 0.05]))
    else:                                                         # its raised seats: a plate has them on its ribbed side
        rise = width / 2 + m.get("rise_mm", s["boss_mm"])
        for a, b, c, d in seats(s, m):
            for w in ((rise,) if s["style"] == "plate" else (-rise, rise)):
                boxes.append(([a, b, w - 0.05], [c, d, w + 0.05]))
    ax, o = PLANES[s["plane"]], s["origin_mm"]
    for lo, hi in boxes:
        x, y = [0.0] * 3, [0.0] * 3
        for i, k in enumerate(ax):
            x[k], y[k] = lo[i] + o[k], hi[i] + o[k]
        yield x + y


def conducts(material):
    from .fea import TABLE
    return TABLE[material].get("k_W_mK") or 0.2                   # a plastic, if its row doesn't say


def solve(s, width, step):
    """Every load case and the first mode in 3D, and the margin: 1 when all that was asked holds with the mesh's own error in hand."""
    from . import fea
    at, cases, hz = {m["id"]: m for m in s["mounts"]}, [], None
    for n, k in enumerate(s["cases"]):
        loads = []
        for i, F in k["loads"].items():
            faces, f = list(face(s, width, at[i])), [0.0] * 3
            for a, x in zip(PLANES[s["plane"]], F):
                f[a] = float(x) / len(faces)
            loads += [dict(box=b, force_N=f) for b in faces]
        r = fea.run(dict(step=step, material=s["material"], fixed=[dict(box=b) for i in k["fixed"] for b in face(s, width, at[i])], loads=loads,
                         modes=1 if n == 0 else 0, mesh_check=False))
        if "error" in r:
            return dict(error=f"3D solve, {k.get('name')}: {r['error'][:300]}")
        cases.append(dict(case=k.get("name") or str(n + 1), safety_factor=r["safety_factor"], deflection_mm=r["max_deflection_mm"]["value"]))
        if n == 0:
            hz = r["modes"][0]["hz"] if isinstance(r["modes"][0], dict) else r["modes"][0]
    sf = min(c["safety_factor"] for c in cases)
    m = min(sf / s["safety_factor"], hz / s["first_mode_hz"] if s["first_mode_hz"] else 9e9) / KEEP
    return dict(safety_factor=round(sf, 2), first_mode_hz=round(hz, 1), margin=round(m, 3), cases=cases)


def finish(s, best, tries, out):
    from . import cad, machining
    from .checks import finding
    b = cad.build(str(Path(__file__).with_name("frame_build.py")), str(out), best["params"], s["material"], timeout_s=300)
    if "error" in b:
        return b
    f, notes = [], []
    if best["margin"] < 1:
        f.append(finding("frame_short", "safety" if best["safety_factor"] < 1 else "function", s["id"],
                         f"nothing tried holds it: the best has safety factor {best['safety_factor']:g} of {s['safety_factor']:g}" + (f" and {best['first_mode_hz']:g} Hz of {s['first_mode_hz']:g}" if s["first_mode_hz"] else "")
                         + ". Give it more room_mm or width_mm, a stronger material, or a smaller load"))
    if s["mass_max_g"] and best["mass_g"] > s["mass_max_g"]:
        f.append(finding("frame_heavy", "function", s["id"], f"{best['mass_g']:.0f} g is over the {s['mass_max_g']:g} g allowed, and it is the lightest of {len(tries)} tries"))
    for k in best["params"]["cables"]:
        if not k["clear"]:
            f.append(finding("frame_cable_bolt", "function", s["id"], f"{k['id']} has no way past a bolt or a keep-out: move its ends, or give more width_mm"))
        if k["tightest_bend_mm"] < BEND * k["d_mm"]:
            f.append(finding("frame_cable_bend", "function", s["id"], f"{k['id']} bends to {k['tightest_bend_mm']:g} mm, under {BEND} times its {k['d_mm']:g} mm"))
    if (h := best["params"].get("heat")) and h["hottest_C"] > s["temp_max_C"]:
        f.append(finding("frame_hot", "function", s["id"], f"{h['hottest_C']:g} C at the hottest mount, over {s['temp_max_C']:g} C. " + (
            f"More metal can't cure it: this much skin alone would sit at {h['skin_alone_C']:g} C, so it needs more skin, moving air or less heat" if h["skin_alone_C"] > s["temp_max_C"]
            else "The skin is enough, the way to it is not: more metal, or a heat pipe")))
    cut = None
    try:
        cut = machining.check_model(out / b["parts"][0]["step"], s["material"])
        f += [finding(f"dfm_{x['rule']}", "function" if x["level"] == "fail" else "improve", s["id"], f"{x['title']}. {x.get('fix') or ''}".strip())
              for x in cut["findings"] if x["level"] in ("fail", "warn")]
    except (OSError, ValueError, RuntimeError) as e:
        notes.append(f"not checked for machining: {e}")
    if not any(abs(F[w]) > 0 for k in s["cases"] for F in k["loads"].values() for w in ((2,) if s["style"] == "side" else (0, 1))):
        f.append(finding("frame_one_way", "improve", s["id"], "no case pushes it " + ("sideways (Fw)" if s["style"] == "side" else "along its plane (Fu, Fv)")
                         + ": the shape is open and may be weak that way. Add a case if it will ever be knocked or twisted that way"))
    notes += ["est: linear stress in 3D with the forces spread evenly over each mount's face; no bolt preload, no moments but those the forces make, no fatigue (fatigue_check) and no buckling",
              "the first mode is the bare part held as its first case holds it: what it carries lowers it (stress_and_modes with masses)",
              *(["est: heat spread along the frame only, its whole skin at h_W_m2K (10 is still air with radiation), every watt given going into the frame"] if s["heat"] else []),
              "nothing this engine has drawn has been cut or loaded yet"]
    res = dict(id=s["id"], material=s["material"], mass_g=best["mass_g"], width_mm=best["width_mm"], floor_mm=best["floor_mm"] or "cut through", safety_factor=best["safety_factor"],
               first_mode_hz=best["first_mode_hz"], cases=best["cases"],
               cables=[{k: v for k, v in c.items() if k != "path_mm"} for c in best["params"]["cables"]], heat=best["params"].get("heat"), passed=not any(x["level"] in ("safety", "function") for x in f), findings=f, notes=notes,
               step=str(out / b["parts"][0]["step"]), design=b["design"], out_dir=str(out),
               tries=[{k: v for k, v in t.items() if k in ("width_mm", "floor_mm", "share", "mass_g", "safety_factor", "first_mode_hz", "margin", "error")} for t in tries])
    (out / "frame.json").write_text(json.dumps(dict(res, spec=s), indent=1))
    return res


# ------------------------------------------------------------------------------------------------ the child: shape and pockets
def grid(s):
    import numpy as np
    u0, v0, u1, v1 = map(float, s["room_mm"])
    h = max(s["rib_mm"] / 3, math.sqrt((u1 - u0) * (v1 - v0) / CELLS))
    nx, ny = max(6, round((u1 - u0) / h)), max(6, round((v1 - v0) / h))
    return np.linspace(u0, u1, nx + 1), np.linspace(v0, v1, ny + 1), nx, ny


def plate_element(hx, hy, D):
    """A thin plate in bending: w, dw/dy and -dw/dx at each of four nodes (the twelve-term element), for the bending stiffness D."""
    import numpy as np
    P = [(0, 0), (1, 0), (0, 1), (2, 0), (1, 1), (0, 2), (3, 0), (2, 1), (1, 2), (0, 3), (3, 1), (1, 3)]
    d = lambda x, y, i, j: np.array([(math.perm(a, i) * x ** (a - i) if a >= i else 0) * (math.perm(b, j) * y ** (b - j) if b >= j else 0) for a, b in P])
    C = np.linalg.inv(np.array([f for x, y in ((0, 0), (hx, 0), (hx, hy), (0, hy)) for f in (d(x, y, 0, 0), d(x, y, 0, 1), -d(x, y, 1, 0))]))
    K, at = np.zeros((12, 12)), ((0.5 - math.sqrt(0.15), 5 / 18), (0.5, 8 / 18), (0.5 + math.sqrt(0.15), 5 / 18))
    for a, wa in at:
        for b, wb in at:
            B = np.array([d(a * hx, b * hy, 2, 0), d(a * hx, b * hy, 0, 2), 2 * d(a * hx, b * hy, 1, 1)])
            K += B.T @ D @ B * wa * wb * hx * hy
    return C.T @ K @ C


def topology(s):
    """(u centres, v centres, density, what the cables and the heat came to) of the stiffest view with `share` of the room's metal, over every case at once."""
    import numpy as np
    from scipy.ndimage import convolve
    from scipy.sparse import coo_matrix, diags
    from scipy.sparse.linalg import splu
    X, Y, nx, ny = grid(s)
    hx, hy = X[1] - X[0], Y[1] - Y[0]
    cx, cy = (X[:-1] + X[1:]) / 2, (Y[:-1] + Y[1:]) / 2
    W, web, nu, plate = s["width_mm"], max(s["floor_mm"] / s["width_mm"], 0), 0.33, s["style"] == "plate"

    KE = np.zeros((8, 8))                                         # a flat four-node element of unit stiffness and thickness
    D = np.array([[1, nu, 0], [nu, 1, 0], [0, 0, (1 - nu) / 2]]) / (1 - nu ** 2)
    for a in (-1 / math.sqrt(3), 1 / math.sqrt(3)):
        for b in (-1 / math.sqrt(3), 1 / math.sqrt(3)):
            dN = np.array([[-(1 - b), 1 - b, 1 + b, -(1 + b)], [-(1 - a), -(1 + a), 1 + a, 1 - a]]) / 4
            dx, dy = dN[0] * 2 / hx, dN[1] * 2 / hy
            B = np.zeros((3, 8))
            B[0, ::2], B[1, 1::2], B[2, ::2], B[2, 1::2] = dx, dy, dy, dx
            KE += B.T @ D @ B * hx * hy / 4
    if plate:
        KE = plate_element(hx, hy, D)
    node = np.arange((nx + 1) * (ny + 1)).reshape(nx + 1, ny + 1)
    n4 = np.stack([node[:-1, :-1], node[1:, :-1], node[1:, 1:], node[:-1, 1:]], -1).reshape(-1, 4)
    q = 3 if plate else 2
    dof = np.stack([q * n4 + i for i in range(q)], -1).reshape(-1, 4 * q)
    I, J = np.repeat(dof, 4 * q, 1).ravel(), np.tile(dof, (1, 4 * q)).ravel()
    N = q * node.size

    CX, CY = np.meshgrid(cx, cy, indexing="ij")
    inside = lambda b, g=0.0: (CX > b[0] - g) & (CX < b[2] + g) & (CY > b[1] - g) & (CY < b[3] + g)
    solid, empty = np.zeros((nx, ny), bool), np.zeros((nx, ny), bool)
    for b in s["keep_out"]:
        empty |= inside(b)
    for m in s["mounts"]:
        for b in seats(s, m):
            solid |= inside(b)
    solid &= ~empty
    NX, NY = np.meshgrid(X, Y, indexing="ij")

    def on(m):
        a, b, c, d = map(float, m["pad_mm"])
        e, t = m.get("end"), 1e-6
        if e:
            return node[(abs((NX if e[0] == "u" else NY) - dict(zip(("u-", "v-", "u+", "v+"), (X[0], Y[0], X[-1], Y[-1])))[e]) < t) & (NX > a - hx) & (NX < c + hx) & (NY > b - hy) & (NY < d + hy)]
        return np.unique(np.concatenate([node[(NX > a - t) & (NX < c + t) & (NY > b - t) & (NY < d + t)] for a, b, c, d in seats(s, m) or [m["pad_mm"]]]))
    at, cases = {m["id"]: on(m) for m in s["mounts"]}, []
    for k in s["cases"]:
        F = np.zeros(N)
        for i, f in k["loads"].items():
            for j, x in enumerate(f[2:] if plate else f[:2]):
                F[q * at[i] + j] += x / len(at[i])
        held = np.concatenate([(q * at[i][:, None] + np.arange(q)).ravel() for i in k["fixed"]])
        if np.abs(F).max() > 0:                                   # a force the view doesn't carry is 3D's to judge
            cases.append((F, np.setdiff1d(np.arange(N), held)))
    if not cases:
        raise SystemExit(json.dumps({"error": "this view carries none of the loads: in style side they lie in the plane (choose another plane), in style plate they are across it"}))

    hot = None
    if s["heat"]:                                                 # conduction along the frame, its two faces to the air: through its width it is one temperature
        G = np.array([[2, -2, -1, 1], [-2, 2, 1, -1], [-1, 1, 2, -2], [1, -1, -2, 2]]) * hy / hx / 6 + np.array([[2, 1, -1, -2], [1, 2, -2, -1], [-1, -2, 2, 1], [-2, -1, 1, 2]]) * hx / hy / 6
        Q, skin = np.zeros(node.size), s["h_W_m2K"] * 1e-6 * hx * hy / 4
        for k in s["heat"]:
            Q[at[k["mount"]]] += k["W"] / len(at[k["mount"]])

        def hot(t, faces):
            """Temperatures over the air at the nodes: t the thickness as a share of the width, faces the skin each cell shows, in its own areas."""
            K = coo_matrix(((t.ravel()[:, None] * W * s["k_W_mK"] * 1e-3 * G.ravel()[None]).ravel(), (np.repeat(n4, 4, 1).ravel(), np.tile(n4, (1, 4)).ravel())), shape=(node.size,) * 2)
            A = np.bincount(n4.ravel(), np.repeat(faces.ravel() * skin, 4), node.size)
            return splu((K + diags(A + 1e-12)).tocsc(), permc_spec="MMD_AT_PLUS_A", options=dict(SymmetricMode=True), diag_pivot_thresh=0.0).solve(Q)
    R = max(1.5, 0.75 * s["rib_mm"] / min(hx, hy))
    g = int(math.ceil(R)) - 1
    a, b = np.meshgrid(np.arange(-g, g + 1), np.arange(-g, g + 1), indexing="ij")
    w = np.maximum(0, R - np.hypot(a, b))
    Hs = convolve(np.ones((nx, ny)), w, mode="constant")
    filt, back = lambda z: convolve(z, w, mode="constant") / Hs, lambda z: convolve(z / Hs, w, mode="constant")
    free_cells = ~(solid | empty)
    project = lambda z, B: (math.tanh(B / 2) + np.tanh(B * (z - 0.5))) / (2 * math.tanh(B / 2))

    cap, runs = np.ones((nx, ny)), []

    def real(x, B):
        r = project(filt(x), B)
        return np.minimum(np.where(solid, 1.0, np.where(empty, 0.0, r)), cap)
    target = s["share"] * (~empty).sum()
    weight = lambda r: (np.where(empty, 0, web + r * (1 - web))).sum()
    if weight(real(np.zeros((nx, ny)), 1)) > 0.97 * target:
        raise SystemExit(json.dumps({"error": f"{100 * s['share']:.0f} % of the room is less than the mounts and the pocket floors alone"}))
    x, scale = np.where(solid, 1.0, np.where(empty, 0.0, min(max(s["share"], 0.1), 1))), None
    for it in range(95):
        B = 1 if it < 30 else 2 if it < 45 else 4 if it < 60 else 8 if it < 78 else 16
        r = real(x, B)
        w0 = web ** 3 if plate else web                           # a plate's stiffness goes with its thickness cubed
        t = np.where(empty, 1e-6, np.maximum(w0 + r ** 3 * (1 - w0), 1e-6)).ravel()
        K = coo_matrix(((t[:, None] * KE.ravel()[None]).ravel(), (I, J)), shape=(N, N)).tocsc()
        dc, c, lu = np.zeros(nx * ny), [], {}
        for F, fr in cases:
            key = (len(fr), int(fr.sum()))
            lu[key] = lu.get(key) or splu(K[fr][:, fr], permc_spec="MMD_AT_PLUS_A", options=dict(SymmetricMode=True), diag_pivot_thresh=0.0)
            u = np.zeros(N)
            u[fr] = lu[key].solve(F[fr])
            c.append(F @ u)
            ue = u[dof]
            dc += np.einsum("ij,jk,ik->i", ue, KE, ue) / (scale[len(c) - 1] if scale else c[-1])
        if s["cables"] and it == 30:                              # the shape is a sketch by now: the runs take its quiet side, and the rest grows round them
            for k in s["cables"]:
                wide = k["d_mm"] + 1
                runs.append(run(s, k, X, Y, cx, cy, (t * dc).reshape(nx, ny), empty, [p for p, _ in runs]))
                cap[inside_path(runs[-1][0], CX, CY, wide / 2)] = max((1 - wide / W - web) / (1 - web), 0)
        if hot:
            faces = np.where(empty, 0, 2.0 if web else 2 * r)
            T = hot(np.where(empty, 1e-6, np.maximum(web + r ** 3 * (1 - web), 1e-6)), faces)
            Te = T[n4]
            c.append(Q @ T)
            d1 = np.einsum("ij,jk,ik->i", Te, G, Te) * W * s["k_W_mK"] * 1e-3
            if not web:                                           # cut through, metal is also skin to cool by
                d1 = d1 + 2 * skin * (Te ** 2).sum(1) / np.maximum(3 * r.ravel() ** 2, 0.03)
            dc += HEAT * len(cases) * d1 / (scale[-1] if scale else c[-1])
        scale = scale or list(c)
        slope = np.where(free_cells & (real(x, B) < cap), B * (1 - np.tanh(B * (filt(x) - 0.5)) ** 2) / (2 * math.tanh(B / 2)), 0)
        gain = back(dc.reshape(nx, ny) * 3 * r ** 2 * (1 - w0) * slope)
        cost = np.maximum(back((1 - web) * slope), 1e-9)
        lo, hi = 1e-12, 1e12
        while hi / lo > 1.0005:
            lam = math.sqrt(lo * hi)
            new = np.clip(x * np.sqrt(np.maximum(gain, 0) / cost / lam), np.maximum(x - 0.15, 0.001), np.minimum(x + 0.15, 1))
            new = np.where(solid, 1.0, np.where(empty, 0.0, new))
            lo, hi = (lam, hi) if weight(real(new, B)) > target else (lo, lam)
        moved, x = np.abs(new - x).max(), new
        if it > 84 and moved < 0.02:
            break
    r, more = real(x, 16), dict(cables=[dict(id=k.get("id") or f"cable {i + 1}", d_mm=k["d_mm"], **p[1], path_mm=p[0].round(2).tolist()) for i, (k, p) in enumerate(zip(s["cables"], runs))])
    if hot:
        metal = r > 0.5
        edge = np.pad(metal, 1)
        step = sum(np.where(edge[a] != edge[b], e, 0).sum() for a, b, e in ((np.s_[1:], np.s_[:-1], hy), (np.s_[:, 1:], np.s_[:, :-1], hx)))
        walls = step * W * (1 - web) / (hx * hy * max((metal if not web else ~empty).sum(), 1))      # the ribs' sides, shared out over the cells there are
        faces = np.where(empty | (~metal & (web == 0)), 0, 2 + walls)
        T, area = hot(np.where(empty, 1e-6, np.maximum(web + r * (1 - web), 1e-6)), faces), float(faces.sum() * hx * hy)
        more["heat"] = dict(mounts_C={k["mount"]: round(float(T[at[k["mount"]]].mean()) + s["air_C"], 1) for k in s["heat"]}, skin_cm2=round(area / 100, 1),
                            skin_alone_C=round(s["air_C"] + sum(k["W"] for k in s["heat"]) / (s["h_W_m2K"] * 1e-6 * area), 1))
        more["heat"]["hottest_C"] = max(more["heat"]["mounts_C"].values())
    return cx, cy, np.where(cap < 1, project(filt(x), 16), r), more


def inside_path(path, CX, CY, r):
    import numpy as np
    a, b = path[:-1], np.diff(path, axis=0)
    d = np.full(CX.shape, 9e9)
    for (x, y), (dx, dy) in zip(a, b):
        t = np.clip(((CX - x) * dx + (CY - y) * dy) / max(dx * dx + dy * dy, 1e-12), 0, 1)
        d = np.minimum(d, np.hypot(CX - x - t * dx, CY - y - t * dy))
    return d <= r


def run(s, k, X, Y, cx, cy, work, empty, taken):
    """A cable's way from end to end: shortest where every step also costs the work the metal there does, clear of the bolts and of the other runs."""
    import numpy as np
    from scipy.ndimage import gaussian_filter, gaussian_filter1d
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import dijkstra
    nx, ny, wide = len(cx), len(cy), k["d_mm"] + 1
    CX, CY = np.meshgrid(cx, cy, indexing="ij")
    cost, bolts = 0.1 + np.minimum(work / np.quantile(work[~empty], 0.9), 3), empty.copy()
    ends = [np.array(k[e], float) for e in ("from", "to")]
    for m in s["mounts"]:
        a, b, c, d = m["pad_mm"]
        for h in m.get("holes") or []:
            (u, v), g = h["at"], h["d"] / 2 + 1 + wide / 2
            if e := m.get("end"):                                 # an end's bolts run into it: the groove passes over them or beside them
                deep = h.get("depth_mm") or 3 * h["d"]
                near = (abs((CY if e[0] == "u" else CX) - u) < g) & (abs((CX if e[0] == "u" else CY) - {"u-": a, "v-": b, "u+": c, "v+": d}[e]) < deep + wide / 2)
                bolts |= near & (v + h["d"] / 2 + 1 > s["width_mm"] / 2 - wide)
            else:
                bolts |= np.hypot(CX - u, CY - v) < g
    u0, v0, u1, v1 = s["room_mm"]
    rim = np.minimum(np.minimum(CX - u0, u1 - CX), np.minimum(CY - v0, v1 - CY)) < wide / 2
    for e in ends:                                                # it stays inside the room, but for going in and out
        rim &= np.hypot(CX - e[0], CY - e[1]) > wide
    cost[rim] += 30
    for p in taken:
        cost[inside_path(p, CX, CY, wide)] += 50
    cost += 6 * gaussian_filter(bolts.astype(float), 3 / (cx[1] - cx[0])) + 1e3 * bolts
    ids, I, J, V = np.arange(nx * ny).reshape(nx, ny), [], [], []
    for a, b in ((1, 0), (0, 1), (1, 1), (1, -1), (2, 1), (1, 2), (2, -1), (1, -2)):
        p = (slice(0, nx - a), slice(max(0, -b), ny - max(0, b)))
        q = (slice(a, nx), slice(max(0, b), ny + min(0, b)))
        I.append(ids[p].ravel()), J.append(ids[q].ravel()), V.append(((cost[p] + cost[q]) / 2 * np.hypot(a * (cx[1] - cx[0]), b * (cy[1] - cy[0]))).ravel())
    g = coo_matrix((np.concatenate(V), (np.concatenate(I), np.concatenate(J))), shape=(nx * ny,) * 2).tocsr()
    i, j = (ids[abs(cx - e[0]).argmin(), abs(cy - e[1]).argmin()] for e in ends)
    _, back = dijkstra(g, directed=False, indices=i, return_predecessors=True)
    way = [j]
    while way[-1] != i:
        way.append(back[way[-1]])
    way = np.array(way[::-1])
    p = np.vstack([ends[0], np.c_[CX.ravel()[way], CY.ravel()[way]][1:-1], ends[1]])
    at = np.r_[0, np.cumsum(np.hypot(*np.diff(p, axis=0).T))]
    even = np.linspace(0, at[-1], max(int(at[-1]), 8))            # a point a millimetre, then eased until the bundle can take the bend
    p = np.c_[np.interp(even, at, p[:, 0]), np.interp(even, at, p[:, 1])]
    best = None
    for ease in (2, 3, 4, 6, 8, 10, 13, 18):
        z = np.array([gaussian_filter1d(np.pad(q, 60, mode="reflect", reflect_type="odd"), ease)[60:-60] for q in p.T]).T
        z[0], z[-1] = ends
        d1, d2 = np.gradient(z, axis=0), np.gradient(np.gradient(z, axis=0), axis=0)
        bend = 1 / max((abs(d1[:, 0] * d2[:, 1] - d1[:, 1] * d2[:, 0]) / np.maximum(np.hypot(*d1.T), 1e-9) ** 3)[2:-2].max(), 1e-6)
        clear = not bolts[[abs(cx - u).argmin() for u, _ in z], [abs(cy - v).argmin() for _, v in z]].any()
        if best is None or (clear, min(bend, BEND * k["d_mm"])) > best[0]:
            best = (clear, min(bend, BEND * k["d_mm"])), z, bend
    (clear, _), z, bend = best
    z = z[np.unique(np.r_[0:len(z):3, len(z) - 1])]
    length = float(np.hypot(*np.diff(z, axis=0).T).sum())
    return z, dict(groove_mm=wide, length_mm=round(length, 1), straight_mm=round(float(np.hypot(*(ends[1] - ends[0]))), 1), tightest_bend_mm=round(min(float(bend), 9999), 1), clear=bool(clear))


def drawn(coords, r):
    """A ring as [x, y] for a line to there and [x, y, mx, my] for an arc through m: shapely's chords of radius r read back as the arcs they were."""
    p = [tuple(q) for q in coords[:-1]]
    p = [q for i, q in enumerate(p) if math.dist(q, p[i - 1]) > 0.01]
    n, chord, step = len(p), 2 * r * math.sin(math.pi / 4 / ARC), math.pi / 2 / ARC
    side = [math.dist(p[i], p[(i + 1) % n]) for i in range(n)]
    on = [abs(d / chord - 1) < 0.02 for d in side]                # side i runs from point i to the next

    def bends(i):                                                 # sides i - 1 and i are chords of one arc
        a, b, c = p[i - 1], p[i], p[(i + 1) % n]
        t = abs((math.atan2(c[1] - b[1], c[0] - b[0]) - math.atan2(b[1] - a[1], b[0] - a[0]) + math.pi) % (2 * math.pi) - math.pi)
        return on[i - 1] and on[i] and abs(t / step - 1) < 0.05
    start = next((i for i in range(n) if not bends(i)), 0)
    out, i = [], 0
    while i < n:
        k = 1
        while i + k < n and bends((start + i + k) % n):
            k += 1
        end = p[(start + i + k) % n]
        out.append([*end, *p[(start + i + k // 2) % n]] if k > 1 else [*end])
        i += k
    keep = []                                                     # an edge under SHORT is dropped: the next one starts where it did
    for q in out:
        if len(q) > 2 or not keep or math.dist(q, keep[-1][:2]) >= SHORT:
            keep.append(q)
    while len(keep) > 3 and len(keep[0]) == 2 and math.dist(keep[0], keep[-1][:2]) < SHORT:
        keep.pop(0)
    return [[round(x, 4) for x in q] for q in keep]


def pockets(s, cx, cy, rho, more):
    """The view as an outline and the pockets in it, as a cutter leaves them: every inside corner its arc, no edge too short to mesh."""
    import numpy as np
    from contourpy import FillType, contour_generator
    from shapely import make_valid
    from shapely.geometry import LineString, MultiPolygon, Polygon, box
    from shapely.ops import unary_union
    r, hx, hy = s["cutter_mm"] / 2 + 0.2, cx[1] - cx[0], cy[1] - cy[0]
    polys = lambda g: [p for p in (g.geoms if hasattr(g, "geoms") else [g]) if isinstance(p, Polygon) and p.area > 1e-6]
    z = np.pad(rho, 1)
    X, Y = np.r_[cx[0] - hx, cx, cx[-1] + hx], np.r_[cy[0] - hy, cy, cy[-1] + hy]
    pts, offs = contour_generator(X, Y, z.T, fill_type=FillType.OuterOffset).filled(0.5, 9)
    metal = unary_union([make_valid(Polygon(p[o[0]:o[1]], [p[a:b] for a, b in zip(o[1:-1], o[2:])])) for p, o in zip(pts, offs)])
    pads = unary_union([box(*b) for m in s["mounts"] for b in seats(s, m)])
    a = s["rib_mm"] / 5                                           # the grid's teeth, and hairs thinner than two fifths of a rib, go
    metal = unary_union([metal.buffer(a).buffer(-2 * a).buffer(a).intersection(box(*s["room_mm"])), pads])
    if s["keep_out"]:
        metal = metal.difference(unary_union([box(*b) for b in s["keep_out"]]))
    tol = 0.3 * min(hx, hy) + 0.1
    if s["floor_mm"]:                                             # the floor joins the ribs: the outline goes round both, and an open bay's pocket runs out over the edge
        part = unary_union([metal, *(box(*m["pad_mm"]) for m in s["mounts"])]).convex_hull
        part = max(polys(part.difference(unary_union([box(*b) for b in s["keep_out"]])) if s["keep_out"] else part), key=lambda p: p.area)
        bays = []
        for b in polys(Polygon(part.exterior).difference(metal)):
            edge = b.boundary.intersection(part.exterior.buffer(1e-6))
            bays += polys(b.union(edge.buffer(3 * r, cap_style="flat").difference(part)))
    else:
        part = max(polys(metal), key=lambda p: p.area)
        bays = [Polygon(h) for h in part.interiors]
    if part.buffer(0.01).intersection(pads).area < 0.98 * pads.area:
        return {"error": "the metal falls apart between the mounts: this little doesn't reach from one to the other"}
    outer = Polygon(part.exterior).buffer(r, join_style="mitre", mitre_limit=3).simplify(tol)
    if not isinstance(outer, Polygon):
        outer = max(polys(outer), key=lambda p: p.area)
    guard = pads.buffer(r + (1 if s["style"] == "plate" else 0.02), join_style="mitre")      # a plate's seat stands on a shoulder of its own, not flush with a pocket's wall
    cores = [c for b in bays for a in polys(b.buffer(-r)) for c in polys(a.simplify(tol).difference(guard)) if c.buffer(r).area > 12 * r * r]
    cut = unary_union([c.buffer(r, quad_segs=ARC) for c in cores]) if cores else MultiPolygon()
    edge = max(polys(Polygon(outer.exterior).buffer(-r, quad_segs=ARC)), key=lambda p: p.area)
    ribs, ring = edge.difference(cut), lambda p: drawn(p.exterior.coords, r)
    if (not s["floor_mm"] and len(polys(ribs)) != 1) or ribs.intersection(pads).area < 0.97 * pads.area:
        return {"error": "the pockets a cutter can make would part it or cut a mount"}
    grooves = []
    for k in more["cables"]:
        g = LineString(k["path_mm"]).buffer(k["groove_mm"] / 2, cap_style="square")
        left = ribs.difference(g)                                 # what a pocket and the groove leave between them too thin to stand goes with the groove
        thin = [p for p in polys(left.difference(left.buffer(-THIN / 2).buffer(THIN / 2 + 0.01, join_style="mitre"))) if p.area > 0.02 and p.distance(g) < 0.01]
        g = unary_union([g, *(p.buffer(0.15, join_style="mitre") for p in thin)]).simplify(0.02)
        grooves += [([ring(p), *(drawn(h.coords, r) for h in p.interiors)], k["groove_mm"]) for p in polys(g)]
    return dict(more, grooves=[g for g, _ in grooves], groove_deep_mm=[d for _, d in grooves], outline=[ring(edge)], pockets=[[ring(p), *(drawn(h.coords, r) for h in p.interiors)] for p in polys(cut)], view_area_mm2=round(ribs.area, 1))


if __name__ == "__main__":
    job = json.load(sys.stdin)
    print(json.dumps(pockets(job, *topology(job)), default=lambda x: x.item()))
