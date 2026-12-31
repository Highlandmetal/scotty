"""The best sizes of a part whose worth only a simulation can tell: a build_cad script's params searched against
stress_and_modes, heat_check or airflow, with no language model in the loop.

A full run is dear, so most tries are quick ones (one mesh, no mesh check; airflow on its coarse mesh). sweep.propose
picks each batch from what the ones before gave: the objective, and how far inside or outside each limit they came. The
leaders are then run in full. How far full runs read from quick ones corrects the quick numbers for the rest of the
search. Only a design whose full run holds every limit is ever the answer.
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
import os
import shutil
import statistics
import tempfile
import time
from pathlib import Path

import numpy as np

from .models import memory, sweep

BATCH = 4                 # tries side by side; the same on every computer, so the same call tries the same designs
TRIES = 500
QUICK = dict(stress_and_modes=dict(mesh_check=False), heat_check={}, airflow=dict(mesh="coarse", iterations=400))
CODE = dict(stress_and_modes="fea.py", heat_check="heat.py", airflow="cfd.py")
POLL_S = 2
NO_NUMBER = "no number called"


def pick(numbers: dict, name: str):
    """A number by its name, build.mass_g or stress_and_modes.modes.0.hz; None when it isn't there."""
    v = numbers
    try:
        for k in name.split("."):
            v = v[int(k)] if isinstance(v, list) else v[k]
    except (KeyError, IndexError, ValueError, TypeError):
        return None
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


def flat(v, name="") -> dict:
    """A call's plain values by dotted name: what one job differs from another in."""
    if isinstance(v, dict):
        return {k: x for a, b in v.items() for k, x in flat(b, f"{name}.{a}" if name else str(a)).items()}
    if isinstance(v, list):
        return {k: x for i, b in enumerate(v) for k, x in flat(b, f"{name}.{i}").items()}
    return {} if v is None else {name: v}


def slack(v: float, lo, hi) -> float:
    """How far inside its limit a number is, by its ratio where both are above 0 (twice too weak is as far as twice too
    strong); below 0 is outside."""
    def far(a, b, scale):
        return math.log(a / b) if a > 0 and b > 0 else (a - b) / (abs(scale) or 1)
    return min(([] if lo is None else [far(v, lo, lo)]) + ([] if hi is None else [far(hi, v, hi)]))


def airflow(args: dict, folder: str, deadline: float) -> dict:
    """An airflow run beside the design it is of, waited for; stopped when the search's time is up."""
    from types import SimpleNamespace

    from . import cfd
    run = Path(folder) / "airflow"
    r = cfd.start(dict(args, run_dir=str(run), where="local", cores=int(os.environ.get("SCOTTY_CORES") or 1)))
    while "error" not in r and "drag_N" not in r:
        if time.time() > deadline:
            pid = json.loads((run / "status.json").read_bytes())["pid"]
            cfd.stop(SimpleNamespace(pid=pid, kill=lambda: None))
            return {"error": sweep.LATE}
        time.sleep(POLL_S)
        r = cfd.status(str(run))
    return r


def tried(job: dict, params: dict, folder: str, full: bool, deadline: float) -> dict:
    """One design built and simulated in a worker process: its numbers by tool, or why not. It never raises."""
    if time.time() > deadline:
        return {"error": sweep.LATE}
    from . import cad, fea, heat
    try:
        if start := next((s["design"] for s in job["study"] if s.get("design")), None):       # build keeps its fields
            Path(folder).mkdir(parents=True, exist_ok=True)
            (Path(folder) / "design.json").write_text(json.dumps(start))
        b = cad.build(job["script"], folder, params, job["material"] or None)
        if "error" in b:
            return {"error": f"not built: {b['error']}"}
        parts = {p["id"]: p for p in b["parts"]}
        out = dict(build={i: {k: p.get(k) for k in ("mass_g", "volume_mm3", "size_mm")} for i, p in parts.items()})
        for k in ("mass_g", "volume_mm3"):                # the whole design's, when every part has one (mass: a material)
            if None not in (each := [p.get(k) for p in parts.values()]):
                out["build"][k] = round(sum(each), 3)
        for s in job["study"]:
            args = {**s["args"], **({} if full else {**QUICK[s["tool"]], **s["quick"]})}
            if s["tool"] == "stress_and_modes":
                p = parts.get(s["part"] or next(iter(parts)))
                if not p or not p.get("step"):
                    return {"error": f"not built: no STEP of part {s['part']!r}"}
                r = fea.run({"modes": 6, "mesh_check": True, "material": job["material"], **args, "step": str(Path(folder) / p["step"])})
            elif s["tool"] == "heat_check":
                r = heat.run(dict(args, design=b["design"], assembly_dir=""))
            else:
                r = airflow(dict(args, design=b["design"], look=not full), folder, deadline)
            if "error" in r:
                return {"error": r["error"] if r["error"] == sweep.LATE else f"{s['tool']}: {str(r['error'])[:300]}"}
            out[s["tool"]] = r
        if lost := [k for k in job["names"] if pick(out, k) is None]:
            near = [k for k in flat(out) if k.split(".")[0] in {x.split(".")[0] for x in lost}]
            return {"error": f"{NO_NUMBER} {', '.join(lost)} (mass_g needs material). There are: {', '.join(near[:60])}"}
        return dict(numbers=out)
    except Exception as e:
        return {"error": f"{type(e).__name__}: {e}"}


