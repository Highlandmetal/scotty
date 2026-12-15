"""Every run, in one log on this computer: what ran, on what shape, in what conditions, what came out, how long it took,
where its files are, and why it failed when it did. record.py's JSON records are the proof of each run, one file beside
each design; this is the index over all of them, so a past run can be found, a failed one isn't started again blind, and
airflow can start from a finished one (cfd.donor).

~/.local/share/scotty/runs.db (SQLite); SCOTTY_RUNLOG names another file, or off. Nothing here is sent anywhere.
Each run also has its `share` column: the only numbers that may ever leave (run_fields.json), kept apart from the rest,
which holds paths and names. sharing.py sends that column, and only when the user switched it on.
A log that can't be written never stops a run.
"""
from __future__ import annotations

import contextlib
import json
import math
import os
import platform
import sqlite3
import time
from pathlib import Path

FIELDS = json.loads(Path(__file__).with_name("run_fields.json").read_bytes())
# Not runs: checks and drawings made over and over while a design changes, and the tools that only ask how a run is.
SKIP = {"check_design", "board_from_kicad", "check_board", "fmea", "requirements_report", "part_faces", "make_drawing",
        "check_machining", "import_step"}
KINDS = (("mesh", ("mesh", "snappy", "gmsh", "checkmesh", "negative volume", "jacobian")), ("memory", ("memory", "killed", "bad_alloc")),
         ("time", ("timed out", "timeout", "time limit")), ("setup", ("not installed", "offline", "could not fetch")),
         ("solver", ("foam", "su2", "calculix", "diverge", "floating point", "singular")), ("input", ("no file", "no design", "name one of", "above 0", "needs")))
TABLE = """create table if not exists runs (
  id integer primary key, tool text not null, at real not null, seconds real, status text not null, error text,
  design text, run_dir text, key text, record text, scotty text, source text not null default 'scotty',
  args text not null default '{}', result text not null default '{}', share text, shared_at real);
create unique index if not exists runs_dir on runs (run_dir) where run_dir is not null;
create index if not exists runs_key on runs (key);"""


def file() -> Path | None:
    v = os.environ.get("SCOTTY_RUNLOG", "").strip()
    if v.lower() in ("off", "0", "no", "false"):
        return None
    return Path(v).expanduser() if v else Path.home() / ".local" / "share" / "scotty" / "runs.db"


@contextlib.contextmanager
def db():
    """The log, made if need be, readable only by the user; saved when the block ends well."""
    f = file()
    if f is None:
        raise OSError("the run log is off (SCOTTY_RUNLOG)")
    if not f.exists():
        f.parent.mkdir(parents=True, exist_ok=True)
        f.touch(mode=0o600)
    c = sqlite3.connect(f, timeout=10)
    c.row_factory = sqlite3.Row
    try:
        with c:
            c.executescript(TABLE)
            yield c
    finally:
        c.close()


def started(tool: str) -> str:
    """The run a status answer belongs to: airflow_status is airflow's."""
    return tool.removesuffix("_status")


def flat(d: dict) -> dict:
    """A result's or call's plain values: numbers, yes/no and short words, one level of nesting deep."""
    out = {}
    for k, v in (d or {}).items():
        for name, x in ([(k, v)] if not isinstance(v, dict) else [(f"{k}.{a}", b) for a, b in v.items()]):
            if isinstance(x, (bool, int, float)) or (isinstance(x, str) and len(x) <= 120):
                out[name] = x
    return out


# ------------------------------------------------------------------------------------------------ what may be shared
def digits(v, n: int):
    """v to n significant figures."""
    if not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v):
        return None
    r = float(f"{v:.{n}g}")
    return int(r) if r == int(r) and abs(r) < 1e15 else r


def kept(v, rule):
    """v as run_fields.json lets it go (rounded, or one of its words), else None."""
    if rule == "yes or no":
        return v if isinstance(v, bool) else None
    if isinstance(rule, list):
        return v if v in rule else None
    v = digits(v, rule["digits"])
    return v if v is not None and rule["min"] <= v <= rule["max"] else None


def error_kind(msg) -> str:
    """Why a run failed, as one of a few words: the message itself can hold a path or a part's name."""
    m = str(msg).lower()
    return next((k for k, words in KINDS if any(w in m for w in words)), "other")


