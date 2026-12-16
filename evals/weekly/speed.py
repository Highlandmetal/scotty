"""Speed and prediction: the same solver cases every week, each at four mesh sizes, with exact answers to check against.

  python speed.py OUT.json            every case, each in its own process (seconds, peak memory, elements, error)

For each case: time against elements fitted on the three coarser meshes as seconds = a + b x elements^c, the finest
mesh's time predicted from it before it runs, and how far off that was. And the smallest mesh that is good enough: the
first whose answer is within 1 % of the exact one and moves under 1 % on the next mesh. Nothing is read from Scotty's
saved answers. Each size is timed twice, the faster kept. On a computer busy with something else the times say nothing:
that is told (`busy`), and no time is predicted from them.
"""
import json
import math
import os
import resource
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("SCOTTY_UNDER_TEST", HERE.parents[1]))
sys.path.insert(0, str(ROOT))
BUSY = 0.35                       # of the cores: an idle Mac with its editor and sync running sits under this
SIZES = (4.0, 3.2, 2.6, 2.0)      # under about 3,000 elements the programs' start-up is most of the time, and predicts nothing


def beam(h):
    """A cantilever's tip against beam theory (evals/validation/fea_cantilever.py)."""
    from scotty import server
    E, NU, L, B, H, P = 68900, 0.33, 200, 20, 10, 100
    want = P * L ** 3 / (3 * E * B * H ** 3 / 12) + P * L / (5 / 6 * E / (2 * (1 + NU)) * B * H)
    r = server.stress_and_modes(str(ROOT / "evals/cases/fea/cantilever.step"), "6061-T6", [dict(box=[-1, -1, -1, 1, 99, 99])],
                                [dict(box=[199, -1, -1, 201, 99, 99], force_N=[0, 0, -P])], modes=2, mesh_mm=h, mesh_check=False, fresh=True)
    return r, r.get("elements"), None if "error" in r else -r["max_deflection_mm"]["xyz"][2], want


def joints(n):
    """Heat through a chain of n parts (heat_check's network and stepping) with 5 W in at one end: at rest, what leaves
    to the air is what came in."""
    from scotty import heat
    n = int(n)
    parts = [dict(id=f"p{i}", mass_g=20, box=[20, 20, 20], pos=[30 * i, 0, 0], heat_W=5 if not i else 0,
                  held_by=[dict(to=f"p{i - 1}", how="bond", W_K=2)] if i else []) for i in range(n)]
    nodes, _, links, _ = heat.network(dict(parts=parts), None)
    G, Q, amb, outside = heat.phase_net({p["id"]: p for p in parts}, nodes, links, dict(name="x", ambient_c=20.0))
    import numpy as np
    heat.report(dict(parts=parts), None, [dict(name="x", minutes=10)])
    T = heat.steady(G, outside, Q, amb, np.full(len(nodes), 20.0))
    return {}, n, float((outside(T) * (T - amb)).sum()), 5.0


def motor(n):
    """n motors sized by the motor model, one after another: the time a robot's servos cost."""
    from scotty import models
    for i in range(int(n)):
        r = models.size("motor", dict(power_w=100 + 10 * i, rpm=4000, volts=48), "unused")
    return r, int(n), None, None


CASES = dict(stress=(beam, SIZES), heat=(joints, (50, 100, 200, 400)), motor=(motor, (2, 4, 8, 16)))


def fit(xs, ys):
    """seconds = a + b x^c through three or more points: c by search, a and b by least squares, neither below zero."""
    best = None
    for k in range(20, 301):
        c = k / 100
        u = [x ** c for x in xs]
        n, su, sy = len(u), sum(u), sum(ys)
        den = n * sum(v * v for v in u) - su * su
        b = (n * sum(v * y for v, y in zip(u, ys)) - su * sy) / den if den else 0.0
        a = (sy - b * su) / n
        if a < 0:
            a, b = 0.0, sum(v * y for v, y in zip(u, ys)) / sum(v * v for v in u)
        if b < 0:
            a, b = sy / n, 0.0
        e = sum((a + b * v - y) ** 2 for v, y in zip(u, ys))
        if best is None or e < best[0]:
            best = (e, a, b, c)
    return best[1:]