def refused(script_path, vary, study, objective, limits, out_dir, params, tries, confirm) -> dict:
    """What is wrong with a call as an error, before anything is built; else its axes and settings."""
    script = Path(script_path).expanduser().resolve()
    if not script.is_file():
        return {"error": f"no script at {script}"}
    if not out_dir or (Path(out_dir).expanduser() / "search.csv").exists():
        return {"error": f"out_dir is needed, a folder of this search's own: got {out_dir!r}" + (" (it holds a search.csv)" if out_dir else "")}
    if type(tries) is not int or not 4 <= tries <= TRIES or type(confirm) is not int or not 1 <= confirm <= 20:
        return {"error": f"tries is 4 to {TRIES} and confirm 1 to 20: got {tries!r} and {confirm!r}"}
    axes = {k: sweep.values(v) for k, v in (vary or {}).items()} if isinstance(vary, dict) else {}
    if not axes or None in axes.values():
        return {"error": 'vary is needed: {param: [values]} or {param: {"min": , "max": , "steps": }}'}
    if both := set(axes) & set(params or {}):
        return {"error": f"{', '.join(sorted(both))}: in vary or in params, not both"}
    for s in study if isinstance(study, list) and study else [None]:
        if not isinstance(s, dict) or s.get("tool") not in QUICK or not isinstance(s.get("args", {}), dict) or not isinstance(s.get("quick", {}), dict):
            return {"error": f"study is a list of {{tool, args}}, tool one of {', '.join(QUICK)}: got {s!r}"}
        parts = s["design"].get("parts") if isinstance(s.get("design"), dict) else []
        if not isinstance(parts, list) or not all(isinstance(p, dict) and p.get("id") for p in parts) or s.get("design") is not None and not parts:
            return {"error": 'a study\'s design is what a design.json holds, {"parts": [{"id": "sink", "heat_W": 5}]}: ' f"got {s['design']!r}"}
        if s["tool"] == "heat_check" and not any(p.get("heat_W") for p in parts):
            return {"error": 'heat_check needs each warm part\'s watts: add "design": {"parts": [{"id": <the script\'s part>, "heat_W": 5}]} to its study'}
    known = {"build", *(s["tool"] for s in study)}
    way, _, name = objective.strip().partition(" ") if isinstance(objective, str) else ("", "", "")
    if way not in ("min", "max") or name.split(".")[0] not in known or "." not in name:
        return {"error": f'objective is "min <number>" or "max <number>", the number named by its tool, as build.mass_g or '
                         f"stress_and_modes.safety_factor: got {objective!r}"}
    for k, v in (limits or {}).items() if isinstance(limits, dict) else [(limits, None)]:
        ok = isinstance(v, (list, tuple)) and len(v) == 2 and any(x is not None for x in v) and all(
            x is None or (isinstance(x, (int, float)) and not isinstance(x, bool)) for x in v)
        if not ok or str(k).split(".")[0] not in known:
            return {"error": f"limits is {{number: [least, most]}}, null for none, as {{\"stress_and_modes.safety_factor\": [2, null]}}: got {k!r}: {v!r}"}
    return dict(script=script, axes=axes, sign=1 if way == "min" else -1, name=name)