def numbers(tool: str, args: dict, out: dict, seconds: float) -> dict | None:
    """The run as it may be shared: run_fields.json's fields only, rounded; None for a tool it doesn't list."""
    name = f"run_model {args.get('model')}" if tool == "run_model" else tool
    if name not in FIELDS or name in ("about", "every"):
        return None
    get = lambda path: _pick(out, path)
    job = {}
    if out.get("run_dir") or args.get("run_dir"):
        with contextlib.suppress(OSError, ValueError):
            job = json.loads((Path(out.get("run_dir") or args["run_dir"]) / "job.json").read_bytes())
    r = dict(where="rented" if out.get("rented") or job.get("where") == "rented" else "local", status="failed" if "error" in out else "done",
             seconds=seconds, cores=job.get("cores"), os=platform.system())
    if "error" in out:
        r["error"] = error_kind(out["error"])
    if tool.startswith("airflow"):
        size = sorted((h - l for l, h in zip(job.get("lo", []), job.get("hi", []))), reverse=False)
        box = dict(zip(("length_mm", "width_mm", "height_mm"), [1000 * (h - l) for l, h in zip(job.get("lo", []), job.get("hi", []))])) if size else {}
        r |= {k: job.get(k) for k in ("speed_ms", "alpha_deg", "beta_deg", "mesh", "meshes", "transition", "mach", "alt_m")} | box | dict(
            parts=len(job.get("parts") or []) or None, mesh_reused="mesh_from" in out, facing_m2=job.get("facing_m2"), skin_m2=job.get("skin_m2"),
            cells=get("cells"), coarse_cells=get("mesh_check.coarse_cells"), iterations=get("settled.iterations"), transient=get("settled.transient"),
            drag_spread_pct=get("settled.drag_spread_pct"), drag_change_pct=get("mesh_check.change_pct.drag"), y_plus=get("y_plus.average"),
            **{k: get(k) for k in ("drag_N", "lift_N", "side_N", "friction_N")})
    elif tool == "stress_and_modes":
        m = out.get("material") or {}
        m = m if isinstance(m, dict) else {}                             # several materials: none is the part's own
        box = get("box_mm")
        if isinstance(box, list) and len(box) == 2 and isinstance(box[0], list):
            box = [b - a for a, b in zip(*box)]
        if isinstance(box, list) and len(box) == 3:
            r |= dict(zip(("length_mm", "width_mm", "height_mm"), sorted(box, reverse=True)))
        loads = [x for x in (args.get("loads") or []) if isinstance(x, dict)]
        pull = [math.sqrt(sum(c * c for c in f)) for x in loads if isinstance(f := x.get("force") or x.get("force_N"), list)]
        r |= dict(E_GPa=m.get("E_GPa"), yield_MPa=m.get("yield_MPa"), mass_g=get("mass_g"), load_N=sum(pull) or None, bolts=len(args.get("bolts") or []),
                  mesh_mm=get("mesh_mm"), elements=get("elements"), peak_MPa=get("peak_away_MPa.von_mises"), deflection_mm=get("max_deflection_mm.value"),
                  safety_factor=get("safety_factor"), first_mode_hz=get("modes.0.hz"))
    elif tool == "run_model":
        from . import models
        r |= {"spec_" + k: v for k, v in (out.get("spec") or {}).items()} | dict(passed=out.get("passed"))
        r |= {"out_" + k: get(path) for k, path in models.declaration(args["model"])["numbers"].items()}
    rules = FIELDS["every"] | FIELDS[name]
    return dict(tool=name) | {k: v for k in rules if (v := kept(r.get(k), rules[k])) is not None}


def _pick(out, path):
    from .record import pick
    try:
        return pick(out, path)
    except (KeyError, IndexError, TypeError, ValueError):
        return None


# ------------------------------------------------------------------------------------------------ writing
def note(tool: str, args: dict, out, t0: float, key: str | None = None) -> int | None:
    """One run in the log: a started one as started, its result in the same row when it comes; a tool that answers at
    once as done or failed. Never raises."""
    try:
        return _note(tool, args, out, t0, key)
    except Exception:                                   # a full disk, a locked or broken log: the run matters more
        return None


def _note(tool, args, out, t0, key):
    if file() is None or tool in SKIP or not isinstance(out, dict) or ("stage" in out and "error" not in out) or "cached" in out:
        return None                                     # not a run, still going, or an answer already in the log
    run, name = out.get("run_dir") or args.get("run_dir"), started(tool)
    status = "failed" if "error" in out else "started" if out.get("status") == "started" else "done"
    if status == "failed" and "key" in _starts(name) and tool == name:
        return None                                     # refused before anything ran (no such file, a wrong mesh level)
    now = time.time()
    from .highland import VERSION
    with db() as c:
        was = c.execute("select * from runs where run_dir = ?", (str(run),)).fetchone() if run else None
        if tool != name and not was and not (Path(str(run)) / "job.json").is_file():
            return None                                 # a status asked of a run that isn't one
        if was and was["status"] in ("done", "failed"):
            return was["id"]                            # the same result asked for again
        seconds = 60 * out["minutes"] if isinstance(out.get("minutes"), (int, float)) else now - (was["at"] if was else t0)
        args = json.loads(was["args"]) | {} if was else args
        share = None if status == "started" else numbers(name, args, out, seconds)
        design = next((str(args[k]) for k in ("design_path", "step", "model") if isinstance(args.get(k), str)), None)
        row = dict(status=status, seconds=None if status == "started" else round(seconds, 2), error=str(out["error"])[:2000] if status == "failed" else None,
                   record=out.get("record"), result=json.dumps(flat(out)), share=json.dumps(share) if share else None)
        if was:
            c.execute(f"update runs set {', '.join(f'{k} = ?' for k in row)} where id = ?", (*row.values(), was["id"]))
            return was["id"]
        row |= dict(tool=name, at=t0, design=design, run_dir=str(run) if run else None, key=key, scotty=VERSION, args=json.dumps(args, default=str))
        return c.execute(f"insert into runs ({', '.join(row)}) values ({', '.join('?' * len(row))})", tuple(row.values())).lastrowid


