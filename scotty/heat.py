"""Heat: a lumped thermal network of the design over a mission, as Highland's Scout heat study (scripts/scout/sims11/
systems/s7_heat.py) built by hand, here from the design file.

Nodes: every part with mass (its heat capacity: mass x cp, 900 J/kg K unless thermal.cp_J_kgK), plus one air node in
each enclosure. An enclosure is a part whose box holds other parts' boxes (a skin, a shell, a case): the smallest that
holds a part is its bay (as airflow finds sealed cavities). Links (W/K):
- each held_by joint: thermal.W_K on the joint, else by how (est): screw 0.03 a screw, bond 0.2, solder 0.5, press 0.1,
  clip, strap or tape 0.02
- each part inside a bay to the bay's air: 10 W/m2 K (natural convection and radiation in a closed box, est; 30 with
  thermal.fan on the enclosure) over its box's area
- the bay's air to its enclosure's inside, the same; a vent (thermal.vent_m2 on the enclosure) trades air out at a
  tenth of the airspeed (est)
- every outside surface (enclosures, and parts in no bay) to the ambient air: radiation, emissivity x sigma (T^4 -
  Tair^4) (thermal.emissivity, 0.9 unless given), plus natural convection by Churchill & Chu on the box's sides and
  Lloyd-Moran / McAdams on its top and bottom (the hot face up or down), at the part's own temperature difference,
  mixed with forced convection 3.9 sqrt(V / L) (a flat plate, laminar) as (n^3 + f^3)^(1/3), V the phase's airspeed or
  the part's thermal.air_ms (a motor in its prop wash). These films are re-evaluated as the temperatures move
- the sun on the top of every outside surface: 1000 W/m2 x absorptance (0.9 unless thermal.absorptance) when the
  phase says sun
Heat: each part's heat_W, one number or {phase name: W}. Limits: ratings.temp_c (max), else thermal.limit_c.
Implicit Euler in 1 s steps, the step's matrix inverted once and again only when an outside film moves. Every film
coefficient is an estimate: a thermocouple in the first hover settles it.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

HOW_W_K = dict(screw=0.03, bond=0.2, solder=0.5, press=0.1, clip=0.02, strap=0.02, tape=0.02)
H_IN, H_FAN = 10.0, 30.0
SIGMA, EPS = 5.670e-8, 0.9
RETUNE_K = 0.2                         # an outside surface moving this far re-evaluates its film
PHASES = [dict(name="flight", minutes=20, airspeed_ms=0.0)]


def boxes(d, asm):
    """Each part's box (lo, hi in mm, design axes): the assembly's if placed, else the design's pos and box."""
    out = {}
    placed = (asm or {}).get("parts", {})
    for p in d.get("parts", []):
        if p["id"] in placed and "lo" in placed[p["id"]]:
            out[p["id"]] = (list(map(float, placed[p["id"]]["lo"])), list(map(float, placed[p["id"]]["hi"])))
        elif p.get("box"):
            c, b = p.get("pos", [0, 0, 0]), p["box"]
            out[p["id"]] = ([c[i] - b[i] / 2 for i in range(3)], [c[i] + b[i] / 2 for i in range(3)])
        elif p.get("lo") and p.get("hi"):                                 # measured() from its mesh
            out[p["id"]] = (p["lo"], p["hi"])
    return out


def measured(d, base):
    """The design with lo and hi on each part that has a mesh and no box (build_cad's parts): without a size a part has no
    skin to lose heat through, and read 1,900 C."""
    import numpy as np

    from .drop_sim import read_stl
    for p in d.get("parts", []):
        files = [p["mesh"]] if isinstance(p.get("mesh"), str) else p.get("mesh") or []
        if not p.get("box") and files and all((base / f).is_file() for f in files):
            pts = np.concatenate([read_stl(base / f).reshape(-1, 3) for f in files]) + np.array(p.get("pos") or (0, 0, 0), float)
            p.update(lo=pts.min(0).tolist(), hi=pts.max(0).tolist())
    return d


def inside(a, b):
    """Box a within box b (and smaller)."""
    return all(b[0][i] <= a[0][i] and a[1][i] <= b[1][i] for i in range(3)) and vol(a) < vol(b)


def vol(b):
    return math.prod(b[1][i] - b[0][i] for i in range(3))


def area(b):
    x, y, z = (max(b[1][i] - b[0][i], 0.0) / 1000 for i in range(3))
    return 2 * (x * y + y * z + z * x)


