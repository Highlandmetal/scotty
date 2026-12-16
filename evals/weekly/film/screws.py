"""Where the robot's screws are: uv run --with build123d python screws.py ROBOT_DIR OUT.json

Reads the holes out of every part's own CAD. A clearance hole in line with a threaded hole of the same size is a screw; its
head sits on the clearance hole's outer end. Nothing is placed where the design has no such pair.
"""
import json
import math
import sys
from pathlib import Path

import numpy as np
from build123d import GeomType, import_step

CLEAR, TAP = {2: 2.2, 2.5: 2.9, 3: 3.4, 4: 4.5, 5: 5.5}, {2: 1.6, 2.5: 2.05, 3: 2.5, 4: 3.3, 5: 4.2}


def kind(d):
    for what, table in (("clear", CLEAR), ("tap", TAP)):
        for m, x in table.items():
            if abs(d - x) < 0.06:
                return what, m
    return None


def holes(shape):
    """(point, unit axis, from, to, kind, size) of every small round hole; from and to are along the axis from the world's origin."""
    out = {}
    for f in shape.faces().filter_by(GeomType.CYLINDER):
        k = kind(2 * f.radius)
        if not k:
            continue
        ax = f.axis_of_rotation
        a, p = np.array(tuple(ax.direction)), np.array(tuple(ax.position))
        a = a * (1 if a[np.abs(a).argmax()] > 0 else -1)
        p = p - (p @ a) * a
        c, n = np.array(tuple(f.center(_center()))), None
        n = np.array(tuple(f.normal_at(f.center(_center()))))
        if (c - p - ((c - p) @ a) * a) @ n > 0:                    # a pin, not a hole
            continue
        s = [np.array(tuple(v.center())) @ a for v in f.vertices()] or [0]
        key = (*np.round(p, 1), *np.round(a, 2), k)
        lo, hi = out.get(key, (None, None, 1e9, -1e9))[2:4]
        out[key] = p, a, min(lo, *s), max(hi, *s), *k
    return list(out.values())


def _center():
    from build123d import CenterOf
    return CenterOf.GEOMETRY


def main():
    root, to = Path(sys.argv[1]), Path(sys.argv[2])
    every = []
    for p in json.loads((root / "design.json").read_text())["parts"]:
        if p.get("cad") and (root / p["cad"]).is_file() and not p.get("fastener"):
            every += [(p["id"], *h) for h in holes(import_step(root / p["cad"]))]
    print("holes", len(every), flush=True)
    screws, clears, taps = [], [h for h in every if h[5] == "clear"], [h for h in every if h[5] == "tap"]
    for _, p, a, lo, hi, _, m in taps:
        line = [h for h in clears if h[6] == m and abs(h[2] @ a) > 0.9995 and np.linalg.norm(h[1] - p) < 0.2]
        for up in (1, -1):                                         # the stack of clearance holes next to the thread, on either side
            end, last, left = (hi if up > 0 else -lo), None, list(line)
            while True:
                nxt = next((h for h in left if -1.5 < (h[3] if up > 0 else -h[4]) - end < 1.5), None)
                if nxt is None:
                    break
                left = [h for h in left if h is not nxt]
                end, last = (nxt[4] if up > 0 else -nxt[3]), nxt
            if last:
                screws.append(dict(part=last[0], at=(p + a * up * end).round(3).tolist(), out=(a * up).round(5).tolist(), m=m))
    seen, only = set(), []
    for s in screws:                                               # one screw, however many pieces its thread is cut in
        k = (*np.round(s["at"], 0), s["m"])
        if k not in seen:
            seen.add(k)
            only.append(s)
    to.write_text(json.dumps(only))
    print("screws", len(only), {m: sum(s["m"] == m for s in only) for m in CLEAR}, "on", len({s["part"] for s in only}), "parts")
    assert all(math.isclose(np.linalg.norm(s["out"]), 1, abs_tol=1e-3) for s in only)


if __name__ == "__main__":
    main()