def _starts(tool):
    """{'key': True} for a tool that answers 'started' and has a status tool of its own."""
    return {"key": True} if tool in ("airflow", "airflow_compressible", "antenna_check", "crush", "flight_sim", "assemble") else {}


def refresh(c):
    """Runs still marked started whose folder says otherwise: nobody asked for their result."""
    for r in c.execute("select * from runs where status = 'started' and run_dir is not null").fetchall():
        run = Path(r["run_dir"])
        out = None
        with contextlib.suppress(OSError, ValueError):
            if (run / "result.json").is_file():
                out = json.loads((run / "result.json").read_bytes())
            elif (run / "status.json").is_file() and (s := json.loads((run / "status.json").read_bytes())).get("stage") == "failed":
                out = {"error": s.get("error") or "failed"}
            elif not run.is_dir():
                out = {"error": "its folder is gone"}
        if isinstance(out, dict):
            args, failed = json.loads(r["args"]), "error" in out
            sec = 60 * out["minutes"] if isinstance(out.get("minutes"), (int, float)) else None
            share = numbers(r["tool"], args, dict(out, run_dir=str(run)), sec or 0) if run.is_dir() else None
            c.execute("update runs set status = ?, seconds = ?, error = ?, result = ?, share = ? where id = ?",
                      ("failed" if failed else "done", sec, str(out.get("error"))[:2000] if failed else None, json.dumps(flat(out)), json.dumps(share) if share else None, r["id"]))


def add(tool: str, at: float, args: dict, result: dict, source: str, seconds: float | None = None, error: str | None = None,
        design: str | None = None, key: str | None = None) -> bool:
    """A run from before the log, or from another program (source says which). The same key twice is added once. It is
    never offered for sharing: no one was asked when it ran."""
    with db() as c:
        if key and c.execute("select 1 from runs where key = ?", (key,)).fetchone():
            return False
        c.execute("insert into runs (tool, at, seconds, status, error, design, key, source, args, result) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                  (tool, at, seconds, "failed" if error else "done", error, design, key, source, json.dumps(args, default=str), json.dumps(flat(result))))
        return True


# ------------------------------------------------------------------------------------------------ reading
def failed_before(key: str | None) -> dict | None:
    """The last run of exactly this (record.cache_key), when it failed."""
    if not key:
        return None
    with contextlib.suppress(Exception):
        with db() as c:
            refresh(c)
            r = c.execute("select * from runs where key = ? and status in ('done', 'failed') order by at desc limit 1", (key,)).fetchone()
        if r and r["status"] == "failed":
            return dict(when=day(r["at"]), error=r["error"][:400])
    return None


def folders(tool: str, limit: int = 200) -> list[Path]:
    """The folders of that tool's finished runs that are still here, newest first."""
    with contextlib.suppress(Exception):
        with db() as c:
            refresh(c)
            return [p for r in c.execute("select run_dir from runs where tool = ? and status = 'done' and run_dir is not null order by at desc limit ?", (tool, limit))
                    if (p := Path(r["run_dir"])).is_dir()]
    return []


def day(at) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(at))


def rows(tool: str = "", text: str = "", status: str = "", limit: int = 20) -> dict:
    """The log's runs, newest first: {runs, matched, totals}."""
    q, v = "from runs where (? = '' or tool = ?) and (? = '' or status = ?)", [tool, tool, status, status]
    for w in text.split():
        q += " and (coalesce(design, '') || ' ' || args || ' ' || result || ' ' || coalesce(error, '') || ' ' || source) like ? escape '\\'"
        v.append("%" + w.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%")
    with db() as c:
        refresh(c)
        got = c.execute(f"select * {q} order by at desc limit ?", (*v, max(1, min(int(limit), 200)))).fetchall()
        n = c.execute(f"select count(*) {q}", v).fetchone()[0]
        tot = c.execute("select tool, count(*) n, sum(status = 'done') done, sum(status = 'failed') failed, sum(seconds) s from runs group by tool order by n desc").fetchall()
    one = lambda r: {k: v for k, v in dict(id=r["id"], tool=r["tool"], when=day(r["at"]), status=r["status"], seconds=r["seconds"], design=r["design"], error=r["error"],
                                           conditions={k: v for k, v in flat(json.loads(r["args"])).items() if v not in ("", None) and k not in ("design_path", "step")},
                                           result=json.loads(r["result"]), run_dir=r["run_dir"], record=r["record"], source=None if r["source"] == "scotty" else r["source"]).items() if v not in (None, {})}
    return dict(runs=[one(r) for r in got], matched=n, log=str(file()),
                totals=[dict(tool=t["tool"], runs=t["n"], done=t["done"], failed=t["failed"], hours=round((t["s"] or 0) / 3600, 2)) for t in tot])