def network(d, asm, up=(0, 0, 1)):
    """The nodes, their capacities and the links, with each link's name (for what a change buys)."""
    parts = {p["id"]: p for p in d.get("parts", [])}
    bx = boxes(d, asm)
    hosts = {i: min((h for h in bx if h != i and inside(bx[i], bx[h])), key=lambda h: vol(bx[h]), default=None) for i in bx}
    shells = {h for h in hosts.values() if h}
    nodes = [i for i in parts if parts[i].get("mass_g") or parts[i].get("heat_W") or i in shells] + [f"air in {h}" for h in sorted(shells)]
    cap = {}
    for i in nodes:
        if i.startswith("air in "):
            cap[i] = 1.2 * 1005 * vol(bx[i[7:]]) / 1e9 + 1.0              # the air, plus a little for what's in it (est)
        else:
            p = parts[i]
            cap[i] = max(float(p.get("mass_g") or 1.0) * float(p.get("qty", 1)) / 1000, 1e-3) * float((p.get("thermal") or {}).get("cp_J_kgK", 900))
    links = []                                                            # (a, b, kind, W/K or (A, L, air_ms) for outside films)
    seen = set()
    for i, p in parts.items():
        for j in p.get("held_by") or []:
            to = j.get("to")
            if i in cap and to in cap and (to, i) not in seen:
                seen.add((i, to))
                g = j.get("W_K") or (j.get("thermal") or {}).get("W_K")
                links.append((i, to, f"{i} to {to} ({j.get('how', 'joint')})",
                              float(g) if g else HOW_W_K.get(j.get("how"), 0.02) * (j.get("count", 1) if j.get("how") == "screw" else 1)))
    for i in nodes:
        if i.startswith("air in "):
            h = i[7:]
            th = parts[h].get("thermal") or {}
            if h in cap:
                links.append((i, h, f"{h}'s inside to its air", (H_FAN if th.get("fan") else H_IN) * area(bx[h])))
            if th.get("vent_m2"):
                links.append((i, "amb", f"{h}'s vents", ("vent", float(th["vent_m2"]))))
            continue
        if i not in bx:
            continue
        th = parts[i].get("thermal") or {}
        h = hosts.get(i)
        if h:
            links.append((i, f"air in {h}", f"{i} to the air in {h}", (H_FAN if (parts[h].get("thermal") or {}).get("fan") else H_IN) * area(bx[i])))
        else:
            L = max(bx[i][1][k] - bx[i][0][k] for k in range(3)) / 1000
            top = abs(sum(u * (math.prod(bx[i][1][k] - bx[i][0][k] for k in range(3) if k != n) / 1e6)
                          for n, u in enumerate(up)))
            d = [max(bx[i][1][k] - bx[i][0][k], 0.0) / 1000 for k in range(3)]
            n = max(range(3), key=lambda k: abs(up[k]))                   # the box's axis nearest up
            a, b = (d[k] for k in range(3) if k != n)
            links.append((i, "amb", f"{i}'s outside", ("film", area(bx[i]), L, th.get("air_ms"), top,
                                                            float(th.get("absorptance", 0.9)), max(d[n], 1e-3),
                                                            max(a * b / (2 * (a + b)), 1e-3) if a + b else 1e-3,
                                                            float(th.get("emissivity", EPS)))))
    return nodes, cap, links, hosts


def film(A, L, v, top, H, Lc, eps, ts, ta):
    """An outside surface's conductance to the air (W/K) at surface ts and air ta (C): radiation linearised exactly at
    ts, natural convection (Churchill & Chu on the sides H tall, Lloyd-Moran / McAdams on the top and bottom, Lc their
    area over perimeter; Incropera eqs. 9.26, 9.30-9.32) mixed with forced 3.9 sqrt(v / L)."""
    Ts, Ta = ts + 273.15, ta + 273.15
    tf = (Ts + Ta) / 2
    nu, k, pr = 1.5e-5 * (tf / 293.15) ** 1.75, 0.0257 * (tf / 293.15) ** 0.85, 0.71       # air at the film temperature
    ra = lambda x: 9.81 / tf * max(abs(Ts - Ta), 1e-3) * x ** 3 / (nu * nu / pr)
    side = (0.825 + 0.387 * ra(H) ** (1 / 6) / (1 + (0.492 / pr) ** (9 / 16)) ** (8 / 27)) ** 2 * k / H
    r = ra(Lc)
    up = (0.54 * r ** 0.25 if r < 1e7 else 0.15 * r ** (1 / 3)) * k / Lc                 # the hot face up (or the cold face down)
    down = 0.27 * r ** 0.25 * k / Lc
    nat = side * max(A - 2 * top, 0.0) + (up + down) * top
    forced = 3.9 * math.sqrt(v / max(L, 0.01)) * A if v and v > 0.3 else 0.0
    return (nat ** 3 + forced ** 3) ** (1 / 3) + eps * SIGMA * (Ts * Ts + Ta * Ta) * (Ts + Ta) * A