def run(script_path: str, vary: dict, study: list[dict], objective: str, limits: dict | None = None, out_dir: str = "",
        params: dict | None = None, material="", tries: int = 80, confirm: int = 3, time_limit_s: float = 3600, seed: int = 0) -> dict:
    t0 = time.time()
    c = refused(script_path, vary, study, objective, limits, out_dir, params, tries, confirm)
    if "error" in c:
        return c
    axes, sign, name, params, limits = c["axes"], c["sign"], c["name"], params or {}, limits or {}
    study = [dict(tool=s["tool"], args=s.get("args") or {}, quick=s.get("quick") or {}, part=s.get("part") or "", design=s.get("design") or {}) for s in study]
    job = dict(script=str(c["script"]), study=study, material=material, names=[name, *limits])
    out, deadline, rng = Path(out_dir).expanduser().resolve(), t0 + time_limit_s, np.random.default_rng(seed)
    out.mkdir(parents=True, exist_ok=True)
    space = math.prod(len(v) for v in axes.values())
    tries = min(tries, space)

    # what is held fixed, by name: a job other than this one's still teaches, as far as it is alike
    fixed = flat(dict(params=params, material=material, study=[dict(s["args"], quick=s["quick"], part=s["part"], design=s["design"]) for s in study]))
    fixed = {k: v for k, v in fixed.items() if v != ""}
    # the script, and the code of what judges it: another version of either may give other numbers
    version = hashlib.sha256(c["script"].read_bytes() + json.dumps(QUICK, sort_keys=True).encode())
    for t in [s["tool"] for s in study]:
        version.update(t.encode() + (Path(__file__).parent / CODE[t]).read_bytes())
    book = memory.file("script", version.hexdigest()[:12])
    rows, reads = [], {}                                  # reads: a number's full reading over its quick one

    def observe(params_, got):
        """A quick try as propose's observation, its numbers corrected by what full runs have shown so far."""
        if "error" in got:
            return dict(combo=params_, refused=True, y=None, slack=None)
        v = {k: None if (x := pick(got, k)) is None else x * statistics.median(reads.get(k) or [1]) for k in job["names"]}
        if None in v.values():
            return dict(combo=params_, refused=True, y=None, slack=None)
        s = [slack(v[k], *limits[k]) for k in limits]
        return dict(combo=params_, refused=min(s, default=0) < 0, y=sign * v[name], slack=s)

    past = []
    for r in memory.last(book):
        if isinstance(r.get("spec"), dict) and set(r["spec"]) == {*axes, *fixed} and isinstance(r.get("got"), dict):
            past.append((r["spec"], r["got"]))
    earlier = len(past)

    pool, why = sweep._pool(BATCH)
    with pool as ex, tempfile.TemporaryDirectory(prefix="scotty-search-") as tmp:
        def go(todo, full):
            futs = [ex.submit(tried, job, {**params, **q}, str((out / f"design-{n:03d}") if full else Path(tmp) / f"{n}"), full, deadline)
                    for n, q in todo]
            return [sweep.answer(f) for f in futs]

        def quick(todo):
            todo = list(enumerate(todo, len(rows) + 1))
            for (n, q), r in zip(todo, go(todo, False)):
                shutil.rmtree(Path(tmp) / f"{n}", ignore_errors=True)
                if r.get("error") == sweep.LATE:
                    continue
                got = r.get("numbers") or dict(error=r["error"])
                rows.append(dict(n=n, combo=q, got=got, full=None))
                memory.append(book, [dict(spec={**q, **fixed}, got=got if "error" in got else {k: x for k, x in flat(got).items() if isinstance(x, (int, float))})])

        def leaders():
            """The best quick tries that hold every limit as corrected, and were not run in full yet."""
            seen = [(observe(r["combo"], r["got"]), r) for r in rows if r["full"] is None]
            return [r for o, r in sorted(((o, r) for o, r in seen if not o["refused"]), key=lambda x: x[0]["y"])]

        def settle():
            todo = leaders()[:confirm]
            for r, a in zip(todo, go([(r["n"], r["combo"]) for r in todo], True)):
                r["full"] = a.get("numbers") or dict(error=a["error"])
                for k in job["names"]:
                    q, f = pick(r["got"], k), pick(r["full"], k)
                    if q and f and q * f > 0:
                        reads.setdefault(k, []).append(f / q)
            return bool(todo)

        def holds(r):
            v = {k: pick(r["full"] or {}, k) for k in job["names"]}
            return None not in v.values() and all(slack(v[k], *limits[k]) >= 0 for k in limits)

        first = min(tries, max(2 * BATCH, 2 * len(axes) + 2))
        quick(sweep.lhs_combos(axes, first // 2 if earlier else first, rng))
        if rows and all("error" in r["got"] for r in rows) and len({r["got"]["error"][:60] for r in rows}) == 1:
            return {"error": f"all {len(rows)} first designs stopped the same way: {rows[0]['got']['error']}"}
        for upto in (math.ceil(0.7 * tries), tries):      # then the leaders in full, and the rest knowing how those read
            while len(rows) < upto and time.time() < deadline:
                seen = {sweep.combo_key(r["combo"], axes) for r in rows}
                nxt = sweep.propose(axes, seen, [observe(r["combo"], r["got"]) for r in rows], rng, k=min(BATCH, upto - len(rows)),
                                    job=fixed, past=[observe(s, flat_back(g)) for s, g in past])
                if not nxt:
                    break
                before = len(rows)
                quick(nxt)
                if len(rows) == before:
                    break                                # the time ran out in this batch
            settle()
        for _ in range(3):                               # no leader held in full: the next ones, by the corrected numbers
            if any(holds(r) for r in rows) or time.time() > deadline or not settle():
                break

    done = [r for r in rows if r["full"]]
    good = sorted((r for r in done if holds(r)), key=lambda r: sign * pick(r["full"], name))

    def row(r):
        o = observe(r["combo"], r["got"])
        full = r["full"] or {}
        return dict(n=r["n"], **r["combo"], **{k: pick(full if r["full"] else r["got"], k) for k in job["names"]}, run="full" if r["full"] else "quick",
                    result="error" if "error" in r["got"] or "error" in full else
                    ("pass" if holds(r) else "fail") if r["full"] else ("looks good" if not o["refused"] else "fail"),
                    worst=full.get("error") or r["got"].get("error") or "", built=f"design-{r['n']:03d}" if r["full"] else "")
    order = ("pass", "looks good", "fail", "error")
    table = sorted((row(r) for r in rows), key=lambda r: (order.index(r["result"]), r[name] is None, sign * (r[name] or 0)))
    with open(out / "search.csv", "w", newline="") as f:
        w = csv.DictWriter(f, list(table[0]) if table else ["n"])
        w.writeheader()
        w.writerows(table)
    off = {k: round((statistics.median(v) - 1) * 100, 1) for k, v in reads.items()}
    notes = [f"{len(rows)} of {space} designs tried with quick runs, {len(done)} of them then run in full. best held every limit in a full "
             "run; it is the best found, not proof of the best there is"]
    if earlier:
        notes.append(f"it started from {earlier} tries of earlier searches of this script on this computer")
    if off:
        notes.append("full runs against quick ones (median): " + ", ".join(f"{k} {v:+g} %" for k, v in off.items()))
    if not good:
        notes.append("no design held every limit in a full run: widen vary, or see worst and the limits missed in the table")
    if good and len(rows) < space and good[0]["n"] > 0.75 * len(rows):
        notes.append(f"best came late (try {good[0]['n']} of {len(rows)}): more tries may well find better; the same call with another "
                     "out_dir and more tries starts from these")
    if time.time() > deadline:
        notes.append(f"the time limit of {time_limit_s:g} s ended it with {len(rows)} of {tries} tries made")
    best = dict(row(good[0]), folder=str(out / f"design-{good[0]['n']:03d}")) if good else None
    return dict(best=best, tried=len(rows), run_in_full=len(done), space=space, rows=table[:10], csv=str(out / "search.csv"), out_dir=str(out),
                full_against_quick_pct=off, cores=why, seconds=round(time.time() - t0, 1), notes=notes)


def flat_back(got: dict) -> dict:
    """Numbers kept by dotted name as pick() reads them: nested again."""
    if "error" in got:
        return got
    out: dict = {}
    for k, v in got.items():
        at, (*path, leaf) = out, k.split(".")
        for p in path:
            at = at.setdefault(p, {})
        at[leaf] = v
    return out
