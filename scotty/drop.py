"""A first drop estimate (the Scout's drop study, cut down to rigid-body impacts): the assembled design dropped on each
of 26 faces, edges and corners; for each, the peak contact force, every part's peak acceleration and the load on every
joint that states its strength.

Each impact is one contact spring under the body: peak force F = v sqrt(k m_eff), with m_eff the mass the contact point
feels (a corner that strikes off the centre of mass lets the body rotate, so it feels less). The contact stiffness k is
the big unknown: set it per kind in requirements.drop.k_n_mm. The defaults are the Scout's carbon box on concrete, read
back from its 2 m drops (corner and edge 2.4-2.9 kN, the flat belly 73 kN): est.

Not in it: the parts' own flex (the Scout's frame peaked near 1,000 g while its pack saw 800), rebounds, a second
strike, arms that fold. For what breaks, run the full drop study (MuJoCo and FEA) on what this flags.
Run: python -m scotty.drop design.json [assembly dir]
"""
from __future__ import annotations

import itertools
import json
import math
import sys
from pathlib import Path

G = 9.81
K_N_MM = dict(face=500_000.0, edge=600.0, corner=800.0)
HEIGHT_M = 2.0
TIE_MM = 0.5            # support points within this of the lowest count as one contact


def _sub(a, b):
    return [x - y for x, y in zip(a, b)]


def _cross(a, b):
    return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def _solve(m, v):
    """m^-1 v for a 3x3 matrix, by Cramer's rule."""
    det = lambda a: (a[0][0] * (a[1][1] * a[2][2] - a[1][2] * a[2][1]) - a[0][1] * (a[1][0] * a[2][2] - a[1][2] * a[2][0])
                     + a[0][2] * (a[1][0] * a[2][1] - a[1][1] * a[2][0]))
    d = det(m)
    return [det([[v[r] if c == k else m[r][c] for c in range(3)] for r in range(3)]) / d for k in range(3)]


def directions():
    """The 26 ways down: 6 faces, 12 edges, 8 corners of the body's box."""
    out = []
    for v in itertools.product((-1, 0, 1), repeat=3):
        n = sum(map(abs, v))
        if n:
            name = " ".join(f'{"+" if x > 0 else "-"}{a}' for x, a in zip(v, "xyz") if x)
            out.append((name, {1: "face", 2: "edge", 3: "corner"}[n], [x / math.sqrt(n) for x in v]))
    return out


def estimate(d, asm):
    req = d.get("requirements", {}).get("drop", {})
    h = req.get("height_m", HEIGHT_M)
    k_mm = dict(K_N_MM, **req.get("k_n_mm", {}))
    parts = {p["id"]: p for p in d.get("parts", [])}
    where = asm["parts"]
    mass = {i: parts[i]["mass_g"] * parts[i].get("qty", 1) / 1000 for i in where if parts.get(i, {}).get("mass_g")}
    m = sum(mass.values())
    at = {i: [x / 1000 for x in where[i]["at"]] for i in mass}
    cg = [sum(mass[i] * at[i][k] for i in mass) / m for k in range(3)]
    inertia = [[0.0] * 3 for _ in range(3)]
    for i, mi in mass.items():                          # each part a box of its size at its centroid
        r = _sub(at[i], cg)
        s = [(where[i]["hi"][k] - where[i]["lo"][k]) / 1000 for k in range(3)]
        own = [mi / 12 * (s[1] ** 2 + s[2] ** 2), mi / 12 * (s[0] ** 2 + s[2] ** 2), mi / 12 * (s[0] ** 2 + s[1] ** 2)]
        for a in range(3):
            for b in range(3):
                inertia[a][b] += mi * ((_dot(r, r) if a == b else 0.0) - r[a] * r[b]) + (own[a] if a == b else 0.0)
    corners = [[(where[i]["lo"], where[i]["hi"])[c][k] / 1000 for k, c in enumerate(bits)]
               for i in where for bits in itertools.product((0, 1), repeat=3)]
    v = math.sqrt(2 * G * h)
    hits, peak, joints = [], {}, {}
    for name, kind, n in directions():
        low = max(_dot(p, n) for p in corners)
        touch = [p for p in corners if _dot(p, n) >= low - TIE_MM / 1000]
        c = [sum(p[k] for p in touch) / len(touch) for k in range(3)]   # the lowest points, wherever they are
        r = _sub(c, cg)
        u = _cross(r, n)
        m_eff = 1 / (1 / m + _dot(u, _solve(inertia, u)))
        f = v * math.sqrt(k_mm[kind] * 1000 * m_eff)
        fv = [-f * x for x in n]                        # the ground pushes back, against the way down
        acc = [x / m for x in fv]
        alpha = _solve(inertia, _cross(r, fv))
        hits.append(dict(way=name, kind=kind, force_n=round(f), g_cg=round(f / m / G)))
        for i in mass:
            ap = [x + y for x, y in zip(acc, _cross(alpha, _sub(at[i], cg)))]
            g = math.sqrt(_dot(ap, ap)) / G
            if g > peak.get(i, (0, ""))[0]:
                peak[i] = (g, name)
            for hb in parts[i].get("held_by", []):
                if hb.get("strength_n"):
                    load = mass[i] * g * G / len(parts[i]["held_by"])
                    key = (i, hb["to"])
                    sf = hb["strength_n"] / load
                    if sf < joints.get(key, (math.inf, ""))[0]:
                        joints[key] = (sf, name, load)
    found = [dict(code="joint_breaks", level="function", where=f"{i}>{to}",
                  msg=f"{i} on {to}: {load:.0f} N at a {h:g} m drop ({way}) against {sf * load:.0f} N: safety factor {sf:.2f}")
             for (i, to), (sf, way, load) in sorted(joints.items(), key=lambda x: x[1][0]) if sf < 1]
    borrowed = sorted(set(K_N_MM) - set(req.get("k_n_mm", {})))
    if borrowed:
        found.append(dict(code="drop_stiffness_assumed", level="improve", where="requirements.drop",
                          msg=f'no contact stiffness given for {", ".join(borrowed)}: the Scout\'s carbon box on concrete '
                              f"was used (est), which reads far too hard for guards, skids or foam; give k_n_mm from a "
                              f"bench crush or a contact model"))
    return dict(height_m=h, v_ms=round(v, 2), mass_g=round(m * 1000, 1), k_n_mm=k_mm, hits=hits,
                peak_g={i: dict(g=round(g), way=w) for i, (g, w) in sorted(peak.items(), key=lambda x: -x[1][0])},
                joints=[dict(part=i, to=to, sf=round(sf, 2), way=w, load_n=round(ld)) for (i, to), (sf, w, ld) in joints.items()],
                findings=found, left_out=[i for i in where if i not in mass],
                note="rigid body on one contact spring a hit: an estimate to aim the full drop study, not a test")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        print(__doc__)
        return 2
    design = Path(argv[0])
    asm = Path(argv[1]) if len(argv) > 1 else design.parent / "assembly"
    r = estimate(json.loads(design.read_bytes()), json.loads((asm / "assembly.json").read_bytes()))
    print(json.dumps(r, indent=1))
    return 1 if r["findings"] else 0


if __name__ == "__main__":
    sys.exit(main())