def phase_net(parts, nodes, links, ph, scale=None):
    """One phase's fixed conductances G and Ga0 (to the air), heat Q, its air temperature and outside(T): Ga0 with the
    outside films at temperatures T."""
    import numpy as np
    ix = {n: k for k, n in enumerate(nodes)}
    n = len(nodes)
    amb, v = float(ph.get("ambient_c", 20.0)), float(ph.get("airspeed_ms", 0.0))
    G, Q, Ga0, films = np.zeros((n, n)), np.zeros(n), np.zeros(n), []
    for a, b, name, g in links:
        f = (scale or {}).get(name, 1.0)
        if isinstance(g, tuple) and g[0] == "film":
            _, A, L, own, top, ab, H, Lc, eps = g
            films.append((ix[a], f, (A, L, own if own is not None else v, top, H, Lc, eps)))
            if ph.get("sun"):
                Q[ix[a]] += 1000.0 * ab * top
            continue
        if isinstance(g, tuple):                                          # a vent: air out at a tenth of the airspeed (est)
            g = 1.2 * 1005 * g[1] * max(0.1 * v, 0.05)
        g *= f
        if b == "amb":
            Ga0[ix[a]] += g
        else:
            G[ix[a], ix[b]] -= g
            G[ix[b], ix[a]] -= g
            G[ix[a], ix[a]] += g
            G[ix[b], ix[b]] += g
    for x in nodes:
        w = parts.get(x, {}).get("heat_W")
        Q[ix[x]] += float(w.get(ph["name"], 0.0) if isinstance(w, dict) else (w or 0.0))

    def outside(T):
        Ga = Ga0.copy()
        for k, f, args in films:
            Ga[k] += f * film(*args, T[k], amb)
        return Ga
    return G, Q, amb, outside


def run_mission(d, asm, phases, up=(0, 0, 1)):
    """Temperatures over the phases."""
    import numpy as np
    parts = {p["id"]: p for p in d.get("parts", [])}
    nodes, cap, links, hosts = network(d, asm, up)
    C = np.array([cap[x] for x in nodes])
    T = np.full(len(nodes), float(phases[0].get("ambient_c", 20.0)))
    hist, t = [], 0.0
    for ph in phases:
        G, Q, amb, outside = phase_net(parts, nodes, links, ph)
        Ga, at, Minv = None, None, None
        for _ in range(int(round(float(ph["minutes"]) * 60))):            # implicit Euler, dt 1 s: (C/dt + G + Ga) T' = C T/dt + Q + Ga amb
            if Minv is None or np.abs(T - at).max() > RETUNE_K:
                Ga, at = outside(T), T.copy()
                Minv = np.linalg.inv(np.diag(C) + G + np.diag(Ga))
            T = Minv @ (C * T + Q + Ga * amb)
            t += 1.0
            hist.append((t, ph["name"], T.copy()))
        ph["_steady"] = dict(zip(nodes, steady(G, outside, Q, amb, T)))
    return nodes, links, hosts, hist


def steady(G, outside, Q, amb, T):
    """The temperatures a phase would settle at: the films iterated to their own temperatures."""
    import numpy as np
    for _ in range(100):
        Ga = outside(T)
        T2 = np.linalg.solve(G + np.diag(Ga) + 1e-12 * np.eye(len(T)), Q + Ga * amb)
        if np.abs(T2 - T).max() < 1e-4:
            return T2
        T = 0.5 * T + 0.5 * T2
    return T2


def limit_of(p):
    r = ((p.get("ratings") or {}).get("temp_c"))
    if isinstance(r, dict):
        r = r.get("max")
    return float(r) if r is not None else ((p.get("thermal") or {}).get("limit_c"))