def summary(rows, load=0.0):
    """`load`: the share of the computer's cores in use before the first run."""
    good = [r for r in rows if "error" not in r]
    out = dict(rows=rows)
    if load > BUSY or len(good) == 4 and good[3]["seconds"] < 0.9 * good[0]["seconds"]:
        out["busy"] = f"the computer was busy with something else ({100 * load:.0f} % of its cores before the first run): these times say nothing about the solver"
    elif len(good) == 4:
        a, b, c = fit([r["size"] for r in good[:3]], [r["seconds"] for r in good[:3]])
        p = a + b * good[3]["size"] ** c
        out["predicted"] = dict(size=good[3]["size"], seconds=round(p, 2), took=good[3]["seconds"], off_pct=round(100 * (p / good[3]["seconds"] - 1), 1),
                                curve=dict(a=round(a, 3), b=b, c=c))
    for r, finer in zip(good, good[1:]):
        if r.get("error_pct") is not None and abs(r["error_pct"]) < 1 and abs(r["answer"] / finer["answer"] - 1) < 0.01:
            out["enough"] = dict(size=r["size"], seconds=r["seconds"], error_pct=r["error_pct"])
            break
    out["seconds"] = round(sum(r.get("seconds", 0) for r in rows), 1)
    return out


def one(case, x):
    fn, _ = CASES[case]
    t = time.perf_counter()
    r, size, got, want = fn(x)
    s = time.perf_counter() - t
    kb = max(resource.getrusage(w).ru_maxrss for w in (resource.RUSAGE_CHILDREN, resource.RUSAGE_SELF)) / (1024 if sys.platform == "darwin" else 1)
    row = dict(asked=x, size=size, seconds=round(s, 3), memory_MB=round(kb / 1024), answer=got, exact=want)
    if "error" in r:
        return dict(row, error=str(r["error"])[:300])
    return row | (dict(error_pct=round(100 * (got / want - 1), 3)) if want else {})


def main(out):
    res = {}
    for _ in range(40):                                  # the design just ended: up to ten minutes for the computer to settle
        load = os.getloadavg()[0] / os.cpu_count()
        if load <= BUSY:
            break
        time.sleep(15)
    for case, (_, xs) in CASES.items():
        rows = []
        for x in (xs[0], *xs, *xs):                           # the first one wakes the programs up, and isn't kept
            with tempfile.TemporaryDirectory() as tmp:
                p = subprocess.run([sys.executable, __file__, "--one", case, str(x)], capture_output=True, text=True, timeout=3600,
                                   env=dict(os.environ, SCOTTY_RECORDS=tmp), stdin=subprocess.DEVNULL)
            line = next((ln for ln in reversed(p.stdout.splitlines()) if ln.startswith("{")), None)
            rows.append(json.loads(line) if line else dict(asked=x, error=p.stderr[-300:]))
        rows = [min(two, key=lambda r: r.get("seconds", math.inf)) for two in zip(rows[1:len(xs) + 1], rows[len(xs) + 1:])]
        res[case] = summary(rows, load)
        s = res[case]
        print(case, f"{s['seconds']} s;", f"predicted {s['predicted']['seconds']} s, took {s['predicted']['took']}" if "predicted" in s else s.get("busy") or "no prediction", flush=True)
    Path(out).write_text(json.dumps(res, indent=1))
    return res


if __name__ == "__main__":
    if sys.argv[1] == "--one":
        print(json.dumps(one(sys.argv[2], float(sys.argv[3])), default=lambda v: None if isinstance(v, float) and math.isnan(v) else str(v)))
    else:
        main(sys.argv[1])
