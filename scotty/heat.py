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
- every outside surface (enclosures, and parts in no bay) to the ambient air: 6 W/m2 K of radiation plus convection,
  3.9 sqrt(V / L) (a flat plate, laminar) or 4 in still air, V the phase's airspeed or the part's thermal.air_ms (a
  motor in its prop wash)
- the sun on the top of every outside surface: 1000 W/m2 x absorptance (0.9 unless thermal.absorptance) when the
  phase says sun
Heat: each part's heat_W, one number or {phase name: W}. Limits: ratings.temp_c (max), else thermal.limit_c.
Implicit Euler in 1 s steps. Every film coefficient is an estimate: a thermocouple in the first hover settles it.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

HOW_W_K = dict(screw=0.03, bond=0.2, solder=0.5, press=0.1, clip=0.02, strap=0.02, tape=0.02)
H_IN, H_FAN, H_RAD = 10.0, 30.0, 6.0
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
    return out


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
            links.append((i, "amb", f"{i}'s outside", ("film", area(bx[i]), L, th.get("air_ms"), top,
                                                            float(th.get("absorptance", 0.9)))))
    return nodes, cap, links, hosts


def film(A, L, v):
    hc = 3.9 * math.sqrt(v / max(L, 0.01)) if v and v > 0.3 else 4.0
    return (H_RAD + hc) * A


def run_mission(d, asm, phases, up=(0, 0, 1), scale=None):
    """Temperatures over the phases. scale: {link name: factor}, for what a change buys."""
    import numpy as np
    parts = {p["id"]: p for p in d.get("parts", [])}
    nodes, cap, links, hosts = network(d, asm, up)
    ix = {n: k for k, n in enumerate(nodes)}
    n = len(nodes)
    C = np.array([cap[x] for x in nodes])
    T = np.full(n, float(phases[0].get("ambient_c", 20.0)))
    hist, t = [], 0.0
    for ph in phases:
        amb, v = float(ph.get("ambient_c", 20.0)), float(ph.get("airspeed_ms", 0.0))
        G, Ga, Q = np.zeros((n, n)), np.zeros(n), np.zeros(n)
        for a, b, name, g in links:
            f = (scale or {}).get(name, 1.0)
            if isinstance(g, tuple) and g[0] == "film":
                _, A, L, own, top, ab = g
                g = film(A, L, own if own is not None else v)
                if ph.get("sun"):
                    Q[ix[a]] += 1000.0 * ab * top
            elif isinstance(g, tuple):                                    # a vent: air out at a tenth of the airspeed (est)
                g = 1.2 * 1005 * g[1] * max(0.1 * v, 0.05)
            g *= f
            if b == "amb":
                Ga[ix[a]] += g
            else:
                G[ix[a], ix[b]] -= g
                G[ix[b], ix[a]] -= g
                G[ix[a], ix[a]] += g
                G[ix[b], ix[b]] += g
        for x in nodes:
            w = parts.get(x, {}).get("heat_W")
            Q[ix[x]] += float(w.get(ph["name"], 0.0) if isinstance(w, dict) else (w or 0.0))
        M = np.diag(C) + G + np.diag(Ga)                                  # implicit Euler, dt 1 s: (C/dt + G) T' = C T/dt + Q + Ga amb
        for _ in range(int(round(float(ph["minutes"]) * 60))):
            T = np.linalg.solve(M, C * T + Q + Ga * amb)
            t += 1.0
            hist.append((t, ph["name"], T.copy()))
        steady = np.linalg.solve(G + np.diag(Ga) + 1e-12 * np.eye(n), Q + Ga * amb)
        ph["_steady"] = dict(zip(nodes, steady))
    return nodes, links, hosts, hist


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
                   end_c=round(float(T[-1, k]), 1), steady_c=round(float(last), 1))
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
        for a, b, name, _ in links:                                       # what doubling each link on its way out buys
            if x in (a, b) or (hosts.get(x) and f"air in {hosts[x]}" in (a, b)) or (hosts.get(x) and hosts[x] in (a, b)):
                n2, _, _, h2 = run_mission(d, asm, [dict(p) for p in phases], up, scale={name: 2.0})
                gain.append((round(r["peak_c"] - max(h[2][n2.index(x)] for h in h2), 1), name))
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
    return dict(parts=sorted(rows, key=lambda r: -r["peak_c"]), findings=find, notes=notes,
                bays={h: sorted(i for i, hh in hosts.items() if hh == h) for h in sorted({h for h in hosts.values() if h})},
                phases=[{k: v for k, v in p.items() if not k.startswith("_")} for p in phases])


def run(spec):
    """The heat_check tool: design file, its assembly if placed, the mission's phases."""
    design = Path(spec["design"])
    if not design.is_file():
        return {"error": f"no design file at {design}"}
    asm_p = Path(spec.get("assembly_dir") or design.parent / "assembly") / "assembly.json"
    d = json.loads(design.read_text())
    if not any(p.get("heat_W") for p in d.get("parts", [])):
        return {"error": "no part has a heat_W: give each part that warms (ESC, boards, motors, the pack, lights) its watts, "
                         "one number or {phase name: W}"}
    phases = spec.get("phases") or PHASES
    for p in phases:
        if not p.get("name") or not float(p.get("minutes", 0)) > 0:
            return {"error": "phases: each {name, minutes, airspeed_ms, ambient_c, sun}"}
    up = (d.get("flight") or {}).get("up") or [0, 0, 1]
    out = report(d, json.loads(asm_p.read_text()) if asm_p.is_file() else None, phases, up)
    out["placed_from"] = "the assembly" if asm_p.is_file() else "the design's pos and box"
    return out
