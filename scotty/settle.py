"""Repeat until clean: rebuild a design's own CAD script with other sizes, check it, keep what helps, stop when nothing is
wrong or nothing helps. It may only change the sizes it is given, inside their limits: never a rule, a joint or a part.

The search is a plain pattern search (Hooke and Jeeves, 1961): one size up or down a step at a time, longer steps while
they help, half steps when they don't. The same start always gives the same end.
"""
from __future__ import annotations

import json
import math
import time
from pathlib import Path

from .clean import stops

GEOMETRY = ("cad", "mesh", "box", "params", "script", "mass_g", "volume_mm3", "volume", "bbox", "bbox_mm")


def rules(design):
    """What the loop may not touch: everything in the design but its shapes."""
    d = json.loads(Path(design).read_bytes())
    return dict(d, parts=[{k: v for k, v in p.items() if k not in GEOMETRY} for p in d.get("parts", [])])


def faults(*answers):
    """Faults of one or more checks: (how many that stop it working, how far off they are in all, the small ones), and the list."""
    hard, off, soft, all_ = 0, 0.0, 0, []
    for a in answers:
        for f in a.get("findings", []):
            all_.append(f)
            if not stops(f):
                soft += 1
            else:
                hard, off = hard + 1, off + f.get("size", 0.0)
        hard += a.get("more", 0)
    return (hard, round(off, 3), soft), all_


def search(look, start, vary, tries=40, seconds=1800):
    """look(sizes) -> (score, findings), smaller scores better. Returns the best sizes, their findings and why it stopped."""
    for k, v in vary.items():
        if not v["min"] <= start[k] <= v["max"] or v["step"] <= 0:
            raise ValueError(f"{k} starts at {start[k]:g}: give min <= start <= max and a step over 0")
    t0, seen, log = time.time(), {}, []

    def ask(x):
        key = tuple(round(x[k], 6) for k in vary)
        if key not in seen:
            seen[key] = look(x)
            log.append(dict(sizes={k: round(x[k], 4) for k in vary}, score=list(seen[key][0])))
        return seen[key]

    best, (score, found) = dict(start), ask(start)
    step, way = {k: v["step"] for k, v in vary.items()}, {}
    while score[0]:
        gain = None
        for k, v in vary.items():
            for s in (way.get(k, 1), -way.get(k, 1)):
                x = dict(best, **{k: min(v["max"], max(v["min"], best[k] + s * step[k]))})
                if x[k] == best[k]:
                    continue
                if len(log) >= tries or time.time() - t0 > seconds:
                    return best, score, found, log, f"stopped at its limit ({len(log)} builds, {time.time() - t0:.0f} s) with faults left"
                got = ask(x)
                if got[0][:2] < (gain[1][0][:2] if gain else score[:2]):
                    gain = (x, got, k, s)
                if not got[0][0]:
                    break
            if gain and not gain[1][0][0]:
                break
        if gain:
            best, (score, found), k, s = gain
            way[k], step[k] = s, step[k] * 2
        elif max(step[k] / vary[k]["step"] for k in vary) > 1 / 4:
            step = {k: min(step[k], vary[k]["step"]) / 2 for k in vary}
        else:
            return best, score, found, log, "no size it may change makes the rest any better: the layout itself, or a size not given to it, has to change"
    return best, score, found, log, "nothing left that stops it working"


def run(script_path, out_dir, vary, params=None, material=None, machining=True, tries=40, seconds=1800, timeout_s=120):
    from . import cad, clean
    from . import machining as dfm
    out = Path(out_dir)
    d = out / "design.json"
    if not d.is_file():
        return dict(error=f"no design at {d}: build_cad writes it, then give it its joints (held_by) and its rule (clean.gap_mm)")
    if not json.loads(d.read_bytes()).get("clean", {}).get("gap_mm"):
        return dict(error='the design has no gap rule: give it "clean": {"gap_mm": ...} first')
    start = {k: (params or {}).get(k, v.get("start")) for k, v in vary.items()}
    if bad := [k for k, v in vary.items() if not all(isinstance(q, (int, float)) and math.isfinite(q) for q in (start[k], v.get("min"), v.get("max"), v.get("step")))]:
        return dict(error=f"{', '.join(bad)}: each size needs min, max, step and where it starts (start, or its value in params)")
    was, unknown = rules(d), []

    def build(x):
        r = cad.build(script_path, out_dir, dict(params or {}, **x), material, timeout_s)
        now = rules(d)
        if {k: v for k, v in now.items() if k != "parts"} != {k: v for k, v in was.items() if k != "parts"} or [p for p in was["parts"] if p not in now["parts"]]:
            raise PermissionError("the script changed the design's rules or joints: the loop may only change sizes")
        return r

    def look(x):
        r = build(x)
        if r.get("error"):                              # a size the script can't build with is simply a bad one
            return (10 ** 6, 0.0, 0), [dict(code="not_built", level="function", where="script", msg=str(r["error"])[:300])]
        a = clean.run(dict(design=str(d)))
        if a.get("error"):
            raise RuntimeError(a["error"])
        unknown[:] = a["unknown"]
        return faults(a, dfm.check_design(d)) if machining else faults(a)

    try:
        best, score, found, log, why = search(look, start, vary, tries, seconds)
        build(best)                                     # what is left in the folder is the best one, not the last one tried
    except (ValueError, RuntimeError, OSError) as e:
        return dict(error=str(e))
    return dict(clean=not score[0] and not unknown, why=why, sizes={k: round(v, 4) for k, v in best.items()}, changed={k: [start[k], round(best[k], 4)] for k in vary if best[k] != start[k]},
                builds=len(log), faults_first=log[0]["score"][0], faults_left=score[0], findings=found, unknown=unknown, tried=log, design=str(d))
