"""A model over a grid of specs, with no language model in the loop: every variant is sized and checked in worker
processes on this computer (or on one of Highland's computers, through remote.py: the same code there), the best few
are built, and the table is ranked by a number the caller names.

Two passes, because the geometry is the slow part (the propeller: about 3 s to size and check, 12 s more to build):
  1  every variant through models.size(): the spec validated, sized and checked, nothing built
  2  the best passing variants through models.build(), each in its own folder with a run_model record
A number only the build gives (the propeller's mass_g) is empty for a variant that was not built; ranking by one builds
every passing variant. docs/models.md has the how-to.
"""
from __future__ import annotations

import csv
import itertools
import math
import os
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from . import build, declaration, names, size, validate

CAP = 200                 # variants in one sweep
SHOWN = 160               # characters of a finding in the returned rows (the CSV has it whole)
FRONT = 30                # Pareto rows returned (the CSV marks them all)
LATE = "not run: the sweep's time limit passed first"


def values(v):
    """A varied field's values from a list or {min, max, steps}, or None when it is neither."""
    if isinstance(v, list) and v:
        return list(v)
    if isinstance(v, dict) and set(v) == {"min", "max", "steps"} and type(v["steps"]) is int and v["steps"] >= 2 \
            and all(type(v[k]) in (int, float) for k in ("min", "max")):
        return [round(v["min"] + (v["max"] - v["min"]) * i / (v["steps"] - 1), 6) for i in range(v["steps"])]
    return None


def grid(decl: dict, spec: dict | None, vary) -> tuple[list[dict], str | None]:
    """Every combination of the varied values, each value checked against the model's ranges, or what is wrong."""
    if not isinstance(vary, dict) or not vary:
        return [], 'vary is needed: {field: [values]} or {field: {"min": , "max": , "steps": }}'
    _, bad = validate(decl, spec)
    if bad:
        return [], bad
    lists = {name: values(v) for name, v in vary.items()}
    if name := next((k for k, v in lists.items() if v is None), None):
        return [], f"vary.{name} is a list of values, or min, max and steps (2 or more)"
    n = math.prod(len(v) for v in lists.values())
    if n > CAP:
        return [], f"{' x '.join(str(len(v)) for v in lists.values())} = {n} variants is over the limit of {CAP} in " \
                   f"one sweep: vary fewer fields or give fewer values"
    for name, vs in lists.items():
        for i, v in enumerate(vs):
            clean, bad = validate(decl, {**(spec or {}), name: v})
            if bad:
                return [], f"vary.{name}: {bad}"
            vs[i] = clean[name]
    return [dict(zip(lists, c)) for c in itertools.product(*lists.values())], None


def goals(decl: dict, objective) -> list[tuple[str, int]] | None:
    """[(number, 1 to minimise or -1 to maximise)] from "min power_w" or two such, or None."""
    obj = [objective] if isinstance(objective, str) else objective
    if not isinstance(obj, list) or not 1 <= len(obj) <= 2:
        return None
    out = []
    for o in obj:
        way, _, name = o.strip().partition(" ") if isinstance(o, str) else ("", "", "")
        if way not in ("min", "max") or name.strip() not in decl["numbers"]:
            return None
        out.append((name.strip(), 1 if way == "min" else -1))
    return out


def sized(model: str, spec: dict, out_dir: str, deadline: float) -> dict:
    """One variant in a worker process: sized and checked, or why not. It never raises: a broken variant is a row."""
    if time.time() > deadline:
        return {"error": LATE}
    try:
        return size(model, spec, out_dir)
    except Exception as e:
        return {"error": f"{type(e).__name__}: {e}"}


def built(s: dict, folder: str, deadline: float) -> dict | None:
    """One sized variant's geometry in a worker process (None: past the time limit), with when it started."""
    if time.time() > deadline:
        return None
    t0 = time.time()
    try:
        return dict(t0=t0, out=build(s, folder))
    except Exception as e:
        return dict(t0=t0, out={"error": f"{type(e).__name__}: {e}"})


