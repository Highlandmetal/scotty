"""A run record beside every result, for a firm's quality system: what was asked, the exact input files (sha256),
Scotty's own code (sha256) and every solver version it pins, the machine, and the result. Written to a records folder
beside the design (or the run), or to SCOTTY_RECORDS when a firm keeps them in one place. A records folder Scotty makes
gets a .gitignore of *, so a design kept in git does not publish its records by accident.

A costly run's identity keys a result cache: an exact repeat (same tool, arguments, input files, and the same code and
solver versions behind that tool) answers from the stored result at once, unless fresh is true. Every run also goes in
one log on this computer (runlog.py). And a user's own measurement of a
recorded result (log_test) goes into the records folder, chained to that record's sha256; with three or more in one
tool's regime, later results there carry a corrected band beside the raw value, never in its place. Nothing here is
sent anywhere.
"""
from __future__ import annotations

import ast
import functools
import hashlib
import inspect
import json
import math
import os
import platform
import secrets
import sys
import time
from importlib import metadata
from pathlib import Path

from . import offline

PINS = ("PKGS", "BUILD_PKGS", "VERSION", "AP_TAG", "OC_TAG", "OPENEMS_REF", "NEURALFOIL", "JULIACALL", "DUCTAPE",
        "JULIA", "OCCT", "PY", "GMSH", "KERNELS", "AP_COMMIT", "SHA", "AP_SHA", "OC_SHA")
NOTE = "Scotty's results support an engineer's decision; they do not replace one."