def report(d, asm, phases, up=(0, 0, 1)):
    import numpy as np
    phases = [dict(p) for p in phases]
    parts = {p["id"]: p for p in d.get("parts", [])}
    nodes, links, hosts, hist = run_mission(d, asm, phases, up)
    T = np.array([h[2] for h in hist])
    rows, find = [], []
    for k, x in enumerate(nodes):
        j = int(T[:, k].argmax())
        lim = limit_of(parts.get(x, {}))
        last = phases[-1]["_steady"][x]
        row = dict(part=x, peak_c=round(float(T[j, k]), 1), at_min=round(hist[j][0] / 60, 1), phase=hist[j][1],
                   end_c=round(float(T[-1, k]), 1), steady_c=round(float(last), 1),
                   steady_in_phase=float(next(p for p in phases if p["name"] == hist[j][1])["_steady"][x]))
        if x in parts:
            row["bay"] = hosts.get(x)
            w = parts[x].get("heat_W")
            row["heat_W"] = w
        if lim is not None:
            row.update(limit_c=lim, margin_c=round(lim - float(T[j, k]), 1))
        rows.append(row)
    for r in rows:
        if "margin_c" not in r:
            continue
        hot = r["margin_c"] < 10
        if not hot:
            continue
        x = r["part"]
        gain = []
        ph = next(p for p in phases if p["name"] == r["phase"])
        k, amb = nodes.index(x), float(ph.get("ambient_c", 20.0))
        rise = min(1.0, (r["peak_c"] - amb) / max(r["steady_in_phase"] - amb, 1e-9))   # the peak's share of its phase's settled rise
        for a, b, name, _ in links:                                       # what doubling each link on its way out buys:
            if x in (a, b) or (hosts.get(x) and f"air in {hosts[x]}" in (a, b)) or (hosts.get(x) and hosts[x] in (a, b)):
                G, Q, amb, outside = phase_net(parts, nodes, links, ph, {name: 2.0})   # the settled change in the peak's phase, at the peak's share (est)
                gain.append((round((r["steady_in_phase"] - steady(G, outside, Q, amb, T[-1])[k]) * rise, 1), name))
        gain = sorted(g for g in gain if g[0] > 0.05)[::-1][:3]
        what = "; ".join(f"doubling {n} cools it {g} C" for g, n in gain) or "no single link helps much: less heat, or more area"
        level = "safety" if any(k in x.lower() for k in ("batt", "pack", "cell")) and r["margin_c"] < 0 else (
            "function" if r["margin_c"] < 0 else "improve")
        find.append(dict(code="over_temp" if r["margin_c"] < 0 else "hot", level=level, where=x, msg=(
            f"{x} reaches {r['peak_c']} C in {r['phase']} at {r['at_min']} min against its {r['limit_c']} C limit"
            + (f" (it would settle at {r['steady_c']} C)" if r["steady_c"] > r["peak_c"] + 1 else "") + f": {what}")))
    no_limit = [r["part"] for r in rows if r.get("heat_W") and "limit_c" not in r]
    notes = ["est: every film coefficient, joint conductance and heat figure not given; a lumped network, each part at one "
             "temperature. A thermocouple on the hottest part in the first flight settles it"]
    if no_limit:
        notes.append(f"no temperature limit (ratings.temp_c or thermal.limit_c) on {', '.join(no_limit)}: not judged")
    for r in rows:
        r.pop("steady_in_phase")
    return dict(parts=sorted(rows, key=lambda r: -r["peak_c"]), findings=find, notes=notes,
                bays={h: sorted(i for i, hh in hosts.items() if hh == h) for h in sorted({h for h in hosts.values() if h})},
                phases=[{k: v for k, v in p.items() if not k.startswith("_")} for p in phases])


def run(spec):
    """The heat_check tool: design file, its assembly if placed, the mission's phases."""
    design = Path(spec["design"])
    if not design.is_file():
        return {"error": f"no design file at {design}"}
    asm_p = Path(spec.get("assembly_dir") or design.parent / "assembly") / "assembly.json"
    d = measured(json.loads(design.read_bytes()), design.parent)
    if not any(p.get("heat_W") for p in d.get("parts", [])):
        return {"error": "no part has a heat_W: give each part that warms (ESC, boards, motors, the pack, lights) its watts, "
                         "one number or {phase name: W}"}
    phases = spec.get("phases") or PHASES
    for p in phases:
        if not p.get("name") or not float(p.get("minutes", 0)) > 0:
            return {"error": "phases: each {name, minutes, airspeed_ms, ambient_c, sun}"}
    up = (d.get("flight") or {}).get("up") or [0, 0, 1]
    out = report(d, json.loads(asm_p.read_bytes()) if asm_p.is_file() else None, phases, up)
    out["placed_from"] = "the assembly" if asm_p.is_file() else "the design's pos and box"
    return out
