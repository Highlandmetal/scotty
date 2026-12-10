"""A run record beside every result, for a firm's quality system: what was asked, the exact input files (sha256),
Scotty's own code (sha256) and every solver version it pins, the machine, and the result. Written to a records folder
beside the design (or the run), or to SCOTTY_RECORDS when a firm keeps them in one place.
"""
from __future__ import annotations

import functools
import hashlib
import inspect
import json
import os
import platform
import secrets
import sys
import time
from importlib import metadata
from pathlib import Path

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


def inputs(args: dict) -> dict:
    """sha256 of every file the call names, the meshes a design names, and the top-level .json of a named folder."""
    out = {}

    def add(p: Path):
        if p.is_file() and str(p) not in out:
            out[str(p)] = sha(p)
            if p.suffix == ".json":
                try:
                    d = json.loads(p.read_text())
                except ValueError:
                    return
                for part in d.get("parts", []) if isinstance(d, dict) else []:
                    m = part.get("mesh") if isinstance(part, dict) else None
                    for f in [m] if isinstance(m, str) else (m or []):
                        if (p.parent / f).is_file():
                            out[str((p.parent / f).resolve())] = sha(p.parent / f)
    for v in args.values():
        if isinstance(v, str) and v and len(v) < 4096:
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
    for v in args.values():
        if isinstance(v, str) and v and len(v) < 4096:
            p = Path(v).expanduser()
            try:
                if p.is_file():
                    return p.resolve().parent / "records"
                if p.is_dir():
                    return p.resolve() / "records"
            except OSError:
                pass
    return Path.home() / ".local" / "share" / "scotty" / "records"


def write(tool: str, args: dict, out, t0: float) -> str:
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
               result=out, offline=os.environ.get("SCOTTY_OFFLINE") not in (None, "", "0"), note=NOTE)
    d = folder(args)
    d.mkdir(parents=True, exist_ok=True)
    last = sorted(d.glob("*.json"))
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
    recs = sorted(Path(d).expanduser().glob("*.json"))
    broken = []
    for a, b in zip(recs, recs[1:]):
        try:
            prev = json.loads(b.read_text()).get("previous_sha256")
        except ValueError:
            broken.append(f"{b.name}: not a record")
            continue
        if prev != hashlib.sha256(a.read_bytes()).hexdigest():
            broken.append(f"{b.name}: does not follow {a.name}")
    return dict(folder=str(d), records=len(recs), intact=not broken, broken=broken)


def recorded(fn):
    """The tool, with a run record written for each answer (not for a still-running status)."""
    sig = inspect.signature(fn)

    @functools.wraps(fn)
    def wrap(*a, **k):
        t0 = time.time()
        out = fn(*a, **k)
        if isinstance(out, dict) and not ("stage" in out and "error" not in out):
            b = sig.bind(*a, **k)
            b.apply_defaults()
            try:
                out["record"] = write(fn.__name__, dict(b.arguments), out, t0)
            except OSError as e:
                out["record_error"] = f"the run record was not written: {e}"
        return out
    return wrap