def sha(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while b := f.read(1 << 20):
            h.update(b)
    return h.hexdigest()


@functools.cache
def code_sha() -> str:
    """One hash over Scotty's own files: a changed install shows as a different hash."""
    root = Path(__file__).parent
    h = hashlib.sha256()
    for p in sorted(x for x in root.rglob("*") if x.is_file() and "__pycache__" not in x.parts):
        h.update(str(p.relative_to(root)).encode() + b"\0" + sha(p).encode())
    return h.hexdigest()


def solvers() -> dict:
    """Every solver version Scotty pins (the module's constant), e.g. {"su2.VERSION": "8.6.0"}."""
    out = {}
    for name, m in sorted(sys.modules.items()):
        if name.startswith("scotty.") and m is not None:
            out |= {f"{name[7:]}.{k}": getattr(m, k) for k in PINS if hasattr(m, k)}
    return out


def declared(args: dict) -> list[str]:
    """The arguments that name files or folders (step, path, *_path, *_dir): only these are read, never any other string."""
    return [v for k, v in args.items() if (k in ("step", "path") or k.endswith(("_path", "_dir"))) and isinstance(v, str)
            and v and len(v) < 4096]


def inputs(args: dict) -> dict:
    """sha256 of every file the call names, the meshes a design names, and the top-level .json of a named folder."""
    out = {}

    def add(p: Path):
        if p.is_file() and str(p) not in out:
            out[str(p)] = sha(p)
            if p.suffix == ".json":
                try:
                    d = json.loads(p.read_bytes())
                except ValueError:
                    return
                for part in d.get("parts", []) if isinstance(d, dict) else []:
                    m = part.get("mesh") if isinstance(part, dict) else None
                    for f in [m] if isinstance(m, str) else (m or []):
                        if (p.parent / f).is_file():
                            out[str((p.parent / f).resolve())] = sha(p.parent / f)
    for v in declared(args):
        p = Path(v).expanduser()
        try:
            if p.is_dir():
                for f in sorted(p.glob("*.json")):
                    add(f.resolve())
            elif p.is_file():
                add(p.resolve())
        except OSError:
            pass
    return out


def folder(args: dict) -> Path:
    if os.environ.get("SCOTTY_RECORDS"):
        return Path(os.environ["SCOTTY_RECORDS"]).expanduser()
    try:                                # a run's result goes beside the design its job names, with the start's record
        job = json.loads((Path(args["run_dir"]).expanduser() / "job.json").read_bytes()) if args.get("run_dir") else {}
        design = job.get("design") if isinstance(job, dict) else None
        if isinstance(design, str) and Path(design).is_file():
            return Path(design).resolve().parent / "records"
    except (OSError, ValueError, TypeError):
        pass
    for v in declared(args):
        p = Path(v).expanduser()
        try:
            if p.is_file():
                return p.resolve().parent / "records"
            if p.is_dir():
                return p.resolve() / "records"
        except OSError:
            pass
    return Path.home() / ".local" / "share" / "scotty" / "records"


def make(d: Path) -> Path:
    """The records folder, made if need be with a .gitignore of * in it."""
    if not d.is_dir():
        d.mkdir(parents=True, exist_ok=True)
        (d / ".gitignore").write_text("*\n")
    return d


def write(tool: str, args: dict, out, t0: float, d: Path | None = None) -> str:
    when = time.gmtime(t0)
    try:
        version = metadata.version("scotty")
    except metadata.PackageNotFoundError:
        version = "unknown"
    body = json.dumps(out, sort_keys=True, default=str)
    rec = dict(tool=tool, started_utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", when), seconds=round(time.time() - t0, 3),
               scotty=dict(version=version, code_sha256=code_sha()), solvers=solvers(),
               machine=dict(system=platform.system(), release=platform.release(), arch=platform.machine(),
                            python=platform.python_version()),
               args=args, inputs_sha256=inputs(args), result_sha256=hashlib.sha256(body.encode()).hexdigest(),
               result=out, offline=offline.on(), note=NOTE)
    d = make(d or folder(args))                         # d: a sweep keeps its variants' records beside its own
    last = sorted(x for x in d.glob("*.json") if x.name != CALIBRATION)
    rec["previous_sha256"] = hashlib.sha256(last[-1].read_bytes()).hexdigest() if last else None   # a chain: see check()
    now = time.time()                                   # named by when it's written, so names sort in chain order
    p = d / f"{time.strftime('%Y%m%dT%H%M%S', time.gmtime(now))}.{int(now % 1 * 1e6):06d}Z-{tool}-{secrets.token_hex(3)}.json"
    tmp = p.with_suffix(".part")
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:   # only the user reads them
        f.write(json.dumps(rec, indent=1, default=str))
    tmp.replace(p)
    return str(p)


def check(d) -> dict:
    """A records folder's chain: each record names the one before it by its sha256, so a record changed, deleted or put
    in afterwards shows here. shortcut: two tools finishing in the same instant can fork the chain; it says so."""
    recs = sorted(x for x in Path(d).expanduser().glob("*.json") if x.name != CALIBRATION)
    broken = []
    for a, b in zip(recs, recs[1:]):
        try:
            prev = json.loads(b.read_bytes()).get("previous_sha256")
        except ValueError:
            broken.append(f"{b.name}: not a record")
            continue
        if prev != hashlib.sha256(a.read_bytes()).hexdigest():
            broken.append(f"{b.name}: does not follow {a.name}")
    return dict(folder=str(d), records=len(recs), intact=not broken, broken=broken)


CACHE = Path.home() / ".cache" / "scotty" / "results"
CACHED = dict(airflow="cfd", airflow_compressible="su2", antenna_check="antenna", stress_and_modes="fea")   # the costly runs, and each one's module
NOT_PHYSICS = {"highland", "login", "offline", "record", "runlog", "sharing", "usage", "remote", "server"}   # the account, the log, the network
VOLATILE = ("where", "cores", "fresh", "run_dir", "rented")                     # where and how fast, not what


@functools.cache
def physics_sha(module: str) -> str:
    """One hash over the code behind a tool's answer: its module and every module of Scotty's that one imports (inside a
    function too), with the data files they name; NOT_PHYSICS aside. The solver versions are constants in those files, so
    a new solver changes it, and a change anywhere else in Scotty doesn't."""
    root, seen, todo, h = Path(__file__).parent, set(), [module], hashlib.sha256()
    data = {p.name: p for p in root.iterdir() if p.is_file() and p.suffix != ".py"}
    while todo:
        m = todo.pop()
        p = next((x for x in (root / f"{m.replace('.', '/')}.py", root / m.replace(".", "/") / "__init__.py") if x.is_file()), None)
        if m in seen or m.split(".")[0] in NOT_PHYSICS or p is None:
            continue
        seen.add(m)
        src = p.read_text(encoding="utf-8")
        seen |= {f"file {n}" for n in data if f'"{n}"' in src}
        inside = m.split(".") if p.name == "__init__.py" else m.split(".")[:-1]
        for n in ast.walk(ast.parse(src)):
            if isinstance(n, ast.ImportFrom) and n.level:
                base = inside[:len(inside) - (n.level - 1)] + (n.module.split(".") if n.module else [])
                todo += [".".join(base)] * bool(base) + [".".join([*base, a.name]) for a in n.names]
    for m in sorted(seen):
        p = data[m[5:]] if m.startswith("file ") else next(x for x in (root / f"{m.replace('.', '/')}.py", root / m.replace(".", "/") / "__init__.py") if x.is_file())
        h.update(m.encode() + b"\0" + sha(p).encode())
    return h.hexdigest()


def cache_key(tool: str, args: dict) -> str:
    """The run's identity: tool, arguments (bar where and how fast it runs), every input file's sha256 (and the
    assembly beside a design, which a run reads for the centre of mass), and the code and solver versions behind it."""
    ins = inputs(args)
    for v in declared(args):
        a = Path(v).expanduser().parent / "assembly" / "assembly.json"
        if a.is_file():
            ins[str(a.resolve())] = sha(a)
    body = json.dumps([tool, {k: v for k, v in args.items() if k not in VOLATILE}, ins, physics_sha(CACHED[tool])],
                      sort_keys=True, default=str)
    return hashlib.sha256(body.encode()).hexdigest()


def cached(key: str):
    """The stored answer for this key: a finished result, or a started run's result once its run_dir has one."""
    f = CACHE / f"{key}.json"
    try:
        c = json.loads(f.read_bytes())
        if "result" in c:
            return c["result"]
        res = Path(c["run_dir"]) / "result.json"
        out = json.loads(res.read_bytes()) if res.is_file() else None
        return None if isinstance(out, dict) and "error" in out else out    # a run that failed is run again, not repeated
    except (OSError, ValueError, KeyError):
        return None


def store(key: str, out: dict):
    CACHE.mkdir(parents=True, exist_ok=True)
    keep = dict(run_dir=out["run_dir"]) if out.get("status") == "started" else dict(result=out)
    tmp = CACHE / f"{key}.part"
    tmp.write_text(json.dumps(keep, default=str))
    tmp.replace(CACHE / f"{key}.json")


CALIBRATION = "calibration.json"
MIN_POINTS = 3


def regime(tool: str, result: dict) -> str:
    """The bin a result's calibration holds in: Mach for compressible flow, speed for airflow, tip Mach for a rotor,
    one bin for the rest. shortcut: coarse bins by hand; finer (Reynolds number, mesh level) once there is data to fill them."""
    if tool.startswith("airflow_compressible"):
        return f"mach {math.floor((result.get('mach') or 0) * 10) / 10:.1f}"
    if tool.startswith("airflow"):
        return f"mesh {result.get('cells') and round(math.log10(result['cells']))}, speed {2 ** round(math.log2(max(result.get('speed_ms') or 1, 1)))} m/s"
    if tool == "rotor_hover":
        return f"tip mach {math.floor(((result.get('hover') or {}).get('tip_mach') or 0) * 10) / 10:.1f}"
    return "all"


def pick(result, path: str):
    """A value inside a result by its dotted path (surfaces.wing.flutter_ms, curve.0.ct)."""
    v = result
    for k in path.split("."):
        v = v[int(k)] if isinstance(v, list) else v[k]
    return v


def log_test(record_path: str, quantity: str, value: float, unit: str, uncertainty: float, method: str) -> dict:
    """A measurement of a recorded result: kept in the records folder's tests/ (with the record's sha256) and added to
    its calibration.json under the record's tool and regime."""
    rec_p = Path(record_path).expanduser()
    try:
        rec = json.loads(rec_p.read_bytes())
        predicted = float(pick(rec["result"], quantity))
    except (OSError, ValueError):
        return {"error": f"no run record at {rec_p}"}
    except (KeyError, IndexError, TypeError):
        return {"error": f"{quantity}: not a number in that record's result (a dotted path, e.g. drag_N or surfaces.wing.flutter_ms)"}
    if not (value == value and uncertainty >= 0 and predicted):
        return {"error": "value a number, uncertainty 0 or more, and a predicted value that isn't zero"}
    d = rec_p.parent
    tool, reg = rec["tool"], regime(rec["tool"], rec["result"])
    test = dict(record=rec_p.name, record_sha256=sha(rec_p), tool=tool, regime=reg, quantity=quantity, predicted=predicted,
                measured=dict(value=value, unit=unit, uncertainty=uncertainty, method=method),
                logged_utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    (d / "tests").mkdir(exist_ok=True)
    tp = d / "tests" / f"{time.strftime('%Y%m%dT%H%M%S', time.gmtime())}-{tool}-{secrets.token_hex(3)}.json"
    tp.write_text(json.dumps(test, indent=1))
    cal_p = d / CALIBRATION
    cal = json.loads(cal_p.read_bytes()) if cal_p.is_file() else {}
    pts = cal.setdefault(tool, {}).setdefault(reg, {}).setdefault(quantity, [])
    if pts and pts[0]["unit"] != unit:
        tp.unlink()
        return {"error": f"{quantity} is logged in {pts[0]['unit']} here, not {unit}"}
    pts.append(dict(predicted=predicted, measured=value, uncertainty=uncertainty, unit=unit, test=tp.name))
    cal_p.write_text(json.dumps(cal, indent=1))
    return dict(test=str(tp), calibration=str(cal_p), tool=tool, regime=reg, quantity=quantity, predicted=predicted,
                points_in_regime=len(pts), corrects_from=MIN_POINTS)


def calibrated(tool: str, args: dict, out: dict) -> dict:
    """Beside the raw result, for each quantity with MIN_POINTS or more measurements in this regime and a raw value
    inside the predicted range they span: the measured / predicted ratio's mean applied, with a band of twice its
    scatter (and the tests' own uncertainty)."""
    import statistics
    cal_p = folder(args) / CALIBRATION
    try:
        cal = json.loads(cal_p.read_bytes()).get(tool, {}).get(regime(tool, out), {})
    except (OSError, ValueError):
        return {}
    got = {}
    for q, pts in cal.items():
        try:
            raw = float(pick(out, q))
        except (KeyError, IndexError, TypeError, ValueError):
            continue
        lo, hi = min(p["predicted"] for p in pts), max(p["predicted"] for p in pts)
        if len(pts) < MIN_POINTS or not lo <= raw <= hi:
            continue
        r = [p["measured"] / p["predicted"] for p in pts]
        f = statistics.fmean(r)
        s = math.hypot(statistics.stdev(r), statistics.fmean(p["uncertainty"] / abs(p["predicted"]) for p in pts))
        got[q] = dict(raw=raw, corrected=round(raw * f, 6), band=[round(raw * (f - 2 * s), 6), round(raw * (f + 2 * s), 6)],
                      factor=round(f, 4), points=len(pts), unit=pts[0]["unit"], regime=regime(tool, out), fitted_over=[lo, hi])
    return got


def recorded(fn):
    """The tool, with a run record written for each answer (not for a still-running status)."""
    sig = inspect.signature(fn)

    @functools.wraps(fn)
    def wrap(*a, **k):
        from . import bands, runlog, sharing
        t0 = time.time()
        b = sig.bind(*a, **k)
        b.apply_defaults()
        args, tool = dict(b.arguments), fn.__name__
        key = cache_key(tool, args) if tool in CACHED else None
        hit = None if not key or args.get("fresh") else cached(key)
        if hit is not None:
            out = dict(hit, cached=dict(key=key, note="an exact repeat (same arguments, input files, and code and solver "
                                                      "versions): the stored result. fresh=true runs it again"))
            out.pop("record", None)
        else:
            before = None if not key else runlog.failed_before(key)
            try:
                out = fn(*a, **k)
            except Exception as e:
                runlog.note(tool, args, {"error": f"{type(e).__name__}: {e}"}, t0, key)
                raise
            if key and isinstance(out, dict) and "error" not in out and (out.get("status") == "started" or "stage" not in out):
                try:
                    store(key, out)
                except OSError:
                    pass
            if before and isinstance(out, dict) and "error" not in out:
                out["failed_before"] = dict(before, note="exactly this run failed last time: the same cause will stop it again unless it was the machine's")
        if isinstance(out, dict) and "error" not in out and "stage" not in out and out.get("status") != "started":
            if u := bands.uncertainty(tool, out):
                out["uncertainty"] = u
            if c := calibrated(tool, args, out):
                out["calibrated"] = c
        if isinstance(out, dict) and not ("stage" in out and "error" not in out):
            try:
                out["record"] = write(tool, args, out, t0)
            except OSError as e:
                out["record_error"] = f"the run record was not written: {e}"
            if runlog.note(tool, args, out, t0, key) and runlog.numbers(runlog.started(tool), args, out, 0) and out.get("status") != "started":
                if o := sharing.offer():
                    out["share"] = o
                else:
                    sharing.finished()
        return out
    return wrap
