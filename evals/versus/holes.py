"""Do the screw holes of parts that are screwed together line up, and are any walls too thin to make?
uv run --with build123d --with trimesh --with embreex python holes.py ROBOT_DIR OUT.cad.json"""
import json
import sys
from pathlib import Path

import numpy as np
import trimesh
from build123d import CenterOf, GeomType, import_step


def holes(f):
    """(point nearest the origin on its axis, axis, from, to, diameter) of every round hole a screw could use"""
    out = {}
    for c in import_step(f).faces().filter_by(GeomType.CYLINDER):
        d = 2 * c.radius
        if not 1.2 <= d <= 7:
            continue
        a, p = np.array(tuple(c.axis_of_rotation.direction)), np.array(tuple(c.axis_of_rotation.position))
        a = a * (1 if a[np.abs(a).argmax()] > 0 else -1)
        p = p - (p @ a) * a
        m = np.array(tuple(c.center(CenterOf.GEOMETRY)))
        if (m - p - ((m - p) @ a) * a) @ np.array(tuple(c.normal_at(c.center(CenterOf.GEOMETRY)))) > 0:
            continue                                              # a pin
        s = [np.array(tuple(v.center())) @ a for v in c.vertices()] or [m @ a]
        k = (*np.round(p, 1), *np.round(a, 2), round(d, 1))
        lo, hi = out.get(k, (0, 0, 1e9, -1e9))[2:4]
        out[k] = p, a, min(lo, *s), max(hi, *s), d
    return list(out.values())


def main():
    root = Path(sys.argv[1])
    parts = {p["id"]: p for p in json.loads((root / "design.json").read_text())["parts"]}
    H = {}

    def of(i):
        if i not in H:
            f = root / str(parts.get(i, {}).get("cad"))
            H[i] = holes(f) if f.is_file() else None
        return H[i]
    pairs = {tuple(sorted((i, h["to"]))) for i, p in parts.items() for h in p.get("held_by") or [] if h.get("how") == "screw"}
    lined, bad, no = 0, [], []
    for a, b in sorted(pairs):
        A, B = of(a), of(b)
        if A is None or B is None:
            no.append(f"{a}/{b}")
            continue
        n = sum(any(abs(u @ v) > 0.999 and np.linalg.norm(p - q) < 0.35 and max(s0, t0) - min(s1, t1) < 12 for q, v, t0, t1, _ in B) for p, u, s0, s1, _ in A)
        lined += n >= 2
        if n < 2:
            bad.append(f"{a}/{b} ({n})")
    thick, thin, walls = 0, [], 0
    rng = np.random.default_rng(0)
    for i, p in parts.items():
        f = root / str(p.get("mesh"))
        if p.get("kind") != "made" or i.startswith(("act_", "harness", "screws", "pdb", "power_board")) or not f.is_file():
            continue
        m = trimesh.load(f)
        at, face = trimesh.sample.sample_surface(m, 4000, seed=rng.integers(1 << 30))
        n = m.face_normals[face]
        hit, ray, tri = m.ray.intersects_location(at - n * 1e-3, -n, multiple_hits=False)
        d = np.linalg.norm(hit - at[ray], axis=1)
        flat = np.einsum("ij,ij->i", m.face_normals[tri], n[ray]) < -0.9                # a wall has a far side that faces away; a corner hasn't
        share = float(((d < 0.8) & flat).sum()) / 4000
        walls += 1
        if share < 0.01:
            thick += 1
        else:
            thin.append(f"{i} {100 * share:.0f} %")
    Path(sys.argv[2]).write_text(json.dumps(dict(screwed=len(pairs) - len(no), lined=lined, no_cad=no, **{"not": bad}, walls=walls, thick=thick, thin=thin), indent=1))
    print("screwed", len(pairs), "no CAD", len(no), no[:5], "lined", lined, bad[:12], "| walls", walls, "thin", thin[:12])


main()