def answer(f):
    return {"error": f"the worker process stopped: {e!r}"} if (e := f.exception()) else f.result()


def plan(model: str, spec: dict | None, vary, out_dir: str, objective):
    """(the model's declaration, the goals, the grid), or an error: every check, before a variant runs here or the
    sweep is sent to Highland's computers."""
    if model not in names():
        return {"error": f"no model called {model!r}: the models are {', '.join(names())}"}
    if not out_dir or not isinstance(out_dir, str):
        return {"error": "out_dir is needed: the folder the sweep's table, the built variants and the records go in"}
    out = Path(out_dir).expanduser()
    if (out / "sweep.csv").exists():                     # its variant folders would mix with this sweep's
        return {"error": f"{out} already holds a sweep (sweep.csv): give this one its own folder"}
    decl = declaration(model)
    want = goals(decl, objective)
    if not want:
        return {"error": f'objective is "min <number>" or "max <number>", or a list of two for the Pareto set: '
                         f"{model}'s numbers are {', '.join(decl['numbers'])}"}
    combos, bad = grid(decl, spec, vary)
    return {"error": bad} if bad else (decl, want, combos)


def run(model: str, spec: dict | None, vary, out_dir: str, objective, n_build: int = 3, top: int = 10,
        time_limit_s: float = 900) -> dict:
    from .. import cad, cfd, record
    t0 = time.time()
    p = plan(model, spec, vary, out_dir, objective)
    if isinstance(p, dict):
        return p
    (decl, want, combos), out, numbers = p, Path(out_dir).expanduser(), p[0]["numbers"]
    shown = {k: p for k, p in numbers.items() if k not in vary}          # a varied field keeps its column

    def cells(r):
        got = {}
        for k, path in shown.items():
            try:
                v = record.pick(r, path)
            except (KeyError, IndexError, TypeError, ValueError):
                v = None                                 # mass_g before the build
            got[k] = v if type(v) in (int, float) else None
        return got

    def ranked(rows):
        name, sign = want[0]
        return sorted(rows, key=lambda r: (("pass", "fail", "error").index(r["result"]), r[name] is None,
                                           sign * (r[name] or 0), r["n"]))

    # the same CPU limit airflow keeps (the Highland account's, else 70 %), counting what is busy now
    if os.environ.get("SCOTTY_CORES"):                   # as airflow reads it: Highland's computers set it to all of the
        cores = max(1, min(len(combos), int(os.environ["SCOTTY_CORES"])))   # machine's, which is this run's alone
        why = f"SCOTTY_CORES: {cores} worker processes"
    else:
        _, cores, why = cfd.place(dict(where="local", cores=min(len(combos), os.cpu_count() or 1)), "models")
    deadline, rows = t0 + time_limit_s, []
    if time.time() < deadline:                           # advisory: never spend the whole time limit on the store
        from .. import knowledge
        clean, _ = validate(decl, spec)
        seen = set()
        for c in combos:
            merged = {**(clean or {}), **c}
            key = (merged.get("material"), merged.get("process"), merged.get("alloy"))
            if key in seen:
                continue
            seen.add(key)
            if time.time() >= deadline:
                break
            knowledge.prebuild(model, merged)
    out.mkdir(parents=True, exist_ok=True)
    with ProcessPoolExecutor(cores) as ex:
        got = [answer(f) for f in [ex.submit(sized, model, {**(spec or {}), **c}, str(out), deadline) for c in combos]]
        for n, (c, r) in enumerate(zip(combos, got), 1):
            if "error" in r:
                rows.append(dict(n=n, **c, **dict.fromkeys(shown), result="error", worst=r["error"], built=""))
            else:
                w = r["findings"][:1]
                rows.append(dict(n=n, **c, **cells(r), result="pass" if r["passed"] else "fail",
                                 worst=f"{w[0]['level']}: {w[0]['msg']}" if w else "", built=""))
        passing = [r for r in ranked(rows) if r["result"] == "pass"]
        by_build = [k for k, _ in want if passing and all(r[k] is None for r in passing)]   # only the solid gives it
        todo = passing if by_build else passing[:max(0, n_build)]
        if todo:
            try:                                         # made once, here: workers making it at the same moment (a first
                cad.python()                             # sweep, every rented machine) would clear each other's
            except RuntimeError:
                pass                                     # each build says why
        futs = [ex.submit(built, got[r["n"] - 1], str(out / f"{model}-{r['n']:03d}"), deadline) for r in todo]
        recs = record.folder(dict(out_dir=str(out)))
        for r, f in zip(todo, futs):
            b = answer(f)
            if b is None:
                continue
            name, res = f"{model}-{r['n']:03d}", b.get("out", b)
            try:                                         # here, one after another: a records folder is one chain
                record.write("run_model", dict(model=model, spec=got[r["n"] - 1]["spec"], out_dir=str(out / name)),
                             res, b.get("t0", t0), recs)
            except OSError:
                pass
            if "error" in res:
                r.update(result="error", worst=f"not built: {res['error']}")
            else:
                r.update(cells(res), built=name)
    rows = ranked(rows)
    front = []
    if len(want) == 2:
        (a, sa), (b, sb) = want
        ok = [r for r in rows if r["result"] == "pass" and r[a] is not None and r[b] is not None]
        front = [r for r in ok if not any(sa * q[a] <= sa * r[a] and sb * q[b] <= sb * r[b] and (q[a], q[b]) != (r[a], r[b])
                                          for q in ok)]
        for r in rows:
            r["pareto"] = "yes" if r in front else ""
    with open(out / "sweep.csv", "w", newline="") as f:
        w = csv.DictWriter(f, list(rows[0]))
        w.writeheader()
        w.writerows(rows)

    def short(r):
        return {**r, "worst": r["worst"] if len(r["worst"]) <= SHOWN else r["worst"][:SHOWN] + "..."}

    count, top = Counter(r["result"] for r in rows), max(1, top)
    best = short(rows[0]) if rows[0]["result"] == "pass" else None
    done = [r["built"] for r in rows if r["built"]]
    notes = [f"built: {', '.join(done) or 'none'} (folders in out_dir, each as run_model writes it). Every other row is "
             f"sized and checked, not built: run_model with its values builds it"]
    if by_build:
        notes.append(f"{', '.join(by_build)} comes from the built solid, so every passing variant was to be built")
    if late := sum(r["worst"] == LATE for r in rows) + sum(not r["built"] for r in todo if r["result"] == "pass"):
        notes.append(f"the time limit of {time_limit_s:g} s passed with {late} variants not run or not built")
    if best and not best["built"]:
        notes.append("the best variant is not built")
    if not best:
        notes.append("no variant passed: worst says why for each")
    if len(rows) > top:
        notes.append(f"rows holds the best {top} of {len(rows)}: the rest are in the CSV")
    res = dict(model=model, variants=len(rows), passed=count["pass"], failed=count["fail"], errors=count["error"],
               objective=[f"{'min' if s > 0 else 'max'} {k}" for k, s in want], best=best,
               rows=[short(r) for r in rows[:top]], csv=str(out / "sweep.csv"), csv_sha256=record.sha(out / "sweep.csv"),
               out_dir=str(out), cores=why, seconds=round(time.time() - t0, 1), notes=notes)
    from .. import knowledge                     # asked once for the sweep, not once per variant
    worst = [r["worst"] for r in rows if r["result"] != "pass" and r["worst"]]
    res = knowledge.ground(res, model, spec) if not worst or best else \
        knowledge.ground(dict(res, findings=[dict(level="function", msg=w) for w in dict.fromkeys(worst)][:3]), model, spec)
    if len(want) == 2:
        res["pareto"] = [{k: r[k] for k in ("n", *vary, *dict(want))} for r in front[:FRONT]]
        if len(front) > FRONT:
            notes.append(f"pareto holds {FRONT} of {len(front)}: the CSV marks them all")
    return res
